#!/usr/bin/env python3
"""Fixture-scale correctness, fallback, recovery and negative-control checks for round three."""
from __future__ import annotations
import argparse, copy, gzip, hashlib, json, os, shutil, sqlite3, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import round3_bench as rb


def file_sha(p: Path) -> str:
    h = hashlib.sha256(); h.update(p.read_bytes()); return h.hexdigest()


def base_count_in_index(html: str, n: int) -> bool:
    return (f"{n} collection records" in html) or (f'stat-total">{n}<' in html)


def run(cmd, env, check=True):
    p = subprocess.run(cmd, cwd=ROOT, env=env, text=True, capture_output=True)
    if check and p.returncode:
        raise RuntimeError(f"command failed {p.returncode}: {cmd}\n{p.stdout[-2000:]}\n{p.stderr[-2000:]}")
    return p


def check_html_policy(text: str) -> list[str]:
    errs = []
    if "Unofficial Nift Labs migration" not in text:
        errs.append("notice_missing")
    if "data.nhm.ac.uk" not in text: errs.append("canonical_source_missing")
    if "CC0" not in text and "Creative Commons" not in text: errs.append("licence_missing")
    import re
    if re.search(r"<img\b|<audio\b|<video\b|<source\b|(?:src|srcset|poster)\s*=\s*[\"'][^\"']*content/media/", text, re.I):
        errs.append("prohibited_media_markup")
    return errs


def check_added(meta: dict) -> list[str]:
    mo = rb.mode()
    name = rb.route_name(meta["family"], meta["id"], mo)
    errs = []
    if not rb.ctx_path(name).is_file(): errs.append("context_missing")
    if not rb.out_path(name).is_file(): errs.append("output_missing")
    if not errs:
        if meta["marker"].encode() not in rb.ctx_path(name).read_bytes(): errs.append("context_marker_missing")
        if meta["marker"].encode() not in rb.out_path(name).read_bytes(): errs.append("output_marker_missing")
    if rb.db_marker_fts_count(meta["marker"]) < 1: errs.append("search_marker_missing")
    if not rb.db_rows(rb.db_connect_ro(), [name]).get(name): errs.append("search_row_missing")
    sm = rb.sitemap_report()
    meta_rep = rb.jload(rb.GEN / "prepare-meta.json")
    if sm.get("urls") != meta_rep.get("routes"): errs.append("sitemap_count_mismatch")
    return errs


def check_deleted(meta: dict) -> list[str]:
    mo = rb.mode(); name = rb.route_name(meta["family"], meta["id"], mo); errs = []
    if rb.ctx_path(name).exists(): errs.append("context_present")
    if rb.out_path(name).exists(): errs.append("output_present")
    if (ROOT / 'content' / (name + '.html')).exists(): errs.append("content_placeholder_present")
    if (ROOT / 'content').exists(): errs.append("content_root_present")
    if rb.db_marker_fts_count(meta["marker"]) > 0: errs.append("search_marker_present")
    return errs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo-source", required=True)
    ap.add_argument("--raw", required=True)
    ap.add_argument("--limit", type=int, default=300)
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--nift-bin", default="/root/bin/nift-v4.21.0")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    work = Path(a.workdir); out = Path(a.out); out.parent.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(work, ignore_errors=True)
    shutil.copytree(a.repo_source, work)
    global ROOT
    ROOT = work
    for rel in (".nift/public", ".nift/.lock", ".nift/.unfinished"):
        pp = work / rel
        if pp.is_dir(): shutil.rmtree(pp, ignore_errors=True)
        elif pp.exists(): pp.unlink()
    rb.ROOT = work
    rb.GEN = work / "generated"
    rb.PUBLIC = work / "public"
    rb.STATE = rb.GEN / "incremental-state.json"
    rb.WORK = work / ".build" / "r3"
    rb.EVENTS_DIR = rb.WORK / "events"
    rb.TIMES_DIR = rb.WORK / "times"
    rb.NIFT_BIN = a.nift_bin
    # remove any accidentally copied generated state
    for rel in ("generated", ".build", "public/dataset", "public/specimens", "public/indexlots", "public/artefacts", "public/collections", "public/search", "public/datasets", "public/departments"):
        p = work / rel
        if p.is_dir(): shutil.rmtree(p, ignore_errors=True)
        elif p.exists(): p.unlink()
    for p in list((work / "public").glob("sitemap*")) + [work / "public" / "robots.txt"]:
        if p.exists(): p.unlink()
    (work / "public" / "assets").mkdir(parents=True, exist_ok=True)
    (work / "generated" / "data" / "routes").mkdir(parents=True, exist_ok=True)
    (work / ".build").mkdir(parents=True, exist_ok=True)
    env = os.environ.copy(); env["NIFT_BIN"] = a.nift_bin; env["NIFT_INFO_PACK_THRESHOLD"] = "1"; env["GOGC"] = "400"
    checks = {}; errors = []
    try:
        run([sys.executable, str(work / "scripts" / "prepare.py"), "--raw", a.raw, "--workers", "2", "--limit", str(a.limit)], env)
        run([a.nift_bin, "build", "--all"], env)
        run([sys.executable, str(work / "scripts" / "build_search.py")], env)
        run([sys.executable, str(work / "scripts" / "build_sitemaps.py")], env)
        checks["fixture_build"] = {"limit": a.limit, "meta": rb.jload(work / "generated" / "prepare-meta.json")}
        # First raw specimen is prepared under deterministic limit allocation.
        sys.path.insert(0, str(work / "scripts"))
        from rawreader import iter_records
        rec = next(iter_records(Path(a.raw), "specimens"))
        rid = str(rec["_id"]); mo = rb.mode()
        name = rb.route_name("specimens", rid, mo)
        if not rb.ctx_path(name).exists():
            # find any prepared specimen context and its raw record
            routes = [json.loads(l) for l in (work / "generated" / "routes.jsonl").read_text().splitlines() if l.strip()]
            route = next(r for r in routes if r["family"] == "specimens")
            rid = route["id"].rsplit("/", 1)[-1]; name = route["id"]
            for rr in iter_records(Path(a.raw), "specimens"):
                if str(rr["_id"]) == rid: rec = rr; break
        baseline = rb.file_rollup([{"family": "specimens", "id": rid, "marker": "", "searchable": False}], mo)
        db_base = rb.db_fingerprint([name])
        # 1 targeted update/revert
        ev, meta = rb.update_event(rec, "R3FIXTUREUPD1", False, "specimens")
        ev_rev = {"op": "update", "family": "specimens", "id": rid, "record": copy.deepcopy(rec)}
        rb.reset_state(); r1 = rb.run_pipeline([ev], "fix-update", nift_bin=a.nift_bin)
        checks["targeted_update"] = {"strategy": r1["strategy_used"], "reasons": r1["fallback_reasons"], "targets": r1["targets"], "marker_present": "R3FIXTUREUPD1" in rb.out_path(name).read_text(errors="replace")}
        rb.reset_state(); r1r = rb.run_pipeline([ev_rev], "fix-update-revert", nift_bin=a.nift_bin)
        df = rb.file_rollup([{"family": "specimens", "id": rid, "marker": "", "searchable": False}], mo); dbnow = rb.db_fingerprint([name])
        checks["targeted_update"]["restored"] = df == baseline and dbnow == db_base
        if r1["strategy_used"] != "targeted" or not checks["targeted_update"]["marker_present"] or not checks["targeted_update"]["restored"]:
            errors.append("targeted update/revert check failed")
        # 2 template change -> full fallback (actual rebuild)
        tpl = work / "templates" / "partials" / "footer.html"
        if not tpl.exists(): tpl = next(p for p in sorted((work / "templates").rglob("*")) if p.is_file())
        tb = tpl.read_bytes(); tst = tpl.stat()
        try:
            tpl.write_bytes(tb + b"\n<!-- R3FIXTURETPLMARK -->\n")
            ev2, meta2 = rb.update_event(rec, "R3FIXTURETPL", False, "specimens")
            r2 = rb.run_pipeline([ev2], "fix-template", nift_bin=a.nift_bin)
            tpl_hit = "R3FIXTURETPLMARK" in rb.out_path(name).read_text(errors="replace")
            checks["template_fallback"] = {"strategy": r2["strategy_used"], "reasons": r2["fallback_reasons"], "template_marker_present": tpl_hit}
            if r2["strategy_used"] != "full" or "shared_dependency_changed" not in r2["fallback_reasons"] or not tpl_hit:
                errors.append("template fallback check failed")
        finally:
            tpl.write_bytes(tb); os.utime(tpl, ns=(tst.st_atime_ns, tst.st_mtime_ns))
        # restore after template fallback (state still has modified-template fingerprint; restore triggers full fallback)
        r2r = rb.run_pipeline([ev_rev], "fix-template-revert", nift_bin=a.nift_bin)
        checks["template_restore"] = {"strategy": r2r["strategy_used"], "reasons": r2r["fallback_reasons"], "template_marker_gone": "R3FIXTURETPLMARK" not in rb.out_path(name).read_text(errors="replace")}
        if "R3FIXTURETPLMARK" in rb.out_path(name).read_text(errors="replace"):
            errors.append("template restore failed")
        # 3 config change -> full fallback decision/actual
        cfg = work / ".nift" / "config.json"; cb = cfg.read_bytes(); cst = cfg.stat()
        try:
            cfg.write_bytes(cb + b"\n")
            ev3, _ = rb.update_event(rec, "R3FIXTURECFG", False, "specimens")
            r3 = rb.run_pipeline([ev3], "fix-config", nift_bin=a.nift_bin)
            checks["config_fallback"] = {"strategy": r3["strategy_used"], "reasons": r3["fallback_reasons"]}
            if r3["strategy_used"] != "full" or "shared_dependency_changed" not in r3["fallback_reasons"]:
                errors.append("config fallback check failed")
        finally:
            cfg.write_bytes(cb); os.utime(cfg, ns=(cst.st_atime_ns, cst.st_mtime_ns))
        rb.run_pipeline([ev_rev], "fix-config-revert", nift_bin=a.nift_bin)
        # 4 addition and deletion fallback + negative controls
        base_rec = rec; synth_id = "R3FIXADD001"; marker = "R3FIXTUREADD"
        synth = rb.synth_record(base_rec, synth_id, marker)
        add_ev = {"op": "add", "family": "specimens", "id": synth_id, "record": synth}
        del_ev = {"op": "delete", "family": "specimens", "id": synth_id}
        name_add = rb.route_name("specimens", synth_id, mo)
        rb.reset_state(); ra = rb.run_pipeline([add_ev], "fix-add", nift_bin=a.nift_bin)
        meta_add = {"family": "specimens", "id": synth_id, "marker": marker, "searchable": True}
        errs_pos = check_added(meta_add)
        meta_add_doc = rb.jload(work / "generated" / "prepare-meta.json")
        index_add = (work / "public" / "index.html").read_text(errors="replace")
        base_meta_ok = base_count_in_index(index_add, meta_add_doc['records'])
        checks["addition"] = {"strategy": ra["strategy_used"], "reasons": ra["fallback_reasons"], "errors": errs_pos, "base_metadata_updated": base_meta_ok}
        if ra["strategy_used"] != "targeted" or errs_pos or not base_meta_ok: errors.append(f"addition check failed {errs_pos} base={base_meta_ok}")
        # negative control: missing output
        save_out = rb.out_path(name_add).read_bytes(); rb.out_path(name_add).unlink()
        neg1 = check_added(meta_add); rb.out_path(name_add).write_bytes(save_out)
        # negative control: stale output
        rb.out_path(name_add).write_bytes(b"<html><body>stale no marker</body></html>")
        neg2 = check_added(meta_add); rb.out_path(name_add).write_bytes(save_out)
        # negative control: stale search FTS entry (backup/restore SQLite fixture DB)
        dbp = work / "generated" / "search.sqlite"; dbbak = work / ".build" / "search.backup.sqlite"; shutil.copyfile(dbp, dbbak)
        c = sqlite3.connect(dbp); c.execute("DELETE FROM records_fts WHERE rowid=(SELECT rid FROM records WHERE id=?)", (name_add,)); c.commit(); c.close()
        neg3 = check_added(meta_add); shutil.copyfile(dbbak, dbp)
        # negative control: prohibited media markup in rendered HTML
        sample = next(p for p in (work / "public").rglob("*.html") if "dataset/" not in p.name and p.name != "index.html")
        smode = sample.stat().st_mode
        sbytes = sample.read_bytes(); os.chmod(sample, 0o644); sample.write_bytes(sbytes + b'<img src="/content/media/x.jpg">')
        neg4 = check_html_policy(sample.read_text(errors="replace")); sample.write_bytes(sbytes); os.chmod(sample, smode)
        pos_policy = check_html_policy(sample.read_text(errors="replace"))
        checks["negative_controls"] = {
            "missing_output_detected": "output_missing" in neg1,
            "stale_output_detected": "output_marker_missing" in neg2,
            "stale_search_detected": "search_marker_missing" in neg3,
            "prohibited_media_detected": "prohibited_media_markup" in neg4,
            "policy_positive_clean": not pos_policy,
        }
        if not all([checks["negative_controls"][k] for k in ("missing_output_detected","stale_output_detected","stale_search_detected","prohibited_media_detected")]) or pos_policy:
            errors.append("negative control detection failed")
        # deletion fallback and negative control: deleted record still published
        rb.reset_state(); rd = rb.run_pipeline([del_ev], "fix-delete", nift_bin=a.nift_bin)
        errs_del = check_deleted(meta_add)
        # deliberately recreate stale output, verify checker catches, then remove
        rb.out_path(name_add).write_text("<html>stale deleted record</html>")
        neg5 = check_deleted(meta_add); rb.out_path(name_add).unlink()
        meta_del_doc = rb.jload(work / "generated" / "prepare-meta.json")
        index_del = (work / "public" / "index.html").read_text(errors="replace")
        base_meta_restored = (base_count_in_index(index_del, meta_del_doc['records']) and meta_del_doc['records'] == meta_add_doc['records'] - 1)
        checks["deletion"] = {"strategy": rd["strategy_used"], "reasons": rd["fallback_reasons"], "errors_before_negative": errs_del, "deleted_output_stale_detected": "output_present" in neg5, "base_metadata_restored": base_meta_restored}
        if rd["strategy_used"] != "targeted" or errs_del or "output_present" not in neg5 or not base_meta_restored:
            errors.append("deletion targeted/negative control failed")
        # 5 corrupted metadata cache recovery
        cache = work / ".nift" / "public" / "tracked-cache.bin"
        if cache.exists():
            cbak = cache.read_bytes()
            corrupted = bytearray(cbak); corrupted[:min(64, len(corrupted))] = b"\x00" * min(64, len(corrupted)); cache.write_bytes(corrupted)
            ev4, meta4 = rb.update_event(rec, "R3FIXTURECACHE", False, "specimens")
            rb.reset_state(); rc = rb.run_pipeline([ev4], "fix-corrupt-cache", nift_bin=a.nift_bin)
            marker_ok = "R3FIXTURECACHE" in rb.out_path(name).read_text(errors="replace")
            checks["corrupted_cache_recovery"] = {"strategy": rc["strategy_used"], "targeted_report": rc.get("strategy_used") == "targeted", "marker_present": marker_ok, "cache_regenerated_or_repaired": bool(marker_ok and rc.get("outer_wall_s") is not None)}
            if not marker_ok: errors.append("corrupted cache recovery marker missing")
            if rc.get("strategy_used") != "targeted": errors.append("corrupted cache recovery did not stay on targeted path")
            rb.reset_state(); rr = rb.run_pipeline([ev_rev], "fix-corrupt-cache-revert", nift_bin=a.nift_bin)
        else:
            checks["corrupted_cache_recovery"] = {"skipped": "tracked-cache.bin not present"}
        # 5b untrusted external context edit: targeted auto misses it; forced full reconciliation catches it
        routes = [json.loads(l) for l in (work / "generated" / "routes.jsonl").read_text().splitlines() if l.strip()]
        ext_route = next(r for r in routes if r["family"] == "specimens" and r["id"] != name)
        ext_ctx = work / "generated" / "data" / "routes" / (ext_route["id"] + ".json")
        ext_out = work / "public" / (ext_route["id"] + ".html")
        ext_orig = ext_ctx.read_bytes(); ext_st = ext_ctx.stat(); ext_marker = "R3EXTERNALMARK"
        try:
            obj = json.loads(ext_ctx.read_text()); obj["t"] = str(obj.get("t", "")) + " " + ext_marker
            ext_ctx.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))
            ev_ext, _ = rb.update_event(rec, "R3EXTERNALEVENT", False, "specimens")
            rb.reset_state(); r_ext1 = rb.run_pipeline([ev_ext], "fix-external-targeted", nift_bin=a.nift_bin)
            stale_before = ext_marker not in ext_out.read_text(errors="replace")
            rb.reset_state(); r_ext2 = rb.run_pipeline([ev_rev], "fix-external-full", extra_args=["--strategy", "full"], nift_bin=a.nift_bin)
            caught = ext_marker in ext_out.read_text(errors="replace")
            checks["untrusted_external_writer"] = {"targeted_strategy": r_ext1["strategy_used"], "stale_before_reconcile": stale_before, "forced_full_strategy": r_ext2["strategy_used"], "reconciled": caught}
            if r_ext1["strategy_used"] != "targeted" or not stale_before or r_ext2["strategy_used"] != "full" or not caught:
                errors.append("untrusted external writer boundary check failed")
        finally:
            ext_ctx.write_bytes(ext_orig); os.utime(ext_ctx, ns=(ext_st.st_atime_ns, ext_st.st_mtime_ns))
        rb.reset_state(); rb.run_pipeline([{"op":"update","family":"specimens","id":rid,"record":copy.deepcopy(rec)}], "fix-external-restore", extra_args=["--strategy", "full"], nift_bin=a.nift_bin)
        # 6 incorrect classification detection via expected-target checker
        ev5, meta5 = rb.update_event(rec, "R3FIXTUREEXPT", False, "specimens")
        rb.reset_state(); rex = rb.run_pipeline([ev5], "fix-expect", nift_bin=a.nift_bin)
        good = rb.check_strategy(rex, "targeted", expect_sitemaps=False, expected_targets=[name])
        bad = rb.check_strategy(rex, "targeted", expect_sitemaps=False, expected_targets=[])
        checks["classification_check"] = {"good_targets": good.get("targets_exact"), "wrong_targets_detected": bad.get("targets_exact") is False}
        if not good.get("targets_exact") or bad.get("targets_exact") is not False:
            errors.append("classification negative control failed")
        rb.reset_state(); rb.run_pipeline([ev_rev], "fix-expect-revert", nift_bin=a.nift_bin)
        # External tracked-registry write is detected independently of the periodic bound.
        trp = work / ".nift" / "tracked.json"
        trp.write_bytes(trp.read_bytes() + b"\n")
        ev6, _ = rb.update_event(rec, "R3TRACKEDSTAMP", False, "specimens")
        r6 = rb.run_pipeline([ev6], "fix-tracked-stamp", nift_bin=a.nift_bin)
        checks["tracked_registry_external_change"] = {"strategy": r6["strategy_used"], "reasons": r6["fallback_reasons"], "marker_present": "R3TRACKEDSTAMP" in rb.out_path(name).read_text(errors="replace")}
        if r6["strategy_used"] != "full" or "tracked_registry_changed_externally" not in r6["fallback_reasons"] or not checks["tracked_registry_external_change"]["marker_present"]:
            errors.append("tracked registry external-change fallback check failed")
        rb.reset_state(); rb.run_pipeline([ev_rev], "fix-tracked-stamp-revert", nift_bin=a.nift_bin)
        # final status
        ps = run([a.nift_bin, "status"], env, check=False)
        checks["final_status_rc"] = ps.returncode
        checks["final_status_tail"] = ps.stdout[-300:]
    except Exception as exc:
        errors.append(f"exception: {type(exc).__name__}: {exc}")
    report = {"mode": rb.mode(), "ok": not errors, "errors": errors, "checks": checks, "finished_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"ok": report["ok"], "errors": errors, "mode": report["mode"], "out": str(out)}, indent=2))
    if errors: sys.exit(1)


if __name__ == "__main__":
    main()
