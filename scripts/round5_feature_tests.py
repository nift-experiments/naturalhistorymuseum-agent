#!/usr/bin/env python3
"""v4.23 feature and migration-inventory correctness checks.

Covers project-level template-engine modes (legacy/vm/vm-strict), the mature
`hybrid` mode and `hybrid-exp` alias, route-inventory overlay + range-partitioned
targeted sitemap updates, deletion/re-add of genuine records, sitemap/logical
URL set equality, and explicit route-inventory compaction.
"""
from __future__ import annotations
import argparse, copy, gzip, hashlib, json, os, re, shutil, subprocess, sys, time
from pathlib import Path


def run(cmd, cwd, envx=None, ok=True):
    env = os.environ.copy(); env.pop('NIFT_VM_TEMPLATES', None); env.update(envx or {})
    p = subprocess.run(cmd, cwd=cwd, env=env, text=True, capture_output=True)
    if ok and p.returncode:
        raise RuntimeError(f'failed rc={p.returncode} {cmd}\n{p.stdout[-1500:]}\n{p.stderr[-1500:]}')
    if not ok and p.returncode == 0:
        raise RuntimeError(f'unexpected success {cmd}\n{p.stdout[-500:]}')
    return p


def digest(root: Path) -> dict:
    h = hashlib.sha256(); n = 0
    for dp, dns, fns in os.walk(root):
        dns.sort(); fns.sort()
        for fn in fns:
            p = Path(dp) / fn; rel = str(p.relative_to(root)); data = p.read_bytes(); n += 1
            h.update(rel.encode() + b'\0' + hashlib.sha256(data).digest())
    return {'sha256': h.hexdigest(), 'files': n}


def set_config(root: Path, key: str, value):
    p = root / '.nift' / 'config.json'; d = json.loads(p.read_text()); d.setdefault('config', {})[key] = value
    p.write_text(json.dumps(d, indent=2) + '\n')


def sitemap_urls(root: Path) -> list[str]:
    urls = []
    for p in sorted((root / 'public').glob('sitemap-*.xml.gz')):
        with gzip.open(p, 'rt', encoding='utf-8') as f:
            urls.extend(re.findall(r'<loc>(.*?)</loc>', f.read()))
    return urls


def logical_urls(root: Path) -> list[str]:
    sys.path.insert(0, str(root / 'scripts'))
    import route_inventory
    base = root / 'generated' / 'routes.jsonl'; ov = root / 'generated' / 'routes-overlay.jsonl'
    return ['https://data.nhm.ac.uk/' + r['id'].lstrip('/') for r in route_inventory.iter_routes(base, ov)]


def validate_parts(root: Path) -> list[str]:
    errs = []
    m = json.loads((root / 'generated' / 'sitemap-parts.json').read_text())
    parts = m['parts']
    prev = None
    for p in parts:
        path = root / 'public' / p['file']
        if not path.exists(): errs.append(f'missing part {p["file"]}'); continue
        with gzip.open(path, 'rt', encoding='utf-8') as f:
            us = re.findall(r'<loc>(.*?)</loc>', f.read())
        if len(us) != p['count']: errs.append(f'count mismatch {p["file"]}')
        if us != sorted(us): errs.append(f'unsorted {p["file"]}')
        if len(us) > 50000: errs.append(f'oversize {p["file"]}')
        if us and (us[0] != p['min'] or us[-1] != p['max']): errs.append(f'range mismatch {p["file"]}')
        if prev is not None and prev >= (us[0] if us else p['min']): errs.append(f'overlap {p["file"]}')
        if us: prev = us[-1]
    return errs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--repo-source', required=True); ap.add_argument('--raw', required=True); ap.add_argument('--workdir', required=True)
    ap.add_argument('--nift-bin', required=True); ap.add_argument('--out', required=True); ap.add_argument('--limit', type=int, default=500)
    a = ap.parse_args(); work = Path(a.workdir); shutil.rmtree(work, ignore_errors=True); work.mkdir(parents=True)
    checks = {}; errors = []
    base = work / 'fixture'; shutil.copytree(a.repo_source, base)
    for rel in ('.nift/public', '.nift/.lock', '.nift/.unfinished', 'generated', 'public'):
        p = base / rel
        if p.is_dir(): shutil.rmtree(p)
        elif p.exists(): p.unlink()
    (base / 'public' / 'assets').mkdir(parents=True, exist_ok=True)
    (base / 'generated' / 'data' / 'routes').mkdir(parents=True, exist_ok=True); (base / '.build').mkdir(exist_ok=True)
    srcpub = Path(a.repo_source) / 'public' / 'assets'
    if srcpub.exists():
        for f in srcpub.glob('*'):
            if f.is_file(): shutil.copy2(f, base / 'public' / 'assets' / f.name)
    env0 = {'NIFT_BIN': a.nift_bin, 'NIFT_INFO_PACK_THRESHOLD': '1', 'GOGC': '400'}
    run([sys.executable, 'scripts/prepare.py', '--raw', a.raw, '--workers', '2', '--limit', str(a.limit)], base, env0)
    run([sys.executable, 'scripts/build_search.py'], base, env0)
    run([sys.executable, 'scripts/build_sitemaps.py'], base, env0)
    # template-engine config: legacy vs vm-strict byte-identical
    set_config(base, 'template-engine', 'legacy')
    run([a.nift_bin, 'build', '--all'], base, env0)
    d_legacy = digest(base / 'public')
    set_config(base, 'template-engine', 'vm-strict')
    run([a.nift_bin, 'build', '--all'], base, env0)
    d_vm = digest(base / 'public')
    checks['template_engine_config'] = {'legacy': d_legacy, 'vm_strict': d_vm, 'output_equal': d_legacy == d_vm}
    if d_legacy != d_vm: errors.append('template-engine config legacy/vm-strict output mismatch')
    # unadmitted mini project: vm config falls back; vm-strict fails
    mini = work / 'mini'; mini.mkdir()
    for d in ('.nift', 'templates', 'content', 'public'): (mini / d).mkdir()
    (mini / '.nift' / 'config.json').write_text(json.dumps({'config': {'content-dir': 'content/', 'content-ext': '.html', 'output-dir': 'public/', 'output-ext': '.html', 'default-template': 'templates/template.html', 'build-threads': 1, 'incremental-mode': 'modified', 'optional-content': False}}))
    (mini / 'templates' / 'template.html').write_text("@markup('md'){# hi}\n@content")
    (mini / 'content' / 'p.html').write_text('body\n')
    (mini / '.nift' / 'tracked.json').write_text(json.dumps({'tracked': [{'name': 'p', 'title': 'P', 'template': 'templates/template.html'}]}))
    set_config(mini, 'template-engine', 'vm-strict')
    req = run([a.nift_bin, 'build', '--all'], mini, env0, ok=False)
    set_config(mini, 'template-engine', 'vm')
    fb = run([a.nift_bin, 'build', '--all'], mini, env0, ok=True)
    checks['unadmitted_template_engine'] = {'vm_strict_rc': req.returncode, 'vm_fallback_rc': fb.returncode,
                                           'diagnostic': 'unadmitted' in (req.stdout + req.stderr).lower()}
    if req.returncode == 0 or fb.returncode != 0: errors.append('unadmitted template-engine config semantics failed')
    # mature hybrid + alias: output equality, timestamp-only, timestamp-preserving same-size edit
    ctxs = sorted((base / 'generated' / 'data' / 'routes').rglob('*.json'))
    target = None
    for c in ctxs:
        rel = str(c.relative_to(base / 'generated' / 'data' / 'routes'))[:-5]
        if rel.startswith('specimens/') or '/record/' in rel:
            target = rel; break
    if not target: raise SystemExit('no specimen context')
    mode_res = {}
    base_digest = d_vm
    for mode in ('modified', 'hash', 'hybrid', 'hybrid-exp'):
        proj = work / f'mode-{mode}'; shutil.copytree(base, proj); set_config(proj, 'incremental-mode', mode)
        run([a.nift_bin, 'build', '--all'], proj, env0)
        r = {'digest_equal': digest(proj / 'public') == base_digest}
        cp = proj / 'generated' / 'data' / 'routes' / (target + '.json')
        raw = cp.read_bytes(); st = cp.stat()
        # timestamp-only touch identical content
        os.utime(cp, ns=(st.st_atime_ns, st.st_mtime_ns + 1_500_000_000)); time.sleep(0.05)
        out = run([a.nift_bin, 'build'], proj, env0).stdout
        r['touch_rebuilt'] = 0 if 'up to date' in out else int((re.search(r'(\d+) files? rebuilt', out) or [0, -1])[1])
        # timestamp-preserving same-size content edit
        obj = json.loads(raw); key = 'm' if 'm' in obj else 't'; val = str(obj.get(key) or '')
        new = json.dumps(obj, ensure_ascii=False, separators=(',', ':')).replace(val[:1], 'X' if val[:1] != 'X' else 'Y', 1).encode()
        cp.write_bytes(new); os.utime(cp, ns=(st.st_atime_ns, st.st_mtime_ns)); time.sleep(0.05)
        out = run([a.nift_bin, 'build'], proj, env0).stdout
        r['preserved_mtime_rebuilt'] = 0 if 'up to date' in out else int((re.search(r'(\d+) files? rebuilt', out) or [0, -1])[1])
        r['preserved_mtime_output_changed'] = digest(proj / 'public') != base_digest
        mode_res[mode] = r
        shutil.rmtree(proj, ignore_errors=True)
    checks['incremental_modes'] = mode_res
    if not all(v['digest_equal'] for v in mode_res.values()): errors.append('mode output digest mismatch')
    if mode_res['modified']['preserved_mtime_rebuilt'] != 0: errors.append('modified unexpectedly rebuilt preserved-mtime edit')
    if mode_res['hash']['preserved_mtime_rebuilt'] != 1 or mode_res['hybrid']['preserved_mtime_rebuilt'] != 1: errors.append('hash/hybrid missed preserved-mtime edit')
    if mode_res['hash']['touch_rebuilt'] != 0 or mode_res['hybrid']['touch_rebuilt'] != 0: errors.append('hash/hybrid rebuilt on timestamp-only touch')
    if mode_res['hybrid'] != mode_res['hybrid-exp'] and (mode_res['hybrid']['preserved_mtime_rebuilt'] != mode_res['hybrid-exp']['preserved_mtime_rebuilt']): errors.append('hybrid alias mismatch')
    # inventory + sitemap pipeline checks
    sys.path.insert(0, str(base / 'scripts')); import round3_bench as rb
    rb.ROOT = base; rb.GEN = base / 'generated'; rb.PUBLIC = base / 'public'; rb.STATE = rb.GEN / 'incremental-state.json'
    rb.WORK = base / '.build' / 'r5'; rb.EVENTS_DIR = rb.WORK / 'events'; rb.TIMES_DIR = rb.WORK / 'times'; rb.NIFT_BIN = a.nift_bin
    base_routes = rb.route_inventory_digest(); base_urls = sitemap_urls(base)
    if sorted(base_urls) != sorted(logical_urls(base)): errors.append('baseline sitemap/logical URL mismatch')
    if validate_parts(base): errors.append('baseline sitemap parts invalid: ' + '; '.join(validate_parts(base)))
    pool_path = work / 'pool.json'
    run([sys.executable, 'scripts/round3_bench.py', 'make-pool', '--raw', a.raw, '--out', str(pool_path), '--contiguous', '10', '--random-n', '10'], base, env0)
    pool = json.loads(pool_path.read_text()); rec0 = pool['contiguous'][0]['record']
    sid = '9900550001'; marker = 'R5PIPEMARK'; ev_add = {'op': 'add', 'family': 'specimens', 'id': sid, 'record': rb.synth_record(rec0, sid, marker)}
    rb.reset_state(); ra = rb.run_pipeline([ev_add], 'r5-add', nift_bin=a.nift_bin)
    name = rb.route_name('specimens', sid, rb.mode())
    new_urls = sitemap_urls(base); logical = logical_urls(base)
    checks['pipeline_add'] = {'strategy': ra['strategy_used'], 'output': rb.out_path(name).is_file(), 'marker': marker in rb.out_path(name).read_text(errors='replace'),
                              'search': bool(rb.db_rows(rb.db_connect_ro(), [name]).get(name)), 'sitemap_count': len(new_urls),
                              'sitemap_matches_logical': sorted(new_urls) == sorted(logical), 'parts_errors': validate_parts(base)}
    if not all([checks['pipeline_add']['output'], checks['pipeline_add']['marker'], checks['pipeline_add']['search'], checks['pipeline_add']['sitemap_matches_logical']]) or checks['pipeline_add']['parts_errors']:
        errors.append('pipeline add check failed')
    rb.reset_state(); rd = rb.run_pipeline([{'op': 'delete', 'family': 'specimens', 'id': sid}], 'r5-del', nift_bin=a.nift_bin)
    checks['pipeline_delete_synthetic'] = {'strategy': rd['strategy_used'], 'output_absent': not rb.out_path(name).exists(),
                                           'sitemap_restored': sorted(sitemap_urls(base)) == sorted(base_urls),
                                           'logical_restored': rb.route_inventory_digest() == base_routes, 'parts_errors': validate_parts(base)}
    if not all([checks['pipeline_delete_synthetic']['output_absent'], checks['pipeline_delete_synthetic']['sitemap_restored'], checks['pipeline_delete_synthetic']['logical_restored']]) or checks['pipeline_delete_synthetic']['parts_errors']:
        errors.append('pipeline delete synthetic check failed')
    # delete a genuine base record then restore it from its original raw record
    rid = str(rec0['_id']); orig_name = rb.route_name('specimens', rid, rb.mode())
    rb.reset_state(); rb.run_pipeline([{'op': 'delete', 'family': 'specimens', 'id': rid}], 'r5-del-real', nift_bin=a.nift_bin)
    gone = {'ctx_absent': not rb.ctx_path(orig_name).exists(), 'out_absent': not rb.out_path(orig_name).exists(),
            'search_absent': not rb.db_rows(rb.db_connect_ro(), [orig_name]).get(orig_name),
            'url_absent': rb.url_for_url(orig_name) if hasattr(rb, 'url_for_url') else ('https://data.nhm.ac.uk/' + orig_name.lstrip('/') not in sitemap_urls(base))}
    ev_readd = {'op': 'add', 'family': 'specimens', 'id': rid, 'record': copy.deepcopy(rec0)}
    rb.reset_state(); rr = rb.run_pipeline([ev_readd], 'r5-readd-real', nift_bin=a.nift_bin)
    readd = {'ctx': rb.ctx_path(orig_name).is_file(), 'out': rb.out_path(orig_name).is_file(),
             'search': bool(rb.db_rows(rb.db_connect_ro(), [orig_name]).get(orig_name)),
             'url': ('https://data.nhm.ac.uk/' + orig_name.lstrip('/')) in sitemap_urls(base),
             'logical_digest_restored': rb.route_inventory_digest() == base_routes,
             'parts_errors': validate_parts(base)}
    checks['pipeline_delete_readd_real'] = {'deleted': gone, 'readded': readd, 'strategies': [rr['strategy_used']]}
    if not all([gone['ctx_absent'], gone['out_absent'], gone['search_absent'], gone['url_absent']] + [readd[k] for k in ('ctx', 'out', 'search', 'url', 'logical_digest_restored')]) or readd['parts_errors']:
        errors.append('genuine record delete/re-add check failed')
    # explicit route inventory compaction
    sys.path.insert(0, str(base / 'scripts')); import route_inventory
    n_before = sum(1 for _ in (base / 'generated' / 'routes.jsonl').open())
    comp = route_inventory.compact(base / 'generated' / 'routes.jsonl', base / 'generated' / 'routes-overlay.jsonl')
    n_after = sum(1 for _ in (base / 'generated' / 'routes.jsonl').open())
    checks['route_inventory_compaction'] = {'before_lines': n_before, 'after_lines': n_after, 'compacted': comp,
                                            'overlay_removed': not (base / 'generated' / 'routes-overlay.jsonl').exists(),
                                            'digest_equal': route_inventory.digest(base / 'generated' / 'routes.jsonl', base / 'generated' / 'routes-overlay.jsonl') == base_routes}
    if not checks['route_inventory_compaction']['digest_equal'] or not checks['route_inventory_compaction']['overlay_removed']:
        errors.append('route inventory compaction check failed')
    report = {'mode': Path(a.repo_source).name, 'ok': not errors, 'errors': errors, 'checks': checks, 'finished': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}
    Path(a.out).write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'ok': report['ok'], 'errors': errors, 'out': a.out}, indent=2))
    if errors: sys.exit(1)


if __name__ == '__main__':
    main()
