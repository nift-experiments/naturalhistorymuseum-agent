#!/usr/bin/env python3
"""Screen renderer × incremental-mode matrix on a smaller genuine-data subset."""
from __future__ import annotations
import argparse, hashlib, json, os, re, shutil, subprocess, sys, time
from pathlib import Path

def run_measure(cmd, cwd, env_extra=None, log=None, cgroup=False):
    import tempfile
    env=os.environ.copy(); env.update(env_extra or {})
    tf=tempfile.NamedTemporaryFile(delete=False); tf.close(); tfp=Path(tf.name)
    if cgroup:
        cg=Path('/sys/fs/cgroup/nhmbench'); cg.mkdir(parents=True,exist_ok=True)
        try: (cg/'memory.peak').write_text('0\n')
        except Exception: pass
        full=['sh','-c','echo $$ > /sys/fs/cgroup/nhmbench/cgroup.procs; exec "$@"','measure','/usr/bin/time','-v','-o',str(tfp),*cmd]
    else:
        full=['/usr/bin/time','-v','-o',str(tfp),*cmd]
    t0=time.perf_counter()
    p=subprocess.run(full,cwd=cwd,env=env,text=True,capture_output=True)
    wall=round(time.perf_counter()-t0,4)
    txt=tfp.read_text(errors='replace'); tfp.unlink(missing_ok=True)
    rec={'cmd':cmd,'env':env_extra or {},'rc':p.returncode,'wall_s':wall,'stdout':p.stdout[-2000:],'stderr':p.stderr[-2000:]}
    m=re.search(r'Elapsed \(wall clock\) time.*?:\s*([0-9:.]+)',txt)
    if m:
        parts=m.group(1).split(':'); rec['time_wall_s']=round(int(parts[0])*60+float(parts[1]) if len(parts)==2 else int(parts[0])*3600+int(parts[1])*60+float(parts[2]),4)
    for k,pat in [('user_s',r'User time \(seconds\):\s*([0-9.]+)'),('sys_s',r'System time \(seconds\):\s*([0-9.]+)'),('max_rss_kib',r'Maximum resident set size \(kbytes\):\s*(\d+)'),('fs_outputs',r'File system outputs:\s*(\d+)')]:
        mm=re.search(pat,txt)
        if mm: rec[k]=float(mm.group(1)) if k.endswith('_s') else int(mm.group(1))
    if cgroup:
        try: rec['cgroup_peak_mib']=round(int(Path('/sys/fs/cgroup/nhmbench/memory.peak').read_text())/1048576,2)
        except Exception: pass
    if log: Path(log).write_text(p.stdout+'\n---STDERR---\n'+p.stderr)
    return rec

def digest_tree(root: Path) -> dict:
    h=hashlib.sha256(); n=0; b=0
    files=[]
    for dp,dns,fns in os.walk(root):
        dns.sort(); fns.sort()
        for fn in fns:
            p=Path(dp)/fn; rel=str(p.relative_to(root)); files.append((rel,p))
    for rel,p in sorted(files):
        data=p.read_bytes(); n+=1; b+=len(data)
        h.update(rel.encode()); h.update(b'\0'); h.update(hashlib.sha256(data).digest())
    return {'sha256':h.hexdigest(),'files':n,'bytes':b}

def parse_built(out: str) -> dict:
    d={}
    m=re.search(r'(\d+) files? rebuilt successfully',out)
    if m: d['rebuilt']=int(m.group(1))
    m=re.search(r'(\d+) files? built successfully',out)
    if m and 'rebuilt' not in d: d['built']=int(m.group(1))
    m=re.search(r'✓ all (\d+) tracked files are up to date',out)
    if m: d['up_to_date']=int(m.group(1)); d['rebuilt']=d.get('rebuilt',0)
    if 'failed' in out.lower(): d['failed']=True
    return d

def set_mode(root: Path, mode: str):
    p=root/'.nift'/'config.json'; d=json.loads(p.read_text()); d.setdefault('config',{})['incremental-mode']=mode; p.write_text(json.dumps(d,indent=2)+'\n')

def dir_size(root: Path):
    n=0; b=0
    for dp,dns,fns in os.walk(root):
        for fn in fns:
            p=Path(dp)/fn
            try: n+=1; b+=p.stat().st_size
            except OSError: pass
    return {'files':n,'bytes':b}

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--repo-source',required=True); ap.add_argument('--raw',required=True); ap.add_argument('--workdir',required=True)
    ap.add_argument('--nift-bin',required=True); ap.add_argument('--limit',type=int,default=50000); ap.add_argument('--workers',type=int,default=4)
    ap.add_argument('--out',required=True); ap.add_argument('--cgroup',action='store_true')
    a=ap.parse_args()
    work=Path(a.workdir); work.mkdir(parents=True,exist_ok=True)
    base=work/'base'
    if not (base/'.nift'/'tracked.json').exists():
        shutil.rmtree(base,ignore_errors=True); shutil.copytree(a.repo_source,base)
        for rel in ('.nift/public','generated','public'):
            p=base/rel
            if p.exists(): shutil.rmtree(p)
        (base/'public'/'assets').mkdir(parents=True,exist_ok=True)
        # copy repo static assets from source public (excluding generated pages)
        srcpub=Path(a.repo_source)/'public'
        for item in (srcpub/'assets').glob('*') if (srcpub/'assets').exists() else []:
            if item.is_file(): shutil.copy2(item, base/'public'/'assets'/item.name)
        (base/'generated'/'data'/'routes').mkdir(parents=True,exist_ok=True); (base/'.build').mkdir(exist_ok=True)
        prep=run_measure([sys.executable,'scripts/prepare.py','--raw',a.raw,'--workers',str(a.workers),'--limit',str(a.limit)],base,cgroup=a.cgroup,log=work/'prepare.log')
        (work/'prepare.json').write_text(json.dumps(prep,indent=2)+'\n')
    # find a record context path in base (relative to generated/data/routes)
    ctxs=sorted((base/'generated'/'data'/'routes').rglob('*.json'))
    target=None
    for c in ctxs:
        rel=str(c.relative_to(base/'generated'/'data'/'routes'))[:-5]
        if rel.startswith('specimens/') or '/record/' in rel:
            target=rel; break
    if not target: raise SystemExit('no record context found')
    configs=[(r,m) for r in ('legacy','vm') for m in ('modified','hash','hybrid','hybrid-exp')]
    results={}
    for renderer,mode in configs:
        label=f'{renderer}_{mode}'
        proj=work/label
        if proj.exists(): shutil.rmtree(proj)
        shutil.copytree(base,proj)
        set_mode(proj,mode)
        envx={'NIFT_VM_TEMPLATES':'0' if renderer=='legacy' else 'require'}
        r={}
        rb=run_measure([a.nift_bin,'build','--all'],proj,env_extra=envx,cgroup=a.cgroup,log=work/f'{label}-full.log')
        rb.update(parse_built(rb['stdout'])); r['full']=rb
        if rb['rc']==0:
            r['digest']=digest_tree(proj/'public')
            r['sizes']={'nift_public':dir_size(proj/'.nift'/'public'),'tracked_json':(proj/'.nift'/'tracked.json').stat().st_size,'generated':dir_size(proj/'generated')}
            # first incremental immediately
            r['first']=run_measure([a.nift_bin,'build'],proj,env_extra=envx,cgroup=a.cgroup,log=work/f'{label}-first.log'); r['first'].update(parse_built(r['first']['stdout']))
            time.sleep(0.5)
            r['second']=run_measure([a.nift_bin,'build'],proj,env_extra=envx,cgroup=a.cgroup,log=work/f'{label}-second.log'); r['second'].update(parse_built(r['second']['stdout']))
            time.sleep(2.0)
            r['settled']=run_measure([a.nift_bin,'build'],proj,env_extra=envx,cgroup=a.cgroup,log=work/f'{label}-settled.log'); r['settled'].update(parse_built(r['settled']['stdout']))
            r['status']=run_measure([a.nift_bin,'status'],proj,env_extra=envx,cgroup=a.cgroup,log=work/f'{label}-status.log')
            # one dirty context file
            ctx=proj/'generated'/'data'/'routes'/(target+'.json'); orig=ctx.read_bytes(); obj=json.loads(orig); key='m' if 'm' in obj else 't'; obj[key]=str(obj.get(key) or '')+' R4MATRIX-MARK'; ctx.write_text(json.dumps(obj,ensure_ascii=False,separators=(',',':')))
            r['dirty1']=run_measure([a.nift_bin,'build'],proj,env_extra=envx,cgroup=a.cgroup,log=work/f'{label}-dirty1.log'); r['dirty1'].update(parse_built(r['dirty1']['stdout']))
            # targeted warm probes on the dirty page (now restored to original first)
            ctx.write_bytes(orig)
            r['restore_clean']=run_measure([a.nift_bin,'build'],proj,env_extra=envx,cgroup=a.cgroup)
            reps=[]
            for i in range(3):
                x=run_measure([a.nift_bin,'build',target],proj,env_extra=envx,cgroup=a.cgroup,log=work/f'{label}-target{i}.log'); x.update(parse_built(x['stdout'])); reps.append(x)
            r['targeted']=reps
            r['target_name']=target
            # verify output parity to legacy modified baseline remains
            r['digest_after']=digest_tree(proj/'public')
        results[label]=r
        # free clone output tree if disk constrained
        if mode=='hybrid-exp':
            pass
    out={'limit':a.limit,'target_name':target,'configs':results}
    Path(a.out).write_text(json.dumps(out,indent=2)+'\n')
    print(json.dumps({k:{'full_s':v.get('full',{}).get('wall_s'),'rss':v.get('full',{}).get('max_rss_kib'),'settled_s':v.get('settled',{}).get('wall_s'),'status_s':v.get('status',{}).get('wall_s'),'dirty1_s':v.get('dirty1',{}).get('wall_s'),'rebuilt':v.get('dirty1',{}).get('rebuilt'),'digest':(v.get('digest') or {}).get('sha256','')[:12]} for k,v in results.items()},indent=2))
if __name__=='__main__': main()
