#!/usr/bin/env python3
"""v4.22 VM, hybrid-exp, portability and adversarial fixture checks."""
from __future__ import annotations
import argparse, hashlib, json, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path

def parse_built(o):
    import re
    d={}
    m=re.search(r'(\d+) files? rebuilt successfully',o)
    if m: d['rebuilt']=int(m.group(1))
    if re.search(r'(\d+) tracked files are up to date',o): d['rebuilt']=0
    m=re.search(r'(\d+) files? built successfully',o)
    if m and 'rebuilt' not in d: d['built']=int(m.group(1))
    return d

def run(cmd,cwd,envx=None,ok=True):
    env=os.environ.copy(); env.update(envx or {})
    p=subprocess.run(cmd,cwd=cwd,env=env,text=True,capture_output=True)
    if ok and p.returncode: raise RuntimeError(f'failed rc={p.returncode} {cmd}\n{p.stdout[-1500:]}\n{p.stderr[-1500:]}')
    if not ok and p.returncode==0: raise RuntimeError(f'unexpected success {cmd}\n{p.stdout[-500:]}')
    return p

def digest(root):
    h=hashlib.sha256(); n=0
    for dp,dns,fns in os.walk(root):
        dns.sort(); fns.sort()
        for fn in fns:
            p=Path(dp)/fn; rel=str(p.relative_to(root)); data=p.read_bytes(); n+=1
            h.update(rel.encode()+b'\0'+hashlib.sha256(data).digest())
    return {'sha256':h.hexdigest(),'files':n}

def set_mode(root,mode):
    p=root/'.nift'/'config.json'; d=json.loads(p.read_text()); d['config']['incremental-mode']=mode; p.write_text(json.dumps(d,indent=2)+'\n')

def stats_read(p):
    return [json.loads(l) for l in Path(p).read_text().splitlines() if l.strip()] if Path(p).exists() else []

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--repo-source',required=True); ap.add_argument('--raw',required=True); ap.add_argument('--workdir',required=True); ap.add_argument('--nift-bin',required=True); ap.add_argument('--out',required=True); ap.add_argument('--limit',type=int,default=300)
    a=ap.parse_args(); work=Path(a.workdir); shutil.rmtree(work,ignore_errors=True); work.mkdir(parents=True)
    checks={}; errors=[]
    # prepare a base fixture
    base=work/'fixture'; shutil.copytree(a.repo_source,base)
    for rel in ('.nift/public','.nift/.lock','.nift/.unfinished','generated','public'):
        p=base/rel
        if p.is_dir(): shutil.rmtree(p)
        elif p.exists(): p.unlink()
    (base/'public'/'assets').mkdir(parents=True,exist_ok=True); (base/'generated'/'data'/'routes').mkdir(parents=True,exist_ok=True); (base/'.build').mkdir(exist_ok=True)
    srcpub=Path(a.repo_source)/'public'/'assets'
    if srcpub.exists():
        for f in srcpub.glob('*'):
            if f.is_file(): shutil.copy2(f,base/'public'/'assets'/f.name)
    env0={'NIFT_BIN':a.nift_bin,'NIFT_INFO_PACK_THRESHOLD':'1','GOGC':'400'}
    run([sys.executable,'scripts/prepare.py','--raw',a.raw,'--workers','2','--limit',str(a.limit)],base,env0)
    run([sys.executable,'scripts/build_search.py'],base,env0); run([sys.executable,'scripts/build_sitemaps.py'],base,env0)
    # VM checks on legacy build baseline
    run([a.nift_bin,'build','--all'],base,{**env0,'NIFT_TEMPLATE_STATS':str(work/'legacy-stats.jsonl'),'NIFT_VM_TEMPLATES':'0'})
    d_legacy=digest(base/'public'); checks['legacy_full']={'digest':d_legacy}
    vm_env={**env0,'NIFT_VM_TEMPLATES':'require','NIFT_TEMPLATE_STATS':str(work/'vm-stats.jsonl')}
    run([a.nift_bin,'build','--all'],base,vm_env); d_vm=digest(base/'public'); ev=stats_read(work/'vm-stats.jsonl')
    adm={'pages':len(ev),'vm_pages':sum(1 for e in ev if e.get('vm_executions',0)>0),'fallback_pages':sum(1 for e in ev if e.get('fallback')),'executions':sum(e.get('vm_executions',0) for e in ev),'reasons':sorted({e.get('message') for e in ev if e.get('fallback')})}
    checks['vm_require']={'rc':0,'output_equal_legacy':d_vm==d_legacy,'admission':adm}
    if d_vm!=d_legacy or adm['fallback_pages'] or adm['vm_pages']!=adm['pages']: errors.append('VM require/admission/output equality failed')
    fb_env={**env0,'NIFT_VM_TEMPLATES':'fallback','NIFT_TEMPLATE_STATS':str(work/'fallback-stats.jsonl')}
    run([a.nift_bin,'build','--all'],base,fb_env); d_fb=digest(base/'public'); evf=stats_read(work/'fallback-stats.jsonl')
    checks['vm_fallback']={'rc':0,'output_equal_legacy':d_fb==d_legacy,'pages':len(evf),'fallback_pages':sum(1 for e in evf if e.get('fallback')),'vm_pages':sum(1 for e in evf if e.get('vm_executions',0)>0)}
    if d_fb!=d_legacy: errors.append('VM fallback output mismatch')
    # unadmitted construct mini-project (semantics)
    mini=work/'mini-unadmitted'; mini.mkdir();
    for d in ('.nift','templates','content','public'): (mini/d).mkdir(exist_ok=True)
    (mini/'.nift'/'config.json').write_text(json.dumps({'config':{'content-dir':'content/','content-ext':'.html','output-dir':'public/','output-ext':'.html','default-template':'templates/template.html','build-threads':1,'incremental-mode':'modified','optional-content':False}}))
    (mini/'templates'/'template.html').write_text("@markup('md'){# hi}\n@content")
    (mini/'content'/'p.html').write_text('body\n'); (mini/'.nift'/'tracked.json').write_text(json.dumps({'tracked':[{'name':'p','title':'P','template':'templates/template.html'}]}))
    run([a.nift_bin,'build','--all'],mini,{**env0,'NIFT_VM_TEMPLATES':'0'})
    req=run([a.nift_bin,'build','--all'],mini,{**env0,'NIFT_VM_TEMPLATES':'require'},ok=False)
    fb=run([a.nift_bin,'build','--all'],mini,{**env0,'NIFT_VM_TEMPLATES':'fallback','NIFT_TEMPLATE_STATS':str(work/'mini-fb.jsonl')})
    mf_ev=stats_read(work/'mini-fb.jsonl')
    checks['vm_unadmitted_probe']={'require_rc':req.returncode,'require_diag':('template-directive-unadmitted' in (req.stderr+req.stdout)),'fallback_rc':fb.returncode,'fallback_pages':sum(1 for e in mf_ev if e.get('fallback')),'fallback_used_legacy':all(e.get('vm_executions',0)==0 for e in mf_ev)}
    if req.returncode==0 or not checks['vm_unadmitted_probe']['require_diag'] or fb.returncode!=0 or checks['vm_unadmitted_probe']['fallback_pages']<1: errors.append('unadmitted VM semantics probe failed')
    # incremental mode matrix on small fixture clones
    mode_res={}
    # choose a specimen context from fixture
    routes=[json.loads(l) for l in (base/'generated'/'routes.jsonl').read_text().splitlines() if l.strip()]
    spec=next(r for r in routes if r['family']=='specimens'); name=spec['id']; ctxrel=Path('generated/data/routes')/(name+'.json'); outrel=Path('public')/(name+'.html')
    for mode in ('modified','hash','hybrid','hybrid-exp'):
        proj=work/f'mode-{mode}'; shutil.copytree(base,proj); set_mode(proj,mode)
        run([a.nift_bin,'build','--all'],proj,{**env0,'NIFT_VM_TEMPLATES':'0'})
        d0=digest(proj/'public'); r={'full_digest_equal':d0==d_legacy,'noop':parse_built(run([a.nift_bin,'build'],proj,{**env0,'NIFT_VM_TEMPLATES':'0'}).stdout)}
        cp=proj/ctxrel; raw=cp.read_bytes(); st=cp.stat()
        # same-size content edit with mtime restored, on clean state
        obj=json.loads(raw); key='m' if 'm' in obj else 't'; val=str(obj.get(key) or '')
        if val:
            newch='X' if val[0]!='X' else 'Y'; obj[key]=newch+val[1:]; new=json.dumps(obj,ensure_ascii=False,separators=(',',':')).encode()
            if len(new)==len(raw):
                cp.write_bytes(new); os.utime(cp,ns=(st.st_atime_ns,st.st_mtime_ns)); time.sleep(2.1)
                rr=run([a.nift_bin,'build'],proj,{**env0,'NIFT_VM_TEMPLATES':'0'}); r['same_size_mtime_preserved_edit']=parse_built(rr.stdout)
                r['same_size_mtime_preserved_edit']['output_changed']=digest(proj/'public')!=d0
                cp.write_bytes(raw); os.utime(cp,ns=(st.st_atime_ns,st.st_mtime_ns)); run([a.nift_bin,'build'],proj,{**env0,'NIFT_VM_TEMPLATES':'0'})
            else:
                r['same_size_mtime_preserved_edit']={'skipped':'encoding length changed'}
        # touch identical context (mtime changes, bytes same)
        st=cp.stat(); os.utime(cp,ns=(st.st_atime_ns,st.st_mtime_ns+1_000_000_000))
        r['touch_identical']=parse_built(run([a.nift_bin,'build'],proj,{**env0,'NIFT_VM_TEMPLATES':'0'}).stdout)
        # relocate project preserving timestamps; test no unnecessary rebuilds
        reloc=work/f'reloc-{mode}'; shutil.copytree(proj,reloc)
        r['relocated_noop']=parse_built(run([a.nift_bin,'build'],reloc,{**env0,'NIFT_VM_TEMPLATES':'0'}).stdout)
        r['relocated_digest_equal']=digest(reloc/'public')==d0
        # touch all where possible -> metadata-only timestamp changes (fresh copy)
        touch=work/f'touchall-{mode}'; shutil.copytree(proj,touch)
        for rootdir in (touch/'generated'/'data'/'routes', touch/'templates'):
            for q in rootdir.rglob('*'):
                if q.is_file():
                    st=q.stat(); os.utime(q,ns=(st.st_atime_ns,st.st_mtime_ns+2_000_000_000))
        time.sleep(2.1)
        rr=run([a.nift_bin,'build'],touch,{**env0,'NIFT_VM_TEMPLATES':'0'}); r['all_timestamps_changed']=parse_built(rr.stdout); r['all_timestamps_digest_equal']=digest(touch/'public')==d0
        shutil.rmtree(touch,ignore_errors=True)
        # actual edit after relocation
        cp2=reloc/ctxrel; b2=cp2.read_bytes(); o2=json.loads(b2); o2['m']=str(o2.get('m') or '')+' R4CROSSEDIT'; cp2.write_text(json.dumps(o2,ensure_ascii=False,separators=(',',':')))
        rr=run([a.nift_bin,'build'],reloc,{**env0,'NIFT_VM_TEMPLATES':'0'}); r['post_relocation_content_edit']=parse_built(rr.stdout); r['post_relocation_marker']='R4CROSSEDIT' in (reloc/outrel).read_text(errors='replace')
        # template dependency invalidation
        tpl_rel='templates/record.html'
        for line in (reloc/'.nift'/'tracked.json').read_text().splitlines():
            if f'"name":"{name}"' in line:
                tpl_rel=json.loads(line.strip().rstrip(','))['template']; break
        tpl=reloc/tpl_rel; tb=tpl.read_bytes(); tpl.write_bytes(tb+b'\n<!-- R4DEPTPL -->\n')
        rr=run([a.nift_bin,'build'],reloc,{**env0,'NIFT_VM_TEMPLATES':'0'}); r['shared_template_change']=parse_built(rr.stdout); r['shared_template_marker']='R4DEPTPL' in (reloc/outrel).read_text(errors='replace')
        tpl.write_bytes(tb)
        # corrupt metadata recovery: corrupt tracked-cache and one page-info
        tc=proj/'.nift'/'public'/'tracked-cache.bin'
        if tc.exists():
            bak=tc.read_bytes(); tc.write_bytes(b'CORRUPT00000000'+bak[16:]); rr=run([a.nift_bin,'build','--all'],proj,{**env0,'NIFT_VM_TEMPLATES':'0'}); r['corrupt_tracked_cache_recovered']=rr.returncode==0 and digest(proj/'public')==d0
        info=proj/'.nift'/'public'/(name+'.info.json')
        if info.exists():
            bak=info.read_bytes(); os.chmod(info,0o644); info.write_bytes(b'{corrupt'); rr=run([a.nift_bin,'build'],proj,{**env0,'NIFT_VM_TEMPLATES':'0'}); r['corrupt_page_info_recovered']=rr.returncode==0 and digest(proj/'public')==d0
        mode_res[mode]=r
        # cleanup clone output tree only after extracting? keep small; remove
        shutil.rmtree(proj,ignore_errors=True); shutil.rmtree(reloc,ignore_errors=True)
    checks['incremental_modes']=mode_res
    # migration pipeline cross-path/timestamps plus add/delete after relocation (uses NIFT_BIN)
    cross=work/'cross-migration'; shutil.copytree(base,cross); set_mode(cross,'hybrid-exp')
    run([sys.executable,'scripts/prepare.py','--raw',a.raw,'--workers','2','--limit',str(a.limit)],cross,{**env0,'NIFT_VM_TEMPLATES':'0'})
    run([sys.executable,'scripts/build_search.py'],cross,env0); run([sys.executable,'scripts/build_sitemaps.py'],cross,env0)
    run([a.nift_bin,'build','--all'],cross,{**env0,'NIFT_VM_TEMPLATES':'0'})
    dcross=digest(cross/'public')
    moved=work/'cross-migration-moved'; shutil.copytree(cross,moved); shutil.rmtree(cross)
    # touch all generated contexts and templates
    for rootdir in (moved/'generated'/'data'/'routes', moved/'templates'):
        for q in rootdir.rglob('*'):
            if q.is_file():
                st=q.stat(); os.utime(q,ns=(st.st_atime_ns,st.st_mtime_ns+3_000_000_000))
    time.sleep(2.1)
    rr=run([a.nift_bin,'build'],moved,{**env0,'NIFT_VM_TEMPLATES':'0'}); cross_res={'relocated_timestamps_noop':parse_built(rr.stdout),'output_equal':digest(moved/'public')==dcross}
    # add/delete via migration pipeline on moved project
    sys.path.insert(0,str(moved/'scripts')); import round3_bench as rb
    rb.ROOT=moved; rb.GEN=moved/'generated'; rb.PUBLIC=moved/'public'; rb.STATE=rb.GEN/'incremental-state.json'; rb.WORK=moved/'.build'/'r4'; rb.EVENTS_DIR=rb.WORK/'events'; rb.TIMES_DIR=rb.WORK/'times'; rb.NIFT_BIN=a.nift_bin
    pool=json.loads((work/'events.json').read_text()) if (work/'events.json').exists() else None
    # create minimal raw record from existing context path: use existing fixture record via rawreader
    raw_rec=None
    for p in (moved/'generated'/'data'/'routes'/'specimens').glob('*.json'):
        pass
    # leverage pool from fixture caller path if supplied via env
    pool_path=os.environ.get('V422_POOL')
    if pool_path and Path(pool_path).exists():
        pool=json.loads(Path(pool_path).read_text()); base_rec=pool['contiguous'][0]['record']; sid='R4CROSSADD1'; marker='R4CROSSMARK'
        synth=rb.synth_record(base_rec,sid,marker); ev={'op':'add','family':'specimens','id':sid,'record':synth}
        rb.reset_state(); ra=rb.run_pipeline([ev],'r4-cross-add',nift_bin=a.nift_bin)
        name_add=rb.route_name('specimens',sid,rb.mode())
        add_ok=rb.out_path(name_add).is_file() and marker in rb.out_path(name_add).read_text(errors='replace') and rb.db_marker_fts_count(marker)>=1
        rb.reset_state(); rd=rb.run_pipeline([{'op':'delete','family':'specimens','id':sid}],'r4-cross-del',nift_bin=a.nift_bin)
        del_ok=(not rb.out_path(name_add).exists()) and (not (moved/'content'/(name_add+'.html')).exists()) and rb.db_marker_fts_count(marker)==0
        cross_res.update({'add_strategy':ra.get('strategy_used'),'add_ok':add_ok,'delete_strategy':rd.get('strategy_used'),'delete_ok':del_ok})
        if not (add_ok and del_ok): errors.append('cross-path migration add/delete failed')
    checks['cross_path_migration']=cross_res
    report={'mode':Path(a.repo_source).name,'ok':not errors,'errors':errors,'checks':checks,'finished':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime())}
    Path(a.out).write_text(json.dumps(report,indent=2)+'\n'); print(json.dumps({'ok':report['ok'],'errors':errors,'out':a.out},indent=2))
    if errors: sys.exit(1)
if __name__=='__main__': main()
