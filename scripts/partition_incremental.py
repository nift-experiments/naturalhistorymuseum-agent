#!/usr/bin/env python3
"""Apply change events to a partitioned Nift publication, updating shared contexts, shard registries, targeted/full shard builds and search."""
from __future__ import annotations
import argparse, json, os, subprocess, sys, time, zlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
NIFT = os.environ.get("NIFT_BIN", "nift")
PK = {"specimens": ("collection-specimens", "05ff2255-c38a-40c9-b657-4ccb55ab2feb"), "indexlots": ("collection-indexlots", "bb909597-dedf-427d-8c04-4c02b3a24db3"), "artefacts": ("collection-artefacts", "ec61d82a-748d-4b53-8e99-3e708e76bc4d")}


def route_name(fam, rid, mode):
    if mode == "agent": return f"{fam}/{rid}"
    p, r = PK[fam]; return f"dataset/{p}/resource/{r}/record/{rid}"


def timed(cmd, cwd, timeout=7200):
    t0 = time.perf_counter()
    p = subprocess.run(["/usr/bin/time", "-v", *cmd], cwd=cwd, text=True, capture_output=True, timeout=timeout)
    wall = round(time.perf_counter() - t0, 3)
    rss = None
    for line in p.stderr.splitlines():
        if "Maximum resident set size" in line:
            try: rss = round(int(line.split(":", 1)[1].strip()) / 1024, 3)
            except Exception: pass
    if p.returncode != 0:
        sys.stderr.write(p.stdout[-2000:] + "\n" + p.stderr[-2000:] + "\n")
        raise SystemExit(f"command failed: {cmd}")
    return {"wall_s": wall, "max_rss_mib": rss, "stdout_tail": p.stdout[-300:]}


def shard_append(shard_dir: Path, entry_line: str):
    tr = shard_dir / ".nift/tracked.json"
    data = tr.read_text()
    # canonical line-oriented format ends with \n]}\n
    idx = data.rfind("\n]}")
    if idx < 0: raise RuntimeError("unexpected tracked format")
    body = data[:idx].rstrip()
    sep = ",\n" if not body.endswith('{"tracked":[') else "\n"
    tr.write_text(body + sep + entry_line + "\n]}\n")


def shard_remove(shard_dir: Path, name: str):
    tr = shard_dir / ".nift/tracked.json"
    lines = tr.read_text().splitlines(True)
    out = []; first = True; added = False; prefix = '{"name":' + json.dumps(name, ensure_ascii=False)
    for line in lines:
        s = line.strip()
        if s.startswith('{"name":'):
            if s.startswith(prefix):
                added = True; continue
            # rebuild commas cleanly
            entry = s.rstrip(',')
            out.append(((",\n" if not first else "\n") + entry) if not first else ("{\"tracked\":[\n" + entry))
            first = False
    if not out:
        tr.write_text('{"tracked":[\n]}\n')
    else:
        # reconstruct explicitly
        entries = []
        for line in lines:
            s = line.strip()
            if not s.startswith('{"name":'): continue
            if s.startswith(prefix): continue
            entries.append(s.rstrip(','))
        tr.write_text('{"tracked":[\n' + ',\n'.join(entries) + '\n]}\n')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=ROOT)
    ap.add_argument("--event", action="append", required=True)
    ap.add_argument("--targeted", action="store_true", help="use nift build <changed names> instead of whole-shard build")
    ap.add_argument("--skip-prepare", action="store_true")
    ap.add_argument("--skip-search", action="store_true")
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--workers", type=int, default=1)
    a = ap.parse_args()
    root = a.root.resolve()
    t_all = time.perf_counter()
    meta = json.loads((root / "generated/prepare-meta.json").read_text())
    mode = meta.get("mode", "faithful")
    part = json.loads((root / "partitions/partitioning.json").read_text()); k = part["k"]
    events = []
    for p in a.event:
        d = json.loads(Path(p).read_text())
        if isinstance(d, list): events.extend(d)
        else: events.append(d)
    changed = []  # (op, family, rid, name, shard)
    for ev in events:
        fam = ev.get("family"); rid = str(ev.get("id") or (ev.get("record") or {}).get("_id") or "")
        if "/" in rid: rid = rid.rsplit("/", 1)[-1]
        name = route_name(fam, rid, mode); shard = zlib.crc32(name.encode()) % k
        changed.append((ev.get("op"), fam, rid, name, shard, ev))
    stages = {}
    if not a.skip_prepare:
        cmd = [sys.executable, "scripts/prepare.py"]
        for p in a.event: cmd += ["--changed", str(Path(p).resolve())]
        stages["prepare"] = timed(cmd, root)
    t0 = time.perf_counter()
    # update shard tracked registries
    for op, fam, rid, name, shard, ev in changed:
        sd = root / "partitions" / f"shard-{shard:03d}"
        if op == "add":
            tpl = ("templates/record.html" if mode == "agent" else f"templates/record_{fam[:-1] if fam != 'specimens' else 'specimen'}.html")
            if fam == "indexlots": tpl = "templates/record_indexlot.html"
            if fam == "artefacts": tpl = "templates/record_artefact.html"
            entry = json.dumps({"name": name, "title": "", "template": tpl}, separators=(",", ":"))
            shard_append(sd, entry)
        elif op == "delete":
            shard_remove(sd, name)
    stages["sync_registries"] = {"wall_s": round(time.perf_counter() - t0, 3)}
    # group names by shard; deleted names are no longer tracked so only rebuild/reconcile their shard without naming them
    by_shard = {}
    delete_shards = set()
    for op, fam, rid, name, shard, ev in changed:
        if op == "delete":
            delete_shards.add(shard)
            by_shard.setdefault(shard, [])
        else:
            by_shard.setdefault(shard, []).append(name)
    t0 = time.perf_counter()
    shard_results = []
    def run_shard(item):
        shard, names = item
        sd = root / "partitions" / f"shard-{shard:03d}"
        args = ["build"]
        if a.targeted and names:
            args += names
        r = timed([NIFT, *args], sd)
        r.update({"shard": shard, "names": len(names), "delete_reconcile": shard in delete_shards})
        return r
    items = sorted(by_shard.items())
    if a.workers > 1 and len(items) > 1:
        with ThreadPoolExecutor(max_workers=a.workers) as ex:
            for fut in as_completed([ex.submit(run_shard, it) for it in items]):
                shard_results.append(fut.result())
    else:
        for it in items:
            shard_results.append(run_shard(it))
    shard_results.sort(key=lambda r: r["shard"])
    stages["nift_shards"] = {"wall_s": round(time.perf_counter() - t0, 3), "shards": shard_results}
    t0 = time.perf_counter()
    if not a.skip_search:
        stages["search"] = timed([sys.executable, "scripts/update_search.py"], root)
    else:
        stages["search"] = {"skipped": True}
    total = round(time.perf_counter() - t_all, 3)
    report = {"events": len(events), "changed": [{"op": c[0], "name": c[3], "shard": c[4]} for c in changed], "targeted": a.targeted, "seconds": total, "stages": stages}
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True); a.out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"seconds": total, "stages": {k: (v.get("wall_s") if isinstance(v, dict) and "wall_s" in v else v.get("skipped", v)) for k, v in stages.items()}}, indent=2))


if __name__ == "__main__":
    main()
