#!/usr/bin/env python3
"""Build the isolated SQLite FTS5 search database from prepared JSONL sources."""
from __future__ import annotations
import argparse, json, os, sqlite3, time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "generated" / "search"
DEFAULT_DB = ROOT / "generated" / "search.sqlite"
FAMILIES = ["specimens", "indexlots", "artefacts"]
RECORD_FIELDS = ["id", "family", "url", "title", "sci", "cat", "occ", "loc", "country", "coll", "dept", "type_status", "tax_family", "genus", "material"]
FTS_FIELDS = ["text"]
FACET_FIELDS = ["dept", "coll", "tax_family", "type_status", "country"]


def create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript("""
    PRAGMA journal_mode=OFF;
    PRAGMA synchronous=OFF;
    PRAGMA temp_store=MEMORY;
    PRAGMA cache_size=-200000;
    PRAGMA page_size=4096;
    PRAGMA threads=4;
    CREATE TABLE records(
      rid INTEGER PRIMARY KEY,
      id TEXT NOT NULL UNIQUE,
      family TEXT NOT NULL,
      url TEXT NOT NULL,
      title TEXT NOT NULL,
      sci TEXT NOT NULL,
      cat TEXT NOT NULL,
      occ TEXT NOT NULL,
      loc TEXT NOT NULL,
      country TEXT NOT NULL,
      coll TEXT NOT NULL,
      dept TEXT NOT NULL,
      type_status TEXT NOT NULL,
      tax_family TEXT NOT NULL,
      genus TEXT NOT NULL,
      material TEXT NOT NULL
    );
    CREATE VIRTUAL TABLE records_fts USING fts5(
      text, content='', contentless_delete=1,
      tokenize='unicode61 remove_diacritics 2'
    );
    CREATE TABLE facets(
      family TEXT NOT NULL,
      kind TEXT NOT NULL,
      value TEXT NOT NULL,
      count INTEGER NOT NULL,
      PRIMARY KEY(family, kind, value)
    ) WITHOUT ROWID;
    CREATE INDEX idx_records_family_dept ON records(family, dept);
    CREATE INDEX idx_records_family_coll ON records(family, coll);
    CREATE INDEX idx_records_family_tax_family ON records(family, tax_family);
    CREATE INDEX idx_records_family_type_status ON records(family, type_status);
    CREATE INDEX idx_records_family_country ON records(family, country);
    """)


def facet_values(row: dict, kind: str) -> list[str]:
    v = str(row.get(kind) or "").strip()
    return [v] if v else []


def build(src: Path, out: Path, families: list[str] | None = None) -> dict:
    t0 = time.perf_counter()
    tmp = out.with_suffix(".sqlite.tmp")
    if tmp.exists():
        tmp.unlink()
    conn = sqlite3.connect(tmp)
    create_schema(conn)
    counters: dict[tuple[str, str], Counter] = {}
    counts: dict[str, int] = {}
    rid = 0
    placeholders = ",".join("?" * (len(RECORD_FIELDS) + 1))
    ins = "INSERT INTO records(rid," + ",".join(RECORD_FIELDS) + ") VALUES (" + placeholders + ")"
    fts_ins = "INSERT INTO records_fts(rowid,text) VALUES (?,?)"
    for fam in (families or FAMILIES):
        path = src / f"{fam}.jsonl"
        if not path.exists():
            continue
        n = 0
        rb = []
        fb = []
        with path.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                row = json.loads(line)
                rid += 1
                vals = [str(row.get(k) or "") for k in RECORD_FIELDS]
                rb.append((rid, *vals))
                fb.append((rid, *[str(row.get(k) or "") for k in FTS_FIELDS]))
                for kind in FACET_FIELDS:
                    for val in facet_values(row, kind):
                        counters.setdefault((fam, kind), Counter())[val] += 1
                n += 1
                if len(rb) >= 5000:
                    conn.executemany(ins, rb)
                    conn.executemany(fts_ins, fb)
                    rb.clear(); fb.clear()
        if rb:
            conn.executemany(ins, rb)
            conn.executemany(fts_ins, fb)
        counts[fam] = n
        print(f"indexed {fam}: {n} rows", flush=True)
    conn.executemany("INSERT INTO facets(family, kind, value, count) VALUES (?,?,?,?)", [(fam, kind, val, cnt) for (fam, kind), c in counters.items() for val, cnt in c.items()])
    conn.commit()
    conn.execute("INSERT INTO records_fts(records_fts) VALUES('optimize')")
    conn.commit()
    conn.close()
    os.replace(tmp, out)
    result = {
        "database": str(out), "bytes": out.stat().st_size, "records": rid,
        "families": counts, "seconds": round(time.perf_counter() - t0, 3),
        "schema": "records + contentless FTS5 (contentless_delete=1) + facet table",
    }
    (ROOT / "generated" / "search-build-report.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    return result


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", type=Path, default=SRC)
    ap.add_argument("--output", type=Path, default=DEFAULT_DB)
    ap.add_argument("--families", nargs="*")
    a = ap.parse_args()
    build(a.source, a.output, a.families)


if __name__ == "__main__":
    main()
