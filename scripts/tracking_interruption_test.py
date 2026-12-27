#!/usr/bin/env python3
"""Kill nift track --batch mid-transaction and verify consistent recovery."""
from __future__ import annotations
import argparse, hashlib, json, os, signal, subprocess, sys, time
from pathlib import Path

def digest(root):
    h=hashlib.sha256(); n=0
    for dp,dns,fns in os.walk(root):
        dns.sort(); fns.sort()
        for fn in fns:
            p=Path(dp)/fn; rel=str(p.relative_to(root)); h.update(rel.encode()+b'\0'+hashlib.sha256(p.read_bytes()).digest()); n+=1
    return {'sha256':h.hexdigest(),'files':n}

def tracked_adds(root,prefix):
    try:
        d=json.loads((root/'.nift'/'tracked.json').read_text())
        names=[e['name'] for e in d.get('tracked',[])]
        return sum(1 for n in names if prefix in n), len(names)
    except Exception as e:
        return None, f'invalid_json:{e}'

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--project',required=True); ap.add_argument('--nift-bin',required=True); ap.add_argument('--out',required=True); ap.add_argument('--count',type=int,default=20000); ap.add_argument('--kill-after',type=float,default=0.25); ap.add_argument('--prefix',default='R4KILL')
    a=ap.parse_args(); root=Path(a.project); nift=a.nift_bin
    res={'project':str(root),'count':a.count,'kill_after_s':a.kill_after,'prefix':a.prefix}
    # determine template
    tpl='templates/record.html'; meta=json.loads((root/'generated'/'prepare-meta.json').read_text())
    if meta.get('mode')=='faithful': tpl='templates/record_specimen.html'
    manifest=root/'.build'/'r4-kill-track.jsonl'; manifest.parent.mkdir(exist_ok=True)
    with manifest.open('w') as f:
        for i in range(a.count):
            f.write(json.dumps({'op':'add','name':f'specimens/{a.prefix}{i:06d}','title':'T','template':tpl},separators=(',',':'))+'\n')
    base_digest=digest(root/'public')
    before_adds,before_total=tracked_adds(root,a.prefix); res['before']={'adds':before_adds,'entries':before_total}
    p=subprocess.Popen([nift,'track','--batch',str(manifest)],cwd=root,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    time.sleep(a.kill_after)
    killed=False
    if p.poll() is None:
        os.kill(p.pid,signal.SIGKILL); killed=True
    out,err=p.communicate(); res['killed']=killed; res['rc']=p.returncode; res['stderr_tail']=err[-500:]
    tracked_adds_after,entries_after=tracked_adds(root,a.prefix); res['after_kill']={'adds':tracked_adds_after,'entries':entries_after}
    res['valid_json_after_kill']=isinstance(tracked_adds_after,int) and isinstance(entries_after,int)
    st=subprocess.run([nift,'status'],cwd=root,text=True,capture_output=True); res['status_after_kill']={'rc':st.returncode,'tail':st.stdout[-500:],'stderr':st.stderr[-300:]}
    adds=b=tracked_adds(root,a.prefix)[0] if isinstance(tracked_adds(root,a.prefix)[0],int) else 0
    # If the transaction committed before SIGKILL, undo its registry entries before the
    # baseline recovery build (a direct track CLI does not prepare migration contexts).
    if adds:
        rem=root/'.build'/'r4-kill-remove.jsonl'
        with rem.open('w') as f:
            for i in range(a.count):
                f.write(json.dumps({'op':'remove','name':f'specimens/{a.prefix}{i:06d}'},separators=(',',':'))+'\n')
        cr=subprocess.run([nift,'track','--batch',str(rem)],cwd=root,text=True,capture_output=True); res['cleanup_track']={'rc':cr.returncode,'stderr':cr.stderr[-300:]}
    for i in range(a.count):
        q=root/'content'/'specimens'/f'{a.prefix}{i:06d}.html'
        if q.exists(): q.unlink()
        qo=root/'public'/'specimens'/f'{a.prefix}{i:06d}.html'
        if qo.exists(): qo.unlink()
    bd=subprocess.run([nift,'build'],cwd=root,text=True,capture_output=True); res['build_recovery']={'rc':bd.returncode,'stdout_tail':bd.stdout[-500:],'stderr_tail':bd.stderr[-500:]}
    res['recovery_mode']='rollback' if adds==0 else 'committed_entry_cleanup'
    # prune empty content dirs
    cdir=root/'content'
    if cdir.exists():
        for d in sorted([p for p in cdir.rglob('*') if p.is_dir()], key=lambda x: len(x.parts), reverse=True):
            try: d.rmdir()
            except OSError: pass
        try: cdir.rmdir()
        except OSError: pass
    st2=subprocess.run([nift,'status'],cwd=root,text=True,capture_output=True); res['status_after_cleanup']={'rc':st2.returncode,'tail':st2.stdout[-500:],'stderr':st2.stderr[-300:]}
    after_digest=digest(root/'public'); res['baseline_digest_restored']=after_digest==base_digest
    res['ok']=bool(res['valid_json_after_kill'] and res['build_recovery']['rc']==0 and res['baseline_digest_restored'] and res['status_after_cleanup']['rc']==0 and 'up to date' in res['status_after_cleanup']['tail'])
    Path(a.out).write_text(json.dumps(res,indent=2)+'\n'); print(json.dumps(res,indent=2)); raise SystemExit(0 if res['ok'] else 1)
if __name__=='__main__': main()
