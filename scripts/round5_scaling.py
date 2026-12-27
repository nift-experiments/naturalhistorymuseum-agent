#!/usr/bin/env python3
"""Round-five v4.23 thread/worker scaling on a genuine prepared project subset.

For each requested build-threads value (and renderer) this clones a clean
prepared project, runs a full build, settled no-op, global single-page edit,
shared-template rebuild, and a complete-pipeline 100-record add/remove batch.
Peak RSS and elapsed/CPU times are captured per operation.
"""
from __future__ import annotations
import argparse, json, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path


def set_config(root, key, val):
    p = root / '.nift' / 'config.json'; d = json.loads(p.read_text()); d.setdefault('config', {})[key] = val
    p.write_text(json.dumps(d, indent=2) + '\n')


def measure(cmd, cwd, env_extra=None, timeout=14400, cgroup=True):
    env = os.environ.copy(); env.pop('NIFT_VM_TEMPLATES', None); env.update(env_extra or {})
    tf = tempfile.NamedTemporaryFile(delete=False); tf.close(); tp = Path(tf.name)
    cg = None
    if cgroup and Path('/sys/fs/cgroup/cgroup.controllers').exists():
        cg = Path('/sys/fs/cgroup') / f'nhmbench-scaling-{os.getpid()}-{time.time_ns()}'
        cg.mkdir(parents=True, exist_ok=True)
        full = ['sh', '-c', f'echo $$ > {cg}/cgroup.procs; exec "$@"', 'm', '/usr/bin/time', '-v', '-o', str(tp), *cmd]
    else:
        full = ['/usr/bin/time', '-v', '-o', str(tp), *cmd]
    t0 = time.perf_counter()
    p = subprocess.run(full, cwd=cwd, env=env, text=True, capture_output=True, timeout=timeout)
    wall = round(time.perf_counter() - t0, 4)
    txt = tp.read_text(errors='replace'); tp.unlink(missing_ok=True)
    rec = {'cmd': cmd, 'env': env_extra or {}, 'rc': p.returncode, 'wall_s': wall,
           'stdout_tail': p.stdout[-500:], 'stderr_tail': p.stderr[-500:]}
    for k, pat in [('user_s', r'User time \(seconds\):\s*([0-9.]+)'), ('sys_s', r'System time \(seconds\):\s*([0-9.]+)'),
                   ('max_rss_kib', r'Maximum resident set size \(kbytes\):\s*(\d+)')]:
        m = re.search(pat, txt)
        if m: rec[k] = float(m.group(1)) if k.endswith('_s') else int(m.group(1))
    if cg:
        try: rec['cgroup_peak_mib'] = round(int((cg / 'memory.peak').read_text()) / 1048576, 2); rec['cgroup_path'] = str(cg)
        except Exception: pass
    m = re.search(r'(\d+) files? rebuilt successfully', p.stdout)
    if m: rec['rebuilt'] = int(m.group(1))
    if 'up to date' in p.stdout: rec['up_to_date'] = True; rec['rebuilt'] = 0
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', required=True); ap.add_argument('--workdir', required=True); ap.add_argument('--nift-bin', required=True)
    ap.add_argument('--pool', required=True); ap.add_argument('--out', required=True)
    ap.add_argument('--threads', nargs='*', type=int, default=[1, 2, 4, 6]); ap.add_argument('--renderers', nargs='*', default=['vm'])
    ap.add_argument('--batch', type=int, default=100); ap.add_argument('--keep', action='store_true')
    a = ap.parse_args(); work = Path(a.workdir); work.mkdir(parents=True, exist_ok=True)
    base = Path(a.base).resolve(); pool = json.loads(Path(a.pool).read_text())
    sys.path.insert(0, str(base / 'scripts'))
    import round3_bench as rb
    results = {}
    for renderer in a.renderers:
        results[renderer] = {}
        for th in a.threads:
            label = f'{renderer}_t{th}'; proj = work / label
            if proj.exists(): shutil.rmtree(proj)
            tcopy = time.perf_counter(); shutil.copytree(base, proj)
            copy_s = round(time.perf_counter() - tcopy, 3)
            set_config(proj, 'template-engine', 'legacy' if renderer == 'legacy' else 'vm-strict')
            set_config(proj, 'build-threads', th); set_config(proj, 'incremental-mode', 'modified')
            r = {'threads': th, 'renderer': renderer, 'clone_seconds': copy_s}
            try:
                r['full'] = measure([a.nift_bin, 'build', '--all'], proj)
                if r['full']['rc'] != 0: raise RuntimeError('full build failed ' + r['full']['stderr_tail'])
                # settle
                measure([a.nift_bin, 'build'], proj, cgroup=False); time.sleep(0.2)
                r['noop_settled'] = measure([a.nift_bin, 'build'], proj)
                r['status'] = measure([a.nift_bin, 'status'], proj)
                # global single-page edit
                rb.ROOT = proj; rb.GEN = proj / 'generated'; rb.PUBLIC = proj / 'public'; rb.STATE = rb.GEN / 'incremental-state.json'
                rb.WORK = proj / '.build' / 'r5s'; rb.EVENTS_DIR = rb.WORK / 'events'; rb.TIMES_DIR = rb.WORK / 'times'; rb.NIFT_BIN = a.nift_bin
                entry = pool['contiguous'][0] if pool.get('contiguous') else pool['random'][0]
                rid = str(entry['record']['_id']); fam = entry['family']; name = rb.route_name(fam, rid, rb.mode())
                ctx = rb.GEN / 'data' / 'routes' / (name + '.json')
                raw = ctx.read_bytes(); obj = json.loads(raw); key = 'm' if 'm' in obj else 't'
                obj[key] = str(obj.get(key) or '') + ' R5SCALEDIRTY'; ctx.write_text(json.dumps(obj, ensure_ascii=False, separators=(',', ':')))
                r['global_single_edit'] = measure([a.nift_bin, 'build'], proj)
                r['global_single_edit']['marker'] = 'R5SCALEDIRTY' in rb.out_path(name).read_text(errors='replace')
                ctx.write_bytes(raw); measure([a.nift_bin, 'build'], proj, cgroup=False)
                # shared template rebuild: edit a partial used by record templates
                tpl = proj / 'templates' / 'partials' / 'head.html'
                if not tpl.exists(): tpl = next(p for p in sorted((proj / 'templates').rglob('*.html')) if isinstance(p, Path))
                tb = tpl.read_bytes(); tst = tpl.stat(); marker = 'R5SCALETPL'
                try:
                    tpl.write_bytes(tb + f'\n<!-- {marker} -->\n'.encode())
                    r['shared_template_rebuild'] = measure([a.nift_bin, 'build'], proj)
                    sample = proj / 'public' / 'index.html'
                    r['shared_template_rebuild']['marker'] = (marker in sample.read_text(errors='replace')) if sample.exists() else None
                finally:
                    tpl.write_bytes(tb); os.utime(tpl, ns=(tst.st_atime_ns, tst.st_mtime_ns))
                measure([a.nift_bin, 'build'], proj, cgroup=False)
                # complete-pipeline batch add/remove (Nift affected build scales with threads)
                base_rec = pool['contiguous'][0]['record']; batch = a.batch
                tag = f'S{th}T'
                evs = []
                ids = []
                for i in range(batch):
                    sid = f'9907{tag[:2].encode().hex()}{i:05d}'
                    # keep ids simple/deterministic
                    sid = f'9907{abs(hash(tag)) % 100:02d}{i:05d}'
                    ids.append(sid)
                    evs.append({'op': 'add', 'family': 'specimens', 'id': sid, 'record': rb.synth_record(base_rec, sid, f'R5{batch}{i:05d}')})
                # reset rb state for this project (shared fingerprint includes new config)
                rb.reset_state()
                add = rb.run_pipeline(evs, f'scale-add-t{th}', nift_bin=a.nift_bin)
                r['batch_add'] = {'outer_wall_s': add['outer_wall_s'], 'stage_seconds': add['stage_seconds'], 'peak_rss_mib': add['peak_rss_mib'], 'strategy': add['strategy_used']}
                del_evs = [{'op': 'delete', 'family': 'specimens', 'id': i} for i in ids]
                rb.reset_state()
                rem = rb.run_pipeline(del_evs, f'scale-rem-t{th}', nift_bin=a.nift_bin)
                r['batch_remove'] = {'outer_wall_s': rem['outer_wall_s'], 'stage_seconds': rem['stage_seconds'], 'peak_rss_mib': rem['peak_rss_mib'], 'strategy': rem['strategy_used']}
            finally:
                if not a.keep:
                    shutil.rmtree(proj, ignore_errors=True)
            results[renderer][str(th)] = r
            Path(a.out).write_text(json.dumps({'base': str(base), 'results': results}, indent=2) + '\n')
            print(label, 'full', r.get('full', {}).get('wall_s'), 'noop', r.get('noop_settled', {}).get('wall_s'),
                  'edit', r.get('global_single_edit', {}).get('wall_s'), 'tpl', r.get('shared_template_rebuild', {}).get('wall_s'),
                  'add', r.get('batch_add', {}).get('outer_wall_s'), 'rem', r.get('batch_remove', {}).get('outer_wall_s'), flush=True)


if __name__ == '__main__':
    main()
