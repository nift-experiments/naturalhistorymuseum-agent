#!/usr/bin/env python3
"""Full-corpus graceful cancellation/recovery measurement for Nift v4.24 NHM projects."""
import argparse, fcntl, hashlib, json, os, re, select, shutil, signal, struct, subprocess, sys, termios, time, uuid
from pathlib import Path

PKGS = {"specimens": ("collection-specimens", "05ff2255-c38a-40c9-b657-4ccb55ab2feb"),
        "indexlots": ("collection-indexlots", "bb909597-dedf-427d-8c04-4c02b3a24db3"),
        "artefacts": ("collection-artefacts", "ec61d82a-748d-4b53-8e99-3e708e76bc4d")}
MEASURE = str(Path(__file__).resolve().parent / "round6_measure.py")


def jload(p):
    return json.loads(Path(p).read_text())


def jsave(p, obj):
    p = Path(p); p.parent.mkdir(parents=True, exist_ok=True); p.write_text(json.dumps(obj, indent=2) + "\n")


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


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


def meta_sizes(root):
    out = {}
    for p in (root / ".nift").rglob("*"):
        if p.is_file() and p.name in (
            "tracked.json", "tracked-cache.bin", "tracking-index.bin", "tracked-overlay.bin",
            "tracking-wal.bin", "page-cache.bin", "page-cache-delta.bin", "sidecar-cache.bin",
            "tracked-validation.bin", "authoritative-fast.bin", "dir-snapshot.bin",
            "failed.json", ".unfinished"):
            try: out[str(p.relative_to(root))] = p.stat().st_size
            except OSError: pass
    for rel in ("generated/routes.jsonl", "generated/routes-overlay.jsonl", "generated/search.sqlite"):
        p = root / rel; out[rel] = p.stat().st_size if p.exists() else None
    return out


def read_vmstat():
    d = {}
    try:
        for line in Path('/proc/vmstat').read_text().splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[0] in ('pswpin', 'pswpout', 'pgmajfault', 'pgfault'):
                d[parts[0]] = int(parts[1])
    except Exception: pass
    return d


def read_pressure(path='/proc/pressure/memory'):
    out = {}
    try:
        for line in Path(path).read_text().splitlines():
            parts = line.split()
            if not parts: continue
            out[parts[0]] = {x.split('=', 1)[0]: float(x.split('=', 1)[1]) for x in parts[1:] if '=' in x}
    except Exception: pass
    return out


def cgroup_create(label):
    base = Path('/sys/fs/cgroup')
    if not (base / 'cgroup.controllers').exists(): return None
    p = base / f'nhm-rec8-{label[:20]}-{uuid.uuid4().hex[:8]}'
    try:
        p.mkdir(); (p / 'memory.max').write_text('max'); return p
    except Exception:
        return None


def cgroup_read(p):
    out = {}
    try:
        for line in (p / 'memory.stat').read_text().splitlines():
            parts = line.split()
            if len(parts) == 2: out[parts[0]] = int(parts[1])
        out['memory.current'] = int((p / 'memory.current').read_text())
        try: out['swap.current'] = int((p / 'memory.swap.current').read_text())
        except Exception: out['swap.current'] = 0
        try:
            out['events'] = {line.split()[0]: int(line.split()[1]) for line in (p / 'memory.events').read_text().splitlines() if len(line.split()) == 2}
        except Exception: pass
        try:
            out['pressure'] = read_pressure(p / 'memory.pressure')
        except Exception: pass
    except Exception:
        pass
    return out


def run_measured(label, cmd, root, env, outdir, timeout=14400):
    outp = Path(outdir) / f'{label}.json'
    args = [sys.executable, MEASURE, '--label', label, '--out', str(outp), '--cwd', str(root)]
    for k, v in (env or {}).items():
        args += ['--env', f'{k}={v}']
    args += ['--', *[str(x) for x in cmd]]
    t0 = time.perf_counter()
    p = subprocess.run(args, text=True, capture_output=True, timeout=timeout)
    rec = {}
    if outp.exists():
        try: rec = jload(outp)
        except Exception: rec = {}
    rec['measure_rc'] = p.returncode
    rec['outer_wall_s'] = round(time.perf_counter() - t0, 4)
    if p.stderr: rec['measure_stderr_tail'] = p.stderr[-1000:]
    return rec


def built_count(rec):
    txt = (rec.get('stdout_tail') or '') + '\n' + (rec.get('log_tail') or '')
    if 'up to date' in txt: return 0
    for pat in (r'(\d+) files? rebuilt successfully', r'(\d+) files? built successfully'):
        m = re.search(pat, txt)
        if m: return int(m.group(1))
    return None


def run_cancel_pty(binary, argv, root, fraction, env, label, timeout=14400):
    cg = cgroup_create(label)
    master, slave = os.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
    vm_before = read_vmstat(); pressure_before = read_pressure()
    mem_before = {k: v for k, v in (l.split(':', 1) for l in Path('/proc/meminfo').read_text().splitlines())}
    pid = os.fork()
    if pid == 0:
        try:
            os.setsid(); fcntl.ioctl(slave, termios.TIOCSCTTY, 0)
            os.dup2(slave, 0); os.dup2(slave, 1); os.dup2(slave, 2)
            os.close(master); os.close(slave); os.chdir(root)
            if cg is not None:
                try: (cg / 'cgroup.procs').write_text(str(os.getpid()))
                except Exception: pass
            os.execve(str(binary), [str(binary), *argv], env)
        except Exception:
            pass
        os._exit(127)
    os.close(slave)
    if cg is not None:
        try: (cg / 'cgroup.procs').write_text(str(pid))
        except Exception: pass
    start = time.perf_counter(); buf = bytearray(); done = total = 0
    signalled_at = exit_at = None; status = usage = None; samples = []; last_cg = None
    while True:
        now = time.perf_counter()
        if exit_at is None:
            got = os.wait4(pid, os.WNOHANG)
            if got[0] == pid:
                status, usage = got[1], got[2]; exit_at = now
        if cg is not None:
            st = cgroup_read(cg)
            if st:
                last_cg = st
                samples.append(st)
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
        if signalled_at is None and total > 0 and done >= max(1, int(total * fraction)):
            os.kill(pid, signal.SIGTERM); signalled_at = time.perf_counter()
    if cg is not None:
        st = cgroup_read(cg)
        if st: last_cg = st
    os.close(master)
    vm_after = read_vmstat(); pressure_after = read_pressure()
    mem_after = {k: v for k, v in (l.split(':', 1) for l in Path('/proc/meminfo').read_text().splitlines())}
    code = os.waitstatus_to_exitcode(status)
    clean = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", buf.decode("utf-8", "replace"))
    def grab(pat):
        m = re.search(pat, clean)
        return int(m.group(1)) if m else None
    rec = {"binary": Path(binary).name, "args": argv, "fraction": fraction, "progress_done": done, "progress_total": total,
           "wall_ms": round((exit_at - start) * 1000, 2),
           "signal_to_exit_ms": round((exit_at - signalled_at) * 1000, 2) if signalled_at else None,
           "peak_rss_kib": usage.ru_maxrss if usage else None,
           "cpu_ms": round((usage.ru_utime + usage.ru_stime) * 1000, 2) if usage else None,
           "exit_code": code, "signaled": code < 0,
           "summary_completed": grab(r"(\d+) pages? completed"),
           "summary_remaining": grab(r"(\d+) pages? remaining"),
           "vmstat_before": vm_before, "vmstat_after": vm_after,
           "vmstat_delta": {k: (vm_after.get(k, 0) - vm_before.get(k, 0)) for k in sorted(set(vm_before) | set(vm_after))},
           "system_memory_pressure_before": pressure_before, "system_memory_pressure_after": pressure_after,
           "meminfo_before": {k.strip(): v.strip() for k, v in mem_before.items() if k.strip() in ('MemTotal','MemAvailable','Cached','Dirty','Writeback','SwapTotal','SwapFree')},
           "meminfo_after": {k.strip(): v.strip() for k, v in mem_after.items() if k.strip() in ('MemTotal','MemAvailable','Cached','Dirty','Writeback','SwapTotal','SwapFree')},
           "stdout_tail": clean[-1500:], "stderr_tail": ""}
    if last_cg:
        rec['cg_memory_events'] = last_cg.get('events', {})
        rec['cg_memory_pressure'] = last_cg.get('pressure', {})
    if samples:
        rec['cg_peak_current_mib'] = round(max(s.get('memory.current', 0) for s in samples) / 1048576, 2)
        rec['cg_peak_anon_mib'] = round(max(s.get('anon', 0) for s in samples) / 1048576, 2)
        rec['cg_peak_file_mib'] = round(max(s.get('file', 0) for s in samples) / 1048576, 2)
        rec['cg_peak_swap_mib'] = round(max(s.get('swap.current', 0) for s in samples) / 1048576, 2)
        rec['cg_samples'] = len(samples)
    if cg is not None:
        try: shutil.rmtree(cg, ignore_errors=True)
        except Exception: pass
    return rec


def clean_output_state(root):
    pb = root / "public"; nb = root / ".nift" / "public"
    assets_bak = root / ".build" / "assets-backup"
    if not assets_bak.exists() and (pb / "assets").exists():
        assets_bak.parent.mkdir(parents=True, exist_ok=True); shutil.copytree(pb / "assets", assets_bak)
    if pb.exists(): shutil.rmtree(pb)
    if nb.exists(): shutil.rmtree(nb)
    for q in (root / ".nift" / ".lock", root / ".nift" / ".unfinished", root / ".nift" / "failed.json"):
        if q.exists(): q.unlink()
    (root / "public").mkdir()
    if assets_bak.exists(): shutil.copytree(assets_bak, root / "public" / "assets")
    else: (root / "public" / "assets").mkdir(parents=True, exist_ok=True)


def first_specimen_target(root, mode):
    base = root / "generated" / "data" / "routes"
    if mode == "agent":
        d = base / "specimens"
        for e in os.scandir(d):
            if e.name.endswith(".json"): return "specimens/" + e.name[:-5]
    pkg, res = PKGS["specimens"]
    d = base / "dataset" / pkg / "resource" / res / "record"
    for e in os.scandir(d):
        if e.name.endswith(".json"):
            return f"dataset/{pkg}/resource/{res}/record/{e.name[:-5]}"
    raise RuntimeError("no specimen target")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True); ap.add_argument("--mode", default="faithful")
    ap.add_argument("--binary", required=True); ap.add_argument("--outdir", default="/root/out")
    ap.add_argument("--label", default="rec8_faithful_full")
    ap.add_argument("--fractions", nargs="*", type=float, default=[0.5, 0.1, 0.9])
    ap.add_argument("--renderer", default="vm")
    ap.add_argument("--sample-hashes")
    ap.add_argument("--target-reps", type=int, default=3)
    ap.add_argument("--noop-reps", type=int, default=2)
    a = ap.parse_args()
    root = Path(a.project).resolve(); outdir = Path(a.outdir).resolve(); outdir.mkdir(parents=True, exist_ok=True)
    meta = jload(root / "generated" / "prepare-meta.json"); mo = meta.get("mode", a.mode)
    total_routes = meta.get("routes") or meta.get("records")
    env = {"NIFT_VM_TEMPLATES": "require" if a.renderer == "vm" else "0"}
    baseline = jload(a.sample_hashes) if a.sample_hashes else {}
    target = first_specimen_target(root, mo)
    res = {"mode": mo, "binary": a.binary, "renderer": a.renderer, "project": str(root),
           "expected_pages": total_routes, "worker_target": target,
           "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "points": [],
           "baseline_sample_hashes": len(baseline), "pre_metadata": meta_sizes(root)}
    for frac in a.fractions:
        label = f"{int(frac*100)}pct_r0"
        clean_output_state(root)
        meta_before = metadata_bytes(root); sizes_before = meta_sizes(root)
        cancel = run_cancel_pty(Path(a.binary), ["build", "--all"], root, frac, env, f"{a.label}_{label}")
        preserved_html = count_html(root)
        meta_after = metadata_bytes(root); sizes_after = meta_sizes(root)
        resume_rec = run_measured(f"{a.label}_{label}_resume", [a.binary, "build"], root, env, outdir, timeout=14400)
        resumed_built = built_count(resume_rec)
        recovered_html = count_html(root)
        meta_resumed = metadata_bytes(root); sizes_resumed = meta_sizes(root)
        time.sleep(2.1)
        noops = []
        for i in range(a.noop_reps):
            n = run_measured(f"{a.label}_{label}_noop_{i}", [a.binary, "build"], root, env, outdir, timeout=14400)
            n["rebuilt"] = built_count(n); noops.append(n)
        status = run_measured(f"{a.label}_{label}_status", [a.binary, "status"], root, env, outdir, timeout=14400)
        targets = []
        for i in range(a.target_reps):
            t = run_measured(f"{a.label}_{label}_target_{i}", [a.binary, "build", target], root, env, outdir, timeout=14400)
            t["rebuilt"] = built_count(t); targets.append(t)
        sample_ok = None; sample_checked = 0; sample_mismatch = []
        if baseline:
            ok = True
            for rel, h in baseline.items():
                p = root / "public" / rel
                if not p.exists() or sha_file(p) != h:
                    ok = False; sample_mismatch.append(rel)
                    if len(sample_mismatch) >= 5: break
                sample_checked += 1
            sample_ok = ok
        completed = cancel.get("summary_completed") or cancel.get("progress_done") or preserved_html
        pending = max(0, total_routes - completed)
        unnec = (resumed_built - pending) if resumed_built is not None else None
        point = {"label": label, "fraction": frac, "cancel": cancel,
                 "preserved_html_after_cancel": preserved_html, "expected_pages": total_routes,
                 "metadata_before_bytes": meta_before, "metadata_after_cancel_bytes": meta_after,
                 "metadata_after_resume_bytes": meta_resumed,
                 "meta_sizes_before": sizes_before, "meta_sizes_after_cancel": sizes_after,
                 "meta_sizes_after_resume": sizes_resumed,
                 "resume": resume_rec, "resume_built": resumed_built,
                 "recovered_html": recovered_html,
                 "completed_preserved": completed, "pending_expected": pending,
                 "unnecessary_rebuilds": unnec,
                 "settled_noops": [{"label": n.get("label"), "wall_s": n.get("wall_s"), "rebuilt": n.get("rebuilt"),
                                    "max_rss_kib": n.get("max_rss_kib"), "cg_peak_anon_mib": n.get("cg_peak_anon_mib"),
                                    "cg_peak_file_mib": n.get("cg_peak_file_mib"), "cg_peak_swap_mib": n.get("cg_peak_swap_mib")} for n in noops],
                 "status": {"wall_s": status.get("wall_s"), "rc": status.get("rc"), "stdout_tail": (status.get("stdout_tail") or "")[-300:]},
                 "targeted": [{"label": t.get("label"), "wall_ms": round((t.get("wall_s") or 0)*1000, 2), "rss_kib": t.get("max_rss_kib"),
                               "rc": t.get("rc"), "rebuilt": t.get("rebuilt"), "stdout_tail": (t.get("stdout_tail") or "")[-160:]} for t in targets],
                 "sample_hash_restored": sample_ok, "sample_hash_checked": sample_checked, "sample_hash_mismatches": sample_mismatch,
                 "output_count_complete": recovered_html >= (total_routes or 0),
                 "resume_succeeded": resume_rec.get("rc") == 0}
        res["points"].append(point)
        jsave(outdir / f"{a.label}.json", res)
        print(json.dumps({"label": label, "sig_exit_ms": cancel.get("signal_to_exit_ms"), "progress": [cancel.get("progress_done"), cancel.get("progress_total")],
                          "preserved_html": preserved_html, "resume_rc": resume_rec.get("rc"), "resume_wall_s": resume_rec.get("wall_s"),
                          "resume_rss_kib": resume_rec.get("max_rss_kib"), "resume_anon_mib": resume_rec.get("cg_peak_anon_mib"),
                          "resume_file_mib": resume_rec.get("cg_peak_file_mib"), "resume_swap_mib": resume_rec.get("cg_peak_swap_mib"),
                          "resume_events": resume_rec.get("cg_memory_events"), "resume_pressure": resume_rec.get("cg_memory_pressure"),
                          "recovered_html": recovered_html, "resumed_built": resumed_built, "unnec": unnec,
                          "noop_s": [n.get("wall_s") for n in noops], "target_ms": [round((t.get("wall_s") or 0)*1000, 2) for t in targets],
                          "sample_ok": sample_ok}, indent=2), flush=True)
        if resume_rec.get("rc") != 0:
            res["stopped_on_failure"] = label
            res["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            jsave(outdir / f"{a.label}.json", res)
            return 2
    res["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    jsave(outdir / f"{a.label}.json", res)


if __name__ == "__main__":
    raise SystemExit(main())
