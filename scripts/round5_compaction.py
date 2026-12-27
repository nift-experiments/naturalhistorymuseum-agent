#!/usr/bin/env python3
"""Round-five v4.23 tracking overlay growth, maintenance compaction and lookup checks.

Runs repeated add/remove publication cycles through the migration pipeline on a
prepared project, records metadata sizes and Nift lookup/global timings, then
measures explicit maintenance compaction (NIFT_TRACKING_OVERLAY_MAX_OPS=8 on a
mutation batch) on a copy of the full tracked state so the live project stays
usable for later checks.
"""
from __future__ import annotations
import argparse, copy, json, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path


def jload(p): return json.loads(Path(p).read_text())


def measure(cmd, cwd, env_extra=None, timeout=7200):
    env = os.environ.copy(); env.update(env_extra or {})
    tf = tempfile.NamedTemporaryFile(delete=False); tf.close(); tp = Path(tf.name)
    t0 = time.perf_counter()
    p = subprocess.run(['/usr/bin/time', '-v', '-o', str(tp), *cmd], cwd=cwd, env=env, text=True, capture_output=True, timeout=timeout)
    wall = round(time.perf_counter() - t0, 4)
    txt = tp.read_text(errors='replace'); tp.unlink(missing_ok=True)
    rec = {'cmd': [str(x) for x in cmd], 'env': env_extra or {}, 'rc': p.returncode, 'wall_s': wall,
           'stdout_tail': p.stdout[-800:], 'stderr_tail': p.stderr[-800:]}
    for k, pat in [('user_s', r'User time \(seconds\):\s*([0-9.]+)'), ('sys_s', r'System time \(seconds\):\s*([0-9.]+)'),
                   ('max_rss_kib', r'Maximum resident set size \(kbytes\):\s*(\d+)')]:
        m = re.search(pat, txt)
        if m: rec[k] = float(m.group(1)) if k.endswith('_s') else int(m.group(1))
    return rec


def meta_sizes(root: Path) -> dict:
    out = {}
    for p in (root / '.nift').rglob('*'):
        if not p.is_file():
            continue
        rel = str(p.relative_to(root))
        name = p.name
        if name in ('tracked.json', 'tracked-cache.bin', 'tracking-index.bin', 'tracked-overlay.bin',
                    'tracking-wal.bin', 'page-cache.bin', 'page-cache-delta.bin', 'sidecar-cache.bin',
                    'tracked-validation.bin', 'authoritative-fast.bin', 'dir-snapshot.bin'):
            out[rel] = p.stat().st_size
    out['routes.jsonl'] = (root / 'generated' / 'routes.jsonl').stat().st_size if (root / 'generated' / 'routes.jsonl').exists() else 0
    rv = root / 'generated' / 'routes-overlay.jsonl'
    out['routes-overlay.jsonl'] = rv.stat().st_size if rv.exists() else 0
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--project', required=True); ap.add_argument('--nift-bin', required=True); ap.add_argument('--out', required=True)
    ap.add_argument('--pool', required=True); ap.add_argument('--cycles', type=int, default=5); ap.add_argument('--batch', type=int, default=100)
    a = ap.parse_args(); root = Path(a.project).resolve(); nift = a.nift_bin
    sys.path.insert(0, str(root / 'scripts')); import round3_bench as rb
    rb.ROOT = root; rb.GEN = root / 'generated'; rb.PUBLIC = root / 'public'; rb.STATE = rb.GEN / 'incremental-state.json'
    rb.WORK = root / '.build' / 'r5c'; rb.EVENTS_DIR = rb.WORK / 'events'; rb.TIMES_DIR = rb.WORK / 'times'; rb.NIFT_BIN = nift
    pool = jload(a.pool); base = pool['contiguous'][0]['record']; mo = rb.mode()
    # a known base target for lookup measurements
    specimen = next(r for r in rb.route_inventory.iter_routes(rb.GEN / 'routes.jsonl', rb.GEN / 'routes-overlay.jsonl') if r['family'] == 'specimens')
    target = specimen['id']
    res = {'mode': mo, 'project': str(root), 'nift_bin': nift, 'cycles': a.cycles, 'batch': a.batch,
           'started': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
           'baseline_sizes': meta_sizes(root)}
    def synth_events(tag, n, offset=0):
        evs = []
        for i in range(n):
            sid = f'9906{tag}{offset + i:05d}'
            evs.append({'op': 'add', 'family': 'specimens', 'id': sid, 'record': rb.synth_record(base, sid, f'R5C{tag}{i:05d}')})
        return evs, [f'9906{tag}{offset + i:05d}' for i in range(n)]
    res['baseline_global_noop'] = measure([nift, 'build'], root)
    res['baseline_status'] = measure([nift, 'status'], root)
    res['baseline_target'] = measure([nift, 'build', target], root)
    cycles = []
    for c in range(a.cycles):
        tag = f'{c}C'
        add_ev, ids = synth_events(tag, a.batch)
        rb.reset_state(); add = rb.run_pipeline(add_ev, f'compact-add-{c}', nift_bin=nift)
        # add a few cumulative net entries that are not immediately removed to exercise overlay growth
        net_ev, net_ids = synth_events(f'N{c}', 10)
        rb.reset_state(); net_add = rb.run_pipeline(net_ev, f'compact-net-{c}', nift_bin=nift)
        after_add_sizes = meta_sizes(root)
        del_ev = [{'op': 'delete', 'family': 'specimens', 'id': i} for i in ids]
        rb.reset_state(); rem = rb.run_pipeline(del_ev, f'compact-rem-{c}', nift_bin=nift)
        after_rem_sizes = meta_sizes(root)
        target_after = measure([nift, 'build', target], root)
        noop_after = measure([nift, 'build'], root)
        cycles.append({'cycle': c, 'add': {'wall_s': add['outer_wall_s'], 'stages': add['stage_seconds']},
                       'net_add': {'wall_s': net_add['outer_wall_s'], 'stages': net_add['stage_seconds']},
                       'remove': {'wall_s': rem['outer_wall_s'], 'stages': rem['stage_seconds']},
                       'sizes_after_add': after_add_sizes, 'sizes_after_remove': after_rem_sizes,
                       'target_after': target_after, 'global_noop_after': noop_after,
                       'net_ids': net_ids})
    res['cycles_detail'] = cycles
    # clean up cumulative net test entries via pipeline
    all_net = [i for c in cycles for i in c['net_ids']]
    del_ev = [{'op': 'delete', 'family': 'specimens', 'id': i} for i in all_net]
    rb.reset_state(); cleanup = rb.run_pipeline(del_ev, 'compact-cleanup-net', nift_bin=nift)
    res['cleanup_net'] = {'wall_s': cleanup['outer_wall_s'], 'stages': cleanup['stage_seconds']}
    res['sizes_after_cycles'] = meta_sizes(root)
    res['global_noop_after_cycles'] = measure([nift, 'build'], root)
    res['target_after_cycles'] = measure([nift, 'build', target], root)
    # explicit maintenance compaction on a copy of .nift + templates; keep live project intact
    comp = root / '.build' / 'compaction-copy'
    if comp.exists(): shutil.rmtree(comp)
    comp.mkdir(parents=True)
    shutil.copytree(root / '.nift', comp / '.nift')
    shutil.copytree(root / 'templates', comp / 'templates')
    (comp / 'content').mkdir()
    (comp / 'public').mkdir()
    tpl = 'templates/record.html' if mo == 'agent' else 'templates/record_specimen.html'
    man = comp / 'add10.jsonl'
    man.write_text('\n'.join(json.dumps({'op': 'add', 'name': f'specimens/COMPACT{i:04d}', 'title': 'T', 'template': tpl}, separators=(',', ':')) for i in range(10)) + '\n')
    before_comp_sizes = meta_sizes(comp)
    env = {'NIFT_TRACKING_OVERLAY_MAX_OPS': '8'}
    cr = measure([nift, 'track', '--batch', str(man)], comp, env)
    after_comp_sizes = meta_sizes(comp)
    info = measure([nift, 'info', 'specimens/00000000-not-real'], comp)
    # verify canonical tracked JSON is valid JSON without spaces padding explosion and new entries present
    raw = (comp / '.nift' / 'tracked.json').read_text(encoding='utf-8', errors='replace')
    valid_json = True
    try:
        obj = json.loads(raw); count = len(obj.get('tracked', []))
    except Exception:
        valid_json = False; count = None
    res['explicit_compaction'] = {'env': env, 'measure': cr, 'sizes_before': before_comp_sizes,
                                  'sizes_after': after_comp_sizes, 'tracked_json_valid': valid_json,
                                  'tracked_entries': count,
                                  'tracked_json_bytes': (comp / '.nift' / 'tracked.json').stat().st_size,
                                  'overlay_bytes': (comp / '.nift' / 'public' / 'tracked-overlay.bin').stat().st_size if (comp / '.nift' / 'public' / 'tracked-overlay.bin').exists() else None,
                                  'info_measure': info}
    shutil.rmtree(comp, ignore_errors=True)
    res['finished'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    Path(a.out).write_text(json.dumps(res, indent=2) + '\n')
    print(json.dumps({'ok': True, 'out': a.out, 'cycles': a.cycles}, indent=2))


if __name__ == '__main__':
    main()
