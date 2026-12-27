#!/usr/bin/env python3
"""Round-four complete-pipeline add/delete benchmarks with v4.22 batch tracking."""
from __future__ import annotations
import argparse, copy, hashlib, json, os, sqlite3, subprocess, sys, time
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import round3_bench as rb


def sha_file(p: Path) -> str:
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(1<<20), b''): h.update(b)
    return h.hexdigest()


def tracked_state():
    p=rb.ROOT/'.nift'/'tracked.json'
    return {'bytes':p.stat().st_size, 'sha256':sha_file(p)}


def tracked_names_set(names):
    if not names:
        return {}
    need = set(names); found = {}
    deleted, added = rb.route_inventory._load_overlay(rb.GEN / "routes-overlay.jsonl")
    remaining = set(need)
    for n in need:
        if n in added:
            found[n] = True; remaining.discard(n)
        elif n in deleted:
            remaining.discard(n)
    if not remaining:
        return found
    data = (rb.ROOT / '.nift' / 'tracked.json').read_bytes()
    if len(remaining) <= 20:
        for n in remaining:
            if f'"name":"{n}"'.encode() in data:
                found[n] = True
        return found
    encoded = {n.encode(): n for n in remaining}
    for part in data.split(b'"name":"')[1:]:
        j = part.find(b'"')
        if j < 0: continue
        key = part[:j]
        if key in encoded:
            found[encoded[key]] = True
    return found


def synth_event_list(base_rec, prefix, n, marker_prefix):
    ids=[f'{prefix}{i:05d}' for i in range(n)]
    events=[]; metas=[]
    for i,sid in enumerate(ids):
        rec=rb.synth_record(base_rec, sid, f'{marker_prefix}{i:05d}')
        events.append({'op':'add','family':'specimens','id':sid,'record':rec})
        metas.append({'family':'specimens','id':sid,'marker':f'{marker_prefix}{i:05d}','searchable':True})
    return ids, events, metas


def check_added_simple(metas, base_total):
    mo=rb.mode(); meta_doc=rb.jload(rb.GEN/'prepare-meta.json'); errs=[]
    sample=metas if len(metas)<=20 else metas[:20]
    for m in metas:
        name=rb.route_name(m['family'],m['id'],mo)
        if not rb.ctx_path(name).is_file(): errs.append(f'context_missing:{name}')
        if not rb.out_path(name).is_file(): errs.append(f'output_missing:{name}')
        if len(metas)<=100 and m['marker'].encode() not in rb.out_path(name).read_bytes(): errs.append(f'marker_missing:{name}')
    # search rows for all names
    names=[rb.route_name(m['family'],m['id'],mo) for m in metas]
    conn=rb.db_connect_ro(); rows=rb.db_rows(conn,names); conn.close()
    missing=[n for n in names if n not in rows]
    if missing: errs.append(f'search_rows_missing:{len(missing)}')
    # FTS sample (and all <=100)
    for m in (metas if len(metas)<=100 else metas[:20]):
        if rb.db_marker_fts_count(m['marker'])<1: errs.append(f'search_marker_missing:{m["marker"]}')
    if meta_doc.get('records')!=base_total+len(metas): errs.append(f'records_count:{meta_doc.get("records")} want {base_total+len(metas)}')
    sm=rb.sitemap_report(); meta_rep=rb.jload(rb.GEN/'prepare-meta.json')
    if sm.get('urls')!=meta_rep.get('routes'): errs.append(f'sitemap_count:{sm.get("urls")} want {meta_rep.get("routes")}')
    # tracked membership
    found=tracked_names_set(names)
    if len(found)!=len(set(names)): errs.append(f'tracked_missing:{len(set(names))-len(found)}')
    return errs


def check_deleted_simple(metas):
    mo=rb.mode(); errs=[]
    names=[rb.route_name(m['family'],m['id'],mo) for m in metas]
    for m in metas:
        name=rb.route_name(m['family'],m['id'],mo)
        if rb.ctx_path(name).exists(): errs.append(f'context_present:{name}')
        if rb.out_path(name).exists(): errs.append(f'output_present:{name}')
        if (rb.ROOT/'content'/(name+'.html')).exists(): errs.append(f'content_placeholder_present:{name}')
    conn=rb.db_connect_ro(); rows=rb.db_rows(conn,names); conn.close()
    if rows: errs.append(f'search_rows_present:{len(rows)}')
    for m in (metas if len(metas)<=100 else metas[:20]):
        if rb.db_marker_fts_count(m['marker'])>0: errs.append(f'search_marker_present:{m["marker"]}')
    found=tracked_names_set(names)
    if found: errs.append(f'tracked_present:{len(found)}')
    sm=rb.sitemap_report(); meta_rep=rb.jload(rb.GEN/'prepare-meta.json')
    if sm.get('urls')!=meta_rep.get('routes'): errs.append(f'sitemap_count:{sm.get("urls")} want {meta_rep.get("routes")}')
    return errs


def base_state():
    meta=rb.jload(rb.GEN/'prepare-meta.json')
    fp=rb.db_fingerprint([])
    return {'meta_records':meta.get('records'),'meta_routes':meta.get('routes'),'families':meta.get('families'),'routes_sha256':sha_file(rb.GEN/'routes.jsonl'),'search_total':fp.get('total_records'),'search_facets':fp.get('facets_sha256')}


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--pool',required=True); ap.add_argument('--out',required=True)
    ap.add_argument('--sizes',nargs='*',type=int,default=[1,10,100,1000])
    ap.add_argument('--reps',default='3,2,1,1',help='comma list per size or single int')
    ap.add_argument('--nift-bin',default=os.environ.get('NIFT_BIN','/root/bin/nift-v4.22.0'))
    ap.add_argument('--ops',nargs='*',choices=['addition','deletion'],default=['addition','deletion'])
    a=ap.parse_args(); rb.NIFT_BIN=a.nift_bin
    repvals=[int(x) for x in str(a.reps).split(',')]
    pool=rb.jload(a.pool); base_rec=pool['contiguous'][0]['record']; mo=rb.mode()
    base=base_state(); base_tracked=tracked_state()
    results={'mode':mo,'nift_bin':a.nift_bin,'baseline':base,'baseline_tracked':base_tracked,'sizes':{},'ops':a.ops}
    for idx,size in enumerate(a.sizes):
        reps=repvals[idx] if idx<len(repvals) else repvals[-1]
        results['sizes'][str(size)]={}
        for op in a.ops:
            obs=[]
            if op=='addition':
                for rep in range(reps):
                    ids,add_ev,metas=synth_event_list(base_rec,'990010',size,'R4ADD')
                    rb.reset_state(); r=rb.run_pipeline(add_ev,f'r4-add-{size}-{rep}',nift_bin=a.nift_bin)
                    errs=check_added_simple(metas, base['meta_records'])
                    del_ev=[{'op':'delete','family':'specimens','id':sid} for sid in ids]
                    rb.reset_state(); cleanup=rb.run_pipeline(del_ev,f'r4-add-clean-{size}-{rep}',nift_bin=a.nift_bin)
                    after=base_state(); restored=(after==base)
                    obs.append({'rep':rep,'outer_wall_s':r.get('outer_wall_s'),'stage_seconds':r.get('stage_seconds'),'strategy':r.get('strategy_used'),'reasons':r.get('fallback_reasons'),'targets':r.get('targets_count'),'peak_rss_mib':r.get('peak_rss_mib'),'checks_errors':errs[:20],'cleanup_seconds':cleanup.get('outer_wall_s'),'cleanup_strategy':cleanup.get('strategy_used'),'restored_exact_control':restored})
            else:
                ids,add_ev,metas=synth_event_list(base_rec,'990020',size,'R4DEL')
                rb.reset_state(); setup=rb.run_pipeline(add_ev,f'r4-del-setup-{size}',nift_bin=a.nift_bin)
                setup_errs=check_added_simple(metas, base['meta_records'])
                del_ev=[{'op':'delete','family':'specimens','id':sid} for sid in ids]
                for rep in range(reps):
                    rb.reset_state(); r=rb.run_pipeline(del_ev,f'r4-del-{size}-{rep}',nift_bin=a.nift_bin)
                    errs=check_deleted_simple(metas)
                    cleanup=None; restored=None
                    if rep<reps-1:
                        rb.reset_state(); cleanup=rb.run_pipeline(add_ev,f'r4-del-clean-{size}-{rep}',nift_bin=a.nift_bin)
                    else:
                        after=base_state(); restored=(after==base)
                    obs.append({'rep':rep,'outer_wall_s':r.get('outer_wall_s'),'stage_seconds':r.get('stage_seconds'),'strategy':r.get('strategy_used'),'reasons':r.get('fallback_reasons'),'targets':r.get('targets_count'),'peak_rss_mib':r.get('peak_rss_mib'),'setup_seconds':setup.get('outer_wall_s'),'setup_strategy':setup.get('strategy_used'),'setup_errors':setup_errs[:10],'checks_errors':errs[:20],'cleanup_seconds':(cleanup or {}).get('outer_wall_s'),'cleanup_strategy':(cleanup or {}).get('strategy_used'),'restored_exact_control':restored})
            results['sizes'][str(size)][op]=obs
            Path(a.out).write_text(json.dumps(results,indent=2)+'\n')
            print(op,size,[round(o['outer_wall_s'],3) if o.get('outer_wall_s') is not None else None for o in obs],flush=True)
    try:
        st=subprocess.run([a.nift_bin,'status'],cwd=rb.ROOT,text=True,capture_output=True)
        results['final_status']={'rc':st.returncode,'up_to_date':('up to date' in st.stdout),'stdout':st.stdout[-500:]}
    except Exception as exc:
        results['final_status']={'error':str(exc)}
    results['finished']=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime())
    Path(a.out).write_text(json.dumps(results,indent=2)+'\n')
if __name__=='__main__': main()
