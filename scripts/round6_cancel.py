#!/usr/bin/env python3
"""Graceful cancellation/resume experiment for Nift v4.24 on NHM projects."""
import argparse, fcntl, gzip, hashlib, json, os, re, select, shutil, signal, struct, subprocess, sys, termios, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import round6_lib as L


def count_html(root):
    n = 0
    for dp, dns, fns in os.walk(root / "public"):
        for fn in fns:
            if fn.endswith(".html"):
                n += 1
    return n


def metadata_bytes(root):
    total = 0
    for dp, dns, fns in os.walk(root / ".nift"):
        for fn in fns:
            try: total += os.stat(os.path.join(dp, fn)).st_size
            except OSError: pass
    return total


def run_cancel_pty(binary, argv, root, fraction, baseline_s, env, timeout=14400):
    master, slave = os.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
    pid = os.fork()
    if pid == 0:
        try:
            os.setsid(); fcntl.ioctl(slave, termios.TIOCSCTTY, 0)
            os.dup2(slave, 0); os.dup2(slave, 1); os.dup2(slave, 2)
            os.close(master); os.close(slave); os.chdir(root)
            os.execve(str(binary), [str(binary), *argv], env)
        except Exception:
            pass
        os._exit(127)
    os.close(slave)
    start = time.perf_counter(); buf = bytearray(); done = total = 0
    signalled_at = exit_at = None; status = usage = None; samples = []; peak_cg = 0
    while True:
        now = time.perf_counter()
        if exit_at is None:
            got = os.wait4(pid, os.WNOHANG)
            if got[0] == pid:
                status, usage = got[1], got[2]; exit_at = now
        r, _, _ = select.select([master], [], [], 0.03)
        if r:
            try: chunk = os.read(master, 65536)
            except OSError: chunk = b""
            if chunk:
                buf.extend(chunk); text = buf.decode("utf-8", "replace")
                for m in re.finditer(r"(\d+)/(\d+)\s+(\d+)%", text):
                    d, t = int(m.group(1)), int(m.group(2))
                    if t: total = t; done = d
        if exit_at is not None:
            while True:
                r2, _, _ = select.select([master], [], [], 0.03)
                if not r2: break
                try: chunk = os.read(master, 65536)
                except OSError: break
                if not chunk: break
                buf.extend(chunk)
            break
        if now - start > timeout:
            os.kill(pid, signal.SIGKILL); got = os.wait4(pid, 0); status, usage = got[1], got[2]; exit_at = time.perf_counter(); break
        if signalled_at is None:
            threshold = max(1, int(total * fraction)) if total > 0 else None
            reached = (threshold is not None and done >= threshold) or (threshold is None and time.perf_counter() - start >= baseline_s * fraction)
            if reached:
                os.kill(pid, signal.SIGTERM); signalled_at = time.perf_counter()
    os.close(master)
    code = os.waitstatus_to_exitcode(status)
    clean = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", buf.decode("utf-8", "replace"))
    def grab(pat):
        m = re.search(pat, clean)
        return int(m.group(1)) if m else None
    return {"binary": binary.name, "args": argv, "fraction": fraction, "progress_done": done, "progress_total": total,
            "wall_ms": round((exit_at - start) * 1000, 2),
            "signal_to_exit_ms": round((exit_at - signalled_at) * 1000, 2) if signalled_at else None,
            "peak_rss_kib": usage.ru_maxrss if usage else None,
            "cpu_ms": round((usage.ru_utime + usage.ru_stime) * 1000, 2) if usage else None,
            "exit_code": code, "signaled": code < 0,
            "summary_completed": grab(r"(\d+) pages? completed"),
            "summary_remaining": grab(r"(\d+) pages? remaining"),
            "stdout_tail": clean[-1500:], "stderr_tail": ""}


def clean_output_state(root, keep_saved=False):
    pb = root / "public"; nb = root / ".nift" / "public"
    assets_bak = root / ".build" / "assets-backup"
    if not assets_bak.exists() and (pb / "assets").exists():
        assets_bak.parent.mkdir(parents=True, exist_ok=True); shutil.copytree(pb / "assets", assets_bak)
    # Delete old outputs and per-mode metadata to guarantee a clean build and
    # free inodes; on a 7.2M-page project a second full file tree would exceed
    # the Linode filesystem inode budget.
    if pb.exists(): shutil.rmtree(pb)
    if nb.exists(): shutil.rmtree(nb)
    for q in (root / ".nift" / ".lock", root / ".nift" / ".unfinished", root / ".nift" / "failed.json"):
        if q.exists(): q.unlink()
    (root / "public").mkdir()
    if assets_bak.exists(): shutil.copytree(assets_bak, root / "public" / "assets")
    else: (root / "public" / "assets").mkdir(parents=True, exist_ok=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True); ap.add_argument("--mode", required=True)
    ap.add_argument("--binary", required=True); ap.add_argument("--outdir", default="/root/out")
    ap.add_argument("--label", default="cancel")
    ap.add_argument("--fractions", nargs="*", type=float, default=[0.1, 0.5, 0.9])
    ap.add_argument("--baseline-s", type=float, default=30.0)
    ap.add_argument("--renderer", default="vm")
    ap.add_argument("--keep-saved", action="store_true")
    ap.add_argument("--sample-hashes")
    ap.add_argument("--reps-per-fraction", type=int, default=1)
    a = ap.parse_args()
    root = Path(a.project).resolve(); outdir = Path(a.outdir).resolve(); outdir.mkdir(parents=True, exist_ok=True)
    meta = L.jload(root / "generated" / "prepare-meta.json"); mo = meta.get("mode", a.mode)
    total_routes = meta.get("routes") or meta.get("records")
    env = os.environ.copy(); env.pop("NIFT_VM_TEMPLATES", None)
    env["NIFT_VM_TEMPLATES"] = "require" if a.renderer == "vm" else "0"
    env["TERM"] = "xterm-256color"
    res = {"mode": mo, "binary": a.binary, "renderer": a.renderer, "project": str(root), "expected_pages": total_routes,
           "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "points": []}
    # save/load sample hashes of the pre-cancellation complete output
    saved_sample = {}
    if a.sample_hashes:
        saved_sample = L.jload(a.sample_hashes)
    else:
        sample_names = []
        if (root / "public").exists():
            for dp, dns, fns in os.walk(root / "public"):
                for fn in fns:
                    if fn.endswith(".html"):
                        sample_names.append(Path(dp) / fn)
                        if len(sample_names) >= 40: break
                if len(sample_names) >= 40: break
            for p in sample_names:
                saved_sample[str(p.relative_to(root / "public"))] = L.sha_file(p)
    res["pre_sample_hashes"] = saved_sample
    for frac in a.fractions:
        for rep in range(a.reps_per_fraction):
            label = f"{int(frac*100)}pct_r{rep}"
            clean_output_state(root, keep_saved=a.keep_saved)
            meta_before = metadata_bytes(root)
            cancel = run_cancel_pty(Path(a.binary), ["build", "--all"], root, frac, a.baseline_s, env)
            preserved_html = count_html(root)
            meta_after = metadata_bytes(root)
            # pending metadata snapshot
            failed = root / ".nift" / "failed.json"
            failed_info = None
            if failed.exists():
                try:
                    d = json.loads(failed.read_text()); failed_info = {"failed": len(d.get("failed", []) or []), "pending": len(d.get("pending", []) or []), "bytes": failed.stat().st_size}
                except Exception as e: failed_info = {"error": str(e), "bytes": failed.stat().st_size}
            # resume with ordinary build
            resume = L.measure(f"{a.label}_{label}_resume", [a.binary, "build"], root, outdir=outdir, env={"NIFT_VM_TEMPLATES": env["NIFT_VM_TEMPLATES"]}, timeout=14400)
            resumed_built = L.built_count(resume)
            recovered_html = count_html(root)
            meta_resumed = metadata_bytes(root)
            # settle and check status/targeted
            time.sleep(2.1)
            noop = L.measure(f"{a.label}_{label}_noop", [a.binary, "build"], root, outdir=outdir, env={"NIFT_VM_TEMPLATES": env["NIFT_VM_TEMPLATES"]}, timeout=14400)
            noop["rebuilt"] = L.built_count(noop)
            status = L.measure(f"{a.label}_{label}_status", [a.binary, "status"], root, outdir=outdir, env={"NIFT_VM_TEMPLATES": env["NIFT_VM_TEMPLATES"]}, timeout=14400)
            # sample hash equivalence against pre-existing full output
            sample_ok = None; sample_checked = 0
            if saved_sample:
                ok = True
                for rel, h in saved_sample.items():
                    p = root / "public" / rel
                    if not p.exists() or L.sha_file(p) != h:
                        ok = False; break
                    sample_checked += 1
                sample_ok = ok
            point = {"label": label, "fraction": frac, "rep": rep, "cancel": cancel,
                     "preserved_html_after_cancel": preserved_html, "expected_pages": total_routes,
                     "metadata_before_bytes": meta_before, "metadata_after_cancel_bytes": meta_after,
                     "failed_state": failed_info,
                     "resume": resume, "resume_built": resumed_built,
                     "recovered_html": recovered_html, "metadata_after_resume_bytes": meta_resumed,
                     "completed_preserved": (cancel.get("summary_completed") or cancel.get("progress_done") or preserved_html),
                     "pending_expected": max(0, total_routes - (cancel.get("summary_completed") or cancel.get("progress_done") or preserved_html)),
                     "unnecessary_rebuilds": (resumed_built - max(0, total_routes - (cancel.get("summary_completed") or cancel.get("progress_done") or preserved_html))) if resumed_built is not None else None,
                     "settled_noop": {"wall_s": noop.get("wall_s"), "rebuilt": noop.get("rebuilt"), "max_rss_kib": noop.get("max_rss_kib")},
                     "status": {"wall_s": status.get("wall_s"), "rc": status.get("rc")},
                     "sample_hash_restored": sample_ok, "sample_hash_checked": sample_checked,
                     "output_count_complete": recovered_html >= (total_routes or 0)}
            res["points"].append(point)
            L.jsave(outdir / f"{a.label}.json", res)
            print(json.dumps({"label": label, "cancel_wall": cancel.get("wall_ms"), "sig_exit_ms": cancel.get("signal_to_exit_ms"),
                              "progress": [cancel.get("progress_done"), cancel.get("progress_total")], "preserved_html": preserved_html,
                              "resumed_built": resumed_built, "recovered_html": recovered_html,
                              "metadata": [meta_before, meta_after, meta_resumed], "resume_wall_s": resume.get("wall_s"),
                              "noop_s": noop.get("wall_s"), "sample_ok": sample_ok}, indent=2), flush=True)
    # clean saved copy unless requested
    if not a.keep_saved:
        for q in (root / "public.saved", root / ".nift" / "public.saved"):
            if q.exists(): shutil.rmtree(q, ignore_errors=True)
    res["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    L.jsave(outdir / f"{a.label}.json", res)


if __name__ == "__main__":
    main()
