#!/usr/bin/env python3
"""Generate sorted range-partitioned sitemaps from the logical route inventory.

Each sitemap file holds up to 50,000 URLs sorted lexicographically. A compact
`generated/sitemap-parts.json` manifest records the min/max URL and count per
file, so targeted incremental add/delete updates can locate the affected
file(s) by binary search instead of scanning every sitemap.
"""
from __future__ import annotations
import gzip, json, os, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import route_inventory
OUT = ROOT / "public"
GEN = ROOT / "generated"
BASE = "https://data.nhm.ac.uk"
MAX = 50000
HEADER = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
FOOTER = "</urlset>\n"
PARTS = GEN / "sitemap-parts.json"


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;").replace("'", "&apos;")


def url_for(name: str) -> str:
    return BASE + "/" + name.lstrip("/")


def render(urls: list[str]) -> str:
    return HEADER + "".join(f"<url><loc>{esc(u)}</loc></url>\n" for u in urls) + FOOTER


def write_part(p: Path, urls: list[str]) -> None:
    with p.open("wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, compresslevel=6, mtime=0) as gz:
        gz.write(render(urls).encode("utf-8"))


def main() -> None:
    t0 = time.perf_counter()
    for old in OUT.glob("sitemap-*.xml.gz"):
        old.unlink()
    if (OUT / "sitemap-index.xml").exists():
        (OUT / "sitemap-index.xml").unlink()
    if PARTS.exists():
        PARTS.unlink()
    unsorted = GEN / "sitemap-urls.tmp"
    sorted_path = GEN / "sitemap-urls.sorted.tmp"
    t_read = time.perf_counter()
    total = 0
    with unsorted.open("w", encoding="utf-8", newline="\n") as f:
        for name in route_inventory.iter_names():
            url = url_for(name)
            f.write(url)
            f.write("\n")
            total += 1
    read_seconds = time.perf_counter() - t_read
    t_sort = time.perf_counter()
    env = dict(os.environ)
    env["LC_ALL"] = "C"
    subprocess.run(["sort", "-S", "1G", "-T", str(GEN), "-o", str(sorted_path), str(unsorted)],
                   check=True, env=env)
    unsorted.unlink(missing_ok=True)
    sort_seconds = time.perf_counter() - t_sort
    t_write = time.perf_counter()
    parts = []
    files = []
    part = 0
    first_url = last_url = None
    count = 0
    batch: list[str] = []

    def flush() -> None:
        nonlocal part, batch, first_url, last_url, count
        if not batch:
            return
        name = f"sitemap-{part:05d}.xml.gz"
        p = OUT / name
        with p.open("wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, compresslevel=6, mtime=0) as f:
            f.write(HEADER.encode("utf-8"))
            for u in batch:
                f.write(f"<url><loc>{esc(u)}</loc></url>\n".encode("utf-8"))
            f.write(FOOTER.encode("utf-8"))
        parts.append({"file": name, "min": batch[0], "max": batch[-1], "count": len(batch)})
        files.append(name)
        part += 1
        batch = []

    with sorted_path.open("r", encoding="utf-8") as f:
        for line in f:
            u = line.rstrip("\n")
            if not u:
                continue
            if not batch:
                first_url = u
            batch.append(u)
            last_url = u
            count += 1
            if len(batch) >= MAX:
                flush()
        flush()
    sorted_path.unlink(missing_ok=True)
    write_seconds = time.perf_counter() - t_write
    idx = OUT / "sitemap-index.xml"
    with idx.open("w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n')
        for name in files:
            f.write(f"<sitemap><loc>{BASE}/{name}</loc></sitemap>\n")
        f.write("</sitemapindex>\n")
    (OUT / "robots.txt").write_text(f"User-agent: *\nDisallow: /search\nSitemap: {BASE}/sitemap-index.xml\n", encoding="utf-8")
    PARTS.write_text(json.dumps({"base": BASE, "max": MAX, "parts": parts}, indent=2) + "\n")
    report = {"urls": count, "sitemap_files": len(files), "index_bytes": idx.stat().st_size,
              "total_bytes": sum((OUT / n).stat().st_size for n in files),
              "seconds": round(time.perf_counter() - t0, 3),
              "read_seconds": round(read_seconds, 3), "sort_seconds": round(sort_seconds, 3),
              "write_seconds": round(write_seconds, 3)}
    (GEN / "sitemap-report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
