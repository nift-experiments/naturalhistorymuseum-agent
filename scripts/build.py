#!/usr/bin/env python3
"""Orchestrate prepare -> Nift build -> search index -> sitemaps."""
from __future__ import annotations
import argparse, json, os, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NIFT = os.environ.get("NIFT_BIN", "nift")


def run(cmd, cwd=ROOT):
    t = time.perf_counter()
    p = subprocess.run(cmd, cwd=cwd, text=True, capture_output=True)
    if p.returncode:
        sys.stderr.write(p.stdout[-3000:] + "\n" + p.stderr[-3000:] + "\n")
        raise SystemExit(f"command failed ({p.returncode}): {' '.join(cmd)}")
    return {"command": cmd, "seconds": round(time.perf_counter() - t, 3), "stdout_tail": p.stdout[-800:], "stderr_tail": p.stderr[-800:]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cold", action="store_true")
    ap.add_argument("--raw", default=os.environ.get("NHM_DATA_ROOT", "/root/data/nhm/raw"))
    ap.add_argument("--workers", type=int, default=0)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--skip-prepare", action="store_true")
    ap.add_argument("--skip-search", action="store_true")
    ap.add_argument("--skip-sitemaps", action="store_true")
    a = ap.parse_args()
    t0 = time.perf_counter()
    stages = {}
    if not a.skip_prepare:
        cmd = [sys.executable, str(ROOT / "scripts" / "prepare.py"), "--raw", a.raw, "--workers", str(a.workers)]
        if a.limit:
            cmd += ["--limit", str(a.limit)]
        stages["prepare"] = run(cmd)
    if a.cold:
        stages["nift_build"] = run([NIFT, "build", "--all"])
    else:
        stages["nift_build"] = run([NIFT, "build"])
    if not a.skip_search:
        stages["search_build"] = run([sys.executable, str(ROOT / "scripts" / "build_search.py")])
    if not a.skip_sitemaps:
        stages["sitemaps"] = run([sys.executable, str(ROOT / "scripts" / "build_sitemaps.py")])
    total = round(time.perf_counter() - t0, 3)
    report = {"seconds": total, "stages": {k: v.get("seconds") for k, v in stages.items()}, "detail": stages}
    (ROOT / "generated" / "build-report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"seconds": total, "stages": report["stages"]}, indent=2))


if __name__ == "__main__":
    main()
