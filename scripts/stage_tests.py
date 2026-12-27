#!/usr/bin/env python3
"""Full-stage direct Nift global-incremental and targeted command tests."""
from __future__ import annotations
import argparse, hashlib, json, os, re, subprocess, sys, tempfile, time
from pathlib import Path

PKGS={"specimens":("collection-specimens","05ff2255-c38a-40c9-b657-4ccb55ab2feb"),"indexlots":("collection-indexlots","bb909597-dedf-427d-8c04-4c02b3a24db3"),"artefacts":("collection-artefacts","ec61d82a-748d-4b53-8e99-3e708e76bc4d")}

def route_name(fam,rid,mode):
    if mode=='agent': return f'{fam}/{rid}'
    p,r=PKGS[fam]; return f'dataset/{p}/resource/{r}/record/{rid}'

def parse_built(o:str):
    d={}
    for pat,key in [(r'(\d+) files? rebuilt successfully','rebuilt'),(r'(\d+) files? built successfully','built'),(r'(\d+) of (\d+) files built successfully','of')]:
        m=re.search(pat,o)
        if m:
            if key=='of': d['built']=int(m.group(1)); d['specified']=int(m.group(2))
            else: d[key]=int(m.group(1))
    m=re.search(r'(?:all )?(\d+) tracked files are up to date',o)
    if m: d['up_to_date']=int(m.group(1)); d['rebuilt']=0
    if re.search(r'not tracking',o): d['not_tracking']=True
    return d

def run_m(cmd,cwd,envx=None,timeout=14400):
    env=os.environ.copy(); env.update(envx or {})
    tf=tempfile.NamedTemporaryFile(delete=False); tf.close(); tfp=Path(tf.name)
    cg=Path('/sys/fs/cgroup')/f'nhmbench-stage-{os.getpid()}-{time.time_ns()}'
    use_cg=False
    if Path('/sys/fs/cgroup/cgroup.controllers').exists():
        try:
            cg.mkdir(parents=True, exist_ok=True)
            use_cg=True
        except Exception:
            use_cg=False
    if use_cg:
        full=['sh','-c',f'echo $$ > {cg}/cgroup.procs; exec "$@"','m','/usr/bin/time','-v','-o',str(tfp),*cmd]
    else:
        full=['/usr/bin/time','-v','-o',str(tfp),*cmd]
    t0=time.perf_counter()
    p=subprocess.run(full,cwd=cwd,env=env,text=True,capture_output=True,timeout=timeout)
    wall=round(time.perf_counter()-t0,4)
    txt=tfp.read_text(errors='replace'); tfp.unlink(missing_ok=True)
    rec={'cmd':cmd,'env':envx or {},'rc':p.returncode,'wall_s':wall,'stdout_tail':p.stdout[-1500:],'stderr_tail':p.stderr[-1000:]}
    rec.update(parse_built(p.stdout))
    for k,pat in [('user_s',r'User time \(seconds\):\s*([0-9.]+)'),('sys_s',r'System time \(seconds\):\s*([0-9.]+)'),('max_rss_kib',r'Maximum resident set size \(kbytes\):\s*(\d+)')]:
        m=re.search(pat,txt)
        if m: rec[k]=float(m.group(1)) if k.endswith('_s') else int(m.group(1))
    if use_cg:
        try: rec['cgroup_peak_mib']=round(int((cg/'memory.peak').read_text())/1048576,2); rec['cgroup_path']=str(cg)
        except Exception: pass
    return rec

def ctx_path(stage, name): return stage/'generated'/'data'/'routes'/(name+'.json')
def out_path(stage, name): return stage/'public'/(name+'.html')

def edit_ctx(stage,name,marker):
    p=ctx_path(stage,name); orig=p.read_bytes(); obj=json.loads(orig)
    key='m' if 'm' in obj else 't'
    obj[key]=str(obj.get(key) or '')+' '+marker
    p.write_text(json.dumps(obj,ensure_ascii=False,separators=(',',':')))
    return p,orig

def restore_ctx(p,orig):
    p.write_bytes(orig)

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--stage',required=True); ap.add_argument('--nift-bin',required=True); ap.add_argument('--out',required=True)
    ap.add_argument('--pool',required=True); ap.add_argument('--mode',choices=['global','targeted'],required=True)
    ap.add_argument('--renderer',default='legacy'); ap.add_argument('--reps',type=int,default=5)
    ap.add_argument('--dirty-counts',nargs='*',type=int,default=[1,10,100,1000])
    a=ap.parse_args()
    stage=Path(a.stage); pool=json.loads(Path(a.pool).read_text()); meta=json.loads((stage/'generated'/'prepare-meta.json').read_text()); mo=meta.get('mode')
    envx={}
    if a.renderer=='vm': envx['NIFT_VM_TEMPLATES']='require'
    elif a.renderer=='legacy': envx['NIFT_VM_TEMPLATES']='0'
    ents=pool['contiguous']+pool['random']
    # unique by family/id
    seen=set(); entries=[]
    for e in ents:
        rid=str(e['record']['_id']); key=(e['family'],rid)
        if key in seen: continue
        seen.add(key); entries.append((e['family'],rid))
    if not all(ctx_path(stage,route_name(f,r,mo)).exists() for f,r in entries[:5]):
        raise SystemExit('selected pool contexts missing')
    res={'mode':mo,'renderer':a.renderer,'nift_bin':a.nift_bin,'stage':str(stage),'started':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime())}
    if a.mode=='global':
        res['first_incremental']=run_m([a.nift_bin,'build'],stage,envx)
        time.sleep(2.0)
        res['second_incremental']=run_m([a.nift_bin,'build'],stage,envx)
        time.sleep(5.0)
        res['settled_noop']=[run_m([a.nift_bin,'build'],stage,envx) for _ in range(3)]
        res['status']=run_m([a.nift_bin,'status'],stage,envx)
        for n in a.dirty_counts:
            targets=[route_name(f,r,mo) for f,r in entries[:n]]
            saved=[edit_ctx(stage,name,f'R4DIRTY{n}') for name in targets]
            r=run_m([a.nift_bin,'build'],stage,envx); r['dirty_count_requested']=n
            # verify markers in outputs
            r['markers_present']=all(f'R4DIRTY{n}' in out_path(stage,name).read_text(errors='replace') for name in targets[:min(n,20)])
            for p,orig in saved: restore_ctx(p,orig)
            clean=run_m([a.nift_bin,'build'],stage,envx); clean['cleanup_after_dirty']=n
            r['cleanup']=clean
            res[f'dirty_{n}']=r
        # limited-family shared template (department pages) change
        tpl=stage/'templates'/'department.html'
        if tpl.exists():
            tb=tpl.read_bytes()
            tpl.write_bytes(tb+b'\n<!-- R4LIMITEDTPL -->\n')
            r=run_m([a.nift_bin,'build'],stage,envx)
            sample_dep=stage/'public'/'search'/'entomology.html'
            r['template_marker_in_department_page']=('R4LIMITEDTPL' in sample_dep.read_text(errors='replace')) if sample_dep.exists() else None
            tpl.write_bytes(tb)
            r['cleanup']=run_m([a.nift_bin,'build'],stage,envx)
            if sample_dep.exists(): r['template_marker_gone']='R4LIMITEDTPL' not in sample_dep.read_text(errors='replace')
            res['limited_template']=r
        res['status_after']=run_m([a.nift_bin,'status'],stage,envx)
    else:
        # targeted command tests
        root_map={'index':route_name('specimens',entries[0][1],mo)}
        res['build_slash']=run_m([a.nift_bin,'build','/'],stage,envx)
        res['index_warm']=[run_m([a.nift_bin,'build','index'],stage,envx) for _ in range(a.reps)]
        # pick representative specimen targets
        spec=[(f,r) for f,r in entries if f=='specimens'][:20]
        idx=[(f,r) for f,r in entries if f=='indexlots'][:3]
        art=[(f,r) for f,r in entries if f=='artefacts'][:2]
        res['specimen_targets']=[]
        for f,r in spec[:10]:
            name=route_name(f,r,mo)
            reps=[run_m([a.nift_bin,'build',name],stage,envx) for _ in range(a.reps)]
            res['specimen_targets'].append({'name':name,'reps':reps})
        # complex record = largest context among sample
        allc=[]
        for f,r in spec[:20]+idx[:(0)]:
            name=route_name(f,r,mo); c=ctx_path(stage,name); allc.append((c.stat().st_size,name))
        allc.sort(reverse=True); complex_name=allc[0][1]
        res['complex_target']={'name':complex_name,'context_bytes':allc[0][0],'reps':[run_m([a.nift_bin,'build',complex_name],stage,envx) for _ in range(a.reps)]}
        res['indexlot_targets']=[{'name':route_name(f,r,mo),'reps':[run_m([a.nift_bin,'build',route_name(f,r,mo)],stage,envx) for _ in range(3)]} for f,r in idx]
        res['artefact_targets']=[{'name':route_name(f,r,mo),'reps':[run_m([a.nift_bin,'build',route_name(f,r,mo)],stage,envx) for _ in range(3)]} for f,r in art]
        # multi-target single invocation and sequential invocations
        names=[route_name(f,r,mo) for f,r in spec[:10]]
        res['multi_invocation']=run_m([a.nift_bin,'build',*names],stage,envx)
        res['sequential_invocations']=[run_m([a.nift_bin,'build',n],stage,envx) for n in names]
        # source data change then targeted build
        one=route_name(*spec[0],mo)
        p,orig=edit_ctx(stage,one,'R4TARGETEDIT')
        res['targeted_after_source_change']=run_m([a.nift_bin,'build',one],stage,envx)
        res['targeted_after_source_change']['marker_present']='R4TARGETEDIT' in out_path(stage,one).read_text(errors='replace')
        restore_ctx(p,orig)
        res['targeted_after_source_restore']=run_m([a.nift_bin,'build',one],stage,envx)
        # cold metadata probe: evict .nift/tracked.json and .nift/public files from page cache, then target
        evicted=[]
        for q in [stage/'.nift'/'tracked.json', *sorted((stage/'.nift'/'public').glob('*'))]:
            try:
                if q.is_file():
                    fd=os.open(q,os.O_RDONLY); os.posix_fadvise(fd,0,0,os.POSIX_FADV_DONTNEED); os.close(fd); evicted.append(str(q))
            except Exception: pass
        res['cold_metadata_evicted']=evicted
        res['cold_target_probe']=run_m([a.nift_bin,'build',one],stage,envx)
        res['warm_after_cold']=run_m([a.nift_bin,'build',one],stage,envx)
    res['finished']=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime())
    Path(a.out).write_text(json.dumps(res,indent=2)+'\n')
    print(json.dumps(res,indent=2)[:12000])
if __name__=='__main__': main()
