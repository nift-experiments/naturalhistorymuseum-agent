#!/usr/bin/env python3
"""Compare native single tracking commands with nift track --batch on the staged project."""
from __future__ import annotations
import argparse, json, os, re, shutil, subprocess, sys, time
from pathlib import Path

def measure(cmd,cwd,timeout=600):
    import tempfile
    tf=tempfile.NamedTemporaryFile(delete=False); tf.close(); tfp=Path(tf.name)
    t0=time.perf_counter(); p=subprocess.run(['/usr/bin/time','-v','-o',str(tfp),*cmd],cwd=cwd,text=True,capture_output=True,timeout=timeout)
    wall=round(time.perf_counter()-t0,4); txt=tfp.read_text(errors='replace'); tfp.unlink(missing_ok=True)
    rec={'cmd':cmd,'rc':p.returncode,'wall_s':wall,'stderr':p.stderr[-1000:],'stdout':p.stdout[-1000:]}
    for k,pat in [('user_s',r'User time \(seconds\):\s*([0-9.]+)'),('sys_s',r'System time \(seconds\):\s*([0-9.]+)'),('max_rss_kib',r'Maximum resident set size \(kbytes\):\s*(\d+)')]:
        m=re.search(pat,txt)
        if m: rec[k]=float(m.group(1)) if k.endswith('_s') else int(m.group(1))
    return rec

def cleanup_content(root: Path, names):
    for n in names:
        p = root / 'content' / (n + '.html')
        if p.exists(): p.unlink()
    root_content = root / 'content'
    if root_content.exists():
        for d in sorted([p for p in root_content.rglob('*') if p.is_dir()], key=lambda x: len(x.parts), reverse=True):
            try: d.rmdir()
            except OSError: pass
        try: root_content.rmdir()
        except OSError: pass


def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--project',required=True); ap.add_argument('--nift-bin',required=True); ap.add_argument('--out',required=True); ap.add_argument('--count',type=int,default=100); ap.add_argument('--prefix',default='R4TRACK')
    a=ap.parse_args(); root=Path(a.project); meta=json.loads((root/'generated'/'prepare-meta.json').read_text()); mo=meta.get('mode')
    # find template from first tracked line
    tpl='templates/record.html'; first=None
    with (root/'.nift'/'tracked.json').open(encoding='utf-8',errors='replace') as f:
        for line in f:
            if '"name":"' in line:
                try: obj=json.loads(line.strip().rstrip(',')); first=obj; tpl=obj.get('template',tpl); break
                except Exception: pass
    if mo=='faithful':
        # use specimen template
        tpl='templates/record_specimen.html'
    def name(i): return f'specimens/{a.prefix}{i:05d}'
    names=[name(i) for i in range(a.count)]
    res={'mode':mo,'count':a.count,'template':tpl,'nift_bin':a.nift_bin}
    # 1 batch add
    manifest=root.resolve()/'.build'/'r4-track-batch.jsonl'; manifest.parent.mkdir(exist_ok=True)
    manifest.write_text('\n'.join(json.dumps({'op':'add','name':n,'title':'T','template':tpl},separators=(',',':')) for n in names)+'\n')
    res['batch_add_100']=measure([a.nift_bin,'track','--batch',str(manifest)],root)
    # verify content placeholders created; cleanup
    res['batch_add_content_files']=sum(1 for n in names if (root/'content'/(n+'.html')).exists())
    # batch remove
    rmanifest=root.resolve()/'.build'/'r4-track-remove.jsonl'; rmanifest.write_text('\n'.join(json.dumps({'op':'remove','name':n},separators=(',',':')) for n in names)+'\n')
    res['batch_remove_100']=measure([a.nift_bin,'track','--batch',str(rmanifest)],root)
    res['untrack_leaves_content_files']=sum(1 for n in names if (root/'content'/(n+'.html')).exists())
    cleanup_content(root, names)
    # 2 individual adds
    per=[]
    for n in names:
        per.append(measure([a.nift_bin,'track',n,'T',tpl],root))
    res['individual_add_100']={'runs':per,'sum_wall_s':round(sum(x['wall_s'] for x in per),4),'max_rss_kib':max((x.get('max_rss_kib',0) for x in per),default=0)}
    # individual removes with `untrack` or `track --batch`? use untrack individually
    perr=[]
    for n in names:
        perr.append(measure([a.nift_bin,'untrack',n],root))
    res['individual_untrack_100']={'runs':perr,'sum_wall_s':round(sum(x['wall_s'] for x in perr),4),'max_rss_kib':max((x.get('max_rss_kib',0) for x in perr),default=0)}
    res['individual_untrack_leaves_content_files']=sum(1 for n in names if (root/'content'/(n+'.html')).exists())
    cleanup_content(root, names)
    # 3 single add/remove batch vs individual
    n0=name(0)
    manifest.write_text(json.dumps({'op':'add','name':n0,'title':'T','template':tpl},separators=(',',':'))+'\n')
    res['batch_add_1']=measure([a.nift_bin,'track','--batch',str(manifest)],root)
    rmanifest.write_text(json.dumps({'op':'remove','name':n0},separators=(',',':'))+'\n')
    res['batch_remove_1']=measure([a.nift_bin,'track','--batch',str(rmanifest)],root)
    res['individual_add_1']=measure([a.nift_bin,'track',n0,'T',tpl],root)
    res['individual_untrack_1']=measure([a.nift_bin,'untrack',n0],root)
    cleanup_content(root, names)
    # check tracked absent
    txt=(root/'.nift'/'tracked.json').read_text(errors='replace')
    res['tracked_leaks']=sum(1 for n in names if f'"name":"{n}"' in txt)
    Path(a.out).write_text(json.dumps(res,indent=2)+'\n')
    print(json.dumps({k:v for k,v in res.items() if k not in ('individual_add_100','individual_untrack_100')},indent=2))
if __name__=='__main__': main()
