#!/usr/bin/env python3
"""Incrementally maintain sorted range-partitioned sitemap files.

The full generator remains `build_sitemaps.py`. URLs are sorted into files of
at most 50,000 entries and `generated/sitemap-parts.json` records each file's
min/max URL. An incremental add/delete binary-searches those boundaries, then
reads and rewrites only the affected sitemap file(s). Any unexpected condition
falls back to the canonical full generator.
"""
from __future__ import annotations
import argparse, bisect, concurrent.futures, gzip, json, os, re, subprocess, sys, time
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
    body = HEADER + "".join(f"<url><loc>{esc(u)}</loc></url>\n" for u in urls) + FOOTER
    with p.open("wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, compresslevel=6, mtime=0) as f:
        f.write(body.encode("utf-8"))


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
    for url in adds:
        i = locate(parts, url)
        key = (parts[i]["file"], i)
        by_key.setdefault(key, {"part": parts[i], "add": [], "delete": []})["add"].append(url)
    ops = sorted(by_key.items(), key=lambda kv: kv[1]["part"]["min"])
    # Read affected parts in parallel; small updates avoid pool overhead.
    urls_by_file: dict[str, list[str]] = {}
    if len(ops) > 1:
        workers = min(8, os.cpu_count() or 1, len(ops))
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(read_urls, OUT / fname): fname for (fname, _), _ in ops}
            for fut in concurrent.futures.as_completed(futs):
                urls_by_file[futs[fut]] = fut.result()
    else:
        for (fname, _), _ in ops:
            urls_by_file[fname] = read_urls(OUT / fname)
    writes: list[tuple[Path, list[str]]] = []
    new_parts: list[dict] = []
    next_num = max([int(p["file"].split("-")[1].split(".")[0]) for p in parts], default=-1) + 1
    for (fname, i), op in ops:
        p = OUT / fname
        urls = urls_by_file[fname]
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
            op["part"]["dead"] = True
            try:
                p.unlink()
            except FileNotFoundError:
                pass
            continue
        chunks = [urls[j:j + MAX] for j in range(0, len(urls), MAX)]
        if len(chunks) == 1:
            writes.append((p, urls))
            op["part"].update({"min": urls[0], "max": urls[-1], "count": len(urls)})
        else:
            first = chunks[0]
            writes.append((p, first))
            op["part"].update({"min": first[0], "max": first[-1], "count": len(first)})
            for chunk in chunks[1:]:
                nn = f"sitemap-{next_num:05d}.xml.gz"
                next_num += 1
                writes.append((OUT / nn, chunk))
                new_parts.append({"file": nn, "min": chunk[0], "max": chunk[-1], "count": len(chunk)})
    if len(writes) > 1:
        workers = min(8, os.cpu_count() or 1, len(writes))
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
            list(ex.map(lambda item: write_urls(item[0], item[1]), writes))
    elif writes:
        write_urls(*writes[0])
    alive = [p for p in parts if not p.get("dead")] + new_parts
    alive.sort(key=lambda x: x["min"])
    # On deletions coalesce adjacent parts that fit within MAX. Prefer keeping
    # an existing (pre-split) filename so add-then-delete cycles restore the
    # canonical 50k-page partition and deterministic file hashes. Do not merge
    # after pure additions: a split part may later merge with its parent on
    # deletion, and merging it into an unrelated neighbour here would lose that
    # filename boundary.
    merged_parts = 0
    if deletes:
        new_file_names = {p["file"] for p in new_parts}
        changed = True
        while changed and len(alive) > 1:
            changed = False
            for i in range(len(alive) - 1):
                a, b = alive[i], alive[i + 1]
                if a["count"] + b["count"] > MAX:
                    continue
                if a["file"] in new_file_names and b["file"] not in new_file_names:
                    target, other = b, a
                else:
                    target, other = a, b
                ua = read_urls(OUT / target["file"]); ub = read_urls(OUT / other["file"])
                merged = sorted(set(ua) | set(ub))
                write_urls(OUT / target["file"], merged)
                try:
                    (OUT / other["file"]).unlink()
                except FileNotFoundError:
                    pass
                target.update({"min": merged[0], "max": merged[-1], "count": len(merged)})
                alive = [p for p in alive if p["file"] != other["file"]]
                alive.sort(key=lambda x: x["min"])
                merged_parts += 1
                changed = True
                break
    meta["parts"] = alive
    save_parts(meta)
    refresh_index(meta, write_robots=True)
    return {"buckets_touched": len(by_key), "parts": len(alive), "merged_parts": merged_parts}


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
