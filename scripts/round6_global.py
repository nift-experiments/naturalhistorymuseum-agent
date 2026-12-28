#!/usr/bin/env python3
"""Measure v4.24 global incremental workloads on a prepared full project."""
import argparse, copy, json, os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import round6_lib as L


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--mode", required=True)
    ap.add_argument("--binary", required=True)
    ap.add_argument("--pool", required=True)
    ap.add_argument("--outdir", default="/root/out")
    ap.add_argument("--label", default="global")
    ap.add_argument("--renderer", default="vm")
    ap.add_argument("--sizes", nargs="*", type=int, default=[1, 10, 100, 1000])
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--dirty-reps", type=int, default=2)
    ap.add_argument("--template", action="store_true")
    a = ap.parse_args()
    root = Path(a.project).resolve(); outdir = Path(a.outdir).resolve(); outdir.mkdir(parents=True, exist_ok=True)
    env = {"NIFT_VM_TEMPLATES": "require" if a.renderer == "vm" else "0"}
    pool = L.jload(a.pool)
    entries = pool["contiguous"]
    meta = L.jload(root / "generated" / "prepare-meta.json"); mo = meta.get("mode", a.mode)
    res = {"mode": mo, "binary": a.binary, "renderer": a.renderer, "project": str(root),
           "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "settled_noop": [], "status": [], "dirty": {}}

    def meas(label, args):
        return L.measure(f"{a.label}_{label}", [a.binary, *args], root, outdir=outdir, env=env, timeout=14400)

    # settle and record first incremental
    res["first_incremental"] = meas("first_incremental", ["build"])
    res["first_incremental"]["rebuilt"] = L.built_count(res["first_incremental"])
    time.sleep(2.2)
    for i in range(a.reps):
        r = meas(f"noop_{i}", ["build"]); r["rebuilt"] = L.built_count(r)
        res["settled_noop"].append(r)
        time.sleep(0.25)
    for i in range(min(2, a.reps)):
        r = meas(f"status_{i}", ["status"])
        res["status"].append(r)
    # dirty updates
    offset = 0
    for n in a.sizes:
        obs = []
        for rep in range(a.dirty_reps):
            chunk = entries[offset:offset + n]
            offset += n
            if len(chunk) < n:
                offset = 0; chunk = entries[:n]
            backups = []; metas = []
            for j, ent in enumerate(chunk):
                rec = ent["record"]; rid = str(rec["_id"]); fam = ent["family"]
                name = L.route_name(fam, rid, mo); cp = L.ctx_path(root, name); op = L.out_path(root, name)
                raw = cp.read_bytes(); backups.append((cp, raw))
                obj = json.loads(raw); marker = f"G{rep:02d}N{n:05d}J{j:05d}"
                if "heading" in obj:
                    obj["heading"] = str(obj.get("heading") or "") + " " + marker
                else:
                    obj["t"] = str(obj.get("t") or "") + " " + marker
                cp.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))
                metas.append({"name": name, "marker": marker, "op": op})
            r = meas(f"dirty_{n}_{rep}", ["build"]); r["rebuilt"] = L.built_count(r)
            r["requested"] = n
            r["markers_present"] = sum(1 for m in metas if m["op"].exists() and m["marker"] in m["op"].read_text(errors="replace"))
            r["markers_expected"] = len(metas)
            # restore sources and run untimed-ish restore build
            for cp, raw in backups:
                cp.write_bytes(raw)
            rest = meas(f"restore_{n}_{rep}", ["build"]); rest["rebuilt"] = L.built_count(rest)
            r["restore"] = {"wall_s": rest.get("wall_s"), "rebuilt": rest.get("rebuilt"), "max_rss_kib": rest.get("max_rss_kib")}
            r["markers_restored_absent"] = sum(1 for m in metas if m["op"].exists() and m["marker"] not in m["op"].read_text(errors="replace"))
            obs.append(r)
        res["dirty"][str(n)] = obs
    if a.template:
        tpl = root / "templates" / "partials" / "footer.html"
        if not tpl.exists():
            tpl = next(p for p in sorted((root / "templates").rglob("*.html")) if p.is_file())
        tb = tpl.read_bytes(); st = tpl.stat(); marker = "GLOBALTEMPLATEMARKER"
        try:
            tpl.write_bytes(tb + f"\n<!-- {marker} -->\n".encode())
            r = meas("template_change", ["build"]); r["rebuilt"] = L.built_count(r)
            sample = root / "public" / "index.html"
            r["marker_in_index"] = marker in sample.read_text(errors="replace") if sample.exists() else None
            res["template_change"] = r
        finally:
            tpl.write_bytes(tb); os.utime(tpl, ns=(st.st_atime_ns, st.st_mtime_ns))
        r = meas("template_restore", ["build"]); r["rebuilt"] = L.built_count(r)
        res["template_restore"] = r
    res["sizes"] = L.meta_sizes(root)
    res["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    L.jsave(outdir / f"{a.label}.json", res)
    print(json.dumps({"mode": mo, "settled_noop": [x.get("wall_s") for x in res["settled_noop"]],
                      "status": [x.get("wall_s") for x in res["status"]],
                      "dirty": {k: [round(x.get("wall_s"), 2) for x in v] for k, v in res["dirty"].items()},
                      "template": (res.get("template_change") or {}).get("wall_s")}, indent=2))


if __name__ == "__main__":
    main()
