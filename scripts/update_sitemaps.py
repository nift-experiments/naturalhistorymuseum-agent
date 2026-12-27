#!/usr/bin/env python3
"""Incrementally maintain partitioned sitemap files after exact add/delete events.

The full generator remains `build_sitemaps.py`; this updater is used only when
preparation reports exact added/deleted route names. It appends additions to the
last sitemap (or a new file) and removes deletions from their existing sitemap
without regenerating millions of unchanged URLs. Any unexpected condition falls
back to the canonical full generator.
"""
from __future__ import annotations
import argparse, gzip, json, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "public"
GEN = ROOT / "generated"
BASE = "https://data.nhm.ac.uk"
MAX = 50000
REPORT = GEN / "sitemap-report.json"


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;").replace("'", "&apos;")


def files() -> list[Path]:
    return sorted(OUT.glob("sitemap-*.xml.gz"))


def read_text(p: Path) -> str:
    with gzip.open(p, "rt", encoding="utf-8") as f:
        return f.read()


def write_text(p: Path, text: str) -> None:
    with gzip.open(p, "wt", encoding="utf-8", compresslevel=6) as f:
        f.write(text)


def url_for(name: str) -> str:
    return BASE + "/" + name.lstrip("/")


def write_index(files_list: list[Path], write_robots: bool = False) -> None:
    idx = OUT / "sitemap-index.xml"
    with idx.open("w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n')
        for p in files_list:
            f.write(f"<sitemap><loc>{BASE}/{p.name}</loc></sitemap>\n")
        f.write("</sitemapindex>\n")
    if write_robots:
        (OUT / "robots.txt").write_text(f"User-agent: *\nDisallow: /search\nSitemap: {BASE}/sitemap-index.xml\n", encoding="utf-8")


def add_one(name: str) -> None:
    files_list = files()
    if not files_list:
        raise RuntimeError("no sitemap files")
    entry = f"<url><loc>{esc(url_for(name))}</loc></url>\n"
    last = files_list[-1]
    text = read_text(last)
    count = text.count("<url>")
    if count >= MAX:
        nums = []
        for p in files_list:
            try: nums.append(int(p.name.split("-")[1].split(".")[0]))
            except Exception: pass
        part = (max(nums) if nums else len(files_list)) + 1
        new = OUT / f"sitemap-{part:05d}.xml.gz"
        write_text(new, '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + entry + "</urlset>\n")
        files_list.append(new)
        write_index(files_list, write_robots=True)
        return
    if "</urlset>" not in text:
        raise RuntimeError(f"malformed sitemap {last.name}")
    text = text.replace("</urlset>", entry + "</urlset>", 1)
    write_text(last, text)


def delete_one(name: str) -> bool:
    needle = f"<url><loc>{esc(url_for(name))}</loc></url>"
    files_list = files()
    for p in files_list:
        text = read_text(p)
        if needle in text:
            if needle + "\n" in text:
                text = text.replace(needle + "\n", "", 1)
            else:
                text = text.replace(needle, "", 1)
            if text.count("<url>") == 0:
                p.unlink()
                files_list = [x for x in files_list if x != p]
                write_index(files_list, write_robots=True)
            else:
                write_text(p, text)
            return True
    return False


def delete_many(names: list[str]) -> list[Path]:
    if not names:
        return files()
    pending = {url_for(n): n for n in names}
    files_list = files()
    removed_any = False
    for p in list(files_list):
        text = read_text(p)
        lines = text.splitlines()
        out_lines = []
        changed = False
        for line in lines:
            if "<loc>" in line and "</loc>" in line:
                url = line.split("<loc>", 1)[1].split("</loc>", 1)[0]
                if url in pending:
                    pending.pop(url)
                    changed = True
                    continue
            out_lines.append(line)
        if changed:
            if sum(1 for line in out_lines if "<url>" in line) == 0:
                p.unlink()
                files_list = [x for x in files_list if x != p]
                removed_any = True
            else:
                write_text(p, "\n".join(out_lines) + "\n")
        if not pending:
            break
    if pending:
        raise RuntimeError(f"deleted URLs not found in sitemap: {len(pending)}")
    if removed_any:
        write_index(files_list, write_robots=True)
    return files_list

def add_many(names: list[str]) -> list[Path]:
    if not names:
        return files()
    files_list = files()
    if not files_list:
        raise RuntimeError("no sitemap files")
    last = files_list[-1]
    text = read_text(last)
    parts = text.rsplit("</urlset>", 1)
    if len(parts) != 2:
        raise RuntimeError(f"malformed sitemap {last.name}")
    head, tail = parts[0], "</urlset>" + parts[1]
    count = text.count("<url>")
    changed = False
    created_new = False
    nums = []
    for p in files_list:
        try:
            nums.append(int(p.name.split("-")[1].split(".")[0]))
        except Exception:
            pass
    part_index = max(nums) if nums else len(files_list)
    for name in names:
        entry = f"<url><loc>{esc(url_for(name))}</loc></url>\n"
        if count >= MAX:
            write_text(last, head + tail)
            part_index += 1
            last = OUT / f"sitemap-{part_index:05d}.xml.gz"
            files_list.append(last)
            head = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            tail = "</urlset>\n"
            count = 0
            created_new = True
        head += entry
        count += 1
        changed = True
    if changed:
        write_text(last, head + tail)
    if created_new:
        write_index(files_list, write_robots=True)
    return files_list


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
        if not report or not (OUT / "sitemap-index.xml").exists():
            raise RuntimeError("missing baseline sitemap report/index")
        files_list = delete_many(a.delete)
        add_many(a.add)
        files_list = files()
        urls = int(report.get("urls", 0)) - len(a.delete) + len(a.add)
        meta = json.loads((GEN / "prepare-meta.json").read_text()) if (GEN / "prepare-meta.json").exists() else {}
        expected = meta.get("routes")
        if expected is not None and urls != int(expected):
            raise RuntimeError(f"url count {urls} != tracked routes {expected}")
        idx = OUT / "sitemap-index.xml"
        report.update({
            "urls": urls,
            "sitemap_files": len(files_list),
            "index_bytes": idx.stat().st_size if idx.exists() else 0,
            "total_bytes": sum(p.stat().st_size for p in files_list),
            "seconds": round(time.perf_counter() - t0, 3),
            "incremental": True,
            "added": len(a.add), "deleted": len(a.delete),
        })
        REPORT.write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report, indent=2))
    except Exception as exc:
        full_fallback(str(exc))


if __name__ == "__main__":
    main()
