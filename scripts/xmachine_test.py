#!/usr/bin/env python3
"""Cross-machine cache portability and correctness tests on a transferred genuine project."""
from __future__ import annotations
import argparse, hashlib, json, os, re, subprocess, sys, time
from pathlib import Path

def tree_digest(root: Path):
    h=hashlib.sha256(); n=0; b=0
    files=[]
    for dp,dns,fns in os.walk(root):
        dns.sort(); fns.sort()
        for fn in fns:
            p=Path(dp)/fn; files.append((str(p.relative_to(root)),p))
    for rel,p in sorted(files):
        data=p.read_bytes(); n+=1; b+=len(data); h.update(rel.encode()+b'\0'+hashlib.sha256(data).digest())
    return {'sha256':h.hexdigest(),'files':n,'bytes':b}

def run_once(nift,args,cwd,envx=None):
    env=os.environ.copy(); env.update(envx or {})
    t0=time.perf_counter()
    p=subprocess.Popen([nift,*args],cwd=cwd,env=env,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    pid,status,ru=os.wait4(p.pid,0); wall=time.perf_counter()-t0
    out=p.stdout.read() if p.stdout else ''; err=p.stderr.read() if p.stderr else ''
    if p.stdout: p.stdout.close()
    if p.stderr: p.stderr.close()
    p.returncode=os.waitstatus_to_exitcode(status)
    rec={'cmd':args,'rc':p.returncode,'wall_s':round(wall,4),'user_s':round(ru.ru_utime,4),'sys_s':round(ru.ru_stime,4),'rss_kib':ru.ru_maxrss,'stdout_tail':out[-1000:],'stderr_tail':err[-500:]}
    m=re.search(r'(\d+) files? rebuilt successfully',out)
    if m: rec['rebuilt']=int(m.group(1))
    elif 'up to date' in out: rec['rebuilt']=0
    return rec

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--project',required=True); ap.add_argument('--nift-bin',required=True); ap.add_argument('--out',required=True); ap.add_argument('--pool'); ap.add_argument('--label',default='')
    a=ap.parse_args(); root=Path(a.project).resolve(); nift=a.nift_bin
    meta=json.loads((root/'generated'/'prepare-meta.json').read_text()); mode=meta.get('mode'); cfg=json.loads((root/'.nift'/'config.json').read_text())['config'].get('incremental-mode','modified')
    envx={'NIFT_VM_TEMPLATES':'require'} if 'vm' in a.label else {'NIFT_VM_TEMPLATES':'0'}
    res={'label':a.label,'project':str(root),'mode':mode,'incremental_mode':cfg,'nift_bin':nift,'renderer':'vm' if 'vm' in a.label else 'legacy'}
    res['digest_before']=tree_digest(root/'public')
    res['different_checkout_path']=True
    # first command after transfer (different root; preserved timestamps from tar)
    st=run_once(nift,['status'],root,envx); res['status_after_transfer']=st
    b1=run_once(nift,['build'],root,envx); res['first_build_after_transfer']=b1
    res['digest_after_first']=tree_digest(root/'public')
    res['first_output_equal']=res['digest_after_first']==res['digest_before']
    # settled no-op
    time.sleep(2.0)
    b2=run_once(nift,['build'],root,envx); res['settled_noop']=b2
    # touch all generated contexts and templates (changed timestamps, identical bytes)
    for d in (root/'generated'/'data'/'routes', root/'templates'):
        for dp,dns,fns in os.walk(d):
            for fn in fns:
                p=Path(dp)/fn
                try:
                    stp=p.stat(); os.utime(p,ns=(stp.st_atime_ns,stp.st_mtime_ns+3_000_000_000))
                except OSError: pass
    time.sleep(2.1)
    bt=run_once(nift,['build'],root,envx); res['touch_all_timestamps']=bt
    res['digest_after_touch']=tree_digest(root/'public'); res['touch_output_equal']=res['digest_after_touch']==res['digest_before']
    # actual content edit after relocation/timestamp churn
    routes=[json.loads(l) for l in (root/'generated'/'routes.jsonl').read_text().splitlines() if l.strip()]
    rec=next(r for r in routes if r['family']=='specimens')
    name=rec['id']; cp=root/'generated'/'data'/'routes'/(name+'.json'); orig=cp.read_bytes(); obj=json.loads(orig); key='m' if 'm' in obj else 't'; marker='R4CROSSMACHINE'; obj[key]=str(obj.get(key) or '')+' '+marker; cp.write_text(json.dumps(obj,ensure_ascii=False,separators=(',',':')))
    be=run_once(nift,['build'],root,envx); res['content_edit_after_transfer']=be; res['content_edit_marker']=marker in (root/'public'/(name+'.html')).read_text(errors='replace')
    cp.write_bytes(orig); br=run_once(nift,['build'],root,envx); res['content_restore']=br
    res['digest_after_edit_restore']=tree_digest(root/'public'); res['edit_restore_equal']=res['digest_after_edit_restore']==res['digest_before']
    # migration add/delete across the transferred project (when search/sitemap exist)
    if a.pool and Path(a.pool).exists() and (root/'scripts'/'incremental.py').exists() and (root/'generated'/'search.sqlite').exists():
        sys.path.insert(0,str(root/'scripts')); import round3_bench as rb
        rb.ROOT=root; rb.GEN=root/'generated'; rb.PUBLIC=root/'public'; rb.STATE=rb.GEN/'incremental-state.json'; rb.WORK=root/'.build'/'r4'; rb.EVENTS_DIR=rb.WORK/'events'; rb.TIMES_DIR=rb.WORK/'times'; rb.NIFT_BIN=nift
        pool=json.loads(Path(a.pool).read_text()); base_rec=pool['contiguous'][0]['record']
        sid='990088'+a.label.replace('vm_','')[:2].upper(); sid='9900880000'; marker2='R4XADD'
        # make a short numeric-ish safe id per project
        sid='990088'+str(abs(hash(a.label))%100000).zfill(5)
        synth=rb.synth_record(base_rec,sid,marker2); add_ev={'op':'add','family':'specimens','id':sid,'record':synth}; del_ev={'op':'delete','family':'specimens','id':sid}
        rb.reset_state(); ra=rb.run_pipeline([add_ev],'xm-add',nift_bin=nift); nm=rb.route_name('specimens',sid,mode)
        add_ok=rb.out_path(nm).is_file() and marker2 in rb.out_path(nm).read_text(errors='replace') and rb.db_marker_fts_count(marker2)>=1
        rb.reset_state(); rd=rb.run_pipeline([del_ev],'xm-del',nift_bin=nift)
        del_ok=(not rb.out_path(nm).exists()) and (not (root/'content'/(nm+'.html')).exists()) and rb.db_marker_fts_count(marker2)==0
        res['migration_add']=ra; res['migration_add_ok']=add_ok; res['migration_delete']=rd; res['migration_delete_ok']=del_ok
        res['digest_after_add_delete']=tree_digest(root/'public'); res['add_delete_equal']=res['digest_after_add_delete']==res['digest_before']
    # corrupt derived metadata recovery probe (tracked cache) on a copy of state
    tc=root/'.nift'/'public'/'tracked-cache.bin'
    if tc.exists():
        bak=tc.read_bytes(); tc.write_bytes(b'BROKEN0000'+bak[10:])
        rc=run_once(nift,['build','--all'],root,envx); res['corrupt_tracked_cache_build']=rc
        res['digest_after_corrupt_recovery']=tree_digest(root/'public'); res['corrupt_recovery_equal']=res['digest_after_corrupt_recovery']==res['digest_before']
    Path(a.out).write_text(json.dumps(res,indent=2)+'\n')
    print(json.dumps({'label':a.label,'first_rebuilt':b1.get('rebuilt'),'first_wall':b1['wall_s'],'touch_rebuilt':bt.get('rebuilt'),'edit_rebuilt':be.get('rebuilt'),'marker':res.get('content_edit_marker'),'add_ok':res.get('migration_add_ok'),'del_ok':res.get('migration_delete_ok'),'digests':(res['first_output_equal'],res['touch_output_equal'],res['edit_restore_equal'],res.get('corrupt_recovery_equal'))},indent=2))
if __name__=='__main__': main()
