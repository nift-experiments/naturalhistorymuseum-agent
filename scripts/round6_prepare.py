#!/usr/bin/env python3
"""Clean a host project and measure full prepare/search/sitemap stages."""
import argparse, json, os, shutil, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import round6_lib as L


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--mode", required=True)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--raw", default="/root/data/nhm/raw")
    ap.add_argument("--outdir", default="/root/out")
    ap.add_argument("--clean", action="store_true")
    a = ap.parse_args()
    root = Path(a.project).resolve(); outdir = Path(a.outdir); outdir.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    if a.clean:
        assets_tmp = root / ".assets-tmp"
        if assets_tmp.exists(): shutil.rmtree(assets_tmp)
        if (root / "public" / "assets").exists(): shutil.copytree(root / "public" / "assets", assets_tmp)
        for rel in (".nift/public", ".nift/.lock", ".nift/.unfinished", ".nift/tracked.json", "generated", "public", "content"):
            p = root / rel
            if p.is_dir(): shutil.rmtree(p)
            elif p.exists(): p.unlink()
        (root / "public").mkdir(exist_ok=True)
        if assets_tmp.exists():
            shutil.copytree(assets_tmp, root / "public" / "assets"); shutil.rmtree(assets_tmp)
        else:
            (root / "public" / "assets").mkdir(parents=True, exist_ok=True)
        (root / "generated").mkdir(exist_ok=True)
        (root / ".build").mkdir(exist_ok=True)
    res = {"mode": a.mode, "project": str(root), "workers": a.workers, "raw": a.raw,
           "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    prep_cmd = [sys.executable, str(root / "scripts" / "prepare.py"), "--raw", a.raw, "--workers", str(a.workers)]
    if a.limit: prep_cmd += ["--limit", str(a.limit)]
    res["limit"] = a.limit
    res["prepare"] = L.measure(f"{a.mode}_prepare_{a.limit or 'full'}", prep_cmd, root, outdir=outdir)
    res["prepare"]["built"] = None
    try: res["meta"] = L.jload(root / "generated" / "prepare-meta.json")
    except Exception: res["meta"] = {}
    res["sizes_after_prepare"] = L.meta_sizes(root)
    res["search_build"] = L.measure(f"{a.mode}_search_build", [sys.executable, str(root / "scripts" / "build_search.py")], root, outdir=outdir)
    res["sitemap_build"] = L.measure(f"{a.mode}_sitemap_build", [sys.executable, str(root / "scripts" / "build_sitemaps.py")], root, outdir=outdir)
    res["sizes_after_build"] = L.meta_sizes(root)
    try: res["sitemap_report"] = L.jload(root / "generated" / "sitemap-report.json")
    except Exception: res["sitemap_report"] = {}
    res["seconds_total"] = round(time.time() - t0, 3)
    res["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    L.jsave(outdir / f"{a.mode}_prepare_{a.limit or 'full'}.json", res)
    print(json.dumps({"mode": a.mode, "prepare_s": res["prepare"].get("wall_s"), "prepare_rss_kib": res["prepare"].get("max_rss_kib"),
                      "search_s": res["search_build"].get("wall_s"), "sitemap_s": res["sitemap_build"].get("wall_s"),
                      "routes": res.get("meta", {}).get("routes")}, indent=2))


if __name__ == "__main__":
    main()
