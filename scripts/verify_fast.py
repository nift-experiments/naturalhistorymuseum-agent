#!/usr/bin/env python3
"""Bounded-memory full-corpus verification: counts, streaming route checks, random raw-page parity, HTML checks, search."""
from __future__ import annotations
import argparse, html as htmlmod, json, os, random, re, sqlite3, sys, time
from collections import Counter
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from rawreader import raw_files

ROOT = Path(__file__).resolve().parents[1]
GEN = ROOT / "generated"; PUBLIC = ROOT / "public"
FAMILIES = ["specimens", "indexlots", "artefacts"]
NOTICE = "Unofficial Nift Labs migration"


def flatten(v, out):
    if isinstance(v, str): out.append(v)
    elif isinstance(v, dict):
        for x in v.values(): flatten(x, out)
    elif isinstance(v, list):
        for x in v: flatten(x, out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", type=Path, default=Path("/root/data/nhm/raw"))
    ap.add_argument("--samples", type=int, default=200)
    ap.add_argument("--report", type=Path, default=GEN / "verification-fast.json")
    a = ap.parse_args()
    t0 = time.perf_counter(); errors = []; checks = {}
    meta = json.loads((GEN / "prepare-meta.json").read_text())
    expected = meta["families"]; total_expected = meta["records"]
    # manifest counts
    mp = a.raw.parent / "manifest.json"
    manifest = json.loads(mp.read_text()) if mp.exists() else {}
    if manifest and meta.get("limit", 0) == 0:
        for fam in FAMILIES:
            rn = manifest.get("families", {}).get(fam, {}).get("records_acquired")
            if rn is not None and rn != expected.get(fam):
                errors.append(f"raw/prepared count mismatch {fam}: {rn} != {expected.get(fam)}")
    # streaming tracked and routes (avoid dict lists)
    tracked_count = 0; tracked_names = set(); base_names = set()
    with (ROOT / ".nift" / "tracked.json").open(encoding="utf-8") as f:
        for line in f:
            line = line.strip().rstrip(",")
            if not line.startswith('{"name":"'):
                continue
            try:
                obj = json.loads(line)
            except Exception:
                # tolerate line with trailing comma removed above
                try: obj = json.loads(line + "}")
                except Exception: continue
            nm = obj.get("name")
            if nm is None: continue
            tracked_count += 1; tracked_names.add(nm)
            if obj.get("template") and not (nm.startswith("specimens/") or nm.startswith("indexlots/") or nm.startswith("artefacts/") or nm.startswith("dataset/")):
                base_names.add(nm)
    routes_by_fam = Counter(); route_ids = set(); dup = 0; total_routes = 0
    with (GEN / "routes.jsonl").open(encoding="utf-8") as f:
        for line in f:
            if not line.strip(): continue
            r = json.loads(line); total_routes += 1; routes_by_fam[r["family"]] += 1
            rid = r["id"]
            if rid in route_ids: dup += 1
            else: route_ids.add(rid)
    checks["routes"] = {"total": total_routes, "families": dict(routes_by_fam), "duplicate_ids": dup, "tracked_count": tracked_count}
    if dup: errors.append(f"duplicate route ids: {dup}")
    if total_routes != tracked_count: errors.append(f"routes {total_routes} != tracked {tracked_count}")
    for fam in FAMILIES:
        if routes_by_fam.get(fam, 0) != expected.get(fam, 0):
            errors.append(f"family route mismatch {fam}: {routes_by_fam.get(fam)} != {expected.get(fam)}")
    # context counts per family
    ctx_counts = {}
    for fam in FAMILIES:
        if fam == "specimens" or not (GEN / "data" / "routes" / fam).exists():
            base = GEN / "data" / "routes" / "dataset" / f"collection-{fam}" / "resource" / {"specimens": "05ff2255-c38a-40c9-b657-4ccb55ab2feb", "indexlots": "bb909597-dedf-427d-8c04-4c02b3a24db3", "artefacts": "ec61d82a-748d-4b53-8e99-3e708e76bc4d"}[fam] / "record"
            if meta.get("mode") == "agent": base = GEN / "data" / "routes" / fam
        else:
            base = GEN / "data" / "routes" / fam
        if base.exists():
            n = sum(1 for e in os.scandir(base) if e.name.endswith(".json") and e.is_file())
            ctx_counts[fam] = n
            if n != expected.get(fam, 0): errors.append(f"context count mismatch {fam}: {n} != {expected.get(fam)}")
    checks["context_files"] = ctx_counts
    # sample raw pages and check parity + HTML
    rng = random.Random(20261224)
    deep = {"pages": 0, "records": 0, "missing_fields": 0, "bad_html": 0, "missing_context": 0, "missing_output": 0, "media_issues": 0, "notice_missing": 0}
    for fam in FAMILIES:
        files = raw_files(a.raw, fam)
        if not files: errors.append(f"no raw files for {fam}"); continue
        k = min(len(files), max(1, a.samples // 5))
        picked = rng.sample(files, k) if len(files) > k else files
        for p in picked:
            deep["pages"] += 1
            import gzip
            if p.name.endswith(".gz"):
                with gzip.open(p, "rt", encoding="utf-8") as f: recs = json.load(f)
            else:
                with p.open(encoding="utf-8") as f: recs = json.load(f)
            if isinstance(recs, dict): recs = [recs]
            for rec in recs[: max(1, a.samples // (k * 5))]:
                rid = str(rec.get("_id"))
                if meta.get("mode") == "agent":
                    name = f"{fam}/{rid}"
                else:
                    pk = {"specimens": ("collection-specimens", "05ff2255-c38a-40c9-b657-4ccb55ab2feb"), "indexlots": ("collection-indexlots", "bb909597-dedf-427d-8c04-4c02b3a24db3"), "artefacts": ("collection-artefacts", "ec61d82a-748d-4b53-8e99-3e708e76bc4d")}[fam]
                    name = f"dataset/{pk[0]}/resource/{pk[1]}/record/{rid}"
                cp = GEN / "data" / "routes" / f"{name}.json"; op = PUBLIC / f"{name}.html"
                if not cp.is_file(): deep["missing_context"] += 1; continue
                if not op.is_file(): deep["missing_output"] += 1; continue
                ctx = json.loads(cp.read_text(encoding="utf-8"))
                html = op.read_text(encoding="utf-8", errors="replace")
                deep["records"] += 1
                vals = []; flatten(ctx, vals); joined = "\n".join(vals)
                for key, val in rec.items():
                    if key in ("_id", "associatedMedia", "resource_id") or val in (None, "", [], {}): continue
                    if isinstance(val, list): s = ", ".join(str(x) for x in val if str(x) != "")
                    elif isinstance(val, bool): s = "true" if val else "false"
                    elif isinstance(val, dict): s = json.dumps(val, ensure_ascii=False, separators=(",", ":"))
                    else: s = str(val)
                    s = s.strip()
                    if s and s not in joined:
                        deep["missing_fields"] += 1
                        if len(errors) < 100: errors.append(f"missing field {key} in context {name}: {s[:70]}")
                if NOTICE not in html: deep["notice_missing"] += 1
                if re.search(r"<img\b|<audio\b|<video\b|<source\b|(?:src|srcset|poster)\s*=\s*[\"'][^\"']*content/media/", html, re.I): deep["media_issues"] += 1
                title = str(ctx.get("t", ""))[:40]
                if title and htmlmod.escape(title, quote=False).replace("&#x27;", "&#39;") not in html: deep["bad_html"] += 1
                if ctx.get("url") != "/" + name: deep["bad_html"] += 1
                if "data.nhm.ac.uk" not in html or ("CC0" not in html and "Creative Commons" not in html): deep["bad_html"] += 1
    checks["deep_sample"] = deep
    for k, msg in [("missing_fields", "missing raw field values in sampled contexts"), ("bad_html", "sampled HTML parity failures"), ("missing_context", "missing sampled contexts"), ("missing_output", "missing sampled outputs"), ("media_issues", "sampled media markup"), ("notice_missing", "sampled notice missing")]:
        if deep.get(k): errors.append(f"{msg}: {deep[k]}")
    # search db
    db = GEN / "search.sqlite"
    if db.exists():
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        ic = conn.execute("PRAGMA integrity_check").fetchone()[0]
        counts = {r[0]: r[1] for r in conn.execute("SELECT family, count(*) FROM records GROUP BY family")}
        total = conn.execute("SELECT count(*) FROM records").fetchone()[0]
        fts = conn.execute("SELECT count(*) FROM records_fts").fetchone()[0]
        q = "Ditrichum"
        got = conn.execute("SELECT count(*) FROM records_fts WHERE records_fts MATCH ?", (f'"{q}"*',)).fetchone()[0]
        conn.close()
        checks["search_db"] = {"bytes": db.stat().st_size, "records": total, "families": counts, "fts_rows": fts, "integrity": ic, "sample_query": q, "sample_hits": got}
        if ic != "ok": errors.append(f"search integrity {ic}")
        if total != total_expected: errors.append(f"search records {total} != {total_expected}")
        if fts != total: errors.append("FTS row count mismatch")
        if not got: errors.append("sample search query empty")
    else: errors.append("search db missing")
    report = {"ok": not errors, "errors": errors[:100], "error_count": len(errors), "seconds": round(time.perf_counter() - t0, 3), "meta": {"routes": total_expected, "families": expected, "mode": meta.get("mode")}, "checks": checks}
    a.report.parent.mkdir(parents=True, exist_ok=True)
    a.report.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"ok": report["ok"], "error_count": len(errors), "errors": errors[:5], "seconds": report["seconds"], "checks": checks}, indent=2))
    if errors: sys.exit(1)


if __name__ == "__main__":
    main()
