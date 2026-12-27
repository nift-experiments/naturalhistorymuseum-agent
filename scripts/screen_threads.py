#!/usr/bin/env python3
"""Screening: Go prepare worker counts and Nift full-build thread counts on genuine 50k fixture."""
from __future__ import annotations
import argparse, json, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path

def measure(cmd,cwd,envx=None,timeout=1800):
    env=os.environ.copy(); env.update(envx or {})
    tf=tempfile.NamedTemporaryFile(delete=False); tf.close(); tfp=Path(tf.name)
    cg=Path('/sys/fs/cgroup/nhmbench')
    if cg.exists():
        try: (cg/'memory.peak').write_text('0\n')
        except Exception: pass
        full=['sh','-c','echo $$ > /sys/fs/cgroup/nhmbench/cgroup.procs; exec "$@"','m','/usr/bin/time','-v','-o',str(tfp),*cmd]
    else: full=['/usr/bin/time','-v','-o',str(tfp),*cmd]
    t0=time.perf_counter(); p=subprocess.run(full,cwd=cwd,env=env,text=True,capture_output=True,timeout=timeout); wall=round(time.perf_counter()-t0,4)
    txt=tfp.read_text(errors='replace'); tfp.unlink(missing_ok=True)
    rec={'cmd':cmd,'env':envx or {},'rc':p.returncode,'wall_s':wall,'stdout_tail':p.stdout[-500:],'stderr_tail':p.stderr[-500:]}
    for k,pat in [('user_s',r'User time \(seconds\):\s*([0-9.]+)'),('sys_s',r'System time \(seconds\):\s*([0-9.]+)'),('max_rss_kib',r'Maximum resident set size \(kbytes\):\s*(\d+)')]:
        m=re.search(pat,txt)
        if m: rec[k]=float(m.group(1)) if k.endswith('_s') else int(m.group(1))
    try: rec['cgroup_peak_mib']=round(int((cg/'memory.peak').read_text())/1048576,2)
    except Exception: pass
    return rec

def copy_repo(src,dst):
    shutil.rmtree(dst,ignore_errors=True); shutil.copytree(src,dst)
    for rel in ('.nift/public','.nift/.lock','.nift/.unfinished','generated','public'):
        p=dst/rel
        if p.is_dir(): shutil.rmtree(p)
        elif p.exists(): p.unlink()
    (dst/'public'/'assets').mkdir(parents=True,exist_ok=True); (dst/'generated'/'data'/'routes').mkdir(parents=True,exist_ok=True); (dst/'.build').mkdir(exist_ok=True)
    sp=Path(src)/'public'/'assets'
    if sp.exists():
        for f in sp.glob('*'):
            if f.is_file(): shutil.copy2(f,dst/'public'/'assets'/f.name)

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--repo-source',required=True); ap.add_argument('--raw',required=True); ap.add_argument('--workdir',required=True); ap.add_argument('--nift-bin',required=True); ap.add_argument('--out',required=True); ap.add_argument('--limit',type=int,default=50000)
    a=ap.parse_args(); work=Path(a.workdir); work.mkdir(parents=True,exist_ok=True); reps={}
    # prepare worker sweep
    reps['prepare_workers']={}
    prep_dirs={}
    for w in (1,2,4,6):
        d=work/f'prep-w{w}'; copy_repo(a.repo_source,d)
        prep_dirs[w]=d
        r=measure([sys.executable,'scripts/prepare.py','--raw',a.raw,'--workers',str(w),'--limit',str(a.limit)],d,envx={'GOGC':'400'},timeout=1800)
        # built prepare is needed for subsequent Nift tests; keep w4
        reps['prepare_workers'][str(w)]=r
        print('prepare',w,round(r['wall_s'],3),r.get('max_rss_kib'),flush=True)
        if w!=4: shutil.rmtree(d,ignore_errors=True)
    base=prep_dirs[4]
    # set up output dirs for Nift full build thread sweep
    reps['full_build_threads']={}
    for renderer in ('legacy','vm'):
        reps['full_build_threads'][renderer]={}
        for th in (1,2,4,6,8):
            p=base/'.nift'/'config.json'; cfg=json.loads(p.read_text()); cfg.setdefault('config',{})['build-threads']=th; p.write_text(json.dumps(cfg,indent=2)+'\n')
            envx={'NIFT_VM_TEMPLATES':'0' if renderer=='legacy' else 'require'}
            r=measure([a.nift_bin,'build','--all'],base,envx=envx,timeout=3600)
            reps['full_build_threads'][renderer][str(th)]=r
            print('full',renderer,th,round(r['wall_s'],3),r.get('max_rss_kib'),flush=True)
    # restore build-threads 4
    p=base/'.nift'/'config.json'; cfg=json.loads(p.read_text()); cfg.setdefault('config',{})['build-threads']=4; p.write_text(json.dumps(cfg,indent=2)+'\n')
    Path(a.out).write_text(json.dumps({'limit':a.limit,'results':reps},indent=2)+'\n')
if __name__=='__main__': main()
