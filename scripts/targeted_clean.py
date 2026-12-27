#!/usr/bin/env python3
"""Clean native targeted-build latency measurement without timing-wrapper overhead."""
from __future__ import annotations
import argparse, json, os, statistics, subprocess, sys, time
from pathlib import Path
PKGS={"specimens":("collection-specimens","05ff2255-c38a-40c9-b657-4ccb55ab2feb"),"indexlots":("collection-indexlots","bb909597-dedf-427d-8c04-4c02b3a24db3"),"artefacts":("collection-artefacts","ec61d82a-748d-4b53-8e99-3e708e76bc4d")}
def route(f,r,mo):
    if mo=='agent': return f'{f}/{r}'
    p,res=PKGS[f]; return f'dataset/{p}/resource/{res}/record/{r}'
def run_once(nift,args,cwd,envx):
    env=os.environ.copy(); env.update(envx or {})
    t0=time.perf_counter()
    p=subprocess.Popen([nift,*args],cwd=cwd,env=env,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    pid,status,ru=os.wait4(p.pid,0)
    wall=time.perf_counter()-t0
    out=p.stdout.read() if p.stdout else ''; err=p.stderr.read() if p.stderr else ''
    if p.stdout: p.stdout.close()
    if p.stderr: p.stderr.close()
    p.returncode=os.waitstatus_to_exitcode(status)
    rec={'wall_ms':round(wall*1000,4),'user_ms':round(ru.ru_utime*1000,3),'sys_ms':round(ru.ru_stime*1000,3),'rss_kib':ru.ru_maxrss,'rc':p.returncode,'stdout_tail':out[-500:],'stderr_tail':err[-300:]}
    import re
    m=re.search(r'(\d+) files? rebuilt successfully',out)
    if m: rec['rebuilt']=int(m.group(1))
    if 'up to date' in out: rec['rebuilt']=0
    if re.search(r'not tracking',out): rec['not_tracking']=True
    return rec
def summ(rows):
    vals=sorted(r['wall_ms'] for r in rows if r['rc']==0)
    return {'n':len(vals),'median_ms':round(statistics.median(vals),3),'min_ms':round(min(vals),3),'max_ms':round(max(vals),3),'mean_ms':round(statistics.mean(vals),3),'rss_kib_median':statistics.median([r['rss_kib'] for r in rows if r['rc']==0]),'user_ms_median':round(statistics.median([r['user_ms'] for r in rows if r['rc']==0]),3),'sys_ms_median':round(statistics.median([r['sys_ms'] for r in rows if r['rc']==0]),3)} if vals else {'n':0}
def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--stage',required=True); ap.add_argument('--nift-bin',required=True); ap.add_argument('--out',required=True); ap.add_argument('--pool',required=True); ap.add_argument('--renderer',default='legacy'); ap.add_argument('--reps',type=int,default=20)
    a=ap.parse_args(); stage=Path(a.stage); meta=json.loads((stage/'generated'/'prepare-meta.json').read_text()); mo=meta['mode']; pool=json.loads(Path(a.pool).read_text()); envx={'NIFT_VM_TEMPLATES':'0' if a.renderer=='legacy' else 'require'}
    entries=[]
    seen=set()
    for e in pool['contiguous']+pool['random']:
        rid=str(e['record']['_id']); k=(e['family'],rid)
        if k in seen: continue
        seen.add(k); entries.append((e['family'],rid))
    specs=[(f,r) for f,r in entries if f=='specimens'][:20]
    def first_id(fam):
        candidates=[stage/'generated'/'data'/'routes'/fam]
        if fam in PKGS:
            p,res=PKGS[fam]; candidates.append(stage/'generated'/'data'/'routes'/'dataset'/p/'resource'/res/'record')
        for d in candidates:
            if d.is_dir():
                with os.scandir(d) as it:
                    for e in it:
                        if e.name.endswith('.json'):
                            return e.name[:-5]
        raise SystemExit(f'no {fam} contexts found')
    idx=[('indexlots',first_id('indexlots'))]; art=[('artefacts',first_id('artefacts'))]
    names={'specimen':route(specs[0][0],specs[0][1],mo),'indexlot':route(idx[0][0],idx[0][1],mo),'artefact':route(art[0][0],art[0][1],mo)}
    # complex record by context size
    ac=[]
    for f,r in specs:
        n=route(f,r,mo); p=stage/'generated'/'data'/'routes'/(n+'.json'); ac.append((p.stat().st_size,n))
    ac.sort(reverse=True); names['complex']=ac[0][1]
    res={'mode':mo,'renderer':a.renderer,'nift_bin':a.nift_bin,'reps':a.reps,'targets':{}}
    for label,name in names.items():
        rows=[run_once(a.nift_bin,['build',name],stage,envx) for _ in range(a.reps)]
        res['targets'][label]={'name':name,'summary':summ(rows),'reps':rows}
        print(label,res['targets'][label]['summary'],flush=True)
    # index/root page
    rows=[run_once(a.nift_bin,['build','index'],stage,envx) for _ in range(a.reps)]
    res['targets']['index']={'name':'index','summary':summ(rows),'reps':rows}
    res['build_slash']=run_once(a.nift_bin,['build','/'],stage,envx)
    # multi-target one invocation and sequential invocations
    seq_names=[route(f,r,mo) for f,r in specs[:10]]
    res['multi_targets']=run_once(a.nift_bin,['build',*seq_names],stage,envx)
    seq_rows=[run_once(a.nift_bin,['build',name],stage,envx) for name in seq_names]
    res['sequential_targets']={'names':seq_names,'reps':seq_rows,'total_wall_ms':round(sum(x['wall_ms'] for x in seq_rows),3),'median_ms':round(statistics.median(x['wall_ms'] for x in seq_rows),3)}
    # source data change + targeted build + restore
    one=names['specimen']; cp=stage/'generated'/'data'/'routes'/(one+'.json'); orig=cp.read_bytes(); obj=json.loads(orig); key='m' if 'm' in obj else 't'; obj[key]=str(obj.get(key) or '')+' R4TARGETCLEAN'; cp.write_text(json.dumps(obj,ensure_ascii=False,separators=(',',':')))
    res['after_source_change']=run_once(a.nift_bin,['build',one],stage,envx); res['after_source_change']['marker_present']='R4TARGETCLEAN' in (stage/'public'/(one+'.html')).read_text(errors='replace')
    cp.write_bytes(orig); res['restore_source']=run_once(a.nift_bin,['build',one],stage,envx)
    # cold metadata probe via fadvise DONTNEED
    ev=[]
    for q in [stage/'.nift'/'tracked.json', *sorted((stage/'.nift'/'public').glob('*'))]:
        try:
            if q.is_file():
                fd=os.open(q,os.O_RDONLY); os.posix_fadvise(fd,0,0,os.POSIX_FADV_DONTNEED); os.close(fd); ev.append(str(q))
        except Exception: pass
    res['cold_evicted']=ev; res['cold_target']=run_once(a.nift_bin,['build',names['complex']],stage,envx); res['warm_after_cold']=run_once(a.nift_bin,['build',names['complex']],stage,envx)
    Path(a.out).write_text(json.dumps(res,indent=2)+'\n')
if __name__=='__main__': main()
