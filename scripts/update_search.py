#!/usr/bin/env python3
"""Apply prepared change lines to the incrementally-updated search database."""
from __future__ import annotations
import argparse, json, os, sqlite3, time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "generated" / "search.sqlite"
CHANGES = ROOT / "generated" / "changes.jsonl"
RECORD_FIELDS = ["id", "family", "url", "title", "sci", "cat", "occ", "loc", "country", "coll", "dept", "type_status", "tax_family", "genus", "material"]
FTS_FIELDS = ["text"]
FACET_FIELDS = ["dept", "coll", "tax_family", "type_status", "country"]


def facet_values(row: dict, kind: str) -> set[str]:
    v = str(row.get(kind) or "").strip()
    return {v} if v else set()


def record_values(row: dict) -> tuple:
    return tuple(str(row.get(k) or "") for k in RECORD_FIELDS)


def row_key(row: dict) -> tuple:
    return tuple(str(row.get(k) or "") for k in RECORD_FIELDS + FTS_FIELDS)


def apply(changes_path: Path, db_path: Path) -> dict:
    t0 = time.perf_counter()
    if not changes_path.exists():
        print(json.dumps({"ok": False, "error": "changes file missing"}))
        raise SystemExit(1)
    phase_timings = os.environ.get("R3_PHASE_TIMINGS") == "1"
    phase = {}
    def add_phase(name: str, started: float) -> None:
        if phase_timings:
            phase[name] = round(phase.get(name, 0.0) + (time.perf_counter() - started), 6)
    t_connect = time.perf_counter()
    conn = sqlite3.connect(db_path, timeout=60)
    conn.execute("PRAGMA synchronous=NORMAL")
    add_phase("connect", t_connect)
    applied = Counter()
    facet_delta = Counter()

    def add_facets(row: dict | None, sign: int) -> None:
        if not row:
            return
        fam = str(row.get("family") or "")
        if not fam:
            return
        for kind in FACET_FIELDS:
            for value in facet_values(row, kind):
                facet_delta[(fam, kind, value)] += sign

    t_read = time.perf_counter()
    lines = changes_path.read_text(encoding="utf-8").splitlines()
    add_phase("read_changes", t_read)
    t_apply_start = time.perf_counter()
    with conn:
        for line in lines:
            if not line.strip():
                continue
            ch = json.loads(line)
            op = ch.get("op")
            old = ch.get("old"); new = ch.get("new")
            add_facets(old, -1)
            add_facets(new, +1)
            if old is not None and new is not None and row_key(old) == row_key(new):
                applied["skipped_unchanged"] += 1
                continue
            rid = None
            if old:
                old_id = old.get("id")
                row = conn.execute("SELECT rid FROM records WHERE id=?", (old_id,)).fetchone()
                if row:
                    rid = row[0]
                    if new is None or old_id != new.get("id"):
                        conn.execute("DELETE FROM records_fts WHERE rowid=?", (rid,))
                        conn.execute("DELETE FROM records WHERE rid=?", (rid,))
                        if new is not None:
                            rid = None
            if new:
                vals = record_values(new)
                existing = conn.execute("SELECT rid FROM records WHERE id=?", (new.get("id"),)).fetchone()
                if existing:
                    rid = existing[0]
                    old_fts = (str(old.get("text") or "") if old and old.get("id") == new.get("id") else None)
                    new_fts = str(new.get("text") or "")
                    if old_fts is None or old_fts != new_fts:
                        conn.execute("DELETE FROM records_fts WHERE rowid=?", (rid,))
                        conn.execute("INSERT INTO records_fts(rowid,text) VALUES (?,?)", (rid, new_fts))
                    conn.execute("UPDATE records SET " + ",".join(f"{k}=?" for k in RECORD_FIELDS[1:]) + " WHERE rid=?", (*vals[1:], rid))
                elif rid is not None:
                    conn.execute("INSERT INTO records(rid," + ",".join(RECORD_FIELDS) + ") VALUES (" + ",".join("?" * (len(RECORD_FIELDS) + 1)) + ")", (rid, *vals))
                    conn.execute("INSERT INTO records_fts(rowid,text) VALUES (?,?)", (rid, str(new.get("text") or "")))
                else:
                    rid = conn.execute("SELECT COALESCE(MAX(rid),0)+1 FROM records").fetchone()[0]
                    conn.execute("INSERT INTO records(rid," + ",".join(RECORD_FIELDS) + ") VALUES (" + ",".join("?" * (len(RECORD_FIELDS) + 1)) + ")", (rid, *vals))
                    conn.execute("INSERT INTO records_fts(rowid,text) VALUES (?,?)", (rid, str(new.get("text") or "")))
            applied[op or "unknown"] += 1
        add_phase("apply_rows", t_apply_start)
        t_facets = time.perf_counter()
        # Apply aggregated facet deltas once; net-zero facet changes are skipped entirely.
        for (fam, kind, value), delta in facet_delta.items():
            if not fam or delta == 0:
                continue
            cur = conn.execute("SELECT count FROM facets WHERE family=? AND kind=? AND value=?", (fam, kind, value)).fetchone()
            new_count = (cur[0] if cur else 0) + delta
            if new_count > 0:
                conn.execute("INSERT INTO facets(family, kind, value, count) VALUES (?,?,?,?) ON CONFLICT(family,kind,value) DO UPDATE SET count=excluded.count", (fam, kind, value, new_count))
            else:
                conn.execute("DELETE FROM facets WHERE family=? AND kind=? AND value=?", (fam, kind, value))
    add_phase("facet_updates_commit", t_facets)
    t_close = time.perf_counter()
    conn.close()
    add_phase("close", t_close)
    result = {"ok": True, "changes": dict(applied), "facet_updates": sum(1 for d in facet_delta.values() if d), "seconds": round(time.perf_counter() - t0, 3), "database": str(db_path), "applied_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if phase_timings:
        result["phase_seconds"] = phase
    (ROOT / "generated" / "search-incremental-report.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--changes", type=Path, default=CHANGES)
    ap.add_argument("--db", type=Path, default=DB)
    a = ap.parse_args()
    print(json.dumps(apply(a.changes, a.db), indent=2))


if __name__ == "__main__":
    main()
