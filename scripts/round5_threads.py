#!/usr/bin/env python3
"""Round-five v4.23 thread-scaling sweep: build-threads x renderer on a prepared project.

Uses project-level `template-engine` configuration. Can prepare a genuine subset
or sweep an already-prepared full project in place (each `--all` rebuilds all
outputs). Records wall, CPU time, peak RSS and optional cgroup peak.
"""
from __future__ import annotations
import argparse, hashlib, json, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path


def measure(cmd, cwd, env_extra=None, log=None, cgroup=False):
    env = os.environ.copy(); env.pop('NIFT_VM_TEMPLATES', None); env.update(env_extra or {})
    tf = tempfile.NamedTemporaryFile(delete=False); tf.close(); tfp = Path(tf.name)
    cg = None
    if cgroup and Path('/sys/fs/cgroup/cgroup.controllers').exists():
        cg = Path('/sys/fs/cgroup') / f'nhmbench-threads-{os.getpid()}-{time.time_ns()}'
        cg.mkdir(parents=True, exist_ok=True)
        full = ['sh', '-c', f'echo $$ > {cg}/cgroup.procs; exec "$@"', 'm', '/usr/bin/time', '-v', '-o', str(tfp), *cmd]
    else:
        full = ['/usr/bin/time', '-v', '-o', str(tfp), *cmd]
    t0 = time.perf_counter()
    p = subprocess.run(full, cwd=cwd, env=env, text=True, capture_output=True)
    wall = round(time.perf_counter() - t0, 4)
    txt = tfp.read_text(errors='replace'); tfp.unlink(missing_ok=True)
    rec = {'cmd': cmd, 'env': env_extra or {}, 'rc': p.returncode, 'wall_s': wall,
           'stdout_tail': p.stdout[-600:], 'stderr_tail': p.stderr[-600:]}
    for k, pat in [('user_s', r'User time \(seconds\):\s*([0-9.]+)'), ('sys_s', r'System time \(seconds\):\s*([0-9.]+)'),
                   ('max_rss_kib', r'Maximum resident set size \(kbytes\):\s*(\d+)'), ('fs_outputs', r'File system outputs:\s*(\d+)')]:
        m = re.search(pat, txt)
        if m: rec[k] = float(m.group(1)) if k.endswith('_s') else int(m.group(1))
    if cg:
        try: rec['cgroup_peak_mib'] = round(int((cg / 'memory.peak').read_text()) / 1048576, 2); rec['cgroup_path'] = str(cg)
        except Exception: pass
    if log: Path(log).write_text(p.stdout + '\n---STDERR---\n' + p.stderr)
    return rec


def set_config(root, key, val):
    p = root / '.nift' / 'config.json'; d = json.loads(p.read_text()); d.setdefault('config', {})[key] = val
    p.write_text(json.dumps(d, indent=2) + '\n')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--repo-source'); ap.add_argument('--raw'); ap.add_argument('--workdir'); ap.add_argument('--project')
    ap.add_argument('--nift-bin', required=True); ap.add_argument('--limit', type=int, default=50000); ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--renderers', nargs='*', default=['legacy', 'vm']); ap.add_argument('--threads', nargs='*', type=int, default=[1, 2, 4, 6])
    ap.add_argument('--out', required=True); ap.add_argument('--cgroup', action='store_true')
    a = ap.parse_args()
    if a.project:
        base = Path(a.project)
    else:
        work = Path(a.workdir); work.mkdir(parents=True, exist_ok=True); base = work / 'base'
        if not (base / '.nift' / 'tracked.json').exists():
            shutil.rmtree(base, ignore_errors=True); shutil.copytree(a.repo_source, base)
            for rel in ('.nift/public', 'generated', 'public'):
                p = base / rel
                if p.exists(): shutil.rmtree(p)
            (base / 'public' / 'assets').mkdir(parents=True, exist_ok=True)
            srcpub = Path(a.repo_source) / 'public'
            for item in (srcpub / 'assets').glob('*') if (srcpub / 'assets').exists() else []:
                if item.is_file(): shutil.copy2(item, base / 'public' / 'assets' / item.name)
            (base / 'generated' / 'data' / 'routes').mkdir(parents=True, exist_ok=True); (base / '.build').mkdir(exist_ok=True)
            prep = measure([sys.executable, 'scripts/prepare.py', '--raw', a.raw, '--workers', str(a.workers), '--limit', str(a.limit)], base, cgroup=a.cgroup, log=work / 'prepare.log')
            (work / 'prepare.json').write_text(json.dumps(prep, indent=2) + '\n')
    results = {}
    for renderer in a.renderers:
        results[renderer] = {}
        set_config(base, 'template-engine', 'legacy' if renderer == 'legacy' else 'vm-strict')
        for th in a.threads:
            set_config(base, 'build-threads', th)
            log = Path(a.out).with_suffix(f'.{renderer}.t{th}.log')
            r = measure([a.nift_bin, 'build', '--all'], base, cgroup=a.cgroup, log=log)
            r['threads'] = th; r['renderer'] = renderer
            m = re.search(r'(\d+) files? built successfully', r['stdout_tail'])
            if m: r['built'] = int(m.group(1))
            results[renderer][str(th)] = r
            print(renderer, th, r['wall_s'], r.get('max_rss_kib'), r.get('cgroup_peak_mib'), flush=True)
    Path(a.out).write_text(json.dumps({'limit': a.limit, 'project': str(base), 'nift_bin': a.nift_bin, 'results': results}, indent=2) + '\n')


if __name__ == '__main__':
    main()
