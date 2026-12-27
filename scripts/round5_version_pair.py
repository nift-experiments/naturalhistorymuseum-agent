#!/usr/bin/env python3
"""Paired v4.22 vs v4.23 Nift core comparison on the same host/fixture.

Runs ABBA full builds (VM require, 4 threads) and interleaved core operations
(no-op, status, single dirty edit, targeted build, native tracking batch add /
remove) on two clones of the same genuine prepared subset. Migration pipeline
scripts are unchanged between the two clones; only NIFT_BIN and the
template-engine config field differ.
"""
from __future__ import annotations
import argparse, json, os, re, shutil, subprocess, sys, time
from pathlib import Path


def measure(cmd, cwd, env_extra=None, timeout=7200):
    env = os.environ.copy(); env.pop('NIFT_VM_TEMPLATES', None); env.update(env_extra or {})
    tf = '/tmp/vpair-%d.time' % os.getpid()
    cg = Path('/sys/fs/cgroup') / f'nhmbench-vpair-{os.getpid()}-{time.time_ns()}'
    use_cg = False
    try:
        cg.mkdir(parents=True, exist_ok=True); use_cg = True
    except Exception:
        pass
    pre = ['sh', '-c', f'echo $$ > {cg}/cgroup.procs; exec "$@"', 'm', '/usr/bin/time', '-v', '-o', tf] if use_cg else ['/usr/bin/time', '-v', '-o', tf]
    t0 = time.perf_counter()
    p = subprocess.run(pre + cmd, cwd=cwd, env=env, text=True, capture_output=True, timeout=timeout)
    wall = round(time.perf_counter() - t0, 4)
    txt = Path(tf).read_text(errors='replace'); Path(tf).unlink(missing_ok=True)
    rec = {'cmd': cmd, 'env': env_extra or {}, 'rc': p.returncode, 'wall_s': wall,
           'stdout_tail': p.stdout[-500:], 'stderr_tail': p.stderr[-500:]}
    for k, pat in [('user_s', r'User time \(seconds\):\s*([0-9.]+)'), ('sys_s', r'System time \(seconds\):\s*([0-9.]+)'),
                   ('max_rss_kib', r'Maximum resident set size \(kbytes\):\s*(\d+)')]:
        m = re.search(pat, txt)
        if m: rec[k] = float(m.group(1)) if k.endswith('_s') else int(m.group(1))
    if use_cg:
        try: rec['cgroup_peak_mib'] = round(int((cg / 'memory.peak').read_text()) / 1048576, 2)
        except Exception: pass
    m = re.search(r'(\d+) files? built successfully', p.stdout)
    if m: rec['built'] = int(m.group(1))
    m = re.search(r'(\d+) files? rebuilt successfully', p.stdout)
    if m: rec['rebuilt'] = int(m.group(1))
    if 'up to date' in p.stdout: rec['up_to_date'] = True
    return rec


def set_cfg(root, threads):
    p = root / '.nift' / 'config.json'; d = json.loads(p.read_text()); c = d.setdefault('config', {})
    c['build-threads'] = threads; c['incremental-mode'] = 'modified'
    c.pop('template-engine', None)
    p.write_text(json.dumps(d, indent=2) + '\n')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', required=True); ap.add_argument('--workdir', required=True)
    ap.add_argument('--old-bin', required=True); ap.add_argument('--new-bin', required=True)
    ap.add_argument('--pool', required=True); ap.add_argument('--out', required=True); ap.add_argument('--threads', type=int, default=4)
    a = ap.parse_args(); work = Path(a.workdir); work.mkdir(parents=True, exist_ok=True)
    base = Path(a.base).resolve(); pool = json.loads(Path(a.pool).read_text())
    projs = {}
    for tag in ('old', 'new'):
        p = work / tag
        if p.exists(): shutil.rmtree(p)
        shutil.copytree(base, p)
        # drop any built state from the source base
        for rel in ('.nift/public', '.nift/.lock', '.nift/.unfinished'):
            q = p / rel
            if q.is_dir(): shutil.rmtree(q)
            elif q.exists(): q.unlink()
        set_cfg(p, a.threads)
        projs[tag] = p
    bins = {'old': a.old_bin, 'new': a.new_bin}
    env = {'NIFT_VM_TEMPLATES': 'require'}
    res = {'old_bin': a.old_bin, 'new_bin': a.new_bin, 'threads': a.threads, 'full_abba': [], 'ops': {'old': {}, 'new': {}}}
    order = ['old', 'new', 'new', 'old']
    for tag in order:
        r = measure([bins[tag], 'build', '--all'], projs[tag], env)
        r['variant'] = tag
        res['full_abba'].append(r)
        if r['rc'] != 0: raise SystemExit(f'full build failed {tag}: {r["stderr_tail"]}')
    sys.path.insert(0, str(base / 'scripts')); import round3_bench as rb
    # choose a specimen page/context
    specimen = next(r for r in (json.loads(l) for l in (base / 'generated' / 'routes.jsonl').open()) if r['family'] == 'specimens')
    name = specimen['id']; ctx_rel = Path('generated/data/routes') / (name + '.json'); out_rel = Path('public') / (name + '.html')
    base_rec = pool['contiguous'][0]['record']
    tpl = 'templates/record.html'
    meta = json.loads((base / 'generated' / 'prepare-meta.json').read_text())
    if meta.get('mode') == 'faithful': tpl = 'templates/record_specimen.html'
    for tag in ('old', 'new'):
        p = projs[tag]; r = {}
        # settled no-op and status
        time.sleep(2.1)
        r['noop_rounds'] = [measure([bins[tag], 'build'], p, env) for _ in range(3)]
        r['status_rounds'] = [measure([bins[tag], 'status'], p, env) for _ in range(2)]
        # single dirty edit + revert
        ctx = p / ctx_rel; orig = ctx.read_bytes(); obj = json.loads(orig); key = 'm' if 'm' in obj else 't'
        obj[key] = str(obj.get(key) or '') + ' VPAIRMARK'; ctx.write_text(json.dumps(obj, ensure_ascii=False, separators=(',', ':')))
        edit = measure([bins[tag], 'build'], p, env); edit['marker'] = 'VPAIRMARK' in (p / out_rel).read_text(errors='replace')
        r['dirty_edit'] = edit
        ctx.write_bytes(orig); measure([bins[tag], 'build'], p, env)
        # targeted build repetitions
        r['targeted'] = [measure([bins[tag], 'build', name], p, env) for _ in range(5)]
        # native tracking batch add/remove 100
        names = [f'specimens/R5VP{tag[0].upper()}{i:04d}' for i in range(100)]
        man = p / '.build' / 'pair-add.jsonl'; man.parent.mkdir(exist_ok=True)
        man.write_text('\n'.join(json.dumps({'op': 'add', 'name': n, 'title': 'T', 'template': tpl}, separators=(',', ':')) for n in names) + '\n')
        add = measure([bins[tag], 'track', '--batch', str(man)], p)
        r['track_batch_add_100'] = add
        rman = p / '.build' / 'pair-rm.jsonl'
        rman.write_text('\n'.join(json.dumps({'op': 'remove', 'name': n}, separators=(',', ':')) for n in names) + '\n')
        rem = measure([bins[tag], 'track', '--batch', str(rman)], p)
        r['track_batch_remove_100'] = rem
        # remove any content placeholders
        for n in names:
            for q in (p / 'content' / (n + '.html'), p / 'public' / (n + '.html')):
                if q.exists(): q.unlink()
        cdir = p / 'content'
        if cdir.exists():
            for d in sorted([x for x in cdir.rglob('*') if x.is_dir()], key=lambda x: len(x.parts), reverse=True):
                try: d.rmdir()
                except OSError: pass
            try: cdir.rmdir()
            except OSError: pass
        res['ops'][tag] = r
        shutil.rmtree(p, ignore_errors=True)
    Path(a.out).write_text(json.dumps(res, indent=2) + '\n')
    print(json.dumps({'full_abba': [(x['variant'], x['wall_s'], x.get('max_rss_kib'), x.get('cgroup_peak_mib')) for x in res['full_abba']],
                      'noop_new': res['ops']['new']['noop_rounds'][-1]['wall_s'], 'noop_old': res['ops']['old']['noop_rounds'][-1]['wall_s'],
                      'track_add_old': res['ops']['old']['track_batch_add_100']['wall_s'], 'track_add_new': res['ops']['new']['track_batch_add_100']['wall_s']}, indent=2))


if __name__ == '__main__':
    main()
