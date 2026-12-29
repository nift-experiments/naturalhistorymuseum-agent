#!/usr/bin/env python3
"""Consistent Linode measurement wrapper: wall, CPU, max RSS, cgroup memory/IO, swap."""
import argparse, json, os, re, shutil, subprocess, sys, time, uuid
from pathlib import Path

def parse_time_v(text):
    out={}
    for key,pat in [('user_s',r'User time \(seconds\):\s*([0-9.]+)'),('system_s',r'System time \(seconds\):\s*([0-9.]+)'),
                    ('max_rss_kib',r'Maximum resident set size \(kbytes\):\s*(\d+)'),
                    ('minor_faults',r'Minor \(reclaiming a frame\) page faults:\s*(\d+)'),
                    ('major_faults',r'Major \(requiring I/O\) page faults:\s*(\d+)'),
                    ('fs_inputs',r'File system inputs:\s*(\d+)'),('fs_outputs',r'File system outputs:\s*(\d+)'),
                    ('voluntary_ctx',r'Voluntary context switches:\s*(\d+)'),('involuntary_ctx',r'Involuntary context switches:\s*(\d+)'),
                    ('swaps',r'Swaps:\s*(\d+)')]:
        m=re.search(pat,text)
        if m: out[key]=float(m.group(1)) if '.' in m.group(1) else int(m.group(1))
    return out

def meminfo():
    d={}
    try:
        for line in Path('/proc/meminfo').read_text().splitlines():
            k,v=line.split(':',1); d[k]=int(v.strip().split()[0])
    except Exception: pass
    return {k:d.get(k) for k in ('MemTotal','MemAvailable','Cached','Dirty','Writeback','SwapTotal','SwapFree')}

def cgroup_create(label):
    base=Path('/sys/fs/cgroup')
    if not (base/'cgroup.controllers').exists(): return None
    p=base/f'nhm-v424-{label[:24]}-{uuid.uuid4().hex[:8]}'
    try:
        p.mkdir()
        (p/'memory.max').write_text('max')
        return p
    except Exception:
        return None

def read_vmstat():
    d={}
    try:
        for line in Path('/proc/vmstat').read_text().splitlines():
            parts=line.split()
            if len(parts)==2 and parts[0] in ('pswpin','pswpout','pgmajfault','pgfault'):
                d[parts[0]]=int(parts[1])
    except Exception: pass
    return d

def read_pressure(path='/proc/pressure/memory'):
    out={}
    try:
        for line in Path(path).read_text().splitlines():
            parts=line.split()
            if not parts: continue
            kind=parts[0]
            vals={}
            for x in parts[1:]:
                if '=' in x:
                    k,v=x.split('=',1); vals[k]=float(v)
            out[kind]=vals
    except Exception: pass
    return out

def cgroup_read(p):
    out={}
    try:
        for line in (p/'memory.stat').read_text().splitlines():
            parts=line.split()
            if len(parts)==2: out[parts[0]]=int(parts[1])
        out['memory.current']=int((p/'memory.current').read_text())
        try: out['swap.current']=int((p/'memory.swap.current').read_text())
        except Exception: out['swap.current']=0
        try:
            ev={}
            for line in (p/'memory.events').read_text().splitlines():
                parts=line.split()
                if len(parts)==2: ev[parts[0]]=int(parts[1])
            out['events']=ev
        except Exception: pass
        try:
            mp={}
            for line in (p/'memory.pressure').read_text().splitlines():
                parts=line.split()
                if not parts: continue
                kind=parts[0]; vals={}
                for x in parts[1:]:
                    if '=' in x:
                        k,v=x.split('=',1); vals[k]=float(v)
                mp[kind]=vals
            out['pressure']=mp
        except Exception: pass
        try:
            cs={}
            for line in (p/'cpu.stat').read_text().splitlines():
                parts=line.split()
                if len(parts)==2: cs[parts[0]]=int(parts[1])
            out['cpu_usage_usec']=cs.get('usage_usec',0)
        except Exception: pass
    except Exception:
        pass
    return out

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--label',required=True); ap.add_argument('--out',required=True)
    ap.add_argument('--cwd',default='.'); ap.add_argument('--log')
    ap.add_argument('--env',action='append',default=[])
    ap.add_argument('cmd',nargs=argparse.REMAINDER)
    a=ap.parse_args()
    cmd=a.cmd
    if cmd and cmd[0]=='--': cmd=cmd[1:]
    if not cmd: raise SystemExit('missing command')
    outdir=Path('/root/out'); outdir.mkdir(parents=True,exist_ok=True)
    log=Path(a.log) if a.log else outdir/f'{a.label}.log'
    timefile=outdir/f'{a.label}.time'
    env=os.environ.copy()
    for kv in a.env:
        if '=' in kv:
            k,v=kv.split('=',1); env[k]=v
    cg=cgroup_create(a.label); wrapper=[]
    if cg is not None:
        wrapper=['sh','-c',f'echo $$ > {cg}/cgroup.procs; exec "$@"','wrap','/usr/bin/time','-v','-o',str(timefile),*cmd]
    else:
        wrapper=['/usr/bin/time','-v','-o',str(timefile),*cmd]
    before=meminfo(); vm_before=read_vmstat(); pressure_before=read_pressure(); t0=time.perf_counter(); samples=[]; max_cg=None; last_cg=None
    with open(log,'wb') as lf:
        p=subprocess.Popen(wrapper,cwd=a.cwd,env=env,stdout=lf,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL)
        while True:
            rc=p.poll()
            if cg is not None:
                st=cgroup_read(cg)
                if st:
                    last_cg=st
                    cur=st.get('memory.current',0); anon=st.get('anon',0); filev=st.get('file',0); sw=st.get('swap.current',0)
                    samples.append((cur,anon,filev,sw))
                    if max_cg is None or cur>max_cg[0]: max_cg=(cur,anon,filev,sw)
            if rc is not None: break
            time.sleep(0.05)
        rc=p.wait()
        if cg is not None:
            st=cgroup_read(cg)
            if st: last_cg=st
    wall=time.perf_counter()-t0
    after=meminfo(); vm_after=read_vmstat(); pressure_after=read_pressure()
    rec={'label':a.label,'cmd':cmd,'cwd':a.cwd,'env':a.env,'rc':rc,'wall_s':round(wall,4),
         'log':str(log),'meminfo_before':before,'meminfo_after':after,'cgroup':str(cg) if cg else None,
         'vmstat_before':vm_before,'vmstat_after':vm_after,
         'vmstat_delta':{k:(vm_after.get(k,0)-vm_before.get(k,0)) for k in sorted(set(vm_before)|set(vm_after))},
         'system_memory_pressure_before':pressure_before,'system_memory_pressure_after':pressure_after}
    if timefile.exists():
        rec.update(parse_time_v(timefile.read_text(errors='replace')))
    if samples:
        rec['cg_peak_current_mib']=round(max(s[0] for s in samples)/1048576,2)
        rec['cg_peak_anon_mib']=round(max(s[1] for s in samples)/1048576,2)
        rec['cg_peak_file_mib']=round(max(s[2] for s in samples)/1048576,2)
        rec['cg_peak_swap_mib']=round(max(s[3] for s in samples)/1048576,2)
        rec['cg_samples']=len(samples)
    if last_cg:
        rec['cg_memory_events']=last_cg.get('events',{})
        rec['cg_memory_pressure']=last_cg.get('pressure',{})
    if cg is not None:
        try: shutil.rmtree(cg,ignore_errors=True)
        except Exception: pass
    try:
        txt=log.read_text(errors='replace'); rec['stdout_tail']=txt[-2000:]
    except Exception: pass
    Path(a.out).write_text(json.dumps(rec,indent=2)+'\n')
    print(json.dumps({k:rec.get(k) for k in ('label','rc','wall_s','user_s','system_s','max_rss_kib','cg_peak_anon_mib','cg_peak_current_mib','fs_inputs','fs_outputs')}))
    raise SystemExit(rc)

if __name__=='__main__': main()
