#!/usr/bin/env python3
"""Incrementally maintain sorted range-partitioned sitemap files.

The full generator remains `build_sitemaps.py`. URLs are sorted into files of
at most 50,000 entries and `generated/sitemap-parts.json` records each file's
min/max URL. An incremental add/delete binary-searches those boundaries, then
reads and rewrites only the affected sitemap file(s). Any unexpected condition
falls back to the canonical full generator.
"""
from __future__ import annotations
import argparse, bisect, gzip, json, re, subprocess, sys, time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "public"
GEN = ROOT / "generated"
BASE = "https://data.nhm.ac.uk"
MAX = 50000
HEADER = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
FOOTER = "</urlset>\n"
PARTS = GEN / "sitemap-parts.json"
REPORT = GEN / "sitemap-report.json"
LOC_RE = re.compile(r"<loc>(.*?)</loc>")


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;").replace("'", "&apos;")


def url_for(name: str) -> str:
    return BASE + "/" + name.lstrip("/")


def read_urls(p: Path) -> list[str]:
    if not p.exists():
        return []
    with gzip.open(p, "rt", encoding="utf-8") as f:
        return LOC_RE.findall(f.read())


def write_urls(p: Path, urls: list[str]) -> None:
    with gzip.open(p, "wt", encoding="utf-8", compresslevel=6) as f:
        f.write(HEADER)
        for u in urls:
            f.write(f"<url><loc>{esc(u)}</loc></url>\n")
        f.write(FOOTER)


def load_parts() -> dict:
    return json.loads(PARTS.read_text())


def save_parts(meta: dict) -> None:
    meta["parts"] = sorted(meta["parts"], key=lambda x: x["min"])
    PARTS.write_text(json.dumps(meta, indent=2) + "\n")


def refresh_index(meta: dict, write_robots: bool = False) -> list[str]:
    files = [p["file"] for p in sorted(meta["parts"], key=lambda x: x["min"])]
    idx = OUT / "sitemap-index.xml"
    with idx.open("w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n')
        for name in files:
            f.write(f"<sitemap><loc>{BASE}/{name}</loc></sitemap>\n")
        f.write("</sitemapindex>\n")
    if write_robots:
        (OUT / "robots.txt").write_text(f"User-agent: *\nDisallow: /search\nSitemap: {BASE}/sitemap-index.xml\n", encoding="utf-8")
    return files


def locate(parts: list[dict], url: str) -> int:
    if not parts:
        raise RuntimeError("no sitemap parts")
    mins = [p["min"] for p in parts]
    i = bisect.bisect_right(mins, url) - 1
    if i < 0:
        i = 0
    return i


def apply_updates(adds: list[str], deletes: list[str]) -> dict:
    meta = load_parts()
    if meta.get("base") != BASE:
        raise RuntimeError("sitemap base mismatch")
    parts = sorted(meta["parts"], key=lambda x: x["min"])
    by_key: dict[tuple[str, int], dict] = {}
    # Locate deletions against the current range manifest.
    for url in deletes:
        i = locate(parts, url)
        # Check the selected part and neighbours in case of legacy/exact-boundary layouts.
        candidates = [i]
        if i > 0:
            candidates.append(i - 1)
        if i + 1 < len(parts):
            candidates.append(i + 1)
        found = None
        for ci in candidates:
            part = parts[ci]
            if part["min"] <= url <= part["max"]:
                found = ci
                break
        if found is None:
            raise RuntimeError(f"deleted URL outside sitemap range: {url}")
        key = (parts[found]["file"], found)
        by_key.setdefault(key, {"part": parts[found], "add": [], "delete": []})["delete"].append(url)
    # Locate additions; all new URLs are inserted into the range that contains them.
    new_parts: list[dict] = []
    for url in adds:
        i = locate(parts, url)
        key = (parts[i]["file"], i)
        by_key.setdefault(key, {"part": parts[i], "add": [], "delete": []})["add"].append(url)
    # Apply per-part updates in one read/write cycle.
    next_num = max([int(p["file"].split("-")[1].split(".")[0]) for p in parts], default=-1) + 1
    for (fname, i), op in sorted(by_key.items(), key=lambda kv: kv[1]["part"]["min"]):
        p = OUT / fname
        urls = read_urls(p)
        url_set = set(urls)
        for url in op["delete"]:
            if url not in url_set:
                raise RuntimeError(f"deleted URL not found in sitemap {fname}: {url}")
            url_set.remove(url)
            urls.remove(url)
        for url in op["add"]:
            if url not in url_set:
                url_set.add(url)
                bisect.insort(urls, url)
        if not urls:
            p.unlink(missing_ok=True)
            op["part"]["dead"] = True
            continue
        # Split oversized parts without renaming unrelated files.
        chunks = [urls[j:j + MAX] for j in range(0, len(urls), MAX)]
        if len(chunks) == 1:
            write_urls(p, urls)
            op["part"].update({"min": urls[0], "max": urls[-1], "count": len(urls)})
        else:
            first = chunks[0]
            write_urls(p, first)
            op["part"].update({"min": first[0], "max": first[-1], "count": len(first)})
            for chunk in chunks[1:]:
                nn = f"sitemap-{next_num:05d}.xml.gz"
                next_num += 1
                write_urls(OUT / nn, chunk)
                new_parts.append({"file": nn, "min": chunk[0], "max": chunk[-1], "count": len(chunk)})
    alive = [p for p in parts if not p.get("dead")] + new_parts
    # Fix any range overlap at split/merge boundaries and keep parts ordered.
    alive.sort(key=lambda x: x["min"])
    meta["parts"] = alive
    save_parts(meta)
    refresh_index(meta, write_robots=True)
    return {"buckets_touched": len(by_key), "parts": len(alive)}


def full_fallback(reason: str) -> None:
    print(f"incremental sitemap update fallback: {reason}", file=sys.stderr)
    subprocess.run([sys.executable, str(ROOT / "scripts" / "build_sitemaps.py")], cwd=ROOT, check=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--add", action="append", default=[])
    ap.add_argument("--delete", action="append", default=[])
    a = ap.parse_args()
    t0 = time.perf_counter()
    try:
        report = json.loads(REPORT.read_text()) if REPORT.exists() else {}
        if not report or not (OUT / "sitemap-index.xml").exists() or not PARTS.exists():
            raise RuntimeError("missing baseline sitemap report/index/parts manifest")
        stats = apply_updates([url_for(n) for n in a.add], [url_for(n) for n in a.delete])
        meta = load_parts()
        files_list = [p["file"] for p in sorted(meta["parts"], key=lambda x: x["min"])]
        urls = int(report.get("urls", 0)) - len(a.delete) + len(a.add)
        pre = json.loads((GEN / "prepare-meta.json").read_text()) if (GEN / "prepare-meta.json").exists() else {}
        expected = pre.get("routes")
        if expected is not None and urls != int(expected):
            raise RuntimeError(f"url count {urls} != tracked routes {expected}")
        idx = OUT / "sitemap-index.xml"
        report.update({
            "urls": urls,
            "sitemap_files": len(files_list),
            "index_bytes": idx.stat().st_size if idx.exists() else 0,
            "total_bytes": sum((OUT / n).stat().st_size for n in files_list),
            "seconds": round(time.perf_counter() - t0, 3),
            "incremental": True,
            "parts_touched": stats["buckets_touched"],
            "added": len(a.add), "deleted": len(a.delete),
        })
        REPORT.write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report, indent=2))
    except Exception as exc:
        full_fallback(str(exc))


if __name__ == "__main__":
    main()
