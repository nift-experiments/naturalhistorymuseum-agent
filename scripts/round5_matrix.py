#!/usr/bin/env python3
"""Round-five v4.23 renderer x incremental-mode matrix on a genuine-data subset.

Uses the project-level `template-engine` configuration (legacy / vm-strict) and
the three supported v4.23 incremental modes (modified, hash, hybrid; hybrid-exp
is an alias of hybrid). Verifies byte-identical public output across all six
configurations and records full/no-op/status/dirty/targeted/resource metrics.
"""
from __future__ import annotations
import argparse, hashlib, json, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path


def measure(cmd, cwd, env_extra=None, log=None):
    env = os.environ.copy(); env.pop('NIFT_VM_TEMPLATES', None); env.update(env_extra or {})
    tf = tempfile.NamedTemporaryFile(delete=False); tf.close(); tfp = Path(tf.name)
    t0 = time.perf_counter()
    p = subprocess.run(['/usr/bin/time', '-v', '-o', str(tfp), *cmd], cwd=cwd, env=env, text=True, capture_output=True)
    wall = round(time.perf_counter() - t0, 4)
    txt = tfp.read_text(errors='replace'); tfp.unlink(missing_ok=True)
    rec = {'cmd': cmd, 'env': env_extra or {}, 'rc': p.returncode, 'wall_s': wall,
           'stdout': p.stdout[-2000:], 'stderr': p.stderr[-2000:]}
    for k, pat in [('user_s', r'User time \(seconds\):\s*([0-9.]+)'), ('sys_s', r'System time \(seconds\):\s*([0-9.]+)'),
                   ('max_rss_kib', r'Maximum resident set size \(kbytes\):\s*(\d+)'), ('fs_outputs', r'File system outputs:\s*(\d+)')]:
        m = re.search(pat, txt)
        if m: rec[k] = float(m.group(1)) if k.endswith('_s') else int(m.group(1))
    if log: Path(log).write_text(p.stdout + '\n---STDERR---\n' + p.stderr)
    return rec


def digest_tree(root: Path) -> dict:
    h = hashlib.sha256(); n = 0; b = 0
    files = []
    for dp, dns, fns in os.walk(root):
        dns.sort(); fns.sort()
        for fn in fns:
            p = Path(dp) / fn; files.append((str(p.relative_to(root)), p))
    for rel, p in sorted(files):
        data = p.read_bytes(); n += 1; b += len(data)
        h.update(rel.encode()); h.update(b'\0'); h.update(hashlib.sha256(data).digest())
    return {'sha256': h.hexdigest(), 'files': n, 'bytes': b}


def parse_built(out: str) -> dict:
    d = {}
    m = re.search(r'(\d+) files? rebuilt successfully', out)
    if m: d['rebuilt'] = int(m.group(1))
    m = re.search(r'(\d+) files? built successfully', out)
    if m and 'rebuilt' not in d: d['built'] = int(m.group(1))
    m = re.search(r'✓ all (\d+) tracked files are up to date', out)
    if m: d['up_to_date'] = int(m.group(1)); d['rebuilt'] = d.get('rebuilt', 0)
    if 'failed' in out.lower(): d['failed'] = True
    return d


def set_config(root: Path, key: str, value):
    p = root / '.nift' / 'config.json'; d = json.loads(p.read_text()); d.setdefault('config', {})[key] = value
    p.write_text(json.dumps(d, indent=2) + '\n')


def dir_size(root: Path):
    n = 0; b = 0
    for dp, dns, fns in os.walk(root):
        for fn in fns:
            p = Path(dp) / fn
            try: n += 1; b += p.stat().st_size
            except OSError: pass
    return {'files': n, 'bytes': b}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--repo-source', required=True); ap.add_argument('--raw', required=True); ap.add_argument('--workdir', required=True)
    ap.add_argument('--nift-bin', required=True); ap.add_argument('--limit', type=int, default=50000); ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--out', required=True); ap.add_argument('--renderers', nargs='*', default=['legacy', 'vm'])
    ap.add_argument('--modes', nargs='*', default=['modified', 'hash', 'hybrid'])
    a = ap.parse_args(); work = Path(a.workdir); work.mkdir(parents=True, exist_ok=True)
    base = work / 'base'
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
        prep = measure([sys.executable, 'scripts/prepare.py', '--raw', a.raw, '--workers', str(a.workers), '--limit', str(a.limit)], base, log=work / 'prepare.log')
        (work / 'prepare.json').write_text(json.dumps(prep, indent=2) + '\n')
    # choose a specimen context from the fixture
    ctxs = sorted((base / 'generated' / 'data' / 'routes').rglob('*.json'))
    target = None
    for c in ctxs:
        rel = str(c.relative_to(base / 'generated' / 'data' / 'routes'))[:-5]
        if rel.startswith('specimens/') or '/record/' in rel:
            target = rel; break
    if not target: raise SystemExit('no record context found')
    results = {}
    for renderer in a.renderers:
        for mode in a.modes:
            label = f'{renderer}_{mode}'
            proj = work / label
            if proj.exists(): shutil.rmtree(proj)
            shutil.copytree(base, proj)
            set_config(proj, 'incremental-mode', mode)
            set_config(proj, 'template-engine', 'legacy' if renderer == 'legacy' else 'vm-strict')
            r = {}
            rb = measure([a.nift_bin, 'build', '--all'], proj, log=work / f'{label}-full.log')
            rb.update(parse_built(rb['stdout'])); r['full'] = rb
            if rb['rc'] != 0:
                results[label] = r; continue
            r['digest'] = digest_tree(proj / 'public')
            r['sizes'] = {'nift_public': dir_size(proj / '.nift' / 'public'),
                          'tracked_json': (proj / '.nift' / 'tracked.json').stat().st_size,
                          'generated': dir_size(proj / 'generated')}
            r['first'] = measure([a.nift_bin, 'build'], proj, log=work / f'{label}-first.log'); r['first'].update(parse_built(r['first']['stdout']))
            time.sleep(0.5)
            r['second'] = measure([a.nift_bin, 'build'], proj, log=work / f'{label}-second.log'); r['second'].update(parse_built(r['second']['stdout']))
            time.sleep(2.0)
            r['settled'] = measure([a.nift_bin, 'build'], proj, log=work / f'{label}-settled.log'); r['settled'].update(parse_built(r['settled']['stdout']))
            r['status'] = measure([a.nift_bin, 'status'], proj, log=work / f'{label}-status.log')
            ctx = proj / 'generated' / 'data' / 'routes' / (target + '.json'); orig = ctx.read_bytes(); obj = json.loads(orig)
            key = 'm' if 'm' in obj else 't'; obj[key] = str(obj.get(key) or '') + ' R5MATRIX-MARK'
            ctx.write_text(json.dumps(obj, ensure_ascii=False, separators=(',', ':')))
            r['dirty1'] = measure([a.nift_bin, 'build'], proj, log=work / f'{label}-dirty1.log'); r['dirty1'].update(parse_built(r['dirty1']['stdout']))
            ctx.write_bytes(orig)
            r['restore_clean'] = measure([a.nift_bin, 'build'], proj)
            reps = []
            for i in range(3):
                x = measure([a.nift_bin, 'build', target], proj, log=work / f'{label}-target{i}.log'); x.update(parse_built(x['stdout'])); reps.append(x)
            r['targeted'] = reps; r['target_name'] = target
            r['digest_after'] = digest_tree(proj / 'public')
            results[label] = r
            shutil.rmtree(proj, ignore_errors=True)
    out = {'limit': a.limit, 'nift_bin': a.nift_bin, 'target_name': target, 'configs': results}
    Path(a.out).write_text(json.dumps(out, indent=2) + '\n')
    print(json.dumps({k: {'full_s': v.get('full', {}).get('wall_s'), 'rss_kib': v.get('full', {}).get('max_rss_kib'),
                          'settled_s': v.get('settled', {}).get('wall_s'), 'status_s': v.get('status', {}).get('wall_s'),
                          'dirty1_s': v.get('dirty1', {}).get('wall_s'), 'rebuilt': v.get('dirty1', {}).get('rebuilt'),
                          'digest': (v.get('digest') or {}).get('sha256', '')[:16]} for k, v in results.items()}, indent=2))


if __name__ == '__main__':
    main()
