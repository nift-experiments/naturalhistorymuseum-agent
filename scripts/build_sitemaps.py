#!/usr/bin/env python3
"""Generate compliant partitioned sitemap files from generated/routes.jsonl."""
from __future__ import annotations
import gzip, json, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ROUTES = ROOT / "generated" / "routes.jsonl"
OUT = ROOT / "public"
BASE = "https://data.nhm.ac.uk"
MAX = 50000


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;").replace("'", "&apos;")


def main() -> None:
    t0 = time.perf_counter()
    for old in OUT.glob("sitemap-*.xml.gz"):
        old.unlink()
    if (OUT / "sitemap-index.xml").exists():
        (OUT / "sitemap-index.xml").unlink()
    files = []
    part = 0
    batch = []
    total = 0

    def flush():
        nonlocal part, batch
        if not batch:
            return
        part += 1
        name = f"sitemap-{part:05d}.xml.gz"
        path = OUT / name
        with gzip.open(path, "wt", encoding="utf-8", compresslevel=6) as f:
            f.write('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n')
            for u in batch:
                f.write(f"<url><loc>{esc(u)}</loc></url>\n")
            f.write("</urlset>\n")
        files.append(name)
        batch = []

    with ROUTES.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            u = BASE + r["url"]
            batch.append(u)
            total += 1
            if len(batch) >= MAX:
                flush()
    flush()
    idx = OUT / "sitemap-index.xml"
    with idx.open("w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n')
        for name in files:
            f.write(f"<sitemap><loc>{BASE}/{name}</loc></sitemap>\n")
        f.write("</sitemapindex>\n")
    (OUT / "robots.txt").write_text(f"User-agent: *\nDisallow: /search\nSitemap: {BASE}/sitemap-index.xml\n", encoding="utf-8")
    report = {"urls": total, "sitemap_files": len(files), "index_bytes": idx.stat().st_size, "total_bytes": sum((OUT / n).stat().st_size for n in files), "seconds": round(time.perf_counter() - t0, 3)}
    (ROOT / "generated" / "sitemap-report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
