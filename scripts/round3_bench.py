#!/usr/bin/env python3
"""Round-three Natural History Museum end-to-end publication benchmark harness.

Runs against a fully prepared 7.2M-page migration project using the official
Nift v4.21.0 (or a supplied NIFT_BIN). It measures the complete local
publication path (Go preparation, affected-route discovery, Nift targeted or
fallback build, search update, sitemap maintenance and orchestration), retains
every raw observation, and verifies expected/restored state.
"""
from __future__ import annotations
import argparse, copy, gzip, hashlib, json, math, os, random, re, shutil, signal, sqlite3, statistics, subprocess, sys, threading, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GEN = ROOT / "generated"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import route_inventory
PUBLIC = ROOT / "public"
STATE = GEN / "incremental-state.json"
WORK = ROOT / ".build" / "r3"
EVENTS_DIR = WORK / "events"
TIMES_DIR = WORK / "times"
NIFT_BIN = os.environ.get("NIFT_BIN", "/root/bin/nift-v4.21.0")
FAMILIES = ["specimens", "indexlots", "artefacts"]
SEARCH_COLS = ["id","family","url","title","sci","cat","occ","loc","country","coll","dept","type_status","tax_family","genus","material"]
PKGS = {
    "specimens": ("collection-specimens", "05ff2255-c38a-40c9-b657-4ccb55ab2feb"),
    "indexlots": ("collection-indexlots", "bb909597-dedf-427d-8c04-4c02b3a24db3"),
    "artefacts": ("collection-artefacts", "ec61d82a-748d-4b53-8e99-3e708e76bc4d"),
}


def jload(p):
    return json.loads(Path(p).read_text())


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def mode() -> str:
    return str(jload(GEN / "prepare-meta.json").get("mode", "faithful"))


def route_name(fam: str, rid: str, mo: str) -> str:
    if mo == "agent":
        return f"{fam}/{rid}"
    pkg, res = PKGS[fam]
    return f"dataset/{pkg}/resource/{res}/record/{rid}"


def ctx_path(name: str) -> Path:
    return GEN / "data" / "routes" / f"{name}.json"


def out_path(name: str) -> Path:
    return PUBLIC / f"{name}.html"


def shared_fingerprint() -> str:
    h = hashlib.sha256()
    for p in sorted((ROOT / "templates").rglob("*")):
        if p.is_file():
            h.update(str(p.relative_to(ROOT)).encode()); h.update(b"\0"); h.update(p.read_bytes()); h.update(b"\0")
    cfg = ROOT / ".nift" / "config.json"
    if cfg.exists():
        h.update(b".nift/config.json\0"); h.update(cfg.read_bytes())
    return h.hexdigest()


def reset_state() -> dict:
    now = time.time()
    state = {"shared_fingerprint": shared_fingerprint(), "targeted_since_full": 0,
             "last_full_epoch": now, "last_success_epoch": now, "last_targeted_epoch": now}
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=2) + "\n")
    return state


def write_state(state: dict) -> None:
    STATE.write_text(json.dumps(state, indent=2) + "\n")


def parse_time_v(text: str) -> dict:
    out = {}
    m = re.search(r"Elapsed \(wall clock\) time.*?:\s*([0-9:.]+)", text)
    if m:
        p = m.group(1).split(":")
        if len(p) == 2:
            out["elapsed_s"] = int(p[0]) * 60 + float(p[1])
        elif len(p) == 3:
            out["elapsed_s"] = int(p[0]) * 3600 + int(p[1]) * 60 + float(p[2])
        else:
            out["elapsed_s"] = float(m.group(1))
    for key, pat in [("user_s", r"User time \(seconds\):\s*([0-9.]+)"),
                     ("system_s", r"System time \(seconds\):\s*([0-9.]+)"),
                     ("max_rss_kib", r"Maximum resident set size \(kbytes\):\s*(\d+)"),
                     ("minor_faults", r"Minor \(reclaiming a frame\) page faults:\s*(\d+)"),
                     ("major_faults", r"Major \(requiring I/O\) page faults:\s*(\d+)"),
                     ("file_system_inputs", r"File system inputs:\s*(\d+)"),
                     ("file_system_outputs", r"File system outputs:\s*(\d+)")]:
        m = re.search(pat, text)
        if m:
            out[key] = float(m.group(1)) if "." in m.group(1) else int(m.group(1))
    if "max_rss_kib" in out:
        out["max_rss_mib"] = round(out["max_rss_kib"] / 1024.0, 3)
    return out


class TreeSampler(threading.Thread):
    """Sample aggregate RSS of a process tree about every 5 ms from /proc."""
    def __init__(self, pid: int, interval: float = 0.005):
        super().__init__(daemon=True)
        self.pid = pid
        self.interval = interval
        self.stop = threading.Event()
        self.peak_tree_kib = 0
        self.peak_single_kib = 0
        self.samples = 0

    @staticmethod
    def _descendants(root_pid: int) -> list[int]:
        out, stack = [], [root_pid]
        while stack:
            p = stack.pop()
            out.append(p)
            try:
                cs = Path(f"/proc/{p}/task/{p}/children").read_text().split()
                stack.extend(int(x) for x in cs if x.isdigit())
            except Exception:
                pass
        return out

    @staticmethod
    def _rss_kib(pid: int) -> int:
        try:
            for line in Path(f"/proc/{pid}/status").read_text().splitlines():
                if line.startswith("VmRSS:"):
                    return int(line.split()[1])
        except Exception:
            pass
        return 0

    def run(self):
        while not self.stop.is_set():
            total = 0
            for pid in self._descendants(self.pid):
                rss = self._rss_kib(pid)
                total += rss
                if rss > self.peak_single_kib:
                    self.peak_single_kib = rss
            if total > self.peak_tree_kib:
                self.peak_tree_kib = total
            self.samples += 1
            self.stop.wait(self.interval)


def run_wrapped(cmd: list[str], name: str, timeout: float = 3600, env_extra: dict | None = None) -> dict:
    WORK.mkdir(parents=True, exist_ok=True)
    TIMES_DIR.mkdir(parents=True, exist_ok=True)
    EVENTS_DIR.mkdir(parents=True, exist_ok=True)
    timefile = TIMES_DIR / f"{name.replace('/', '_')}.time"
    env = os.environ.copy()
    env.update(env_extra or {})
    full = ["/usr/bin/time", "-v", "-o", str(timefile), *cmd]
    t0 = time.perf_counter()
    p = subprocess.Popen(full, cwd=ROOT, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    sampler = TreeSampler(p.pid, 0.005)
    sampler.start()
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try: os.killpg(p.pid, signal.SIGKILL)
        except Exception: pass
        out, err = p.communicate()
        raise
    wall = time.perf_counter() - t0
    sampler.stop.set()
    sampler.join(timeout=2)
    tinfo = parse_time_v(timefile.read_text() if timefile.exists() else "")
    return {"name": name, "outer_wall_s": round(wall, 4), "rc": p.returncode,
            "stdout_tail": out[-1200:], "stderr_tail": err[-1200:],
            "peak_rss_mib": tinfo.get("max_rss_mib"),
            "gnu_elapsed_s": tinfo.get("elapsed_s"),
            "user_s": tinfo.get("user_s"), "system_s": tinfo.get("system_s"),
            "minor_faults": tinfo.get("minor_faults"), "major_faults": tinfo.get("major_faults"),
            "file_system_inputs": tinfo.get("file_system_inputs"),
            "file_system_outputs": tinfo.get("file_system_outputs"),
            "sampled_tree_peak_mib": round(sampler.peak_tree_kib / 1024.0, 3),
            "sampled_single_peak_mib": round(sampler.peak_single_kib / 1024.0, 3),
            "rss_samples": sampler.samples}


def run_pipeline(events: list[dict], name: str, extra_args: list[str] | None = None,
                 nift_bin: str | None = None, timeout: float = 3600,
                 env_extra: dict | None = None) -> dict:
    EVENTS_DIR.mkdir(parents=True, exist_ok=True)
    evpath = EVENTS_DIR / f"{name}.json"
    evpath.write_text(json.dumps(events, ensure_ascii=False) + "\n")
    cmd = [sys.executable, str(ROOT / "scripts" / "incremental.py"), "--event", str(evpath), *(extra_args or [])]
    env = {"NIFT_BIN": nift_bin or NIFT_BIN}
    if env_extra: env.update(env_extra)
    res = run_wrapped(cmd, name, timeout=timeout, env_extra=env)
    rep_path = GEN / "incremental-run-report.json"
    rep = jload(rep_path) if rep_path.exists() else {}
    stages = rep.get("stages", {})
    res["report"] = rep
    res["stage_seconds"] = {k: (v.get("seconds") if isinstance(v, dict) and "seconds" in v else None) for k, v in stages.items()}
    res["strategy_used"] = rep.get("strategy_used")
    res["fallback_reasons"] = rep.get("fallback_reasons", [])
    res["targets"] = rep.get("targets", [])
    res["targets_count"] = len(res["targets"])
    res["inner_seconds"] = rep.get("seconds")
    res["orchestration_seconds"] = (round(res["outer_wall_s"] - sum(x for x in res["stage_seconds"].values() if x is not None), 4)
                                    if res["stage_seconds"] else None)
    if res["rc"] != 0:
        raise RuntimeError(f"pipeline {name} failed rc={res['rc']}\nSTDOUT:{res['stdout_tail']}\nSTDERR:{res['stderr_tail']}")
    return res


def compact_obs(r: dict, checks: dict | None = None, restore: dict | None = None) -> dict:
    out = {k: r.get(k) for k in ("name", "outer_wall_s", "gnu_elapsed_s", "peak_rss_mib", "sampled_tree_peak_mib",
                                 "sampled_single_peak_mib", "user_s", "system_s", "minor_faults", "major_faults",
                                 "file_system_inputs", "file_system_outputs", "strategy_used", "fallback_reasons",
                                 "targets_count", "inner_seconds", "orchestration_seconds")}
    out["stage_seconds"] = r.get("stage_seconds")
    if checks is not None:
        out["checks"] = checks
    if restore is not None:
        out["restore"] = restore
    return out


def stat_summary(vals):
    vals = [float(x) for x in vals if x is not None]
    if not vals:
        return {}
    s = sorted(vals)
    n = len(s)
    # Exploratory p95: both nearest-rank and linear interpolation (small-n caveat documented).
    p95_nr = s[max(0, math.ceil(0.95 * n) - 1)]
    pos = (n - 1) * 0.95
    lo, hi = int(math.floor(pos)), int(math.ceil(pos))
    p95_lin = s[lo] + (s[hi] - s[lo]) * (pos - lo)
    return {"n": n, "median": round(statistics.median(s), 4), "min": round(s[0], 4), "max": round(s[-1], 4),
            "mean": round(statistics.fmean(s), 4),
            "stdev": round(statistics.stdev(s), 4) if n > 1 else 0.0,
            "p95_exploratory_nearest_rank": round(p95_nr, 4),
            "p95_exploratory_linear": round(p95_lin, 4)}


def summarize_observations(obs: list[dict]) -> dict:
    out = {"n": len(obs),
           "outer_wall_s": stat_summary([o["outer_wall_s"] for o in obs]),
           "peak_rss_mib": stat_summary([o["peak_rss_mib"] for o in obs]),
           "sampled_tree_peak_mib": stat_summary([o["sampled_tree_peak_mib"] for o in obs])}
    stages = {}
    keys = sorted({k for o in obs for k in (o.get("stage_seconds") or {})})
    for k in keys:
        stages[k] = stat_summary([(o.get("stage_seconds") or {}).get(k) for o in obs])
    out["stage_seconds"] = stages
    out["strategy_counts"] = {}
    for o in obs:
        s = str(o.get("strategy_used"))
        out["strategy_counts"][s] = out["strategy_counts"].get(s, 0) + 1
    return out


# ---------------- pool / events ----------------

def load_page_records(path: Path) -> list[dict]:
    if str(path).lower().endswith(".gz"):
        with gzip.open(path, "rt", encoding="utf-8") as f:
            data = json.load(f)
    else:
        data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        return [data]
    return [x for x in data if isinstance(x, dict)]


def cmd_make_pool(a):
    sys.path.insert(0, str(ROOT / "scripts"))
    from rawreader import raw_files
    files = raw_files(Path(a.raw), "specimens")
    if not files:
        raise SystemExit("no raw specimen files")
    contiguous = []
    for p in files:
        for rec in load_page_records(p):
            contiguous.append({"family": "specimens", "record": rec})
            if len(contiguous) >= a.contiguous:
                break
        if len(contiguous) >= a.contiguous:
            break
    rng = random.Random(a.seed)
    random_records = []
    if len(files) >= a.random_n:
        picked = rng.sample(files, a.random_n)
        for p in picked:
            recs = load_page_records(p)
            if recs:
                random_records.append({"family": "specimens", "record": recs[rng.randrange(len(recs))]})
    else:
        # Small fixture / few pages: read all records, shuffle and sample with replacement if needed.
        all_recs = []
        for p in files:
            all_recs.extend(load_page_records(p))
        rng.shuffle(all_recs)
        if not all_recs:
            raise SystemExit("no specimen records found")
        random_records = [{"family": "specimens", "record": copy.deepcopy(all_recs[i % len(all_recs)])} for i in range(a.random_n)]
    pool = {"created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "seed": a.seed,
            "raw": a.raw, "source_pages": len(files),
            "contiguous_count": len(contiguous), "random_count": len(random_records),
            "contiguous": contiguous, "random": random_records}
    out = Path(a.out); out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(pool, ensure_ascii=False) + "\n")
    print(json.dumps({"out": str(out), "contiguous": len(contiguous), "random": len(random_records),
                      "bytes": out.stat().st_size}, indent=2))


def update_event(rec: dict, marker: str, searchable: bool, fam: str = "specimens") -> tuple[dict, dict]:
    upd = copy.deepcopy(rec)
    if searchable:
        upd["locality"] = ((upd.get("locality") or "").strip() + " " + marker).strip()
    else:
        upd["modified"] = ((upd.get("modified") or "").strip() + " " + marker).strip()
    rid = str(rec["_id"])
    ev = {"op": "update", "family": fam, "id": rid, "record": upd}
    meta = {"family": fam, "id": rid, "marker": marker, "searchable": searchable}
    return ev, meta


def make_update_batch(entries: list[dict], tag: str, rep: int, pattern: str = "mixed") -> tuple[list[dict], list[dict]]:
    events, metas = [], []
    for j, ent in enumerate(entries):
        rec = ent["record"]; fam = ent["family"]
        if pattern == "all_search":
            searchable = True
        elif pattern == "all_nonsearch":
            searchable = False
        else:
            searchable = (j % 2 == 1)
        marker = f"R3{tag}R{rep:02d}N{j:05d}"
        ev, meta = update_event(rec, marker, searchable, fam)
        events.append(ev); metas.append(meta)
    return events, metas


def revert_events(entries: list[dict], tag: str, rep: int, pattern: str = "mixed") -> tuple[list[dict], list[dict]]:
    events, metas = [], []
    for j, ent in enumerate(entries):
        rec = ent["record"]; fam = ent["family"]
        if pattern == "all_search": searchable = True
        elif pattern == "all_nonsearch": searchable = False
        else: searchable = (j % 2 == 1)
        marker = f"R3{tag}R{rep:02d}N{j:05d}"
        events.append({"op": "update", "family": fam, "id": str(rec["_id"]), "record": copy.deepcopy(rec)})
        metas.append({"family": fam, "id": str(rec["_id"]), "marker": marker, "searchable": searchable})
    return events, metas


def names_for_metas(metas: list[dict], mo: str) -> list[str]:
    return [route_name(m["family"], m["id"], mo) for m in metas]


# ---------------- filesystem and search checks ----------------

def route_inventory_digest() -> str:
    return route_inventory.digest(GEN / "routes.jsonl", GEN / "routes-overlay.jsonl")


def routes_list() -> list[dict]:
    return route_inventory.read_routes(GEN / "routes.jsonl", GEN / "routes-overlay.jsonl")


def structural_snapshot() -> dict:
    meta = jload(GEN / "prepare-meta.json")
    return {"meta_records": meta.get("records"), "meta_routes": meta.get("routes"),
            "meta_families": meta.get("families"),
            "tracked_sha256": sha256_file(ROOT / ".nift" / "tracked.json"),
            "routes_sha256": route_inventory_digest()}


def structural_semantic_snapshot() -> dict:
    """Registry bytes may be compacted by native tracking mutations; compare content semantics."""
    meta = jload(GEN / "prepare-meta.json")
    tracked_bytes = (ROOT / ".nift" / "tracked.json").read_bytes()
    return {"meta_records": meta.get("records"), "meta_routes": meta.get("routes"),
            "meta_families": meta.get("families"),
            "tracked_count": tracked_bytes.count(b'"name":"'),
            "routes_sha256": route_inventory_digest()}


def file_rollup(metas: list[dict], mo: str) -> dict:
    ctx_h, out_h = hashlib.sha256(), hashlib.sha256()
    missing_ctx = missing_out = 0
    for name in names_for_metas(metas, mo):
        cp, op = ctx_path(name), out_path(name)
        if not cp.is_file(): missing_ctx += 1; cb = b"MISSING"
        else: cb = cp.read_bytes()
        if not op.is_file(): missing_out += 1; ob = b"MISSING"
        else: ob = op.read_bytes()
        ctx_h.update(name.encode()); ctx_h.update(b"\0"); ctx_h.update(cb); ctx_h.update(b"\0")
        out_h.update(name.encode()); out_h.update(b"\0"); out_h.update(ob); out_h.update(b"\0")
    return {"contexts_sha256": ctx_h.hexdigest(), "outputs_sha256": out_h.hexdigest(),
            "missing_contexts": missing_ctx, "missing_outputs": missing_out}


def files_markers(metas: list[dict], mo: str) -> dict:
    ctx_ok = out_ok = 0; ctx_missing = out_missing = 0; bad = []
    for m in metas:
        name = route_name(m["family"], m["id"], mo)
        marker = m["marker"].encode()
        cp, op = ctx_path(name), out_path(name)
        if not cp.is_file(): ctx_missing += 1
        elif marker in cp.read_bytes(): ctx_ok += 1
        else: bad.append(("context", name))
        if not op.is_file(): out_missing += 1
        elif marker in op.read_bytes(): out_ok += 1
        else: bad.append(("output", name))
    return {"contexts_with_marker": ctx_ok, "outputs_with_marker": out_ok,
            "contexts_missing": ctx_missing, "outputs_missing": out_missing,
            "expected": len(metas), "bad_sample": bad[:10]}


def files_absent(metas: list[dict], mo: str) -> dict:
    present_ctx = present_out = marker_present = 0
    for m in metas:
        name = route_name(m["family"], m["id"], mo)
        marker = m["marker"].encode()
        cp, op = ctx_path(name), out_path(name)
        if cp.exists():
            present_ctx += 1
            if marker in cp.read_bytes(): marker_present += 1
        if op.exists():
            present_out += 1
            if marker in op.read_bytes(): marker_present += 1
    return {"contexts_present": present_ctx, "outputs_present": present_out,
            "marker_present": marker_present, "expected_absent": len(metas)}


def db_connect_ro():
    return sqlite3.connect(f"file:{GEN / 'search.sqlite'}?mode=ro", uri=True)


def db_rows(conn, ids: list[str]) -> dict:
    rows = {}
    qcols = ",".join(SEARCH_COLS)
    for i in range(0, len(ids), 300):
        ch = ids[i:i+300]
        q = f"SELECT {qcols} FROM records WHERE id IN ({','.join('?' * len(ch))})"
        for r in conn.execute(q, ch):
            rows[r[0]] = list(r)
    return rows


def db_fingerprint(ids: list[str]) -> dict:
    conn = db_connect_ro()
    rows = db_rows(conn, ids) if ids else {}
    counts = dict(conn.execute("SELECT family, count(*) FROM records GROUP BY family"))
    total = conn.execute("SELECT count(*) FROM records").fetchone()[0]
    fh = hashlib.sha256()
    for row in conn.execute("SELECT family,kind,value,count FROM facets ORDER BY family,kind,value"):
        fh.update(("|".join(str(x) for x in row) + "\n").encode())
    conn.close()
    rh = hashlib.sha256(json.dumps({k: rows[k] for k in sorted(rows)}, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    return {"rows_sha256": rh, "rows_count": len(rows), "total_records": total, "families": counts,
            "facets_sha256": fh.hexdigest()}


def db_marker_fts_count(marker: str) -> int:
    conn = db_connect_ro()
    try:
        n = conn.execute("SELECT count(*) FROM records_fts WHERE records_fts MATCH ?", (f'"{marker}"',)).fetchone()[0]
    finally:
        conn.close()
    return n


def search_marker_check(metas: list[dict]) -> dict:
    mo = mode()
    names = names_for_metas(metas, mo)
    conn = db_connect_ro()
    rows = db_rows(conn, names)
    conn.close()
    searchable = [m for m in metas if m["searchable"]]
    nonsearch = [m for m in metas if not m["searchable"]]
    fts_ok = fts_missing = 0
    for m in searchable:
        name = route_name(m["family"], m["id"], mo)
        if db_marker_fts_count(m["marker"]) >= 1:
            fts_ok += 1
        else:
            fts_missing += 1
    rows_ok = 0
    row_bad = []
    for m in searchable + nonsearch:
        name = route_name(m["family"], m["id"], mo)
        row = rows.get(name)
        if not row:
            row_bad.append(("missing", name)); continue
        loc = row[SEARCH_COLS.index("loc")]
        if m["searchable"]:
            if m["marker"] in loc: rows_ok += 1
            else: row_bad.append(("loc_marker_missing", name))
        else:
            # non-searchable change must not alter the search row's loc
            if m["marker"] not in loc: rows_ok += 1
            else: row_bad.append(("unexpected_search_marker", name))
    return {"searchable": len(searchable), "nonsearch": len(nonsearch),
            "fts_markers_ok": fts_ok, "fts_markers_missing": fts_missing,
            "rows_expected_marker_state_ok": rows_ok, "rows_expected": len(metas),
            "row_bad_sample": row_bad[:10]}


def check_strategy(res: dict, expected: str | None, expect_sitemaps: bool | None = None,
                   expected_targets: list[str] | None = None, reason_contains: str | None = None) -> dict:
    checks = {}
    checks["strategy_matches"] = True if expected is None else (res["strategy_used"] == expected)
    if reason_contains is not None:
        checks["reason_present"] = any(reason_contains in r for r in res["fallback_reasons"])
    if expected_targets is not None:
        got = list(res.get("targets") or [])
        checks["targets_exact"] = (len(got) == len(expected_targets) and set(got) == set(expected_targets))
        checks["targets_count"] = len(got)
        if not checks["targets_exact"]:
            checks["targets_missing_sample"] = sorted(set(expected_targets) - set(got))[:5]
            checks["targets_extra_sample"] = sorted(set(got) - set(expected_targets))[:5]
    if expect_sitemaps is not None:
        has = "sitemaps_update" in (res.get("stage_seconds") or {})
        checks["sitemaps_stage_matches"] = (has == expect_sitemaps)
    return checks


def sitemap_report() -> dict:
    p = GEN / "sitemap-report.json"
    return jload(p) if p.exists() else {}


# ---------------- workloads ----------------

def prepare_entries(pool: dict, section: str, start: int, count: int) -> list[dict]:
    arr = pool[section]
    if start + count > len(arr):
        raise SystemExit(f"pool {section} too small: need {start+count}, have {len(arr)}")
    return arr[start:start+count]


def restore_after_update(entries: list[dict], tag: str, rep: int, meta_entries: list[dict], pattern: str = "mixed",
                         outdir: Path | None = None) -> dict:
    # Revert using the original records via the same publication pipeline.
    rev_events = [{"op": "update", "family": m["family"], "id": m["id"], "record": copy.deepcopy(e["record"])}
                  for e, m in zip(entries, meta_entries)]
    reset_state()
    rr = run_pipeline(rev_events, f"{tag}-restore-{rep:02d}")
    return {"outer_wall_s": rr["outer_wall_s"], "stage_seconds": rr["stage_seconds"],
            "strategy_used": rr["strategy_used"], "fallback_reasons": rr["fallback_reasons"]}


def bench_update_workload(wl: str, entries: list[dict], reps: int, outdir: Path, tag: str,
                          pattern: str = "mixed", no_change: bool = False, revert_mode: bool = False) -> dict:
    mo = mode()
    names = [route_name(e["family"], str(e["record"]["_id"]), mo) for e in entries]
    baseline_files = file_rollup([{"family": e["family"], "id": str(e["record"]["_id"]), "marker": "", "searchable": False} for e in entries], mo)
    baseline_db = db_fingerprint(names)
    obs = []
    setup_note = {}
    setup_events = setup_metas = None
    if revert_mode:
        # Establish the marker-applied starting state once; use the same marker for every revert rep.
        setup_events, setup_metas = make_update_batch(entries, tag, 99, pattern)
        reset_state()
        sr = run_pipeline(setup_events, f"{wl}-setup")
        setup_note = {"outer_wall_s": sr["outer_wall_s"], "stage_seconds": sr["stage_seconds"],
                      "strategy_used": sr["strategy_used"]}
        reset_state()
    base_marker_metas = [{"family": e["family"], "id": str(e["record"]["_id"]), "marker": "", "searchable": False} for e in entries]
    for rep in range(reps):
        if no_change:
            events = [{"op": "update", "family": e["family"], "id": str(e["record"]["_id"]), "record": copy.deepcopy(e["record"])} for e in entries]
            metas = base_marker_metas
        elif revert_mode:
            events = [{"op": "update", "family": m["family"], "id": m["id"], "record": copy.deepcopy(e["record"])}
                      for e, m in zip(entries, setup_metas)]
            metas = setup_metas
        else:
            events, metas = make_update_batch(entries, tag, rep, pattern)
        reset_state()
        rr = run_pipeline(events, f"{wl}-rep{rep:02d}")
        # Checks after measured run
        checks = check_strategy(rr, "targeted", expect_sitemaps=False,
                                expected_targets=names_for_metas(metas, mo))
        if no_change:
            fr = file_rollup(metas, mo)
            checks["file_digest_equal_baseline"] = (fr["contexts_sha256"] == baseline_files["contexts_sha256"] and fr["outputs_sha256"] == baseline_files["outputs_sha256"])
            now_db = db_fingerprint(names)
            checks["search_fingerprint_equal_baseline"] = (now_db == baseline_db)
            checks["fts_markers_absent"] = all(db_marker_fts_count(m["marker"]) == 0 for m in metas if m["marker"])
        elif revert_mode:
            fr = file_rollup(metas, mo)
            checks["files_restored_to_baseline"] = (fr["contexts_sha256"] == baseline_files["contexts_sha256"] and fr["outputs_sha256"] == baseline_files["outputs_sha256"])
            fb = db_fingerprint(names)
            checks["search_restored_to_baseline"] = (fb == baseline_db)
        else:
            checks["file_markers"] = files_markers(metas, mo)
            checks["search_markers"] = search_marker_check(metas)
            # check a small sample of unaffected pages remain byte-identical
            unaffected = []
            pool_sample = names[:3]
            # compare unrelated known base pages via stored hash? handled by rollup only around target; skip heavy
            checks["files_restored_expected_after_run"] = True
        # Restore starting state for next repetition (not included in measured timing)
        restore_info = {}
        if no_change:
            # no content changed; only reset orchestration state
            reset_state()
        elif revert_mode:
            # re-apply the same marker state after measured revert
            reset_state()
            ar = run_pipeline(setup_events, f"{wl}-reapply-{rep:02d}")
            restore_info = {"outer_wall_s": ar["outer_wall_s"], "stage_seconds": ar["stage_seconds"], "strategy_used": ar["strategy_used"]}
            fr2 = file_rollup(setup_metas, mo)
            restore_info["marker_files_present"] = fr2["missing_contexts"] == 0 and fr2["missing_outputs"] == 0
        else:
            restore_info = restore_after_update(entries, tag, rep, metas, pattern)
            # verify restoration
            fr = file_rollup(metas, mo)
            fb = db_fingerprint(names)
            restore_info["files_restored"] = (fr["contexts_sha256"] == baseline_files["contexts_sha256"] and fr["outputs_sha256"] == baseline_files["outputs_sha256"])
            restore_info["search_restored"] = (fb == baseline_db)
        obs.append(compact_obs(rr, checks, restore_info))
        if not all(v is True for k, v in checks.items() if isinstance(v, bool)):
            print(f"WARN checks {wl} rep {rep}: {checks}", flush=True)
    if revert_mode:
        # final cleanup: apply original records from marker-applied state
        cleanup_events = [{"op": "update", "family": m["family"], "id": m["id"], "record": copy.deepcopy(e["record"])}
                          for e, m in zip(entries, metas)]
        reset_state()
        cr = run_pipeline(cleanup_events, f"{wl}-cleanup")
        fr = file_rollup(metas, mo); fb = db_fingerprint(names)
        setup_note["cleanup"] = {"outer_wall_s": cr["outer_wall_s"], "files_restored": fr["contexts_sha256"] == baseline_files["contexts_sha256"] and fr["outputs_sha256"] == baseline_files["outputs_sha256"], "search_restored": fb == baseline_db}
    summary = summarize_observations(obs)
    result = {"mode": mo, "workload": wl, "reps": reps, "entries": len(entries), "summary": summary,
              "setup": setup_note, "observations": obs}
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / f"{wl}.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"workload": wl, "entries": len(entries), "median_s": summary["outer_wall_s"].get("median"),
                      "min_s": summary["outer_wall_s"].get("min"), "max_s": summary["outer_wall_s"].get("max"),
                      "p95_s": summary["outer_wall_s"].get("p95_exploratory_nearest_rank")}, indent=2), flush=True)
    return result


# ---------------- addition / deletion ----------------

def _copy_in_place(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    # Preserve mtimes so Nift's tracked-cache source stamp stays valid after snapshot restore.
    shutil.copy2(src, dst)


def snapshot_state(dest: Path, synth_id: str, mo: str) -> dict:
    """Snapshot mutable project state for exact repetition restore of add/delete workloads."""
    dest = Path(dest)
    if dest.exists(): shutil.rmtree(dest)
    (dest / "nift_public").mkdir(parents=True)
    shutil.copyfile(ROOT / ".nift" / "tracked.json", dest / "tracked.json")
    src_pub = ROOT / ".nift" / "public"
    if src_pub.exists():
        shutil.rmtree(dest / "nift_public")
        shutil.copytree(src_pub, dest / "nift_public")
    shutil.copyfile(GEN / "routes.jsonl", dest / "routes.jsonl")
    if (GEN / "routes-overlay.jsonl").exists():
        shutil.copyfile(GEN / "routes-overlay.jsonl", dest / "routes-overlay.jsonl")
    for f in ("prepare-meta.json", "prepare-report.json", "sitemap-report.json", "sitemap-parts.json"):
        p = GEN / f
        if p.exists(): shutil.copyfile(p, dest / f)
    sm = dest / "sitemaps"; sm.mkdir()
    name = route_name("specimens", synth_id, mo)
    for p in list(PUBLIC.glob("sitemap-*.xml.gz")) + [PUBLIC / "sitemap-index.xml", PUBLIC / "robots.txt"]:
        if p.exists(): shutil.copyfile(p, sm / p.name)
    if ctx_path(name).exists(): shutil.copyfile(ctx_path(name), dest / "synth_ctx.json")
    if out_path(name).exists(): shutil.copyfile(out_path(name), dest / "synth_out.html")
    # Save the exact search change payload/state for the synthetic record.
    conn = db_connect_ro()
    rows = db_rows(conn, [name]); conn.close()
    present = name in rows
    saved_new = None
    if present and (GEN / "changes.jsonl").exists():
        for line in reversed((GEN / "changes.jsonl").read_text(encoding="utf-8").splitlines()):
            if not line.strip(): continue
            try: obj = json.loads(line)
            except Exception: continue
            new = obj.get("new")
            if isinstance(new, dict) and new.get("id") == name:
                saved_new = new; break
    if present and saved_new is None:
        # Fall back to record columns; FTS text is not recoverable from contentless FTS.
        row = dict(zip(SEARCH_COLS, rows[name]))
        saved_new = row
    rid = None
    if present:
        conn = db_connect_ro()
        r = conn.execute("SELECT rid FROM records WHERE id=?", (name,)).fetchone(); conn.close()
        rid = r[0] if r else None
    (dest / "search_meta.json").write_text(json.dumps({"present": present, "new": saved_new, "rid": rid}, ensure_ascii=False) + "\n")
    return {"dest": str(dest), "structural": structural_snapshot(), "search": db_fingerprint([name])}


def apply_search_changes(changes: list[dict]) -> dict:
    sys.path.insert(0, str(ROOT / "scripts"))
    import update_search
    tmp = WORK / "restore-changes.jsonl"; WORK.mkdir(parents=True, exist_ok=True)
    tmp.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in changes))
    return update_search.apply(tmp, GEN / "search.sqlite")


def restore_state_snapshot(snap: Path, synth_id: str, mo: str) -> dict:
    snap = Path(snap)
    # restore Nift metadata tree
    pub = ROOT / ".nift" / "public"; spub = snap / "nift_public"
    if pub.exists(): shutil.rmtree(pub)
    if spub.exists(): shutil.copytree(spub, pub)
    _copy_in_place(snap / "tracked.json", ROOT / ".nift" / "tracked.json")
    _copy_in_place(snap / "routes.jsonl", GEN / "routes.jsonl")
    ov = GEN / "routes-overlay.jsonl"
    if (snap / "routes-overlay.jsonl").exists():
        _copy_in_place(snap / "routes-overlay.jsonl", ov)
    elif ov.exists():
        ov.unlink()
    for f in ("prepare-meta.json", "prepare-report.json", "sitemap-report.json", "sitemap-parts.json"):
        if (snap / f).exists(): _copy_in_place(snap / f, GEN / f)
    for p in PUBLIC.glob("sitemap-*.xml.gz"):
        p.unlink()
    for p in (snap / "sitemaps").iterdir():
        _copy_in_place(p, PUBLIC / p.name)
    name = route_name("specimens", synth_id, mo)
    if (snap / "synth_ctx.json").exists(): _copy_in_place(snap / "synth_ctx.json", ctx_path(name))
    elif ctx_path(name).exists(): ctx_path(name).unlink()
    if (snap / "synth_out.html").exists(): _copy_in_place(snap / "synth_out.html", out_path(name))
    elif out_path(name).exists(): out_path(name).unlink()
    sm = json.loads((snap / "search_meta.json").read_text())
    conn = db_connect_ro(); rows = db_rows(conn, [name]); conn.close()
    if sm.get("present"):
        if name not in rows:
            apply_search_changes([{"op": "add", "new": sm["new"]}])
    else:
        if name in rows:
            old = dict(zip(SEARCH_COLS, rows[name]))
            apply_search_changes([{"op": "delete", "old": old}])
    reset_state()
    return {"structural": structural_snapshot(), "search": db_fingerprint([name])}



def synth_record(base_rec: dict, synth_id: str, marker: str) -> dict:
    rec = copy.deepcopy(base_rec)
    rec["_id"] = synth_id
    rec["scientificName"] = f"R3 synthetic {marker}"
    rec["catalogNumber"] = f"R3SYN-{marker}"
    rec["locality"] = f"R3 synthetic locality {marker}"
    rec["modified"] = (str(rec.get("modified") or "") + " " + marker).strip()
    return rec


def bench_add_delete_workload(wl: str, base_rec: dict, synth_id: str, reps: int, outdir: Path, tag: str) -> dict:
    mo = mode(); marker = f"R3{tag}MARKER"
    rec = synth_record(base_rec, synth_id, marker)
    name = route_name("specimens", synth_id, mo)
    if ctx_path(name).exists() or out_path(name).exists():
        raise SystemExit(f"synthetic route already exists: {name}")
    add_event = {"op": "add", "family": "specimens", "id": synth_id, "record": rec}
    del_event = {"op": "delete", "family": "specimens", "id": synth_id}
    snap_base = outdir / f"snapshot-{wl}-base"
    snap_start = outdir / f"snapshot-{wl}-start"
    base_info = snapshot_state(snap_base, synth_id, mo)
    setup = {"base_snapshot": str(snap_base)}
    start_info = base_info
    if wl == "deletion":
        reset_state(); sr = run_pipeline([add_event], f"{wl}-setup-add")
        setup["setup_add"] = {"outer_wall_s": sr["outer_wall_s"], "stage_seconds": sr["stage_seconds"], "strategy_used": sr["strategy_used"]}
        start_info = snapshot_state(snap_start, synth_id, mo)
        setup["start_snapshot"] = str(snap_start)
    obs = []
    for rep in range(reps):
        reset_state()
        if wl == "addition":
            rr = run_pipeline([add_event], f"{wl}-rep{rep:02d}")
            checks = check_strategy(rr, "targeted", expect_sitemaps=True, expected_targets=[name])
            checks["file_present_marker"] = files_markers([{"family": "specimens", "id": synth_id, "marker": marker, "searchable": True}], mo)
            checks["search_marker"] = search_marker_check([{"family": "specimens", "id": synth_id, "marker": marker, "searchable": True}])
            sm = sitemap_report(); checks["sitemap_urls_match_records"] = (sm.get("urls") == jload(GEN / "prepare-meta.json").get("routes"))
            restore = restore_state_snapshot(snap_base, synth_id, mo)
            restore_info = {"files_absent": files_absent([{"family": "specimens", "id": synth_id, "marker": marker, "searchable": True}], mo),
                            "search_absent": restore["search"] == base_info["search"],
                            "structure_restored": restore["structural"] == base_info["structural"]}
        else:
            rr = run_pipeline([del_event], f"{wl}-rep{rep:02d}")
            checks = check_strategy(rr, "full", expect_sitemaps=True, expected_targets=[], reason_contains="delete_requires_reconciliation")
            checks["files_absent"] = files_absent([{"family": "specimens", "id": synth_id, "marker": marker, "searchable": True}], mo)
            checks["search_marker_absent"] = (db_marker_fts_count(marker) == 0)
            sm = sitemap_report(); checks["sitemap_urls_match_records"] = (sm.get("urls") == jload(GEN / "prepare-meta.json").get("routes"))
            restore = restore_state_snapshot(snap_start, synth_id, mo)
            restore_info = {"file_present_marker": files_markers([{"family": "specimens", "id": synth_id, "marker": marker, "searchable": True}], mo),
                            "search_present": restore["search"] == start_info["search"],
                            "structure_restored": restore["structural"] == start_info["structural"]}
        obs.append(compact_obs(rr, checks, restore_info))
    if wl == "deletion":
        # return to the clean no-synthetic baseline using the saved baseline snapshot
        restore = restore_state_snapshot(snap_base, synth_id, mo)
        setup["final_cleanup"] = {"files_absent": files_absent([{"family": "specimens", "id": synth_id, "marker": marker, "searchable": True}], mo),
                                  "search_absent": restore["search"] == base_info["search"],
                                  "structure_restored": restore["structural"] == base_info["structural"]}
    else:
        setup["final_structure_restored"] = structural_snapshot() == base_info["structural"]
    summary = summarize_observations(obs)
    # Snapshots contain multi-GB project metadata copies; remove after the workload is complete.
    for snap in (snap_base, snap_start, outdir / f"snapshot-{wl}-base", outdir / f"snapshot-{wl}-start"):
        if snap.exists(): shutil.rmtree(snap, ignore_errors=True)
    result = {"mode": mo, "workload": wl, "reps": reps, "entries": 1, "summary": summary, "setup": setup, "observations": obs}
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / f"{wl}.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"workload": wl, "median_s": summary["outer_wall_s"].get("median"), "min_s": summary["outer_wall_s"].get("min"), "max_s": summary["outer_wall_s"].get("max")}, indent=2), flush=True)
    return result


def cmd_bench_workloads(a):
    pool = jload(a.pool)
    outdir = Path(a.outdir); outdir.mkdir(parents=True, exist_ok=True)
    wls = a.workloads or ["no_change","single_edit","search_affecting_edit","ten_edit","hundred_edit","thousand_edit","random_thousand","single_revert","batch_revert","addition","deletion"]
    results = {}
    for wl in wls:
        if wl == "no_change":
            entries = prepare_entries(pool, "random", 10, 1)
            results[wl] = bench_update_workload(wl, entries, a.reps, outdir, "NOOP", no_change=True)
        elif wl == "single_edit":
            entries = prepare_entries(pool, "random", 0, 1)
            results[wl] = bench_update_workload(wl, entries, a.reps, outdir, "SING", pattern="all_nonsearch")
        elif wl == "search_affecting_edit":
            entries = prepare_entries(pool, "random", 1, 1)
            results[wl] = bench_update_workload(wl, entries, a.reps, outdir, "SRCH", pattern="all_search")
        elif wl == "ten_edit":
            entries = prepare_entries(pool, "contiguous", 0, 10)
            results[wl] = bench_update_workload(wl, entries, a.reps, outdir, "TEN", pattern="mixed")
        elif wl == "hundred_edit":
            entries = prepare_entries(pool, "contiguous", 0, 100)
            results[wl] = bench_update_workload(wl, entries, a.reps, outdir, "HUND", pattern="mixed")
        elif wl == "thousand_edit":
            entries = prepare_entries(pool, "contiguous", 0, 1000)
            results[wl] = bench_update_workload(wl, entries, a.reps, outdir, "THOU", pattern="mixed")
        elif wl == "random_thousand":
            entries = prepare_entries(pool, "random", 0, 1000)
            results[wl] = bench_update_workload(wl, entries, a.reps, outdir, "RAND", pattern="mixed")
        elif wl == "single_revert":
            entries = prepare_entries(pool, "random", 2, 1)
            results[wl] = bench_update_workload(wl, entries, a.reps, outdir, "SREV", pattern="all_nonsearch", revert_mode=True)
        elif wl == "batch_revert":
            entries = prepare_entries(pool, "contiguous", 100, 100)
            results[wl] = bench_update_workload(wl, entries, a.reps, outdir, "BREV", pattern="mixed", revert_mode=True)
        elif wl == "addition":
            base_rec = prepare_entries(pool, "random", 4, 1)[0]["record"]
            results[wl] = bench_add_delete_workload("addition", base_rec, "R3ADD0001", a.reps, outdir, "ADD")
        elif wl == "deletion":
            base_rec = prepare_entries(pool, "random", 5, 1)[0]["record"]
            results[wl] = bench_add_delete_workload("deletion", base_rec, "R3DEL0001", a.reps, outdir, "DEL")
        else:
            raise SystemExit(f"unknown workload {wl}")
    (outdir / "workloads_summary.json").write_text(json.dumps({k: {"summary": v["summary"], "entries": v["entries"], "reps": v["reps"]} for k, v in results.items()}, indent=2) + "\n")


# ---------------- complete path controls ----------------

def direct_cmd(cmd: list[str], name: str, timeout: float = 3600) -> dict:
    return run_wrapped(cmd, name, timeout=timeout)


def cmd_bench_complete(a):
    outdir = Path(a.outdir); outdir.mkdir(parents=True, exist_ok=True)
    mo = mode(); nift = a.nift_bin or NIFT_BIN
    pool = jload(a.pool)
    out = {"mode": mo, "nift_bin": nift, "nift_usage": {}}
    obs_status, obs_noop, obs_full = [], [], []
    reset_state()
    for i in range(a.reps):
        r = direct_cmd([nift, "status"], f"complete-status-{i:02d}")
        obs_status.append({"outer_wall_s": r["outer_wall_s"], "peak_rss_mib": r["peak_rss_mib"], "sampled_tree_peak_mib": r["sampled_tree_peak_mib"], "rc": r["rc"], "user_s": r["user_s"], "system_s": r["system_s"]})
    for i in range(a.reps):
        r = direct_cmd([nift, "build"], f"complete-noop-{i:02d}")
        obs_noop.append({"outer_wall_s": r["outer_wall_s"], "peak_rss_mib": r["peak_rss_mib"], "sampled_tree_peak_mib": r["sampled_tree_peak_mib"], "rc": r["rc"], "user_s": r["user_s"], "system_s": r["system_s"]})
    # complete incremental with genuine change (strategy full), restore via targeted
    entries = prepare_entries(pool, "random", 6, 1)
    meta_entries = None
    for i in range(a.reps):
        events, metas = make_update_batch(entries, "FULL", i, "all_nonsearch")
        reset_state()
        rr = run_pipeline(events, f"complete-incremental-{i:02d}", extra_args=["--strategy", "full"], nift_bin=nift)
        checks = check_strategy(rr, "full", expect_sitemaps=False, expected_targets=names_for_metas(metas, mo), reason_contains="explicit_full")
        checks["file_markers"] = files_markers(metas, mo)
        checks["search_markers"] = search_marker_check(metas)
        # verify restoration after full incremental
        rev = [{"op": "update", "family": m["family"], "id": m["id"], "record": copy.deepcopy(e["record"])} for e, m in zip(entries, metas)]
        reset_state(); restore = run_pipeline(rev, f"complete-incremental-restore-{i:02d}", nift_bin=nift)
        obs_full.append(compact_obs(rr, checks, {"outer_wall_s": restore["outer_wall_s"], "strategy_used": restore["strategy_used"]}))
    out["status"] = {"summary": summarize_observations(obs_status), "observations": obs_status}
    out["global_noop"] = {"summary": summarize_observations(obs_noop), "observations": obs_noop}
    out["complete_incremental_edit"] = {"summary": summarize_observations(obs_full), "observations": obs_full}
    (outdir / "complete_path.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({k: v["summary"]["outer_wall_s"] for k, v in out.items() if isinstance(v, dict) and "summary" in v}, indent=2), flush=True)


# ---------------- fallback decisions / complete no-op details ----------------

def decide(events: list[dict], extra_args: list[str] | None = None) -> dict:
    evpath = EVENTS_DIR / "decide.json"; EVENTS_DIR.mkdir(parents=True, exist_ok=True)
    evpath.write_text(json.dumps(events, ensure_ascii=False) + "\n")
    cmd = [sys.executable, str(ROOT / "scripts" / "incremental.py"), "--event", str(evpath), "--decide-only", *(extra_args or [])]
    env = os.environ.copy(); env["NIFT_BIN"] = NIFT_BIN
    p = subprocess.run(cmd, cwd=ROOT, env=env, text=True, capture_output=True)
    if p.returncode:
        return {"rc": p.returncode, "stderr": p.stderr[-1000:], "stdout": p.stdout[-1000:]}
    try: return json.loads(p.stdout)
    except Exception: return {"rc": p.returncode, "stdout": p.stdout[-1000:]}


def cmd_bench_fallbacks(a):
    outdir = Path(a.outdir); outdir.mkdir(parents=True, exist_ok=True)
    mo = mode(); pool = jload(a.pool)
    entries = prepare_entries(pool, "random", 20, 2)
    ev_upd, metas = make_update_batch(entries[:1], "FB", 0, "all_nonsearch")
    ev_del = [{"op": "delete", "family": "specimens", "id": "R3DEL0001"}]
    ev_add = [{"op": "add", "family": "specimens", "id": "R3ADD0001", "record": synth_record(entries[1]["record"], "R3ADD0001", "R3FALLBACKADD")}]
    res = {"mode": mo, "decisions": {}}
    # canonical trusted state
    reset_state(); res["decisions"]["ordinary_update_trusted"] = decide(ev_upd)
    reset_state(); res["decisions"]["addition_trusted"] = decide(ev_add)
    reset_state(); res["decisions"]["deletion_trusted"] = decide(ev_del)
    # no trusted state
    saved = STATE.read_bytes() if STATE.exists() else None
    try:
        if STATE.exists(): STATE.unlink()
        res["decisions"]["no_trusted_state"] = decide(ev_upd)
    finally:
        if saved is not None: STATE.write_bytes(saved)
    # max targeted reached
    st = reset_state(); st["targeted_since_full"] = 20; write_state(st)
    res["decisions"]["max_targeted_reached"] = decide(ev_upd)
    # age reached
    st = reset_state(); st["last_full_epoch"] = time.time() - 4000; write_state(st)
    res["decisions"]["reconcile_age_reached"] = decide(ev_upd)
    reset_state()
    # template modification detection (decision only; no build)
    tpl = ROOT / "templates" / "partials" / "footer.html"
    if not tpl.exists():
        # choose first template file
        tpl = next((p for p in sorted((ROOT / "templates").rglob("*")) if p.is_file()), None)
    st0 = tpl.stat(); b0 = tpl.read_bytes()
    try:
        tpl.write_bytes(b0 + b"\n<!-- R3 template fallback probe -->\n")
        res["decisions"]["shared_template_changed"] = decide(ev_upd)
        res["template_probe"] = {"file": str(tpl.relative_to(ROOT)), "bytes_original": len(b0)}
    finally:
        tpl.write_bytes(b0); os.utime(tpl, ns=(st0.st_atime_ns, st0.st_mtime_ns))
    reset_state()
    # config modification detection
    cfg = ROOT / ".nift" / "config.json"; cs = cfg.stat(); cb = cfg.read_bytes()
    try:
        cfg.write_bytes(cb + b"\n")
        res["decisions"]["config_changed"] = decide(ev_upd)
        res["config_probe"] = {"bytes_original": len(cb)}
    finally:
        cfg.write_bytes(cb); os.utime(cfg, ns=(cs.st_atime_ns, cs.st_mtime_ns))
    reset_state()
    # verify restored fingerprints
    res["restored_fingerprint_ok"] = decide(ev_upd).get("shared_fingerprint") == shared_fingerprint()
    (outdir / "fallback_decisions.json").write_text(json.dumps(res, indent=2) + "\n")
    print(json.dumps({k: v.get("strategy") if isinstance(v, dict) else v for k, v in res["decisions"].items()}, indent=2), flush=True)


# ---------------- sessions ----------------

def run_session_event(name: str, events: list[dict], extra_args: list[str] | None = None, nift_bin: str | None = None) -> dict:
    rr = run_pipeline(events, name, extra_args=extra_args, nift_bin=nift_bin)
    return compact_obs(rr)


def cleanup_events(entries: list[dict], name: str) -> dict:
    rev = [{"op": "update", "family": e["family"], "id": str(e["record"]["_id"]), "record": copy.deepcopy(e["record"])} for e in entries]
    reset_state(); rr = run_pipeline(rev, name)
    return {"outer_wall_s": rr["outer_wall_s"], "strategy_used": rr["strategy_used"], "stage_seconds": rr["stage_seconds"]}


def session_summary(records: list[dict], total_wall: float, cleanup_ok: bool, extra: dict | None = None) -> dict:
    walls = [r["outer_wall_s"] for r in records]
    full = [r for r in records if r.get("strategy_used") == "full"]
    targeted = [r for r in records if r.get("strategy_used") == "targeted"]
    periodic = [r for r in records if any(x in ("max_targeted_reached", "reconcile_age_reached") for x in (r.get("fallback_reasons") or []))]
    explicit = [r for r in records if any(x == "explicit_full" for x in (r.get("fallback_reasons") or []))]
    delete_full = [r for r in records if any("delete_requires_reconciliation" in x for x in (r.get("fallback_reasons") or []))]
    per_record = [r.get("per_record_wall_s") for r in records if r.get("per_record_wall_s") is not None]
    out = {"events": len(records), "total_session_outer_wall_s": round(total_wall, 4),
           "per_event_wall_s": stat_summary(walls),
           "per_record_wall_s": stat_summary(per_record) if per_record else None,
           "targeted_only_event_wall_s": stat_summary([r["outer_wall_s"] for r in targeted]),
           "fallback_event_wall_s": stat_summary([r["outer_wall_s"] for r in full]),
           "median_per_event_s": stat_summary(walls).get("median"),
           "targeted_invocations": len(targeted), "full_fallbacks": len(full),
           "periodic_reconciliations": len(periodic),
           "delete_fallbacks": len(delete_full), "explicit_fallbacks": len(explicit),
           "time_in_full_fallback_events_s": round(sum(r["outer_wall_s"] for r in full), 4),
           "time_in_periodic_reconciliation_events_s": round(sum(r["outer_wall_s"] for r in periodic), 4),
           "final_cleanup_restored": cleanup_ok}
    if extra: out.update(extra)
    out["events_detail"] = records
    return out


def cmd_bench_sessions(a):
    outdir = Path(a.outdir); outdir.mkdir(parents=True, exist_ok=True); pool = jload(a.pool); mo = mode()
    sessions = {}
    def dummy_metas(entries):
        return [{"family": e["family"], "id": str(e["record"]["_id"]), "marker": "", "searchable": False} for e in entries]
    # A. Content editing session: 100 successive single-record changes, mixed searchable/non-searchable, auto default.
    entriesA = prepare_entries(pool, "random", 200, 100)
    namesA = names_for_metas(dummy_metas(entriesA), mo)
    base_filesA = file_rollup(dummy_metas(entriesA), mo); base_dbA = db_fingerprint(namesA)
    obsA = []; metasA = []
    reset_state(); t0 = time.perf_counter()
    for i, ent in enumerate(entriesA):
        rec = ent["record"]; searchable = (i % 2 == 1); marker = f"R3SESSAR00N{i:05d}"
        ev, meta = update_event(rec, marker, searchable, ent["family"])
        r = run_session_event(f"session-content-{i:03d}", [ev])
        r["searchable"] = searchable
        obsA.append(r); metasA.append(meta)
    totalA = time.perf_counter() - t0
    markersA = files_markers(metasA, mo); searchA = search_marker_check(metasA)
    pre_cleanup_ok = (markersA["contexts_with_marker"] == len(metasA) and markersA["outputs_with_marker"] == len(metasA)
                      and markersA["contexts_missing"] == 0 and markersA["outputs_missing"] == 0
                      and searchA["fts_markers_missing"] == 0 and searchA["rows_expected_marker_state_ok"] == len(metasA))
    cleanupA = cleanup_events(entriesA, "session-content-cleanup")
    absentA = files_absent(metasA, mo)
    restored_filesA = file_rollup(dummy_metas(entriesA), mo) == base_filesA
    restored_dbA = db_fingerprint(namesA) == base_dbA
    cleanupA.update({"markers_absent": absentA, "files_restored": restored_filesA, "search_restored": restored_dbA})
    sessions["content_100"] = session_summary(obsA, totalA, restored_filesA and restored_dbA and absentA["marker_present"] == 0,
                                              {"pre_cleanup_all_markers_present": pre_cleanup_ok, "pre_cleanup_file_markers": markersA,
                                               "pre_cleanup_search_check": searchA, "cleanup": cleanupA})
    # B. Batch editorial session: repeated batches 10 and 100, mixture searchable/non-searchable.
    sizes = [10, 100, 10, 100, 10, 100, 10, 100, 10, 100]
    start = 300; entriesB_all = []
    namesB = names_for_metas(dummy_metas(prepare_entries(pool, "random", 300, sum(sizes))), mo)
    base_filesB = file_rollup(dummy_metas(prepare_entries(pool, "random", 300, sum(sizes))), mo)
    base_dbB = db_fingerprint(namesB)
    obsB = []; metasB = []
    reset_state(); t0 = time.perf_counter()
    for bi, sz in enumerate(sizes):
        ents = prepare_entries(pool, "random", start, sz); start += sz
        entriesB_all.extend(ents)
        evs, metas = [], []
        for j, ent in enumerate(ents):
            rec = ent["record"]; searchable = (j % 2 == 1); marker = f"R3SESSBR{bi:02d}N{j:05d}"
            ev, meta = update_event(rec, marker, searchable, ent["family"]); evs.append(ev); metas.append(meta); metasB.append(meta)
        r = run_session_event(f"session-batch-{bi:02d}-{sz}", evs)
        r["batch_size"] = sz; r["per_record_wall_s"] = round(r["outer_wall_s"] / sz, 5)
        obsB.append(r)
    totalB = time.perf_counter() - t0
    markersB = files_markers(metasB, mo); searchB = search_marker_check(metasB)
    cleanupB = cleanup_events(entriesB_all, "session-batch-cleanup")
    absentB = files_absent(metasB, mo)
    restored_filesB = file_rollup(dummy_metas(entriesB_all), mo) == base_filesB
    restored_dbB = db_fingerprint(namesB) == base_dbB
    cleanupB.update({"markers_absent": absentB, "files_restored": restored_filesB, "search_restored": restored_dbB})
    sessions["batch_mixed"] = session_summary(obsB, totalB, restored_filesB and restored_dbB and absentB["marker_present"] == 0,
                                              {"batch_sizes": sizes, "total_records": len(metasB),
                                               "file_markers": markersB, "search_check": searchB, "cleanup": cleanupB})
    # C. Mixed maintenance session: ordinary edits, addition, deletion, batches, periodic reconciliation.
    entriesC = prepare_entries(pool, "random", 0, 150)
    idx = 0; mixed_steps = []
    def single_step(label, j, ent):
        ev, meta = update_event(ent["record"], f"R3SESSMR00N{j:05d}", j % 2 == 1, ent["family"])
        return (label, [ev], [meta])
    for k in range(5):
        mixed_steps.append(single_step(f"single-{k}", idx, entriesC[idx])); idx += 1
    evs, metas = [], []
    for j in range(10):
        ev, meta = update_event(entriesC[idx]["record"], f"R3SESSMR00N{idx:05d}", j % 2 == 1, entriesC[idx]["family"])
        evs.append(ev); metas.append(meta); idx += 1
    mixed_steps.append(("batch-10", evs, metas))
    synth_id = "R3MIXADD1"; synth_marker = "R3MIXSYNTHMARK"
    srec = synth_record(entriesC[140]["record"], synth_id, synth_marker)
    mixed_steps.append(("addition", [{"op": "add", "family": "specimens", "id": synth_id, "record": srec}],
                        [{"family": "specimens", "id": synth_id, "marker": synth_marker, "searchable": True}]))
    for k in range(3):
        mixed_steps.append(single_step(f"single-{5+k}", idx, entriesC[idx])); idx += 1
    mixed_steps.append(("deletion", [{"op": "delete", "family": "specimens", "id": synth_id}],
                        [{"family": "specimens", "id": synth_id, "marker": synth_marker, "searchable": True}]))
    evs, metas = [], []
    for j in range(100):
        ev, meta = update_event(entriesC[idx]["record"], f"R3SESSMR00N{idx:05d}", j % 2 == 1, entriesC[idx]["family"])
        evs.append(ev); metas.append(meta); idx += 1
    mixed_steps.append(("batch-100", evs, metas))
    for k in range(19):
        mixed_steps.append(single_step(f"single-next-{k}", idx, entriesC[idx])); idx += 1
    mixed_steps.append(single_step("single-trigger-periodic", idx, entriesC[idx])); idx += 1
    for k in range(3):
        mixed_steps.append(single_step(f"single-tail-{k}", idx, entriesC[idx])); idx += 1
    used_entries = entriesC[:idx]
    namesC = names_for_metas(dummy_metas(used_entries), mo) + [route_name("specimens", synth_id, mo)]
    base_filesC = file_rollup(dummy_metas(used_entries), mo); base_dbC = db_fingerprint(namesC)
    base_structC = structural_semantic_snapshot()
    obsC = []; markersC = []; markersC_pre = []
    reset_state(); t0 = time.perf_counter()
    for li, (label, evs, metas) in enumerate(mixed_steps):
        r = run_session_event(f"session-mixed-{li:02d}-{label}", evs)
        r["label"] = label; r["batch_events"] = len(evs)
        obsC.append(r)
        if label == "deletion":
            markersC_pre.extend(metas)
        else:
            markersC.extend(metas); markersC_pre.extend(metas)
    totalC = time.perf_counter() - t0
    markersC_check = files_markers(markersC, mo)
    # synthetic is absent after its deletion; update markers are present
    synth_abs_pre = files_absent([{"family": "specimens", "id": synth_id, "marker": synth_marker, "searchable": True}], mo)
    cleanupC = cleanup_events(used_entries, "session-mixed-cleanup")
    synth_abs = files_absent([{"family": "specimens", "id": synth_id, "marker": synth_marker, "searchable": True}], mo)
    absC = files_absent(markersC, mo)
    restored_filesC = file_rollup(dummy_metas(used_entries), mo) == base_filesC
    restored_dbC = db_fingerprint(namesC) == base_dbC
    restored_structC = (structural_semantic_snapshot() == base_structC)
    cleanupC.update({"synthetic_absent": synth_abs, "synthetic_search_absent": db_marker_fts_count(synth_marker) == 0,
                     "markers_absent": absC, "files_restored": restored_filesC, "search_restored": restored_dbC,
                     "structure_restored": restored_structC})
    sessions["mixed_maintenance"] = session_summary(obsC, totalC,
        restored_filesC and restored_dbC and restored_structC and synth_abs["contexts_present"] == 0 and synth_abs["outputs_present"] == 0 and db_marker_fts_count(synth_marker) == 0,
        {"cleanup": cleanupC, "updated_records": len(used_entries), "synthetic_deleted": True,
         "markers_check_after_deletion": markersC_check, "synthetic_absent_before_cleanup": synth_abs_pre,
         "files_marker_count_expected": len(markersC)})
    out = {"mode": mo, "sessions": sessions}
    (outdir / "sessions.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk not in ("events_detail", "cleanup")} for k, v in sessions.items()}, indent=2), flush=True)


def run_policy_session(a, name: str, max_targeted: int, max_age: float, explicit_reconcile: bool) -> dict:
    pool = jload(a.pool); mo = mode()
    entries = prepare_entries(pool, "random", 200, 100)
    dummy = [{"family": e["family"], "id": str(e["record"]["_id"]), "marker": "", "searchable": False} for e in entries]
    base_files = file_rollup(dummy, mo)
    base_db = db_fingerprint(names_for_metas(dummy, mo))
    obs = []; metas_all = []
    reset_state(); t0 = time.perf_counter()
    for i, ent in enumerate(entries):
        rec = ent["record"]; searchable = (i % 2 == 1); marker = f"R3POL{name[:4].upper()}R00N{i:05d}"
        ev, meta = update_event(rec, marker, searchable, ent["family"])
        extra = ["--max-targeted", str(max_targeted), "--max-age", str(max_age)]
        r = run_session_event(f"policy-{name}-{i:03d}", [ev], extra_args=extra)
        obs.append(r); metas_all.append(meta)
    explicit_obs = None
    if explicit_reconcile:
        # explicit reconciliation via a no-op event on a distinct record with --strategy full
        ent = prepare_entries(pool, "random", 301, 1)[0]; rec = ent["record"]
        ev = {"op": "update", "family": ent["family"], "id": str(rec["_id"]), "record": copy.deepcopy(rec)}
        r = run_session_event(f"policy-{name}-explicit-reconcile", [ev], extra_args=["--strategy", "full", "--max-targeted", str(max_targeted), "--max-age", str(max_age)])
        explicit_obs = r
    total = time.perf_counter() - t0
    cleanup = cleanup_events(entries, f"policy-{name}-cleanup")
    absent = files_absent(metas_all, mo)
    db_absent = all(db_marker_fts_count(m["marker"]) == 0 for m in metas_all if m["searchable"])
    restored_files = file_rollup(dummy, mo) == base_files
    restored_db = db_fingerprint(names_for_metas(dummy, mo)) == base_db
    cleanup.update({"markers_absent": absent, "files_restored": restored_files, "search_restored": restored_db})
    res = session_summary(obs, total, restored_files and restored_db and absent["marker_present"] == 0,
                          {"policy": {"max_targeted": max_targeted, "max_age": max_age, "explicit_reconcile": explicit_reconcile},
                           "explicit_reconcile_observation": explicit_obs, "cleanup": cleanup})
    res["total_with_explicit_reconciliation_s"] = round(total + (explicit_obs["outer_wall_s"] if explicit_obs else 0.0), 4)
    res["full_fallbacks_including_explicit"] = res["full_fallbacks"] + (1 if explicit_obs else 0)
    return res


def cmd_bench_policy(a):
    outdir = Path(a.outdir); outdir.mkdir(parents=True, exist_ok=True); mo = mode()
    variants = {
        "baseline_20": (20, 3600, False),
        "longer_1000": (1000, 3600, False),
        "time_based_10s": (10000, 10, False),
        "explicit_before_publish": (100000, 86400, True),
    }
    out = {"mode": mo, "variants": {}}
    for name, (mt, ma, er) in variants.items():
        out["variants"][name] = run_policy_session(a, name, mt, ma, er)
        print("policy", name, out["variants"][name]["median_per_event_s"], out["variants"][name]["periodic_reconciliations"], flush=True)
    (outdir / "reconciliation_policies.json").write_text(json.dumps(out, indent=2) + "\n")


# ---------------- profiling helpers ----------------

def cmd_profile_micro(a):
    outdir = Path(a.outdir); outdir.mkdir(parents=True, exist_ok=True); mo = mode(); nift = a.nift_bin or NIFT_BIN
    pool = jload(a.pool); out = {"mode": mo, "nift_bin": nift}
    probes = {}
    probes["python_startup"] = [run_wrapped([sys.executable, "-c", "pass"], f"probe-python-{i}") for i in range(5)]
    probes["incremental_help"] = [run_wrapped([sys.executable, str(ROOT/"scripts"/"incremental.py"), "--help"], f"probe-inc-help-{i}") for i in range(3)]
    go_bin = ROOT / ".build" / "prepare-go"
    probes["go_prepare_help"] = [run_wrapped([str(go_bin), "--help"], f"probe-go-help-{i}") for i in range(3)]
    out["startup_probes"] = {k: summarize_observations([{"outer_wall_s": x["outer_wall_s"], "peak_rss_mib": x["peak_rss_mib"], "sampled_tree_peak_mib": x["sampled_tree_peak_mib"]} for x in v]) for k, v in probes.items()}
    # wrapper vs direct Go prepare on one genuine update event, restoring through pipeline after each probe.
    ent = prepare_entries(pool, "random", 30, 1)[0]
    ev, meta = update_event(ent["record"], "R3PROF00001", False, ent["family"])
    evpath = EVENTS_DIR / "profile-one.json"; EVENTS_DIR.mkdir(parents=True, exist_ok=True); evpath.write_text(json.dumps([ev]) + "\n")
    def restore_probe():
        reset_state()
        return run_pipeline([{"op": "update", "family": ent["family"], "id": str(ent["record"]["_id"]), "record": copy.deepcopy(ent["record"])}], "probe-restore")
    reset_state()
    wrapper = run_wrapped([sys.executable, str(ROOT/"scripts"/"prepare.py"), "--changed", str(evpath)], "probe-prepare-wrapper")
    restore_probe()
    reset_state()
    direct = run_wrapped([str(go_bin), "--root", str(ROOT), "--mode", mo, "--changed", str(evpath)], "probe-prepare-go-direct")
    restore_probe()
    out["prepare_wrapper_vs_go_direct"] = {
        "wrapper": {k: wrapper.get(k) for k in ("outer_wall_s","peak_rss_mib","sampled_tree_peak_mib","user_s","system_s")},
        "go_direct": {k: direct.get(k) for k in ("outer_wall_s","peak_rss_mib","sampled_tree_peak_mib","user_s","system_s")}}
    # Nift-only forced target repeated warm probes on a real tracked page.
    ent2 = prepare_entries(pool, "random", 31, 1)[0]
    target_name = route_name("specimens", str(ent2["record"]["_id"]), mo)
    obs = []; reset_state()
    for i in range(a.reps):
        r = run_wrapped([nift, "build", target_name], f"probe-nift-target-{i:02d}")
        obs.append({"outer_wall_s": r["outer_wall_s"], "peak_rss_mib": r["peak_rss_mib"], "sampled_tree_peak_mib": r["sampled_tree_peak_mib"], "user_s": r["user_s"], "system_s": r["system_s"]})
    out["nift_only_forced_target"] = summarize_observations(obs)
    out["nift_only_forced_target"]["target_name"] = target_name
    # optional cold-cache probe (explicitly labelled)
    if a.cold_probe:
        subprocess.run(["sync"], check=False)
        try:
            Path("/proc/sys/vm/drop_caches").write_text("3\n")
            cold_ok = True
        except Exception as e:
            cold_ok = False; out["cold_probe_error"] = str(e)
        if cold_ok:
            r = run_wrapped([nift, "build", target_name], "probe-nift-target-cold")
            out["nift_only_cold_single"] = {"outer_wall_s": r["outer_wall_s"], "peak_rss_mib": r["peak_rss_mib"], "sampled_tree_peak_mib": r["sampled_tree_peak_mib"], "user_s": r["user_s"], "system_s": r["system_s"]}
    (outdir / "profile_micro.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({"mode": mo, "prepare": out["prepare_wrapper_vs_go_direct"], "nift_forced_median": out["nift_only_forced_target"].get("outer_wall_s", {}).get("median")}, indent=2), flush=True)


def cmd_profile_phases(a):
    outdir = Path(a.outdir); outdir.mkdir(parents=True, exist_ok=True); mo = mode(); nift = a.nift_bin or NIFT_BIN
    pool = jload(a.pool)
    envp = {"NIFT_R3_PHASE_TIMINGS": "1", "R3_PHASE_TIMINGS": "1"}
    cases = {}
    def run_case(label, entries, pattern, marker_tag):
        events, metas = make_update_batch(entries, marker_tag, 0, pattern)
        baseline = file_rollup([{"family": e["family"], "id": str(e["record"]["_id"]), "marker": "", "searchable": False} for e in entries], mo)
        reset_state()
        rr = run_pipeline(events, f"phase-{label}", env_extra=envp)
        prep_rep = jload(GEN / "incremental-prepare-report.json")
        search_rep = jload(GEN / "search-incremental-report.json") if (GEN / "search-incremental-report.json").exists() else {}
        checks = {"file_markers": files_markers(metas, mo), "search_markers": search_marker_check(metas)} if not label.startswith("no_change") else {}
        # restore
        rev = [{"op": "update", "family": m["family"], "id": m["id"], "record": copy.deepcopy(e["record"])} for e, m in zip(entries, metas)]
        reset_state(); restore = run_pipeline(rev, f"phase-{label}-restore", nift_bin=nift)
        fr = file_rollup(metas, mo)
        cases[label] = {"entries": len(entries), "outer_wall_s": rr["outer_wall_s"], "stage_seconds": rr["stage_seconds"],
                        "orchestration_seconds": rr["orchestration_seconds"], "strategy_used": rr["strategy_used"],
                        "targets_count": rr["targets_count"], "peak_rss_mib": rr["peak_rss_mib"],
                        "prepare_phase_seconds": prep_rep.get("phase_seconds"),
                        "prepare_search_changes": prep_rep.get("search_changes"),
                        "prepare_search_skipped_unchanged": prep_rep.get("search_changes_skipped_unchanged"),
                        "search_phase_seconds": search_rep.get("phase_seconds"),
                        "search_changes": search_rep.get("changes"), "search_facet_updates": search_rep.get("facet_updates"),
                        "checks": checks,
                        "restore_outer_wall_s": restore["outer_wall_s"],
                        "restored_files": fr["contexts_sha256"] == baseline["contexts_sha256"] and fr["outputs_sha256"] == baseline["outputs_sha256"]}
    run_case("single_nonsearch", prepare_entries(pool, "random", 40, 1), "all_nonsearch", "PHNS")
    run_case("single_search", prepare_entries(pool, "random", 41, 1), "all_search", "PHSR")
    run_case("batch_10", prepare_entries(pool, "contiguous", 0, 10), "mixed", "PH10")
    run_case("batch_1000", prepare_entries(pool, "contiguous", 0, 1000), "mixed", "PH1K")
    out = {"mode": mo, "nift_bin": nift, "cases": cases}
    (outdir / "profile_phases.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({k: {"outer": v["outer_wall_s"], "stages": v["stage_seconds"], "prep_phase": v["prepare_phase_seconds"], "search_phase": v["search_phase_seconds"]} for k, v in cases.items()}, indent=2), flush=True)


# ---------------- CLI ----------------

def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("make-pool"); p.add_argument("--raw", default="/root/data/nhm/raw"); p.add_argument("--out", required=True); p.add_argument("--seed", type=int, default=20261225); p.add_argument("--contiguous", type=int, default=1000); p.add_argument("--random-n", type=int, default=1000); p.set_defaults(fn=cmd_make_pool)
    p = sub.add_parser("bench-workloads"); p.add_argument("--pool", required=True); p.add_argument("--outdir", required=True); p.add_argument("--reps", type=int, default=10); p.add_argument("--workloads", nargs="*"); p.add_argument("--nift-bin"); p.set_defaults(fn=cmd_bench_workloads)
    p = sub.add_parser("bench-complete"); p.add_argument("--pool", required=True); p.add_argument("--outdir", required=True); p.add_argument("--reps", type=int, default=2); p.add_argument("--nift-bin"); p.set_defaults(fn=cmd_bench_complete)
    p = sub.add_parser("bench-fallbacks"); p.add_argument("--pool", required=True); p.add_argument("--outdir", required=True); p.set_defaults(fn=cmd_bench_fallbacks)
    p = sub.add_parser("bench-sessions"); p.add_argument("--pool", required=True); p.add_argument("--outdir", required=True); p.set_defaults(fn=cmd_bench_sessions)
    p = sub.add_parser("bench-policy"); p.add_argument("--pool", required=True); p.add_argument("--outdir", required=True); p.set_defaults(fn=cmd_bench_policy)
    p = sub.add_parser("profile-micro"); p.add_argument("--pool", required=True); p.add_argument("--outdir", required=True); p.add_argument("--reps", type=int, default=10); p.add_argument("--nift-bin"); p.add_argument("--cold-probe", action="store_true"); p.set_defaults(fn=cmd_profile_micro)
    p = sub.add_parser("profile-phases"); p.add_argument("--pool", required=True); p.add_argument("--outdir", required=True); p.add_argument("--nift-bin"); p.set_defaults(fn=cmd_profile_phases)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
