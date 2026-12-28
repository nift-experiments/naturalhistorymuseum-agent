#!/usr/bin/env python3
"""Shared helpers for the NHM v4.24 campaign host scripts."""
from __future__ import annotations
import copy, hashlib, json, os, re, shutil, sqlite3, subprocess, sys, time
from pathlib import Path

PKGS = {
    "specimens": ("collection-specimens", "05ff2255-c38a-40c9-b657-4ccb55ab2feb"),
    "indexlots": ("collection-indexlots", "bb909597-dedf-427d-8c04-4c02b3a24db3"),
    "artefacts": ("collection-artefacts", "ec61d82a-748d-4b53-8e99-3e708e76bc4d"),
}
FAMILIES = ["specimens", "indexlots", "artefacts"]
MEASURE = str(Path(__file__).resolve().parent / "round6_measure.py")


def jload(p):
    return json.loads(Path(p).read_text())


def jsave(p, obj):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    Path(p).write_text(json.dumps(obj, indent=2) + "\n")


def set_config(root: Path, key, value):
    p = root / ".nift" / "config.json"
    d = jload(p)
    d.setdefault("config", {})[key] = value
    p.write_text(json.dumps(d, indent=2) + "\n")


def route_name(fam, rid, mode):
    if mode == "agent":
        return f"{fam}/{rid}"
    p, r = PKGS[fam]
    return f"dataset/{p}/resource/{r}/record/{rid}"


def ctx_path(root: Path, name):
    return root / "generated" / "data" / "routes" / f"{name}.json"


def out_path(root: Path, name):
    return root / "public" / f"{name}.html"


def sha_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def measure(label, cmd, cwd, outdir="/root/out", env=None, log=None, timeout=7200):
    outp = Path(outdir) / f"{label}.json"
    args = [sys.executable, MEASURE, "--label", label, "--out", str(outp), "--cwd", str(cwd)]
    if log:
        args += ["--log", str(log)]
    for k, v in (env or {}).items():
        args += ["--env", f"{k}={v}"]
    args += ["--", *[str(x) for x in cmd]]
    t0 = time.perf_counter()
    p = subprocess.run(args, text=True, capture_output=True, timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError(f"measure failed {label} rc={p.returncode}\n{p.stdout[-2000:]}\n{p.stderr[-2000:]}")
    rec = jload(outp)
    rec["outer_wall_s"] = round(time.perf_counter() - t0, 4)
    return rec


def built_count(rec):
    txt = (rec.get("stdout_tail") or "") + "\n" + (rec.get("log_tail") or "")
    if "up to date" in txt:
        return 0
    for pat in (r"(\d+) files? rebuilt successfully", r"(\d+) files? built successfully"):
        m = re.search(pat, txt)
        if m:
            return int(m.group(1))
    return None


def meta_sizes(root: Path):
    out = {}
    for p in (root / ".nift").rglob("*"):
        if p.is_file() and p.name in (
            "tracked.json", "tracked-cache.bin", "tracking-index.bin", "tracked-overlay.bin",
            "tracking-wal.bin", "page-cache.bin", "page-cache-delta.bin", "sidecar-cache.bin",
            "tracked-validation.bin", "authoritative-fast.bin", "dir-snapshot.bin",
            "failed.json", ".unfinished"):
            out[str(p.relative_to(root))] = p.stat().st_size
    for rel in ("generated/routes.jsonl", "generated/routes-overlay.jsonl", "generated/search.sqlite"):
        p = root / rel
        out[rel] = p.stat().st_size if p.exists() else None
    return out


def disk_usage(root: Path):
    # Fast du for public/sitemaps and top-level sizes.
    info = {}
    for rel in ("public", "generated", ".nift"):
        p = root / rel
        n = b = 0
        if p.exists():
            for dp, dns, fns in os.walk(p):
                for fn in fns:
                    try:
                        st = os.stat(os.path.join(dp, fn))
                        n += 1; b += st.st_size
                    except OSError:
                        pass
        info[rel] = {"files": n, "bytes": b}
    return info


def make_pool(root: Path, out: Path, contiguous=10000, random_n=1000):
    cmd = [sys.executable, str(root / "scripts" / "round3_bench.py"), "make-pool", "--raw", "/root/data/nhm/raw",
           "--out", str(out), "--contiguous", str(contiguous), "--random-n", str(random_n)]
    p = subprocess.run(cmd, cwd=root, text=True, capture_output=True, timeout=600)
    if p.returncode != 0:
        raise RuntimeError(p.stdout[-1000:] + p.stderr[-1000:])
    return jload(out)


def reset_incremental_state(root: Path):
    state = root / "generated" / "incremental-state.json"
    sys.path.insert(0, str(root / "scripts"))
    import incremental as inc
    fp = inc.shared_fingerprint()
    now = time.time()
    obj = {"shared_fingerprint": fp, "targeted_since_full": 0, "last_full_epoch": now,
           "last_success_epoch": now, "last_targeted_epoch": now}
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps(obj, indent=2) + "\n")


def run_event_pipeline(root: Path, events, name: str, nift_bin: str, extra_args=None, timeout=3600):
    evdir = root / ".build" / "v424-events"
    evdir.mkdir(parents=True, exist_ok=True)
    evp = evdir / f"{name}.json"
    evp.write_text(json.dumps(events, ensure_ascii=False) + "\n")
    cmd = [sys.executable, str(root / "scripts" / "incremental.py"), "--event", str(evp), *(extra_args or [])]
    env = {"NIFT_BIN": nift_bin}
    rec = measure(f"pipe_{name}", cmd, root, env=env, timeout=timeout)
    rep_path = root / "generated" / "incremental-run-report.json"
    rep = jload(rep_path) if rep_path.exists() else {}
    rec["report"] = rep
    rec["stages"] = {k: (v.get("seconds") if isinstance(v, dict) else v) for k, v in (rep.get("stages") or {}).items()}
    rec["strategy_used"] = rep.get("strategy_used")
    rec["targets_count"] = len(rep.get("targets") or [])
    rec["events"] = len(events)
    if rec.get("rc") != 0:
        raise RuntimeError(f"pipeline {name} failed rc={rec.get('rc')}: {rec.get('stdout_tail','')[-1500:]}")
    return rec


def db_connect_ro(db: Path):
    return sqlite3.connect(f"file:{db}?mode=ro", uri=True)


def db_row_state(db: Path, names):
    c = db_connect_ro(db)
    out = {}
    try:
        for n in names:
            url = "/" + n.lstrip("/")
            r = c.execute("SELECT id,family,title,sci,dept FROM records WHERE url=?", (url,)).fetchone()
            out[n] = list(r) if r else None
    finally:
        c.close()
    return out


def db_facets(db: Path):
    c = db_connect_ro(db)
    try:
        return c.execute("SELECT family,kind,value,count FROM facets ORDER BY family,kind,value").fetchall()
    finally:
        c.close()


def db_search_count(db: Path, marker: str):
    c = db_connect_ro(db)
    try:
        return c.execute("SELECT count(*) FROM records_fts WHERE records_fts MATCH ?", (f'"{marker}"',)).fetchone()[0]
    finally:
        c.close()


def sitemap_part_hashes(root: Path):
    out = {}
    for p in sorted((root / "public").glob("sitemap-*.xml.gz")):
        out[p.name] = sha_file(p)
    for name in ("sitemap-index.xml", "robots.txt"):
        p = root / "public" / name
        if p.exists():
            out[name] = sha_file(p)
    return out


def sitemap_urls(root: Path):
    import gzip
    urls = []
    for p in sorted((root / "public").glob("sitemap-*.xml.gz")):
        with gzip.open(p, "rt", encoding="utf-8") as f:
            urls.extend(re.findall(r"<loc>(.*?)</loc>", f.read()))
    return urls


def synth_record(base_rec, sid, marker):
    rec = copy.deepcopy(base_rec)
    rec["_id"] = sid
    rec["scientificName"] = f"v4.24 synthetic {marker}"
    rec["catalogNumber"] = f"V424SYN-{marker}"
    rec["locality"] = f"v4.24 synthetic locality {marker}"
    rec["modified"] = (str(rec.get("modified") or "") + " " + marker).strip()
    return rec
