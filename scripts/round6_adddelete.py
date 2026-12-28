#!/usr/bin/env python3
"""Complete-pipeline v4.24 update/add/delete/snapshot workloads with restoration checks."""
import argparse, copy, hashlib, json, os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import round6_lib as L


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True); ap.add_argument("--mode", required=True)
    ap.add_argument("--binary", required=True); ap.add_argument("--pool", required=True)
    ap.add_argument("--outdir", default="/root/out"); ap.add_argument("--label", default="adddelete")
    ap.add_argument("--sizes", nargs="*", type=int, default=[1, 10, 100, 1000, 10000])
    ap.add_argument("--ops", nargs="*", default=["additions", "deletions", "updates", "mixed"])
    a = ap.parse_args()
    root = Path(a.project).resolve(); outdir = Path(a.outdir).resolve(); outdir.mkdir(parents=True, exist_ok=True)
    meta = L.jload(root / "generated" / "prepare-meta.json"); mo = meta.get("mode", a.mode)
    pool = L.jload(a.pool); entries = pool["contiguous"]
    md = mo
    base_rec = entries[0]["record"]
    sitemap_base = L.sitemap_part_hashes(root)
    facets_base = L.db_facets(root / "generated" / "search.sqlite")
    meta_base = L.jload(root / "generated" / "prepare-meta.json")
    report_base = L.jload(root / "generated" / "sitemap-report.json")
    res = {"mode": md, "binary": a.binary, "project": str(root), "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "baseline": {"routes": meta_base.get("routes"), "records": meta_base.get("records"),
                        "sitemap_urls": report_base.get("urls"), "sitemap_parts": len(sitemap_base)},
           "sizes": {}}

    def check_baseline(label):
        errs = []
        sm = L.sitemap_part_hashes(root)
        if sm != sitemap_base: errs.append("sitemap hashes differ from baseline")
        if L.db_facets(root / "generated" / "search.sqlite") != facets_base: errs.append("facets differ from baseline")
        m = L.jload(root / "generated" / "prepare-meta.json")
        if m.get("routes") != meta_base.get("routes") or m.get("records") != meta_base.get("records"): errs.append("prepare meta differs")
        rep = L.jload(root / "generated" / "sitemap-report.json")
        if rep.get("urls") != meta_base.get("routes"): errs.append("sitemap report urls mismatch")
        return {"ok": not errs, "errors": errs, "label": label}

    def file_hashes(names):
        out = {}
        for n in names:
            cp, op = L.ctx_path(root, n), L.out_path(root, n)
            out[n] = {"ctx": L.sha_file(cp) if cp.exists() else None, "out": L.sha_file(op) if op.exists() else None}
        return out

    def run_batch(label, events):
        L.reset_incremental_state(root)
        rec = L.run_event_pipeline(root, events, f"{a.label}_{label}", a.binary)
        rec["outer_wall_s"] = rec.get("wall_s")
        rec["stage_seconds"] = rec.get("stages")
        rec["strategy"] = rec.get("strategy_used")
        return rec

    def clean_summary(rec):
        return {k: rec.get(k) for k in ("outer_wall_s", "wall_s", "strategy", "strategy_used", "stage_seconds",
                                        "max_rss_kib", "cg_peak_anon_mib", "cg_peak_current_mib", "fs_inputs", "fs_outputs", "events", "targets_count")}

    for size in a.sizes:
        sr = res["sizes"].setdefault(str(size), {})
        if "additions" in a.ops:
            reps = 2 if size <= 100 else 1
            obs = []
            for rep in range(reps):
                ids = [f"9909{size:05d}{rep:02d}{i:05d}" for i in range(size)]
                events = [{"op": "add", "family": "specimens", "id": sid,
                           "record": L.synth_record(base_rec, sid, f"ADD{size}R{rep}J{i}")} for i, sid in enumerate(ids)]
                names = [L.route_name("specimens", sid, md) for sid in ids]
                add = run_batch(f"add_{size}_{rep}", events)
                present = sum(1 for n in names if L.ctx_path(root, n).is_file() and L.out_path(root, n).is_file())
                marker_ok = all(f"ADD{size}R{rep}J{i}" in L.out_path(root, n).read_text(errors="replace")
                                for i, n in enumerate(names[:min(5, len(names))]))
                db_sample = L.db_row_state(root / "generated" / "search.sqlite", names[:min(5, len(names))])
                search_ok = all(v is not None for v in db_sample.values())
                rep_add = L.jload(root / "generated" / "sitemap-report.json")
                meta_add = L.jload(root / "generated" / "prepare-meta.json")
                cleanup = run_batch(f"addclean_{size}_{rep}", [{"op": "delete", "family": "specimens", "id": sid} for sid in ids])
                absent = sum(1 for n in names if not L.ctx_path(root, n).exists() and not L.out_path(root, n).exists())
                rest = check_baseline(f"addclean_{size}_{rep}")
                obs.append({"add": clean_summary(add), "cleanup_delete": clean_summary(cleanup),
                            "files_present": present, "files_expected": len(names), "marker_sample_ok": marker_ok,
                            "search_sample_ok": search_ok, "sitemap_urls_after_add": rep_add.get("urls"),
                            "meta_routes_after_add": meta_add.get("routes"),
                            "files_absent_after_cleanup": absent, "restored": rest})
            sr["additions"] = obs
        if "deletions" in a.ops:
            reps = 2 if size <= 100 else 1
            obs = []
            for rep in range(reps):
                chunk = entries[:size]
                names = [L.route_name(e["family"], str(e["record"]["_id"]), md) for e in chunk]
                before = file_hashes(names)
                events = [{"op": "delete", "family": e["family"], "id": str(e["record"]["_id"])} for e in chunk]
                rem = run_batch(f"del_{size}_{rep}", events)
                absent = sum(1 for n in names if not L.ctx_path(root, n).exists() and not L.out_path(root, n).exists())
                db_after = L.db_row_state(root / "generated" / "search.sqlite", names[:min(10, len(names))])
                search_absent = all(v is None for v in db_after.values())
                restore_events = [{"op": "add", "family": e["family"], "id": str(e["record"]["_id"]), "record": e["record"]} for e in chunk]
                rest = run_batch(f"delrestore_{size}_{rep}", restore_events)
                after = file_hashes(names)
                hashes_restored = after == before
                rest_ok = check_baseline(f"delrestore_{size}_{rep}")
                db_restored = L.db_row_state(root / "generated" / "search.sqlite", names[:min(10, len(names))])
                search_restored = all(v is not None for v in db_restored.values())
                obs.append({"delete": clean_summary(rem), "restore_add": clean_summary(rest),
                            "files_absent": absent, "files_expected": len(names), "search_sample_absent": search_absent,
                            "all_output_hashes_restored": hashes_restored,
                            "restored": rest_ok, "search_sample_restored": search_restored})
            sr["deletions"] = obs
        if "updates" in a.ops:
            reps = 2 if size <= 100 else 1
            obs = []
            for rep in range(reps):
                chunk = entries[:size]
                names = [L.route_name(e["family"], str(e["record"]["_id"]), md) for e in chunk]
                before = file_hashes(names)
                upd_events = []
                for i, e in enumerate(chunk):
                    rec = copy.deepcopy(e["record"])
                    rec["locality"] = (str(rec.get("locality") or "") + f" UPD{size}R{rep}J{i}").strip()
                    upd_events.append({"op": "update", "family": e["family"], "id": str(e["record"]["_id"]), "record": rec})
                upd = run_batch(f"upd_{size}_{rep}", upd_events)
                sample_ok = all(f"UPD{size}R{rep}J{i}" in L.out_path(root, n).read_text(errors="replace")
                                for i, n in enumerate(names[:min(5, len(names))]))
                rev_events = [{"op": "update", "family": e["family"], "id": str(e["record"]["_id"]), "record": e["record"]} for e in chunk]
                rev = run_batch(f"updrev_{size}_{rep}", rev_events)
                after = file_hashes(names)
                obs.append({"update": clean_summary(upd), "revert": clean_summary(rev),
                            "marker_sample_ok": sample_ok, "output_hashes_restored": after == before,
                            "restored": check_baseline(f"updrev_{size}_{rep}")})
            sr["updates"] = obs
        if "mixed" in a.ops and size in (1, 10, 100, 1000):
            chunk = entries[100:100 + size]
            dels = chunk[:max(1, min(size // 4, len(chunk)))]
            adds_n = max(1, min(size // 4, len(chunk)))
            upd_n = max(1, size - len(dels) - adds_n)
            upd_chunk = chunk[len(dels):len(dels) + upd_n]
            upd_chunk = (upd_chunk * ((upd_n + len(upd_chunk) - 1) // len(upd_chunk)))[:upd_n] if upd_chunk else []
            del_names = [L.route_name(e["family"], str(e["record"]["_id"]), md) for e in dels]
            upd_names = [L.route_name(e["family"], str(e["record"]["_id"]), md) for e in upd_chunk]
            add_ids = [f"9910{size:05d}M{i:05d}" for i in range(adds_n)]
            add_names = [L.route_name("specimens", sid, md) for sid in add_ids]
            del_hashes = file_hashes(del_names + upd_names)
            events = []
            for e in dels: events.append({"op": "delete", "family": e["family"], "id": str(e["record"]["_id"])})
            for i, e in enumerate(upd_chunk):
                rec = copy.deepcopy(e["record"]); rec["locality"] = (str(rec.get("locality") or "") + f" MIX{size}J{i}").strip()
                events.append({"op": "update", "family": e["family"], "id": str(e["record"]["_id"]), "record": rec})
            for i, sid in enumerate(add_ids):
                events.append({"op": "add", "family": "specimens", "id": sid, "record": L.synth_record(base_rec, sid, f"MIX{size}A{i}")})
            mix = run_batch(f"mixed_{size}", events)
            present_add = sum(1 for n in add_names if L.ctx_path(root, n).is_file() and L.out_path(root, n).is_file())
            absent_del = sum(1 for n in del_names if not L.ctx_path(root, n).exists() and not L.out_path(root, n).exists())
            upd_ok = all(f"MIX{size}J{i}" in L.out_path(root, n).read_text(errors="replace") for i, n in enumerate(upd_names[:min(5, len(upd_names))]))
            # restore: re-add deletions, revert updates, delete additions
            revert = []
            for e in dels: revert.append({"op": "add", "family": e["family"], "id": str(e["record"]["_id"]), "record": e["record"]})
            for e in upd_chunk: revert.append({"op": "update", "family": e["family"], "id": str(e["record"]["_id"]), "record": e["record"]})
            for sid in add_ids: revert.append({"op": "delete", "family": "specimens", "id": sid})
            rev = run_batch(f"mixedrev_{size}", revert)
            restored_hashes = file_hashes(del_names + upd_names) == del_hashes
            add_absent = all(not L.ctx_path(root, n).exists() and not L.out_path(root, n).exists() for n in add_names)
            sr["mixed"] = {"events": {"update": len(upd_chunk), "add": len(add_ids), "delete": len(dels)},
                           "mixed": clean_summary(mix), "restore": clean_summary(rev),
                           "adds_present": present_add, "dels_absent": absent_del, "updates_sample_ok": upd_ok,
                           "hashes_restored": restored_hashes, "adds_absent": add_absent,
                           "restored": check_baseline(f"mixedrev_{size}")}
    res["final_baseline"] = check_baseline("final")
    res["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    L.jsave(outdir / f"{a.label}.json", res)
    print(json.dumps({"mode": md, "final_baseline": res["final_baseline"], "sizes": list(res["sizes"])}, indent=2))


if __name__ == "__main__":
    main()
