#!/usr/bin/env python3
"""End-to-end incremental verification using real records and change events."""
from __future__ import annotations
import argparse, copy, json, os, sqlite3, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from rawreader import iter_records

ROOT = Path(__file__).resolve().parents[1]
GEN = ROOT / "generated"
PUBLIC = ROOT / "public"
NIFT = os.environ.get("NIFT_BIN", "nift")


def find_records(raw: Path, family: str, n: int = 3):
    out = []
    for r in iter_records(raw, family):
        out.append(r)
        if len(out) >= n:
            break
    return out


def run_inc(events, events_path: Path):
    events_path.write_text(json.dumps(events, ensure_ascii=False))
    cmd = [sys.executable, str(ROOT / "scripts" / "incremental.py"), "--event", str(events_path)]
    env = os.environ.copy(); env["NIFT_BIN"] = NIFT
    t = time.perf_counter()
    p = subprocess.run(cmd, cwd=ROOT, env=env, text=True, capture_output=True)
    dur = round(time.perf_counter() - t, 3)
    if p.returncode:
        sys.stderr.write(p.stdout[-3000:] + "\n" + p.stderr[-3000:] + "\n")
        raise SystemExit(f"incremental failed: {p.returncode}")
    return dur


def db_info(db: Path):
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    rows = c.execute("SELECT family, count(*) FROM records GROUP BY family").fetchall()
    total = c.execute("SELECT count(*) FROM records").fetchone()[0]
    facets = c.execute("SELECT family,kind,value,count FROM facets ORDER BY family,kind,value").fetchall()
    c.close()
    return {"total": total, "counts": dict(rows), "facets": facets}


def is_tracked(name: str) -> bool:
    p = subprocess.run([NIFT, "info", name], cwd=ROOT, text=True, capture_output=True)
    try:
        obj = json.loads(p.stdout)
    except Exception:
        return False
    tracked = obj.get("tracked") or []
    return any(isinstance(x, dict) and x.get("name") == name for x in tracked)


def route_for(meta_mode, fam, rid):
    if meta_mode == "agent":
        return f"{fam}/{rid}"
    pkgs = {"specimens": ("collection-specimens", "05ff2255-c38a-40c9-b657-4ccb55ab2feb"), "indexlots": ("collection-indexlots", "bb909597-dedf-427d-8c04-4c02b3a24db3"), "artefacts": ("collection-artefacts", "ec61d82a-748d-4b53-8e99-3e708e76bc4d")}
    p, res = pkgs[fam]
    return f"dataset/{p}/resource/{res}/record/{rid}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", type=Path, default=Path(os.environ.get("NHM_DATA_ROOT", "/root/data/nhm/raw")))
    a = ap.parse_args()
    events_dir = ROOT / ".build" / "incremental-events"; events_dir.mkdir(parents=True, exist_ok=True)
    db = GEN / "search.sqlite"
    meta = json.loads((GEN / "prepare-meta.json").read_text())
    mode = meta.get("mode", "faithful")
    meta_before = copy.deepcopy(meta)
    db_before = db_info(db)
    recs = find_records(a.raw, "specimens", 3)
    original, other, third = recs[0], recs[1], recs[2]
    rid = str(original["_id"]); other_id = str(other["_id"])
    name = route_for(mode, "specimens", rid)
    ctx_path = GEN / "data" / "routes" / f"{name}.json"
    out_path = PUBLIC / f"{name}.html"
    marker = "INCREMENTALVERIFYSENTINEL"
    updated = copy.deepcopy(original)
    updated["locality"] = (updated.get("locality") or "") + f" {marker}_UPDATE"
    updated["catalogNumber"] = (updated.get("catalogNumber") or "") + f"-UPD"
    synthetic = copy.deepcopy(other)
    synth_id = "9900000123"
    synthetic["_id"] = synth_id
    synthetic["catalogNumber"] = f"TEMP-VERIFY-{marker}"
    synthetic["scientificName"] = f"Incremental verification {marker}_ADD"
    syn_name = route_for(mode, "specimens", synth_id)
    errors = []
    checks = {}

    # batch 1: update + add
    r1 = run_inc([{"op": "update", "family": "specimens", "id": rid, "record": updated},
                  {"op": "add", "family": "specimens", "id": synth_id, "record": synthetic}], events_dir / "batch1.json")
    checks["batch_1_seconds"] = r1
    ctx = json.loads(ctx_path.read_text())
    if marker + "_UPDATE" not in json.dumps(ctx): errors.append("update marker missing in context")
    if marker not in out_path.read_text(errors="replace"): errors.append("update marker missing in rebuilt HTML")
    if not (GEN / "data" / "routes" / f"{syn_name}.json").is_file(): errors.append("added context missing")
    if not (PUBLIC / f"{syn_name}.html").is_file(): errors.append("added output missing")
    if marker not in (PUBLIC / f"{syn_name}.html").read_text(errors="replace"): errors.append("added HTML content missing")
    if not is_tracked(syn_name): errors.append("added record not tracked")
    meta1 = json.loads((GEN / "prepare-meta.json").read_text())
    if meta1["records"] != meta_before["records"] + 1: errors.append("record count not incremented")
    db1 = db_info(db)
    if db1["total"] != db_before["total"] + 1: errors.append("search db count not incremented")
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    n = c.execute("SELECT count(*) FROM records_fts f JOIN records r ON r.rid=f.rowid WHERE f.records_fts MATCH ? AND r.id=?", (f'"{marker}_ADD"*', syn_name)).fetchone()[0]
    c.close()
    if not n: errors.append("added record not searchable")
    checks["search_after_add"] = db1["total"]

    # batch 2: revert update + delete add
    r2 = run_inc([{"op": "update", "family": "specimens", "id": rid, "record": original},
                  {"op": "delete", "family": "specimens", "id": synth_id}], events_dir / "batch2.json")
    checks["batch_2_seconds"] = r2
    if marker in ctx_path.read_text(): errors.append("reverted marker still in context")
    if marker in out_path.read_text(errors="replace"): errors.append("reverted marker still in output")
    if (PUBLIC / f"{syn_name}.html").exists(): errors.append("deleted output still present")
    if (GEN / "data" / "routes" / f"{syn_name}.json").exists(): errors.append("deleted context still present")
    if is_tracked(syn_name): errors.append("deleted record still tracked")
    meta2 = json.loads((GEN / "prepare-meta.json").read_text())
    if meta2["records"] != meta_before["records"]: errors.append("record count not restored")
    if meta2["families"] != meta_before["families"]: errors.append("family counts not restored")
    db2 = db_info(db)
    if db2["total"] != db_before["total"]: errors.append("search db total not restored")
    if db2["counts"] != db_before["counts"]: errors.append("search family counts not restored")
    if db2["facets"] != db_before["facets"]: errors.append("search facets not restored exactly")
    checks["search_after_revert"] = db2["total"]
    report = {"ok": not errors, "errors": errors, "checks": checks, "record": rid, "seconds": round(r1 + r2, 3)}
    (GEN / "incremental-verification.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    if errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
