#!/usr/bin/env python3
"""Create and operate partitioned Nift projects that share templates, contexts and public output."""
from __future__ import annotations
import argparse, json, os, shutil, subprocess, sys, threading, time, zlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NIFT = os.environ.get("NIFT_BIN", "nift")


def shard_of(name: str, k: int) -> int:
    return zlib.crc32(name.encode("utf-8")) % k


def parse_time(text: str):
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if "Elapsed (wall clock) time" in line:
            val = line.split("): ", 1)[-1].strip(); p = val.split(":")
            secs = int(p[0]) * 60 + float(p[1]) if len(p) == 2 else (int(p[0]) * 3600 + int(p[1]) * 60 + float(p[2]) if len(p) == 3 else float(val))
            out["wall_s"] = round(secs, 3)
        elif "Maximum resident set size" in line:
            try: out["max_rss_mib"] = round(int(line.split(":", 1)[1].strip()) / 1024, 3)
            except Exception: pass
    return out


def cmd_init(root: Path, k: int, threads: int):
    parts = root / "partitions"
    if parts.exists():
        shutil.rmtree(parts)
    parts.mkdir(parents=True)
    shard_dirs = []
    writers = []
    for i in range(k):
        d = parts / f"shard-{i:03d}"
        (d / ".nift").mkdir(parents=True)
        # symlink shared templates, contexts and published output
        for name in ("templates", "generated", "public"):
            target = root / name
            rel = os.path.relpath(target, d)
            os.symlink(rel, d / name)
        tr = d / ".nift/tracked.json"
        tr.write_text('{"tracked":[\n')
        of = tr.open("a")
        writers.append(of)
        shard_dirs.append(d)
    cfg = json.loads((root / ".nift/config.json").read_text())
    cfg["config"]["build-threads"] = threads
    cfg_txt = json.dumps(cfg, indent=2) + "\n"
    for d in shard_dirs:
        (d / ".nift/config.json").write_text(cfg_txt)
    counts = [0] * k
    first = [True] * k
    entries = 0
    # stream root tracked.json lines (optimized line-oriented format)
    with (root / ".nift/tracked.json").open(encoding="utf-8") as f:
        for line in f:
            line = line.strip().rstrip(",")
            if not line.startswith('{"name":'):
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            name = obj.get("name")
            if not name:
                continue
            idx = shard_of(name, k)
            w = writers[idx]
            if not first[idx]:
                w.write(",\n")
            first[idx] = False
            w.write(json.dumps(obj, separators=(",", ":"), ensure_ascii=False))
            counts[idx] += 1
            entries += 1
    for i, w in enumerate(writers):
        w.write("\n]}\n")
        w.close()
    manifest = {"k": k, "assignment": "crc32(name)%k", "entries": entries, "threads": threads,
                "shards": [{"id": i, "dir": str(shard_dirs[i].relative_to(root)), "count": counts[i]} for i in range(k)]}
    (parts / "partitioning.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps({"shards": k, "entries": entries, "min": min(counts), "max": max(counts)}))


def run_one(shard_dir: Path, args: list[str], active: dict, lock: threading.Lock, timeout=7200):
    cmd = ["/usr/bin/time", "-v", NIFT, *args]
    t0 = time.perf_counter()
    p = subprocess.Popen(cmd, cwd=shard_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    with lock:
        active[str(p.pid)] = shard_dir.name
    # sample process-tree rss in a lightweight poll while waiting
    out, err = p.communicate(timeout=timeout)
    wall = round(time.perf_counter() - t0, 3)
    with lock:
        active.pop(str(p.pid), None)
    timing = parse_time(err)
    return {"shard": shard_dir.name, "rc": p.returncode, "wall_s": wall,
            "max_rss_mib": timing.get("max_rss_mib"), "time_wall_s": timing.get("wall_s"),
            "stdout_tail": out[-500:], "stderr_tail": err[-500:]}


def run_shards(root: Path, args: list[str], workers: int, shards: list[int] | None = None, label: str = "build"):
    parts = root / "partitions"
    manifest = json.loads((parts / "partitioning.json").read_text())
    dirs = [parts / f"shard-{i:03d}" for i in range(manifest["k"])]
    if shards is not None:
        dirs = [dirs[i] for i in shards]
    active = {}; lock = threading.Lock(); stop = threading.Event(); peak = {"rss_kib": 0, "procs": 0}

    def monitor():
        while not stop.is_set():
            total = 0; n = 0
            with lock:
                roots = set(int(x) for x in active.keys())
            # build process tree once per sample so /usr/bin/time's nift child is included
            ppid = {}; rss = {}
            try:
                for ent in os.scandir("/proc"):
                    if not ent.name.isdigit(): continue
                    pid = int(ent.name)
                    try:
                        st = Path(f"/proc/{pid}/status").read_text()
                        pp = 0; rr = 0
                        for line in st.splitlines():
                            if line.startswith("PPid:"): pp = int(line.split()[1])
                            elif line.startswith("VmRSS:"): rr = int(line.split()[1])
                        ppid[pid] = pp; rss[pid] = rr
                    except Exception:
                        pass
                desc = set(roots); changed = True
                while changed:
                    changed = False
                    for pid, pp in ppid.items():
                        if pp in desc and pid not in desc:
                            desc.add(pid); changed = True
                total = sum(rss.get(pid, 0) for pid in desc); n = len(desc)
            except Exception:
                pass
            with lock:
                if total > peak["rss_kib"]:
                    peak["rss_kib"] = total; peak["procs"] = n
            time.sleep(0.25)

    th = threading.Thread(target=monitor, daemon=True); th.start()
    t0 = time.perf_counter(); results = []
    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        futs = [ex.submit(run_one, d, args, active, lock) for d in dirs]
        for fut in as_completed(futs):
            r = fut.result(); results.append(r)
            if r["rc"] != 0:
                print(f"shard {r['shard']} failed rc={r['rc']}: {r['stderr_tail'][-300:]}", file=sys.stderr, flush=True)
    wall_total = round(time.perf_counter() - t0, 3)
    stop.set(); th.join(timeout=2)
    results.sort(key=lambda x: x["shard"])
    report = {
        "action": label, "shards": len(dirs), "workers": workers, "nift_args": args,
        "wall_s": wall_total, "sum_shard_wall_s": round(sum(r["wall_s"] for r in results), 3),
        "max_shard_rss_mib": max((r["max_rss_mib"] or 0) for r in results) if results else 0,
        "peak_aggregate_rss_mib": round(peak["rss_kib"] / 1024, 3),
        "total_rss_sum_mib": round(sum((r["max_rss_mib"] or 0) for r in results), 3),
        "ok": all(r["rc"] == 0 for r in results), "results": results,
    }
    return report


def stats(root: Path):
    parts = root / "partitions"; manifest = json.loads((parts / "partitioning.json").read_text())
    out = {"shards": manifest["k"], "nift_bytes": 0, "files": 0, "shard_breakdown": []}
    for i in range(manifest["k"]):
        d = parts / f"shard-{i:03d}"
        b = sum(p.stat().st_size for p in (d / ".nift").rglob("*") if p.is_file())
        f = sum(1 for p in (d / ".nift").rglob("*") if p.is_file())
        out["nift_bytes"] += b; out["files"] += f
        out["shard_breakdown"].append({"shard": i, "nift_bytes": b, "files": f})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["init", "build-all", "noop-all", "noop-one", "build-one", "targeted", "stats", "list"])
    ap.add_argument("--root", type=Path, default=ROOT)
    ap.add_argument("--shards", type=int, default=64)
    ap.add_argument("--threads", type=int, default=1)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--shard", type=int, default=0)
    ap.add_argument("--name", default="")
    ap.add_argument("--out", type=Path, default=None)
    a = ap.parse_args()
    root = a.root.resolve()
    if a.action == "init":
        cmd_init(root, a.shards, a.threads); return
    if a.action == "list":
        m = json.loads((root / "partitions/partitioning.json").read_text()); print(json.dumps(m, indent=2)); return
    if a.action == "stats":
        r = stats(root); print(json.dumps(r, indent=2));
        if a.out: a.out.write_text(json.dumps(r, indent=2) + "\n")
        return
    m = json.loads((root / "partitions/partitioning.json").read_text())
    if a.action == "build-all":
        rep = run_shards(root, ["build", "--all"], a.workers, None, "build-all")
    elif a.action == "noop-all":
        rep = run_shards(root, ["build"], a.workers, None, "noop-all")
    elif a.action in ("noop-one", "build-one", "targeted"):
        shard_dir = root / "partitions" / f"shard-{a.shard:03d}"
        args = ["build"] + (["--all"] if a.action == "build-one" else ([a.name] if a.action == "targeted" and a.name else []))
        active = {}; lock = threading.Lock()
        rep = run_one(shard_dir, args, active, lock)
        rep.update({"action": a.action, "shard_index": a.shard, "name": a.name})
    else:
        raise SystemExit("unknown action")
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True); a.out.write_text(json.dumps(rep, indent=2) + "\n")
    summary = {k: v for k, v in rep.items() if k not in ("results", "stdout_tail", "stderr_tail")}
    if "results" in rep:
        summary["failed"] = [r["shard"] for r in rep["results"] if r["rc"] != 0][:5]
        summary["max_shard_wall_s"] = max((r["wall_s"] for r in rep["results"]), default=0)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
