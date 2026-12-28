#!/usr/bin/env python3
"""Full-scale v4.24 targeted-build restoration and correctness suite."""
import argparse, copy, json, os, re, statistics, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import round6_lib as L


def run_once(binary, args, cwd, envx):
    env = os.environ.copy(); env.update(envx or {})
    t0 = time.perf_counter()
    p = subprocess.Popen([binary, *args], cwd=cwd, env=env, text=True,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    pid, status, ru = os.wait4(p.pid, 0)
    wall = time.perf_counter() - t0
    out = p.stdout.read() if p.stdout else ""
    err = p.stderr.read() if p.stderr else ""
    if p.stdout: p.stdout.close()
    if p.stderr: p.stderr.close()
    p.returncode = os.waitstatus_to_exitcode(status)
    rec = {"args": args, "wall_ms": round(wall * 1000, 3), "user_ms": round(ru.ru_utime * 1000, 2),
           "sys_ms": round(ru.ru_stime * 1000, 2), "rss_kib": ru.ru_maxrss, "rc": p.returncode,
           "stdout_tail": out[-400:], "stderr_tail": err[-300:]}
    m = re.search(r"(\d+) files? rebuilt successfully", out)
    if m: rec["rebuilt"] = int(m.group(1))
    m = re.search(r"(\d+) of (\d+) files built successfully", out)
    if m: rec["built"] = int(m.group(1)); rec["requested"] = int(m.group(2))
    m = re.search(r"all (\d+) specified files built successfully", out)
    if m: rec["built"] = int(m.group(1))
    if "up to date" in out: rec["up_to_date"] = True; rec["rebuilt"] = 0
    if re.search(r"not tracking|not tracked|no tracked file", out, re.I): rec["not_tracking"] = True
    return rec


def summ(rows):
    ok = [r for r in rows if r["rc"] == 0]
    vals = sorted(r["wall_ms"] for r in ok)
    if not vals: return {"n": 0, "rcs": [r["rc"] for r in rows]}
    return {"n": len(vals), "median_ms": round(statistics.median(vals), 3), "min_ms": round(min(vals), 3),
            "max_ms": round(max(vals), 3), "rss_kib_median": statistics.median([r["rss_kib"] for r in ok]),
            "user_ms_median": round(statistics.median([r["user_ms"] for r in ok]), 3),
            "sys_ms_median": round(statistics.median([r["sys_ms"] for r in ok]), 3),
            "up_to_date": all(r.get("up_to_date") for r in ok)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True); ap.add_argument("--mode", required=True)
    ap.add_argument("--binary", required=True); ap.add_argument("--pool", required=True)
    ap.add_argument("--outdir", default="/root/out"); ap.add_argument("--label", default="targeted")
    ap.add_argument("--reps", type=int, default=5); ap.add_argument("--renderers", nargs="*", default=["vm", "legacy"])
    ap.add_argument("--skip-mutations", action="store_true")
    a = ap.parse_args()
    root = Path(a.project).resolve(); outdir = Path(a.outdir).resolve()
    meta = L.jload(root / "generated" / "prepare-meta.json"); mo = meta.get("mode", a.mode)
    pool = L.jload(a.pool)
    entries = []
    seen = set()
    for e in pool["contiguous"] + pool["random"]:
        rid = str(e["record"]["_id"]); fam = e["family"]
        if (fam, rid) in seen: continue
        seen.add((fam, rid)); entries.append((fam, rid))
    specimens = [(f, r) for f, r in entries if f == "specimens"][:120]
    def first_name(fam):
        pkg, res = L.PKGS[fam]
        base = root / "generated" / "data" / "routes"
        candidates = [base / fam, base / "dataset" / pkg / "resource" / res / "record"]
        for d in candidates:
            if d.is_dir():
                with os.scandir(d) as it:
                    for e in it:
                        if e.name.endswith(".json"):
                            return L.route_name(fam, e.name[:-5], mo)
        raise RuntimeError("no " + fam)
    # complex record among first 120 specimens
    sizes = []
    for fam, rid in specimens:
        n = L.route_name(fam, rid, mo); p = L.ctx_path(root, n)
        if p.exists(): sizes.append((p.stat().st_size, n))
    sizes.sort(reverse=True)
    names = {
        "specimen": L.route_name("specimens", specimens[0][1], mo),
        "indexlot": first_name("indexlots"),
        "artefact": first_name("artefacts"),
        "complex": sizes[0][1],
        "collection": "collections/specimens",
        "department_taxonomy": "search/botany",
        "dataset": "dataset/collection-specimens",
        "index": "index",
    }
    res = {"mode": mo, "binary": a.binary, "project": str(root), "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "renderers": {}, "targets_10": [L.route_name(f, r, mo) for f, r in specimens[:10]],
           "targets_100": [L.route_name(f, r, mo) for f, r in specimens[:100]]}
    for renderer in a.renderers:
        envx = {"NIFT_VM_TEMPLATES": "require" if renderer == "vm" else "0"}
        r = {"targets": {}, "slash_build": run_once(a.binary, ["build", "/"], root, envx)}
        for label, name in names.items():
            warm = run_once(a.binary, ["build", name], root, envx)
            rows = [run_once(a.binary, ["build", name], root, envx) for _ in range(a.reps)]
            r["targets"][label] = {"name": name, "context_bytes": (L.ctx_path(root, name).stat().st_size if L.ctx_path(root, name).exists() else None),
                                   "warm": warm, "summary": summ(rows), "reps": rows}
        # targeted rebuild after genuine source change + restore
        name = names["specimen"]; cp = L.ctx_path(root, name); op = L.out_path(root, name)
        orig_ctx = cp.read_bytes(); orig_out = op.read_bytes() if op.exists() else None; st = cp.stat()
        obj = json.loads(orig_ctx); marker = "V424TARGETMARK"
        if "heading" in obj: obj["heading"] = str(obj.get("heading") or "") + " " + marker
        else: obj["t"] = str(obj.get("t") or "") + " " + marker
        cp.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))
        rebuilt = run_once(a.binary, ["build", name], root, envx)
        rebuilt["marker_present"] = op.exists() and marker in op.read_text(errors="replace")
        cp.write_bytes(orig_ctx); os.utime(cp, ns=(st.st_atime_ns, st.st_mtime_ns))
        restored = run_once(a.binary, ["build", name], root, envx)
        restored["output_hash_restored"] = (op.read_bytes() == orig_out) if orig_out is not None else None
        r["source_change_rebuild"] = rebuilt; r["source_change_restore"] = restored
        # explicit 10 and 100 target invocations
        for key, label in (("targets_10", "multi_10"), ("targets_100", "multi_100")):
            tlist = res[key]
            rows = [run_once(a.binary, ["build", *tlist], root, envx) for _ in range(3)]
            r[label] = {"count": len(tlist), "summary": summ(rows), "reps": rows}
        res["renderers"][renderer] = r
        # deterministic update of outputs for next renderer? none
    # mutation-dependent targeted checks using default renderer (first)
    if not a.skip_mutations:
        renderer = a.renderers[0]; envx = {"NIFT_VM_TEMPLATES": "require" if renderer == "vm" else "0"}
        mut = {}
        # targeted after global incremental build
        name = names["specimen"]; cp = L.ctx_path(root, name); orig = cp.read_bytes(); st = cp.stat()
        obj = json.loads(orig); marker = "V424AFTERGLOBAL"
        if "heading" in obj: obj["heading"] = str(obj.get("heading") or "") + " " + marker
        else: obj["t"] = str(obj.get("t") or "") + " " + marker
        cp.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))
        glob = L.measure(f"{a.label}_global_dirty", [a.binary, "build"], root, outdir=outdir, env=envx, timeout=14400)
        mut["global_dirty"] = glob
        target_noop = run_once(a.binary, ["build", names["indexlot"]], root, envx)
        mut["targeted_after_global"] = {"noop_other_page": target_noop}
        cp.write_bytes(orig); os.utime(cp, ns=(st.st_atime_ns, st.st_mtime_ns))
        L.measure(f"{a.label}_global_restore", [a.binary, "build"], root, outdir=outdir, env=envx, timeout=14400)
        # targeted after add then delete via complete pipeline
        base_rec = pool["contiguous"][0]["record"]; sid = "9908000001"; marker = "V424ADDTARGET"
        L.reset_incremental_state(root)
        add = L.run_event_pipeline(root, [{"op": "add", "family": "specimens", "id": sid, "record": L.synth_record(base_rec, sid, marker)}], f"{a.label}_add", a.binary)
        aname = L.route_name("specimens", sid, mo)
        mut["pipeline_add"] = {"wall_s": add.get("wall_s"), "stages": add.get("stages"), "strategy": add.get("strategy_used")}
        mut["targeted_after_add"] = run_once(a.binary, ["build", aname], root, envx)
        L.reset_incremental_state(root)
        rem = L.run_event_pipeline(root, [{"op": "delete", "family": "specimens", "id": sid}], f"{a.label}_delete", a.binary)
        mut["pipeline_delete"] = {"wall_s": rem.get("wall_s"), "stages": rem.get("stages"), "strategy": rem.get("strategy_used")}
        mut["targeted_after_delete"] = run_once(a.binary, ["build", aname], root, envx)
        mut["deleted_output_absent"] = not L.out_path(root, aname).exists()
        # targeted after restoring baseline state
        mut["targeted_after_delete_other"] = run_once(a.binary, ["build", names["indexlot"]], root, envx)
        res["mutation_checks"] = mut
    res["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    L.jsave(outdir / f"{a.label}.json", res)
    print(json.dumps({r: {k: (v.get("summary", {}).get("median_ms") if isinstance(v, dict) else v) for k, v in rr["targets"].items()} for r, rr in res["renderers"].items()}, indent=2))


if __name__ == "__main__":
    main()
