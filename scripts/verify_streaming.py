#!/usr/bin/env python3
"""Streaming full-corpus verification of exact route membership, tracked registry, files and search rows."""
from __future__ import annotations
import argparse, gzip, html as htmlmod, json, os, random, re, sqlite3, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from rawreader import raw_files
import route_inventory

ROOT = Path(__file__).resolve().parents[1]
GEN = ROOT / "generated"; PUBLIC = ROOT / "public"
FAMILIES = ["specimens", "indexlots", "artefacts"]
PK = {"specimens": ("collection-specimens", "05ff2255-c38a-40c9-b657-4ccb55ab2feb"), "indexlots": ("collection-indexlots", "bb909597-dedf-427d-8c04-4c02b3a24db3"), "artefacts": ("collection-artefacts", "ec61d82a-748d-4b53-8e99-3e708e76bc4d")}
BASE = ["index","search","about","licences","developers","dataset/collection-specimens","dataset/collection-indexlots","dataset/collection-artefacts","search/entomology","search/zoology","search/botany","search/palaeontology","search/mineralogy","collections/specimens","collections/indexlots","collections/artefacts"]
NOTICE = "Unofficial Nift Labs migration"


def route_name(fam, rid, mode):
    if mode == "agent": return f"{fam}/{rid}"
    p, r = PK[fam]; return f"dataset/{p}/resource/{r}/record/{rid}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", type=Path, default=Path("/root/data/nhm/raw"))
    ap.add_argument("--samples", type=int, default=200)
    ap.add_argument("--report", type=Path, default=GEN / "streaming-verification.json")
    ap.add_argument("--skip-files", action="store_true")
    ap.add_argument("--semantic-order", action="store_true", help="allow registry/search row order to differ after restore while checking exact membership")
    a = ap.parse_args()
    t0 = time.perf_counter()
    meta = json.loads((GEN / "prepare-meta.json").read_text()); mode = meta.get("mode", "faithful")
    errors = []; checks = {}
    # 1. Stream raw records and compare exact route sequence with routes.jsonl
    ids_by_fam = {f: set() for f in FAMILIES}
    counts = {f: 0 for f in FAMILIES}
    raw_samples = {}
    total_records = sum(meta["families"].get(f, 0) for f in FAMILIES)
    sample_budget = max(1, a.samples // 3)
    rng = random.Random(20261224)
    routes_iter = iter(route_inventory.iter_routes(GEN / "routes.jsonl", GEN / "routes-overlay.jsonl"))
    def next_route():
        return next(routes_iter, None)
    mismatches = 0; seq = 0; seen_fam = {}
    for fam in FAMILIES:
        limit = meta["families"].get(fam, 0)
        ids = ids_by_fam[fam]
        files = raw_files(a.raw, fam)
        chosen_pages = set()
        if files and not a.skip_files:
            chosen_pages = set(rng.sample(files, min(len(files), max(1, sample_budget // 4))))
        n = 0
        for path in files:
            if n >= limit: break
            low = path.name.lower()
            if low.endswith(".gz"):
                f = gzip.open(path, "rt", encoding="utf-8")
            else:
                f = path.open(encoding="utf-8")
            with f:
                data = json.load(f)
            if isinstance(data, dict): data = [data]
            for rec in data:
                if n >= limit: break
                rid = str(rec.get("_id")); n += 1
                ids.add(rid)
                name = route_name(fam, rid, mode)
                r = next_route()
                if r is None or r["id"] != name or r["family"] != fam or r.get("url") != "/" + name:
                    mismatches += 1
                    if len(errors) < 50: errors.append(f"route sequence mismatch at {fam}/{rid}: got {r}")
                seq += 1
                if path in chosen_pages and len(raw_samples) < a.samples and rng.random() < 0.2:
                    raw_samples[name] = (fam, rec)
        counts[fam] = n
    # remaining routes must be exactly the 16 base pages in order
    base_seen = []
    while True:
        r = next_route()
        if r is None: break
        base_seen.append(r["id"])
        if r["id"] not in BASE: errors.append(f"unexpected route after records: {r['id']}")
    if base_seen != BASE: errors.append(f"base route sequence mismatch: {base_seen}")
    if mismatches: errors.append(f"{mismatches} route sequence mismatches")
    checks["routes"] = {"records": total_records, "sequence_compared": seq, "base_routes": len(base_seen), "mismatches": mismatches}
    # 2. Compare tracked registry and routes: exact sequence by default;
    # semantic exact-membership mode after genuine delete/restore operations
    # (which legitimately append restored entries to the registry JSON order).
    import re as _re
    tracked_n = 0; routes_n = 0; tracked_mism = 0
    tracked_raw = (ROOT / ".nift/tracked.json").read_text(encoding="utf-8")
    tracked_iter = (m.group(1) for m in _re.finditer(r'"name":"((?:\\.|[^"\\])*)"', tracked_raw))
    if a.semantic_order:
        route_names = set()
        for r in route_inventory.iter_routes(GEN / "routes.jsonl", GEN / "routes-overlay.jsonl"):
            route_names.add(r["id"]); routes_n += 1
        order_mism = 0
        order_iter = (r["id"] for r in route_inventory.iter_routes(GEN / "routes.jsonl", GEN / "routes-overlay.jsonl"))
        for tn in tracked_iter:
            tracked_n += 1
            if tn not in route_names:
                tracked_mism += 1
                if len(errors) < 100: errors.append(f"unexpected tracked entry: {tn}")
            else:
                route_names.discard(tn)
            rn = next(order_iter, None)
            if rn != tn: order_mism += 1
        missing_tracked = len(route_names)
        if missing_tracked:
            tracked_mism += missing_tracked
            errors.append(f"{missing_tracked} route entries missing from tracked registry")
        if tracked_n != routes_n: errors.append(f"tracked count {tracked_n} != routes {routes_n}")
        checks["tracked"] = {"entries": tracked_n, "routes": routes_n, "membership_mismatches": tracked_mism,
                             "order_mismatches": order_mism, "comparison": "semantic-set"}
    else:
        for r in route_inventory.iter_routes(GEN / "routes.jsonl", GEN / "routes-overlay.jsonl"):
            rid = r["id"]; routes_n += 1
            tn = next(tracked_iter, None)
            if tn != rid:
                tracked_mism += 1
                if tracked_mism == 1: errors.append(f"tracked/route sequence mismatch at {routes_n-1}: {tn} vs {rid}")
            tracked_n += 1
        for _tn in tracked_iter:
            tracked_n += 1; tracked_mism += 1
        if tracked_mism: errors.append(f"{tracked_mism} tracked/route mismatches")
        if tracked_n != routes_n: errors.append(f"tracked count {tracked_n} != routes {routes_n}")
        checks["tracked"] = {"entries": tracked_n, "routes": routes_n, "mismatches": tracked_mism}
    # 3. Exact filesystem membership for record directories (sets avoid per-file stats)
    if not a.skip_files:
        file_checks = {}; expected_total = sum(counts.values())
        missing = 0; unexpected = 0; file_count = 0
        for fam in FAMILIES:
            if mode == "agent":
                out_dir = PUBLIC / fam; ctx_dir = GEN / "data" / "routes" / fam
            else:
                p, r = PK[fam]
                out_dir = PUBLIC / "dataset" / p / "resource" / r / "record"
                ctx_dir = GEN / "data" / "routes" / "dataset" / p / "resource" / r / "record"
            idset = ids_by_fam[fam]
            for label, d, ext in [("output", out_dir, ".html"), ("context", ctx_dir, ".json")]:
                if not d.exists():
                    errors.append(f"missing directory {d}"); continue
                n = 0
                for e in os.scandir(d):
                    if not e.is_file() or not e.name.endswith(ext):
                        continue
                    n += 1
                    rid = e.name[:-len(ext)]
                    if rid not in idset:
                        unexpected += 1
                        if len(errors) < 100: errors.append(f"unexpected {label} file {e.path}")
                file_count += n
                if n != len(idset):
                    missing += max(0, len(idset) - n)
                    errors.append(f"{fam} {label} file count {n} != {len(idset)}")
        checks["files"] = {"record_files_checked": file_count, "expected_outputs": expected_total, "missing": missing, "unexpected": unexpected}
    # 4. Sample raw records against contexts/HTML (scientific fields, licence, media, notice)
    deep = {"checked": 0, "missing_fields": 0, "html_failures": 0}
    for name, (fam, rec) in list(raw_samples.items())[:a.samples]:
        cp = GEN / "data" / "routes" / f"{name}.json"; op = PUBLIC / f"{name}.html"
        if not cp.is_file() or not op.is_file():
            errors.append(f"sampled missing context/output {name}"); continue
        ctx = json.loads(cp.read_text(encoding="utf-8")); html = op.read_text(encoding="utf-8", errors="replace")
        deep["checked"] += 1
        vals = []
        def _flatten(x):
            if isinstance(x, str): vals.append(x)
            elif isinstance(x, dict):
                for y in x.values(): _flatten(y)
            elif isinstance(x, list):
                for y in x: _flatten(y)
        _flatten(ctx)
        flat = "\n".join(vals)
        for k, v in rec.items():
            if k in ("_id", "associatedMedia", "resource_id") or v in (None, "", [], {}): continue
            if isinstance(v, list): s = ", ".join(str(x) for x in v if str(x) != "")
            elif isinstance(v, bool): s = "true" if v else "false"
            elif isinstance(v, dict): s = json.dumps(v, ensure_ascii=False, separators=(",", ":"))
            else: s = str(v)
            s = s.strip()
            if s and s not in flat:
                deep["missing_fields"] += 1
                if len(errors) < 100: errors.append(f"sampled missing field {k} in {name}")
        title = str(ctx.get("t", ""))[:40]
        if (title and htmlmod.escape(title, quote=False).replace("&#x27;", "&#39;") not in html) or NOTICE not in html or "data.nhm.ac.uk" not in html or ("CC0" not in html and "Creative Commons" not in html) or re.search(r"<img\b|<audio\b|<video\b|<source\b", html, re.I):
            deep["html_failures"] += 1
            if len(errors) < 100: errors.append(f"sampled HTML check failed {name}")
    checks["deep_sample"] = deep
    # 5. Search membership exact stream compare
    db = GEN / "search.sqlite"
    if db.exists():
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        total = conn.execute("SELECT count(*) FROM records").fetchone()[0]
        fts = conn.execute("SELECT count(*) FROM records_fts").fetchone()[0]
        cur = conn.execute("SELECT id, family FROM records ORDER BY rid")
        mism = 0; n = 0
        if a.semantic_order:
            route_set = set()
            for r in route_inventory.iter_routes(GEN / "routes.jsonl", GEN / "routes-overlay.jsonl"):
                if r["family"] in FAMILIES: route_set.add((r["id"], r["family"]))
            n = len(route_set); extra = 0
            for row in cur:
                key = (row[0], row[1])
                if key in route_set:
                    route_set.discard(key)
                else:
                    extra += 1
                    if extra <= 100: errors.append(f"unexpected search row: {key}")
            mism = len(route_set)
            if mism: errors.append(f"{mism} route records missing from search")
        else:
            for r in route_inventory.iter_routes(GEN / "routes.jsonl", GEN / "routes-overlay.jsonl"):
                if r["family"] not in FAMILIES: continue
                row = cur.fetchone()
                if row is None or row[0] != r["id"] or row[1] != r["family"]:
                    mism += 1
                    if len(errors) < 100: errors.append(f"search membership mismatch at {n}: {r['id']} vs {row}")
                n += 1
            extra = len(cur.fetchall())
        conn.close()
        checks["search"] = {"records": total, "fts_rows": fts, "compared": n, "mismatches": mism, "extra_rows": extra}
        if total != total_records or fts != total or mism or extra:
            errors.append(f"search membership mismatch total={total} fts={fts} mism={mism} extra={extra}")
    else:
        errors.append("search.sqlite missing")
    report = {"ok": not errors, "errors": errors[:100], "error_count": len(errors), "seconds": round(time.perf_counter() - t0, 3), "mode": mode, "checks": checks}
    a.report.parent.mkdir(parents=True, exist_ok=True)
    a.report.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    if errors: sys.exit(1)


if __name__ == "__main__":
    main()
