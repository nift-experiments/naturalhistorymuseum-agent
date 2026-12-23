#!/usr/bin/env python3
"""Read canonical raw page shards (or JSON/JSONL family files) without loading a full corpus."""
from __future__ import annotations
import gzip, json
from pathlib import Path


def raw_files(raw_root: Path, family: str) -> list[Path]:
    d = raw_root / family
    pages = sorted(d.glob("page-*.json.gz"))
    if pages:
        return pages
    files = []
    for p in sorted(d.iterdir()):
        low = p.name.lower()
        if p.is_dir() or "checkpoint" in low or "manifest" in low:
            continue
        if low.endswith((".json", ".jsonl", ".json.gz", ".jsonl.gz", ".ndjson", ".ndjson.gz")):
            files.append(p)
    return files


def open_text(path: Path):
    if path.name.lower().endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8")
    return path.open(encoding="utf-8")


def iter_records(raw_root: Path, family: str, limit: int = 0):
    n = 0
    for path in raw_files(raw_root, family):
        low = path.name.lower()
        with open_text(path) as f:
            if ".jsonl" in low or ".ndjson" in low:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    rec = json.loads(line)
                    if isinstance(rec, dict):
                        yield rec
                        n += 1
                        if limit and n >= limit:
                            return
            else:
                first = ""
                while True:
                    c = f.read(1)
                    if not c:
                        break
                    if c in " \t\r\n":
                        continue
                    first = c
                    f.seek(f.tell() - 1)
                    break
                if first == "{":
                    dec = json.JSONDecoder()
                    buf = f.read()
                    idx = 0
                    length = len(buf)
                    while idx < length:
                        while idx < length and buf[idx] in " \t\r\n":
                            idx += 1
                        if idx >= length:
                            break
                        obj, end = dec.raw_decode(buf, idx)
                        idx = end
                        if isinstance(obj, dict):
                            yield obj
                            n += 1
                            if limit and n >= limit:
                                return
                else:
                    data = f.read()
                    # remove leading whitespace, parse full array (page shards or moderate files)
                    arr_start = data.find("[")
                    arr_end = data.rfind("]")
                    if arr_start < 0 or arr_end < 0:
                        continue
                    dec = json.JSONDecoder()
                    idx = arr_start + 1
                    while idx < arr_end:
                        while idx < arr_end and data[idx] in " \t\r\n,":
                            idx += 1
                        if idx >= arr_end:
                            break
                        obj, idx = dec.raw_decode(data, idx)
                        if isinstance(obj, dict):
                            yield obj
                            n += 1
                            if limit and n >= limit:
                                return


def count_raw(raw_root: Path, family: str) -> int:
    n = 0
    for _ in iter_records(raw_root, family, 0):
        n += 1
    return n
