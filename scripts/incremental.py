#!/usr/bin/env python3
"""Apply change events through preparation, Nift, search and sitemaps.

Strategy semantics (no silent shortcut):
- ``auto`` (default) uses a targeted Nift build only when the exact affected
  tracked names are supplied by preparation, no delete/shared-dependency change
  is present, and a trusted state exists. Otherwise it falls back to the normal
  complete incremental ``nift build``.
- ``targeted`` asks for the fast path, but still falls back for deletes,
  template/config changes or missing preparation names.
- ``full`` always runs the complete incremental Nift build.

Changes made outside this preparation pipeline cannot be enumerated cheaply.
``auto`` therefore reconciles with a full incremental build after a bounded
number of targeted runs and age (see ``--max-targeted`` / ``--max-age``), and
untried external writers should use ``--strategy full`` or the standard build.
"""
from __future__ import annotations
import argparse, hashlib, json, os, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NIFT = os.environ.get("NIFT_BIN", "nift")
STATE = ROOT / "generated" / "incremental-state.json"


def run(cmd: list[str], env_extra: dict | None = None) -> dict:
    t = time.perf_counter()
    env = os.environ.copy()
    if env_extra:
        env.update(env_extra)
    p = subprocess.run(cmd, cwd=ROOT, env=env, text=True, capture_output=True)
    if p.returncode:
        sys.stderr.write(p.stdout[-3000:] + "\n" + p.stderr[-3000:] + "\n")
        raise SystemExit(f"command failed ({p.returncode}): {' '.join(cmd)}")
    return {"command": cmd, "seconds": round(time.perf_counter() - t, 3), "stdout_tail": p.stdout[-1000:], "stderr_tail": p.stderr[-1000:]}


def prepare_command() -> tuple[list[str], dict]:
    """Use the compiled Go engine directly when it is present and current."""
    src = ROOT / "scripts" / "prepare_go"
    binp = ROOT / ".build" / "prepare-go"
    mode = "faithful"
    try:
        mode = json.loads((ROOT / "generated" / "prepare-meta.json").read_text()).get("mode", mode)
    except Exception:
        pass
    if binp.exists():
        try:
            newest = max((src / "main.go").stat().st_mtime_ns, (src / "go.mod").stat().st_mtime_ns)
            if binp.stat().st_mtime_ns >= newest:
                return [str(binp), "--root", str(ROOT), "--mode", mode], {"GOGC": os.environ.get("GOGC", "400")}
        except OSError:
            pass
    return [sys.executable, str(ROOT / "scripts" / "prepare.py")], {}


def shared_fingerprint() -> str:
    h = hashlib.sha256()
    tpl = ROOT / "templates"
    for p in sorted(tpl.rglob("*")):
        if p.is_file():
            h.update(str(p.relative_to(ROOT)).encode()); h.update(b"\0"); h.update(p.read_bytes()); h.update(b"\0")
    cfg = ROOT / ".nift" / "config.json"
    if cfg.exists():
        h.update(b".nift/config.json\0"); h.update(cfg.read_bytes())
    return h.hexdigest()


def parse_events(paths: list[str]) -> list[dict]:
    events = []
    for p in paths:
        obj = json.loads(Path(p).read_text())
        if isinstance(obj, dict): events.append(obj)
        elif isinstance(obj, list): events.extend(obj)
        else: raise SystemExit(f"invalid change event file: {p}")
    return events


def load_state() -> dict:
    try: return json.loads(STATE.read_text())
    except Exception: return {}


def save_state(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=2) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--event", action="append", required=True, help="change-event JSON file (repeatable)")
    ap.add_argument("--strategy", choices=["auto", "targeted", "full"], default="auto")
    ap.add_argument("--skip-build", action="store_true")
    ap.add_argument("--skip-search", action="store_true")
    ap.add_argument("--max-targeted", type=int, default=20)
    ap.add_argument("--max-age", type=float, default=3600.0, help="seconds before auto forces a full reconciliation")
    ap.add_argument("--decide-only", action="store_true", help="evaluate strategy and report decision without mutating outputs")
    a = ap.parse_args()
    t0 = time.perf_counter()
    events = parse_events(a.event)
    ops = [str(e.get("op", "")) for e in events]
    has_delete = "delete" in ops
    has_add = "add" in ops
    stages = {}
    cmd, prep_env = prepare_command()
    for e in a.event:
        cmd += ["--changed", str(Path(e).resolve())]
    prep_report_path = ROOT / "generated" / "incremental-prepare-report.json"
    if a.decide_only:
        # Evaluate guards without changing preparation state or outputs.
        state = load_state()
        fp = shared_fingerprint()
        reasons = []
        targets = []
        if a.strategy == "full": reasons.append("explicit_full")
        if has_delete: reasons.append("delete_requires_reconciliation")
        if not state.get("shared_fingerprint") and a.strategy != "targeted": reasons.append("no_trusted_state")
        elif state.get("shared_fingerprint") != fp: reasons.append("shared_dependency_changed")
        if state and state.get("targeted_since_full", 0) >= a.max_targeted: reasons.append("max_targeted_reached")
        if state and time.time() - float(state.get("last_full_epoch", 0)) > a.max_age: reasons.append("reconcile_age_reached")
        report = {"decision_only": True, "strategy": "full" if reasons else "targeted", "fallback_reasons": reasons, "events": len(events), "ops": sorted(set(ops)), "shared_fingerprint": fp, "state": state, "targets": targets}
        print(json.dumps(report, indent=2))
        return
    stages["prepare"] = run(cmd, prep_env)
    try:
        prep_report = json.loads(prep_report_path.read_text())
    except Exception:
        prep_report = {}
    targets = [str(x) for x in prep_report.get("affected_names", [])]
    deleted = prep_report.get("deleted_names", [])
    added_names = prep_report.get("added_names", [])
    state = load_state()
    fp = shared_fingerprint()
    reasons = []
    if a.strategy == "full": reasons.append("explicit_full")
    if has_delete or deleted: reasons.append("delete_requires_reconciliation")
    if prep_report.get("needs_full_fallback"): reasons.append("prepare_requested_fallback")
    if not targets and not has_delete: reasons.append("no_exact_targets")
    if len(targets) != len([e for e in events if e.get("op") in ("update", "add")]) and not reasons:
        reasons.append("prepare_target_count_mismatch")
    if not state.get("shared_fingerprint"):
        if a.strategy == "targeted": reasons.append("explicit_targeted_without_state")
        else: reasons.append("no_trusted_state")
    elif state.get("shared_fingerprint") != fp: reasons.append("shared_dependency_changed")
    if state and state.get("targeted_since_full", 0) >= a.max_targeted: reasons.append("max_targeted_reached")
    if state and time.time() - float(state.get("last_full_epoch", 0)) > a.max_age: reasons.append("reconcile_age_reached")
    # explicit targeted still must not bypass deletes or shared-dependency changes
    if a.strategy == "targeted":
        reasons = [r for r in reasons if r not in ("explicit_targeted_without_state", "no_trusted_state")]
    decision = "full" if reasons else "targeted"
    if not a.skip_build:
        if decision == "targeted":
            stages["nift_build"] = run([NIFT, "build", *targets])
            stages["nift_build"]["mode"] = "targeted"
            stages["nift_build"]["targets"] = targets
            if not state.get("last_full_epoch"):
                state["last_full_epoch"] = time.time()
            state["targeted_since_full"] = int(state.get("targeted_since_full", 0)) + 1
            state["last_targeted_epoch"] = time.time()
        else:
            stages["nift_build"] = run([NIFT, "build"])
            stages["nift_build"]["mode"] = "full"
            state["targeted_since_full"] = 0
            state["last_full_epoch"] = time.time()
        state["shared_fingerprint"] = fp
        state["last_success_epoch"] = time.time()
        save_state(state)
    changes = ROOT / "generated" / "changes.jsonl"
    if not a.skip_search:
        if changes.exists() and changes.stat().st_size:
            t_search = time.perf_counter()
            try:
                import update_search
                us_result = update_search.apply(changes, ROOT / "generated" / "search.sqlite")
            except SystemExit:
                raise
            except Exception as exc:
                sys.stderr.write(f"in-process search update failed: {exc}\n")
                raise SystemExit(1)
            stages["search_update"] = {"command": [ "in-process update_search.apply" ], "seconds": round(time.perf_counter() - t_search, 3), "in_process": True, "changes": us_result.get("changes"), "facet_updates": us_result.get("facet_updates")}
        else:
            stages["search_update"] = {"skipped": "no changes"}
    if (has_add or has_delete) and not a.skip_build:
        if added_names or deleted:
            cmd_sm = [sys.executable, str(ROOT / "scripts" / "update_sitemaps.py")]
            for n in added_names:
                cmd_sm += ["--add", n]
            for n in deleted:
                cmd_sm += ["--delete", n]
            stages["sitemaps_update"] = run(cmd_sm)
        else:
            stages["sitemaps_update"] = run([sys.executable, str(ROOT / "scripts" / "build_sitemaps.py")])
    total = round(time.perf_counter() - t0, 3)
    report = {"events": a.event, "seconds": total, "strategy_requested": a.strategy, "strategy_used": decision, "fallback_reasons": reasons, "targets": targets, "stages": stages, "external_change_policy": "targeted batches assume this pipeline is the sole context writer; periodic full fallback bounds untrusted changes"}
    (ROOT / "generated" / "incremental-run-report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"seconds": total, "strategy_used": decision, "fallback_reasons": reasons, "targets": len(targets), "stages": {k: v.get("seconds") if "seconds" in v else v for k, v in stages.items()}}, indent=2))


if __name__ == "__main__":
    main()
