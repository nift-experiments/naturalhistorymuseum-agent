#!/usr/bin/env python3
"""Measure a full Nift build on a prepared host project."""
import argparse, json, os, re, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import round6_lib as L


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--mode", required=True)
    ap.add_argument("--binary", required=True)
    ap.add_argument("--renderer", default="vm", choices=["vm", "legacy"])
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--outdir", default="/root/out")
    ap.add_argument("--label")
    ap.add_argument("--args", nargs="*", default=["build", "--all"])
    a = ap.parse_args()
    root = Path(a.project).resolve(); outdir = Path(a.outdir)
    L.set_config(root, "build-threads", a.threads)
    L.set_config(root, "template-engine", "vm-strict" if a.renderer == "vm" else "legacy")
    env = {"NIFT_VM_TEMPLATES": "require" if a.renderer == "vm" else "0"}
    label = a.label or f"{a.mode}_{Path(a.binary).name}_{a.renderer}_t{a.threads}"
    res = L.measure(label, [a.binary, *a.args], root, outdir=outdir, env=env, timeout=14400)
    res["built"] = L.built_count(res)
    res["mode"] = a.mode; res["binary"] = a.binary; res["renderer"] = a.renderer; res["threads"] = a.threads
    res["sizes"] = L.meta_sizes(root)
    L.jsave(outdir / f"{label}.json", res)
    print(json.dumps({"label": label, "rc": res.get("rc"), "wall_s": res.get("wall_s"), "built": res.get("built"),
                      "user_s": res.get("user_s"), "sys_s": res.get("system_s"), "max_rss_kib": res.get("max_rss_kib"),
                      "cg_peak_anon_mib": res.get("cg_peak_anon_mib"), "fs_inputs": res.get("fs_inputs"), "fs_outputs": res.get("fs_outputs")}, indent=2))


if __name__ == "__main__":
    main()
