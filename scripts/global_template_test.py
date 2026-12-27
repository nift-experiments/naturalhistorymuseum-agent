#!/usr/bin/env python3
"""Compare a globally invalidating shared-template incremental build against --all."""
from __future__ import annotations
import argparse, json, os, re, shutil, subprocess, sys, time
from pathlib import Path

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--stage',required=True); ap.add_argument('--nift-bin',required=True); ap.add_argument('--out',required=True); ap.add_argument('--renderer',default='vm')
    a=ap.parse_args(); stage=Path(a.stage)
    tpl=stage/'templates'/'partials'/'head.html'
    if not tpl.exists():
        cands=[p for p in (stage/'templates').rglob('*.html') if 'head' in p.name]
        tpl=cands[0]
    orig=tpl.read_bytes(); marker='R4GLOBALTPL'
    tpl.write_bytes(orig+b'\n<!-- '+marker.encode()+b' -->\n')
    env={'NIFT_VM_TEMPLATES':'require' if a.renderer=='vm' else '0'}
    tmpout=Path(a.out).with_suffix('.measure.json')
    cmd=['/root/bin/measure.py','--label','global_template_'+a.renderer,'--out',str(tmpout),'--log',str(Path(a.out).with_suffix('.log'))]
    for k,v in env.items(): cmd += ['--env',f'{k}={v}']
    cmd += ['--',a.nift_bin,'build']
    p=subprocess.run(cmd,cwd=stage)
    m=json.loads(tmpout.read_text()) if tmpout.exists() else {'rc':p.returncode}
    text=Path(a.out).with_suffix('.log').read_text(errors='replace') if Path(a.out).with_suffix('.log').exists() else ''
    mm=re.search(r'(\d+) files? rebuilt successfully',text)
    built=int(mm.group(1)) if mm else None
    # marker check on representative outputs
    checked=[]; hit=0
    for rel in ('index.html','specimens/1.html'):
        pth=stage/'public'/rel
        if pth.exists():
            checked.append(rel)
            if marker in pth.read_text(errors='replace'): hit+=1
    tpl.write_bytes(orig)
    out={'renderer':a.renderer,'nift_bin':a.nift_bin,'template':str(tpl),'marker':marker,'marker_checked':checked,'marker_hits':hit,'built':built,'measure':m,'status':m.get('rc')}
    Path(a.out).write_text(json.dumps(out,indent=2)+'\n')
    print(json.dumps({k:v for k,v in out.items() if k!='measure'},indent=2))
if __name__=='__main__': main()
