#!/usr/bin/env python3
"""Logical route inventory with an append-only incremental delta overlay.

Full preparation writes the canonical `generated/routes.jsonl` snapshot.
Incremental additions and removals are appended to
`generated/routes-overlay.jsonl` instead of rewriting the multi-gigabyte
baseline for every deletion. Consumers iterate the logical inventory through
`iter_routes`, which applies the overlay in order (last operation wins).
`compact` materialises the logical inventory back into the baseline and is a
deliberate maintenance action; it is never triggered by a single small update.
"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GEN = ROOT / "generated"
BASE = GEN / "routes.jsonl"
OVERLAY = GEN / "routes-overlay.jsonl"


def _load_overlay(overlay: Path) -> tuple[set[str], dict[str, dict]]:
    deleted: set[str] = set()
    added: dict[str, dict] = {}
    if not overlay.exists():
        return deleted, added
    with overlay.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except Exception:
                # Ignore a torn trailing line from an interrupted append.
                continue
            op = obj.get("op")
            rid = obj.get("id")
            if not isinstance(rid, str) or not rid:
                continue
            if op == "delete":
                added.pop(rid, None)
                deleted.add(rid)
            elif op == "add":
                deleted.discard(rid)
                added[rid] = {
                    "id": rid,
                    "url": obj.get("url", "/" + rid.lstrip("/")),
                    "family": obj.get("family", ""),
                    "title": obj.get("title", ""),
                }
    return deleted, added


def iter_routes(base: Path | None = None, overlay: Path | None = None):
    base = base or BASE
    overlay = overlay or OVERLAY
    deleted, added = _load_overlay(overlay)
    remaining = dict(added)
    if base.exists():
        with base.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                r = json.loads(line)
                rid = r.get("id")
                if rid in deleted:
                    continue
                if rid in remaining:
                    yield remaining.pop(rid)
                else:
                    yield r
    for r in remaining.values():
        yield r


def read_routes(base: Path | None = None, overlay: Path | None = None) -> list[dict]:
    return list(iter_routes(base, overlay))


def count(base: Path | None = None, overlay: Path | None = None) -> int:
    return sum(1 for _ in iter_routes(base, overlay))


def iter_names(base: Path | None = None, overlay: Path | None = None):
    """Fast route-name iterator for sitemap generation (avoids JSON decode per base line)."""
    base = base or BASE
    overlay = overlay or OVERLAY
    deleted, added = _load_overlay(overlay)
    remaining = set(added)
    if base.exists():
        with base.open("rb") as f:
            for line in f:
                i = line.find(b'"id":"')
                if i < 0:
                    if line.strip():
                        try:
                            r = json.loads(line)
                            rid = r.get("id")
                        except Exception:
                            rid = None
                    else:
                        rid = None
                else:
                    i += 6
                    j = line.find(b'"', i)
                    rid = line[i:j].decode("utf-8") if j >= 0 else None
                if not rid or rid in deleted:
                    continue
                remaining.discard(rid)
                yield rid
    for rid in remaining:
        yield rid


def digest(base: Path | None = None, overlay: Path | None = None) -> str:
    """Order-independent digest of the logical route set."""
    entries = []
    for r in iter_routes(base, overlay):
        entries.append(json.dumps(r, sort_keys=True, separators=(",", ":"), ensure_ascii=False))
    entries.sort()
    h = hashlib.sha256()
    for e in entries:
        h.update(e.encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()


def compact(base: Path | None = None, overlay: Path | None = None) -> dict:
    base = base or BASE
    overlay = overlay or OVERLAY
    tmp = base.with_name(base.name + ".tmp")
    n = 0
    with tmp.open("w", encoding="utf-8") as out:
        for r in iter_routes(base, overlay):
            out.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")))
            out.write("\n")
            n += 1
    os.replace(tmp, base)
    if overlay.exists():
        overlay.unlink()
    return {"routes": n, "compacted": True}
