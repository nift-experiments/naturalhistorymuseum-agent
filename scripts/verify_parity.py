#!/usr/bin/env python3
"""Stratified semantic parity between raw records, contexts and rendered HTML."""
from __future__ import annotations
import argparse, html as htmlmod, json, random, sys, time
from collections import defaultdict
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from rawreader import iter_records

ROOT = Path(__file__).resolve().parents[1]
GEN = ROOT / "generated"
PUBLIC = ROOT / "public"
FAMILIES = ["specimens", "indexlots", "artefacts"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", type=Path, default=Path("/root/data/nhm/raw"))
    ap.add_argument("--per-family", type=int, default=25)
    ap.add_argument("--report", type=Path, default=GEN / "parity.json")
    a = ap.parse_args()
    t0 = time.perf_counter()
    routes_by_fam = defaultdict(list)
    for line in (GEN / "routes.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            if r["family"] in FAMILIES:
                routes_by_fam[r["family"]].append(r)
    # Stratify by department for specimens
    targets = {}
    for fam in FAMILIES:
        routes = routes_by_fam.get(fam, [])
        if not routes:
            continue
        step = max(1, len(routes) // max(1, a.per_family))
        chosen = routes[::step][: a.per_family]
        targets[fam] = {r["id"].rsplit("/", 1)[-1]: r for r in chosen}
    errors = []
    checked = 0
    missing_fields = 0
    fam_stats = {f: {"checked": 0, "missing_fields": 0, "examples": []} for f in FAMILIES}
    found_sets = {f: set() for f in FAMILIES}
    for fam in FAMILIES:
        if not targets.get(fam):
            continue
        for rec in iter_records(a.raw, fam, 0):
            rid = str(rec.get("_id"))
            if rid not in targets[fam] or rid in found_sets[fam]:
                continue
            found_sets[fam].add(rid)
            r = targets[fam][rid]
            name = r["id"]
            cp = GEN / "data" / "routes" / f"{name}.json"
            op = PUBLIC / f"{name}.html"
            if not cp.is_file() or not op.is_file():
                errors.append(f"missing context/output for {name}")
                continue
            ctx = json.loads(cp.read_text(encoding="utf-8"))
            html = op.read_text(encoding="utf-8", errors="replace")
            checked += 1
            fam_stats[fam]["checked"] += 1
            # core scientific fields in context
            checks = []
            if fam == "specimens":
                checks = [("scientificName", "sci"), ("catalogNumber", "cat"), ("occurrenceID", "occ")]
            elif fam == "indexlots":
                checks = [("currentScientificName", "sci")]
            else:
                checks = [("artefactName", "t")]
            for raw_key, ctx_key in checks:
                rv = str(rec.get(raw_key) or "").strip()
                if rv:
                    cv = str(ctx.get(ctx_key) or "")
                    if rv not in cv and cv not in rv:
                        errors.append(f"{name}: {raw_key} mismatch {rv!r} != {cv!r}")
                    esc = htmlmod.escape(rv, quote=True)
                    if esc not in html and htmlmod.escape(rv, quote=False) not in html:
                        errors.append(f"{name}: {raw_key} missing in HTML")
            # every non-empty source value present in context
            flat = json.dumps(ctx, ensure_ascii=False)
            for k, v in rec.items():
                if k in ("_id", "associatedMedia", "resource_id") or v in (None, "", [], {}):
                    continue
                if isinstance(v, list):
                    s = ", ".join(str(x) for x in v if str(x) != "")
                elif isinstance(v, bool):
                    s = "true" if v else "false"
                elif isinstance(v, dict):
                    s = json.dumps(v, ensure_ascii=False, separators=(",", ":"))
                else:
                    s = str(v)
                s = s.strip()
                if s and s not in flat:
                    missing_fields += 1
                    fam_stats[fam]["missing_fields"] += 1
                    if len(fam_stats[fam]["examples"]) < 5:
                        fam_stats[fam]["examples"].append([k, s[:80]])
                    if len(errors) < 100:
                        errors.append(f"{name}: raw field {k} missing from context")
            # provenance / licence / canonical
            if r.get("url") != ctx.get("url") or ctx.get("src", "").find("data.nhm.ac.uk") < 0:
                errors.append(f"{name}: canonical/source mismatch")
            if "data.nhm.ac.uk" not in html or "CC0" not in html and "Creative Commons" not in html:
                errors.append(f"{name}: provenance/licence missing in HTML")
            if len(found_sets[fam]) >= len(targets[fam]):
                break
    report = {"ok": not errors, "errors": errors[:100], "error_count": len(errors), "checked": checked, "missing_field_occurrences": missing_fields, "families": fam_stats, "seconds": round(time.perf_counter() - t0, 3)}
    a.report.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    if errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
