#!/usr/bin/env python3
"""Acquire a pinned snapshot of Natural History Museum collection metadata.

Uses the public CKAN API (< 4 requests/second, descriptive user agent, deep
`after` pagination) and stores compressed pages outside version control. No
media binaries are fetched.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

UA = "NiftLabs-Migration-Research/1.0 (collection metadata snapshot; https://nift.dev)"
BASE = "https://data.nhm.ac.uk"
PAGE_SIZE = 1000
MIN_INTERVAL = 0.27  # <= 3.8 requests/second, below the museum's 5 req/s guidance

FAMILIES = {
    "specimens": {
        "package": "collection-specimens",
        "resource_id": "05ff2255-c38a-40c9-b657-4ccb55ab2feb",
    },
    "indexlots": {
        "package": "collection-indexlots",
        "resource_id": "bb909597-dedf-427d-8c04-4c02b3a24db3",
    },
    "artefacts": {
        "package": "collection-artefacts",
        "resource_id": "ec61d82a-748d-4b53-8e99-3e708e76bc4d",
    },
}

_state = {"last": 0.0}


def throttle() -> None:
    now = time.monotonic()
    wait = MIN_INTERVAL - (now - _state["last"])
    if wait > 0:
        time.sleep(wait)
    _state["last"] = time.monotonic()


def get_json(url: str, params: dict | None = None, attempts: int = 8):
    if params:
        url += "?" + urllib.parse.urlencode(params, doseq=True)
    last = None
    for attempt in range(attempts):
        throttle()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=180) as r:
                raw = r.read()
            return json.loads(raw)
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 429:
                retry = e.headers.get("Retry-After")
                time.sleep(min(120, float(retry)) if retry else 5 * (attempt + 1))
            elif e.code >= 500 or e.code == 403:
                time.sleep(min(60, 2 ** attempt))
            else:
                raise
        except Exception as e:
            last = e
            time.sleep(min(60, 2 ** attempt))
    raise RuntimeError(f"request failed after {attempts} attempts: {url}: {last}")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch_dataset_metadata() -> dict:
    out = {}
    for fam, spec in FAMILIES.items():
        d = get_json(f"{BASE}/api/3/action/package_show", {"id": spec["package"]})
        out[fam] = d["result"]
    d = get_json(f"{BASE}/api/3/action/package_search", {"rows": 0})
    out["_catalogue_count"] = d["result"]["count"]
    return out


def page_ok(path: Path, expected: int) -> list | None:
    if not path.exists():
        return None
    try:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            recs = json.load(f)
        if isinstance(recs, list) and len(recs) == expected:
            return recs
    except Exception:
        pass
    return None


def fetch_family(fam: str, raw_root: Path) -> dict:
    spec = FAMILIES[fam]
    rid = spec["resource_id"]
    fam_dir = raw_root / fam
    fam_dir.mkdir(parents=True, exist_ok=True)
    ckpt_path = fam_dir / "checkpoint.json"
    first = get_json(
        f"{BASE}/api/3/action/datastore_search",
        {"resource_id": rid, "limit": 1, "sort": "_id asc"},
    )["result"]
    total = first["total"]
    fields = [f["id"] for f in first["fields"]]
    pages = []
    next_after = None
    index = 0
    acquired = 0
    if ckpt_path.exists():
        ck = json.loads(ckpt_path.read_text())
        if ck.get("resource_id") == rid and ck.get("total") == total:
            pages = ck.get("pages", [])
            next_after = ck.get("next_after")
            index = ck.get("next_index", len(pages))
            acquired = ck.get("acquired", 0)
            if acquired or pages:
                print(f"{fam}: resuming at {acquired}/{total}", flush=True)
    t0 = time.time()
    t_start = t0
    while acquired < total:
        expected = min(PAGE_SIZE, total - acquired)
        page_path = fam_dir / f"page-{index:06d}.json.gz"
        existing = page_ok(page_path, expected)
        if existing is not None and next_after is not None:
            recs = existing
            after = None
        else:
            params = {"resource_id": rid, "limit": PAGE_SIZE, "sort": "_id asc"}
            if next_after is not None:
                params["after"] = json.dumps(next_after)
            res = get_json(f"{BASE}/api/3/action/datastore_search", params)
            if not res.get("success"):
                raise RuntimeError(f"{fam} API failure at {acquired}: {res}")
            recs = res["result"]["records"]
            after = res["result"].get("after")
            if not recs:
                raise RuntimeError(f"{fam} empty page at {acquired} of {total}")
            data = json.dumps(recs, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            tmp = page_path.with_suffix(".gz.tmp")
            with gzip.open(tmp, "wb", compresslevel=6) as f:
                f.write(data)
            tmp.replace(page_path)
        pages.append(
            {
                "index": index,
                "offset": acquired,
                "records": len(recs),
                "file": page_path.name,
                "sha256": sha256_file(page_path),
            }
        )
        acquired += len(recs)
        next_after = after
        index += 1
        ckpt_path.write_text(
            json.dumps(
                {
                    "resource_id": rid,
                    "total": total,
                    "acquired": acquired,
                    "next_index": index,
                    "next_after": next_after,
                    "pages": pages,
                    "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                }
            )
        )
        if index % 25 == 0 or index <= 3:
            el = max(0.001, time.time() - t_start)
            print(
                f"{fam}: {acquired}/{total} records ({acquired / el:.1f} rec/s, page {index})",
                flush=True,
            )
        if len(recs) < expected or after is None:
            break
    elapsed = time.time() - t0
    digest = hashlib.sha256(
        "\n".join(f"{p['file']} {p['sha256']}" for p in pages).encode()
    ).hexdigest()
    return {
        "package": spec["package"],
        "resource_id": rid,
        "total_api_at_start": total,
        "records_acquired": acquired,
        "fields": fields,
        "field_count": len(fields),
        "pages": pages,
        "page_count": len(pages),
        "snapshot_sha256": digest,
        "acquired_seconds_this_run": round(elapsed, 2),
        "acquired_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }


def acquire(raw_root: Path, families: list[str] | None = None) -> dict:
    raw_root.mkdir(parents=True, exist_ok=True)
    manifest_path = raw_root / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    manifest.setdefault("source", BASE)
    st = get_json(f"{BASE}/api/3/action/status_show")["result"]
    manifest.setdefault("api_ckan_version", st["ckan_version"])
    manifest.setdefault("extensions", st["extensions"])
    manifest.setdefault("datasets", fetch_dataset_metadata())
    manifest.setdefault("families", {})
    for fam in families or list(FAMILIES):
        print(f"acquiring {fam}...", flush=True)
        manifest["families"][fam] = fetch_family(fam, raw_root)
        manifest["families"][fam]["licence"] = manifest["datasets"][fam].get("license_id")
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    manifest["total_records"] = sum(v["records_acquired"] for v in manifest["families"].values())
    manifest["completed_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def validate(raw_root: Path, report_path: Path | None = None) -> dict:
    manifest = json.loads((raw_root / "manifest.json").read_text())
    report = {"ok": True, "families": {}}
    for fam, spec in manifest["families"].items():
        fam_dir = raw_root / fam
        bad = []
        total = 0
        ids = set()
        duplicates = 0
        for p in spec["pages"]:
            path = fam_dir / p["file"]
            if not path.exists():
                bad.append(f"missing {p['file']}")
                continue
            if sha256_file(path) != p["sha256"]:
                bad.append(f"sha mismatch {p['file']}")
                continue
            with gzip.open(path, "rt", encoding="utf-8") as f:
                recs = json.load(f)
            if len(recs) != p["records"]:
                bad.append(f"count mismatch {p['file']}")
            for r in recs:
                rid = str(r.get("_id"))
                total += 1
                if rid in ids:
                    duplicates += 1
                else:
                    ids.add(rid)
        ok = not bad and total == spec["records_acquired"] == spec["total_api_at_start"] and duplicates == 0
        report["ok"] = report["ok"] and ok
        report["families"][fam] = {
            "records": total,
            "declared": spec["records_acquired"],
            "api_total": spec["total_api_at_start"],
            "pages": len(spec["pages"]),
            "unique_ids": len(ids),
            "duplicate_ids": duplicates,
            "errors": bad,
            "ok": ok,
        }
    report["total_records"] = sum(v["records"] for v in report["families"].values())
    report["ok"] = report["ok"] and report["total_records"] == manifest["total_records"]
    if report_path:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=2) + "\n")
    return report


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.environ.get("NHM_DATA_ROOT", "/root/data/nhm"))
    ap.add_argument("--families", nargs="*")
    ap.add_argument("--validate-only", action="store_true")
    ap.add_argument("--report", default="")
    a = ap.parse_args()
    root = Path(a.root)
    if a.validate_only:
        rep = validate(root / "raw", Path(a.report) if a.report else None)
        print(json.dumps(rep, indent=2))
        sys.exit(0 if rep["ok"] else 1)
    m = acquire(root / "raw", a.families)
    print(json.dumps({"total_records": m["total_records"], "families": {k: v["records_acquired"] for k, v in m["families"].items()}}, indent=2))


if __name__ == "__main__":
    main()
