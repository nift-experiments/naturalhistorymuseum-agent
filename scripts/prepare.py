#!/usr/bin/env python3
"""Build and run the native Go preparation engine."""
from __future__ import annotations
import os, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "scripts" / "prepare_go"
BIN = ROOT / ".build" / "prepare-go"
MODE = "agent"


def ensure_binary() -> None:
    if BIN.exists():
        newest = max((SRC / "main.go").stat().st_mtime_ns, (SRC / "go.mod").stat().st_mtime_ns)
        if BIN.stat().st_mtime_ns >= newest:
            return
    BIN.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["go", "build", "-buildvcs=false", "-o", str(BIN), "."], cwd=SRC, check=True)


if __name__ == "__main__":
    ensure_binary()
    os.environ.setdefault("GOGC", "400")
    os.execv(str(BIN), [str(BIN), "--root", str(ROOT), "--mode", MODE, *sys.argv[1:]])
