#!/usr/bin/env python3
"""Isolated HTTP JSON search service over the SQLite FTS5 database."""
from __future__ import annotations
import argparse, json, os, re, sqlite3, threading, time, urllib.parse
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "generated" / "search.sqlite"
FAMILIES = {"specimens", "indexlots", "artefacts"}
TOKEN_RE = re.compile(r"[\w\u00c0-\uffff]+", re.UNICODE)
FILTER_COLS = {
    "dept": "dept", "department": "dept", "coll": "coll", "collectionCode": "coll",
    "tax_family": "tax_family", "family_taxon": "tax_family", "family": "family",
    "type_status": "type_status", "typeStatus": "type_status", "country": "country",
    "genus": "genus", "material": "material", "family_key": "family",
}
_local = threading.local()
_db_path = str(DB)
_cache_lock = threading.Lock()
_cache = OrderedDict()
_cache_version = None
CACHE_MAX = 512


def get_conn() -> sqlite3.Connection:
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = sqlite3.connect(f"file:{_db_path}?mode=ro", uri=True, check_same_thread=False, timeout=20)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA cache_size=-32000")
        _local.conn = conn
    return conn


def fts_query(q: str) -> str | None:
    tokens = TOKEN_RE.findall(q)[:8]
    parts = []
    for t in tokens:
        t = t.replace('"', '""')
        if t:
            parts.append(f'"{t}"*')
    return " AND ".join(parts) if parts else None


def facet_rows(conn: sqlite3.Connection, family: str, kinds: list[str]) -> dict:
    out = {}
    for kind in kinds:
        if family:
            rows = conn.execute("SELECT value, count FROM facets WHERE family=? AND kind=? ORDER BY count DESC, value LIMIT 12", (family, kind)).fetchall()
        else:
            rows = conn.execute("SELECT value, sum(count) AS c FROM facets WHERE kind=? GROUP BY value ORDER BY c DESC, value LIMIT 12", (kind,)).fetchall()
        out[kind] = [{"value": r[0], "count": r[1]} for r in rows]
    return out


def search(params: dict[str, str]) -> tuple[int, dict]:
    q = (params.get("q") or "").strip()[:200]
    fam = (params.get("family") or "").strip()
    if fam and fam not in FAMILIES:
        return 400, {"error": "invalid family"}
    try:
        page = max(1, min(int(params.get("page") or "1"), 500))
        per_page = max(1, min(int(params.get("per_page") or "20"), 100))
    except ValueError:
        return 400, {"error": "invalid page or per_page"}
    filters = []
    args: list = []
    for name in ("dept", "department", "coll", "collectionCode", "tax_family", "family_taxon", "type_status", "typeStatus", "country", "genus", "material"):
        val = (params.get(name) or "").strip()[:200]
        if not val:
            continue
        col = FILTER_COLS[name]
        if col == "family":
            filters.append("r.family = ?")
        else:
            filters.append(f"r.{col} = ? COLLATE NOCASE")
        args.append(val)
    if fam:
        filters.append("r.family = ?")
        args.append(fam)
    fts = fts_query(q)
    conn = get_conn()
    cols = "r.id, r.family, r.url, r.title, r.sci, r.cat, r.occ, r.loc, r.country, r.coll, r.dept, r.type_status, r.tax_family, r.genus, r.material"
    offset = (page - 1) * per_page
    # Fast path: FTS-only filtering (no filters or family only). Avoids joining
    # millions of matches for counts and lets FTS5 top-N ranking serve the page.
    fts_simple = fts is not None and not filters
    if fts_simple:
        fts_where = "records_fts MATCH ?"
        fargs = [fts]
        total = conn.execute(f"SELECT count(*) FROM records_fts WHERE {fts_where}", fargs).fetchone()[0]
        ids = [row[0] for row in conn.execute(
            f"SELECT rowid FROM records_fts WHERE {fts_where} ORDER BY rank LIMIT ? OFFSET ?",
            [*fargs, per_page, offset]).fetchall()]
        if ids:
            ph = ",".join("?" * len(ids))
            by_rid = {r["rid"]: r for r in conn.execute(
                f"SELECT r.rid, {cols} FROM records r WHERE r.rid IN ({ph})", ids).fetchall()}
            results = [{k: by_rid[i][k] for k in by_rid[i].keys() if k != "rid"} for i in ids if i in by_rid]
        else:
            results = []
    else:
        join = "FROM records r"
        qargs = list(args)
        if fts:
            join = "FROM records_fts f CROSS JOIN records r ON r.rid = f.rowid"
            qargs.insert(0, fts)
        where = (" WHERE " + " AND ".join(filters)) if filters else ""
        if fts:
            where = (" WHERE f.records_fts MATCH ?" + (" AND " + " AND ".join(filters) if filters else ""))
        total = conn.execute(f"SELECT count(*) {join}{where}", qargs).fetchone()[0]
        order = "ORDER BY f.rank, r.rid" if fts else "ORDER BY r.rid"
        rows = conn.execute(f"SELECT {cols} {join}{where} {order} LIMIT ? OFFSET ?", [*qargs, per_page, offset]).fetchall()
        results = [dict(r) for r in rows]
    facets = facet_rows(conn, fam, ["dept", "coll", "tax_family", "type_status", "country"])
    return 200, {"q": q, "family": fam, "total": total, "page": page, "per_page": per_page, "results": results, "facets": facets}


def db_version() -> tuple:
    try:
        st = os.stat(_db_path)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return (0, 0)


def cache_get(key: tuple, version: tuple):
    global _cache_version
    with _cache_lock:
        if version != _cache_version:
            _cache.clear()
            _cache_version = version
        val = _cache.get(key)
        if val is not None:
            _cache.move_to_end(key)
        return val


def cache_put(key: tuple, version: tuple, value: bytes) -> None:
    global _cache_version
    with _cache_lock:
        if version != _cache_version:
            _cache.clear()
            _cache_version = version
        _cache[key] = value
        _cache.move_to_end(key)
        while len(_cache) > CACHE_MAX:
            _cache.popitem(last=False)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "NHMSearch/1.0"
    disable_nagle_algorithm = True

    def log_message(self, fmt: str, *args) -> None:
        if getattr(self.server, "verbose", False):
            super().log_message(fmt, *args)

    def send_json(self, status: int, body: dict) -> None:
        data = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        params = {k: v[-1] for k, v in urllib.parse.parse_qs(parsed.query, keep_blank_values=True).items()}
        if parsed.path == "/api/health":
            self.send_json(200, {"ok": True, "database": _db_path})
            return
        if parsed.path == "/api/stats":
            try:
                conn = get_conn()
                total = conn.execute("SELECT count(*) FROM records").fetchone()[0]
                fams = {r[0]: r[1] for r in conn.execute("SELECT family, count(*) FROM records GROUP BY family")}
                self.send_json(200, {"records": total, "families": fams, "database_bytes": Path(_db_path).stat().st_size if Path(_db_path).exists() else 0})
            except Exception as exc:
                self.send_json(503, {"error": str(exc)})
            return
        if parsed.path in ("/api/search", "/api/search/"):
            key = tuple(sorted(params.items()))
            version = db_version()
            cached = cache_get(key, version)
            if cached is not None:
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(cached)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Search-Cache", "hit")
                self.end_headers()
                self.wfile.write(cached)
                return
            try:
                status, body = search(params)
            except sqlite3.OperationalError as exc:
                status, body = 503, {"error": f"search database unavailable: {exc}"}
            except Exception as exc:
                status, body = 500, {"error": "search failed", "detail": str(exc)}
            data = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            if status == 200:
                cache_put(key, version, data)
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Search-Cache", "miss" if status == 200 else "none")
            self.end_headers()
            self.wfile.write(data)
            return
        self.send_json(404, {"error": "not found"})


def main() -> None:
    global _db_path
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8090)
    ap.add_argument("--bind", default="127.0.0.1")
    ap.add_argument("--db", type=Path, default=DB)
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    _db_path = str(a.db)
    srv = ThreadingHTTPServer((a.bind, a.port), Handler)
    srv.daemon_threads = True
    srv.request_queue_size = 256
    srv.verbose = a.verbose
    print(f"NHM search server on http://{a.bind}:{a.port} db={_db_path}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
