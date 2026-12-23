#!/usr/bin/env python3
"""Validate prepared routes, tracked pages, contexts, outputs, fidelity and search DB."""
from __future__ import annotations
import argparse, html as htmlmod, json, os, random, re, sqlite3, subprocess, sys, time
from collections import Counter
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from rawreader import iter_records, count_raw

ROOT = Path(__file__).resolve().parents[1]
GEN = ROOT / "generated"
PUBLIC = ROOT / "public"
FAMILIES = ["specimens", "indexlots", "artefacts"]
BASE_FIXED = ["index", "search", "about", "licences", "developers"]
NOTICE = "Unofficial Nift Labs migration"


def sample_evenly(items: list, n: int) -> list:
    if len(items) <= n:
        return list(items)
    step = len(items) / n
    return [items[int(i * step)] for i in range(n)]


def flatten_context(ctx) -> list[str]:
    out = []
    def walk(v):
        if isinstance(v, str):
            out.append(v)
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    walk(ctx)
    return out


def check_raw_fields(rec: dict, ctx: dict, html: str, errors: list, rid: str) -> int:
    missing = 0
    texts = flatten_context(ctx)
    joined = "\n".join(texts)
    for k, v in rec.items():
        if k in ("_id", "associatedMedia", "resource_id"):
            continue
        if v is None or v == "" or v == [] or v == {}:
            continue
        if isinstance(v, list):
            s = ", ".join(str(x) for x in v if x is not None and str(x) != "")
        elif isinstance(v, dict):
            s = json.dumps(v, ensure_ascii=False, separators=(",", ":"))
        elif isinstance(v, bool):
            s = "true" if v else "false"
        else:
            s = str(v)
        s = s.strip()
        if not s:
            continue
        if s not in joined:
            missing += 1
            if len(errors) < 100:
                errors.append(f"field {k} missing in context for {rid}: {s[:80]!r}")
    return missing


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=int, default=40, help="records per family to inspect deeply")
    ap.add_argument("--quick", action="store_true", help="skip per-record filesystem stat checks")
    ap.add_argument("--skip-search", action="store_true")
    ap.add_argument("--raw", type=Path, default=Path(os.environ.get("NHM_DATA_ROOT", "/root/data/nhm/raw")))
    ap.add_argument("--report", type=Path, default=GEN / "verification-report.json")
    a = ap.parse_args()
    t0 = time.perf_counter()
    errors: list = []
    checks: dict = {}
    meta = json.loads((GEN / "prepare-meta.json").read_text())
    expected_counts = meta["families"]
    total_expected = meta["records"]

    # raw manifest consistency
    manifest = {}
    mp = a.raw.parent / "manifest.json"
    if mp.exists():
        manifest = json.loads(mp.read_text())
        if meta.get("limit", 0) == 0:
            for fam in FAMILIES:
                raw_n = manifest.get("families", {}).get(fam, {}).get("records_acquired")
                if raw_n is not None and raw_n != expected_counts.get(fam):
                    errors.append(f"raw/prepared count mismatch {fam}: {raw_n} != {expected_counts.get(fam)}")
    checks["raw"] = {"snapshot_total": manifest.get("total_records"), "families": {f: manifest.get("families", {}).get(f, {}).get("records_acquired") for f in FAMILIES}}

    tracked = json.loads((ROOT / ".nift" / "tracked.json").read_text())["tracked"]
    tracked_names = {x["name"] for x in tracked}
    checks["tracked_pages"] = len(tracked)
    if len(tracked_names) != len(tracked):
        errors.append("duplicate tracked names")
    routes = []
    routes_by_fam = Counter()
    route_ids = set()
    dup_ids = 0
    with (GEN / "routes.jsonl").open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                routes.append(r)
                routes_by_fam[r["family"]] += 1
                if r["id"] in route_ids:
                    dup_ids += 1
                else:
                    route_ids.add(r["id"])
    checks["routes"] = {"total": len(routes), "families": dict(routes_by_fam), "duplicate_ids": dup_ids}
    if dup_ids:
        errors.append(f"{dup_ids} duplicate route ids")
    if len(routes) != len(tracked_names):
        errors.append(f"route/tracked count mismatch: {len(routes)} != {len(tracked_names)}")
    for fam in FAMILIES:
        if routes_by_fam.get(fam, 0) != expected_counts.get(fam, 0):
            errors.append(f"route family mismatch {fam}: {routes_by_fam.get(fam)} != {expected_counts.get(fam)}")
    for b in BASE_FIXED:
        if b not in tracked_names:
            errors.append(f"missing base tracked page {b}")
        if not (PUBLIC / f"{b}.html").is_file():
            errors.append(f"missing base output {b}.html")
    # contexts / outputs all files
    if not a.quick:
        missing_contexts = missing_outputs = empty_outputs = 0
        for r in routes:
            if r["family"] not in FAMILIES:
                continue
            rid = r["id"]
            if not (GEN / "data" / "routes" / f"{rid}.json").is_file():
                missing_contexts += 1
            out = PUBLIC / f"{rid}.html"
            if not out.is_file():
                missing_outputs += 1
            elif out.stat().st_size == 0:
                empty_outputs += 1
        checks["filesystem"] = {"missing_contexts": missing_contexts, "missing_outputs": missing_outputs, "empty_outputs": empty_outputs}
        if missing_contexts: errors.append(f"missing contexts: {missing_contexts}")
        if missing_outputs: errors.append(f"missing outputs: {missing_outputs}")
        if empty_outputs: errors.append(f"empty outputs: {empty_outputs}")

    # deep sample stratified by family
    by_fam = {f: [r for r in routes if r["family"] == f] for f in FAMILIES}
    deep = {"checked": 0, "missing_fields": 0, "title_mismatches": [], "notice_missing": [], "remote_media": [], "bad_pages": []}
    raw_lookup = {}
    samples = {}
    for fam in FAMILIES:
        chosen = sample_evenly(by_fam[fam], a.sample)
        samples[fam] = {r["id"].rsplit("/", 1)[-1] for r in chosen}
    for fam in FAMILIES:
        if not samples[fam]:
            continue
        for rec in iter_records(a.raw, fam, 0):
            rid = str(rec.get("_id"))
            if rid in samples[fam]:
                raw_lookup[(fam, rid)] = rec
                if len(raw_lookup) >= sum(len(v) for v in samples.values()):
                    break
        if len([k for k in raw_lookup if k[0] == fam]) >= len(samples[fam]):
            # continue to next family; records are ordered per family so break only when all found
            pass
    for fam in FAMILIES:
        for r in by_fam[fam]:
            rid_raw = r["id"].rsplit("/", 1)[-1]
            if rid_raw not in samples[fam]:
                continue
            rid = r["id"]
            cp = GEN / "data" / "routes" / f"{rid}.json"
            op = PUBLIC / f"{rid}.html"
            if not cp.is_file() or not op.is_file():
                continue
            deep["checked"] += 1
            ctx = json.loads(cp.read_text(encoding="utf-8"))
            out = op.read_text(encoding="utf-8", errors="replace")
            if ctx.get("url") != "/" + rid or ctx.get("id") != rid:
                deep["bad_pages"].append(rid)
            title = str(ctx.get("t", ""))
            marker = htmlmod.escape(title[:40], quote=False).replace("&#x27;", "&#39;")
            if title and marker not in out:
                deep["title_mismatches"].append(rid)
            if NOTICE not in out:
                deep["notice_missing"].append(rid)
            if re.search(r"<img\b|<audio\b|<video\b|<source\b|(?:src|srcset|poster)\s*=\s*[\"'][^\"']*content/media/", out, re.I):
                deep["remote_media"].append(rid)
            rec = raw_lookup.get((fam, rid_raw))
            if rec is not None:
                deep["missing_fields"] += check_raw_fields(rec, ctx, out, errors, rid)
            if "<h1" not in out or "@@" in out:
                deep["bad_pages"].append(rid)
    if deep["missing_fields"]:
        errors.append(f"missing raw field values in {deep['missing_fields']} sampled contexts")
    if deep["title_mismatches"]:
        errors.append(f"title marker missing in {len(deep['title_mismatches'])} sampled pages")
    if deep["notice_missing"]:
        errors.append(f"independence notice missing in {len(deep['notice_missing'])} sampled pages")
    if deep["remote_media"]:
        errors.append(f"remote/media element found in {len(deep['remote_media'])} sampled pages")
    if deep["bad_pages"]:
        errors.append(f"bad sampled pages: {deep['bad_pages'][:5]}")
    checks["deep_sample"] = {k: (len(v) if isinstance(v, list) else v) for k, v in deep.items()}

    # whole-tree media/notice scan with grep-ish python if not quick and size manageable? use rg
    if not a.quick and subprocess.run(["bash", "-lc", "command -v rg >/dev/null"], check=False).returncode == 0:
        p = subprocess.run(["rg", "-l", "-i", r"<img\b|<audio\b|<video\b|<source\b|(?:src|srcset|poster)\s*=\s*[\"'][^\"']*content/media/", str(PUBLIC)], capture_output=True, text=True)
        checks["whole_tree_media_scan"] = "clean" if not p.stdout.strip() else "failed"
        if p.stdout.strip():
            errors.append(f"media markup found: {p.stdout.strip().splitlines()[:3]}")
        p2 = subprocess.run(["rg", "--files-without-match", NOTICE, "--glob", "*.html", str(PUBLIC)], capture_output=True, text=True, timeout=1800)
        bad = [x for x in p2.stdout.splitlines() if x.strip()]
        checks["whole_tree_notice_scan"] = {"missing": len(bad)}
        if bad:
            errors.append(f"notice missing in {len(bad)} output pages: {bad[:3]}")

    # search db
    db_path = GEN / "search.sqlite"
    if not a.skip_search and db_path.exists():
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        ic = conn.execute("PRAGMA integrity_check").fetchone()[0]
        if ic != "ok": errors.append(f"sqlite integrity: {ic}")
        counts = {r[0]: r[1] for r in conn.execute("SELECT family, count(*) FROM records GROUP BY family")}
        total = conn.execute("SELECT count(*) FROM records").fetchone()[0]
        if total != total_expected: errors.append(f"search record count {total} != {total_expected}")
        for fam in FAMILIES:
            if counts.get(fam, 0) != expected_counts.get(fam, 0):
                errors.append(f"search family count mismatch {fam}: {counts.get(fam)} != {expected_counts.get(fam)}")
        fts_count = conn.execute("SELECT count(*) FROM records_fts").fetchone()[0]
        if fts_count != total: errors.append(f"FTS row count {fts_count} != {total}")
        sample_q = None
        for fam in FAMILIES:
            if by_fam[fam]:
                t = str(by_fam[fam][0].get("title") or "collection").split()[0]
                if t:
                    sample_q = t
                    got = conn.execute("SELECT count(*) FROM records_fts WHERE records_fts MATCH ?", (f'"{t}"*',)).fetchone()[0]
                    if not got: errors.append(f"FTS sample query returned no rows: {t}")
                    break
        checks["search_db"] = {"bytes": db_path.stat().st_size, "records": total, "families": counts, "fts_rows": fts_count, "integrity": ic, "sample_query": sample_q}
        conn.close()
    elif not a.skip_search:
        errors.append("search database missing")

    sm = GEN / "sitemap-report.json"
    if sm.exists():
        checks["sitemaps"] = json.loads(sm.read_text())
    report = {"ok": not errors, "errors": errors[:100], "error_count": len(errors), "seconds": round(time.perf_counter() - t0, 3), "meta": {"routes": total_expected, "families": expected_counts, "mode": meta.get("mode")}, "checks": checks}
    a.report.parent.mkdir(parents=True, exist_ok=True)
    a.report.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"ok": report["ok"], "errors": errors[:10], "error_count": len(errors), "seconds": report["seconds"], "checks": checks}, indent=2))
    if errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
