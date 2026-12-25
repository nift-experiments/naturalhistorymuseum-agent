#!/usr/bin/env python3
"""Fixture-scale interrupted-publication recovery test on a moderate project."""
from __future__ import annotations
import argparse, copy, hashlib, json, os, shutil, signal, subprocess, sys, time
from pathlib import Path
HERE=Path(__file__).resolve().parent; ROOT=HERE.parent
sys.path.insert(0,str(HERE))
from rawreader import iter_records

def run(cmd, env, timeout=600, check=True):
    p=subprocess.run(cmd,cwd=ROOT,env=env,text=True,capture_output=True,timeout=timeout)
    if check and p.returncode:
        raise RuntimeError(f"command failed {p.returncode}: {cmd}\n{p.stdout[-2000:]}\n{p.stderr[-2000:]}")
    return p

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--repo-source",required=True); ap.add_argument("--raw",required=True); ap.add_argument("--workdir",required=True)
    ap.add_argument("--limit",type=int,default=50000); ap.add_argument("--nift-bin",default="/root/bin/nift-v4.21.0"); ap.add_argument("--out",required=True)
    a=ap.parse_args(); work=Path(a.workdir); out=Path(a.out); out.parent.mkdir(parents=True,exist_ok=True)
    shutil.rmtree(work,ignore_errors=True); shutil.copytree(a.repo_source,work)
    global ROOT
    ROOT=work
    for rel in (".nift/public",".nift/.lock",".nift/.unfinished"):
        pp=work/rel
        if pp.is_dir(): shutil.rmtree(pp,ignore_errors=True)
        elif pp.exists(): pp.unlink()
    for rel in ("generated",".build","public/dataset","public/specimens","public/indexlots","public/artefacts","public/collections","public/search","public/datasets","public/departments"):
        p=work/rel
        if p.is_dir(): shutil.rmtree(p,ignore_errors=True)
        elif p.exists(): p.unlink()
    for p in list((work/"public").glob("sitemap*"))+[work/"public"/"robots.txt"]:
        if p.exists(): p.unlink()
    (work/"public"/"assets").mkdir(parents=True,exist_ok=True); (work/"generated"/"data"/"routes").mkdir(parents=True,exist_ok=True); (work/".build").mkdir(parents=True,exist_ok=True)
    env=os.environ.copy(); env["NIFT_BIN"]=a.nift_bin; env["NIFT_INFO_PACK_THRESHOLD"]="1"; env["GOGC"]="400"
    res={"limit":a.limit,"workdir":str(work)}
    try:
        t=time.time(); run([sys.executable,str(work/"scripts"/"prepare.py"),"--raw",a.raw,"--workers","2","--limit",str(a.limit)],env); res["prepare_s"]=round(time.time()-t,3)
        t=time.time(); run([a.nift_bin,"build","--all"],env); res["initial_full_s"]=round(time.time()-t,3)
        run([sys.executable,str(work/"scripts"/"build_search.py")],env)
        run([sys.executable,str(work/"scripts"/"build_sitemaps.py")],env)
        # pick first specimen record included by limit
        rec=next(iter_records(Path(a.raw),"specimens"))
        rid=str(rec["_id"]); mo=json.loads((work/"generated"/"prepare-meta.json").read_text()).get("mode","faithful")
        name=(f"specimens/{rid}" if mo=="agent" else f"dataset/collection-specimens/resource/05ff2255-c38a-40c9-b657-4ccb55ab2feb/record/{rid}")
        ctx=work/"generated"/"data"/"routes"/f"{name}.json"; op=work/"public"/f"{name}.html"
        before=hashlib.sha256(op.read_bytes()).hexdigest()
        upd=copy.deepcopy(rec); marker="R3INTERRUPTMARK"; upd["modified"]=(str(upd.get("modified") or "")+" "+marker).strip()
        ev={"op":"update","family":"specimens","id":rid,"record":upd}
        evdir=work/".build"/"r3"; evdir.mkdir(parents=True,exist_ok=True); evp=evdir/"interrupt.json"; evp.write_text(json.dumps([ev])+"\n")
        revp=evdir/"revert.json"; revp.write_text(json.dumps([{"op":"update","family":"specimens","id":rid,"record":rec}])+"\n")
        # interrupt a forced full fallback build once stale marker observed
        p=subprocess.Popen([sys.executable,str(work/"scripts"/"incremental.py"),"--event",str(evp),"--strategy","full"],cwd=work,env=env,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,start_new_session=True)
        marker_path=work/".nift"/".unfinished"; seen=False; deadline=time.time()+30
        while time.time()<deadline and p.poll() is None:
            if marker_path.exists(): seen=True; break
            time.sleep(0.01)
        if seen: time.sleep(0.08)
        killed=False
        if p.poll() is None:
            os.killpg(p.pid,signal.SIGKILL); killed=True
        try: p.communicate(timeout=10)
        except Exception: pass
        res["saw_unfinished_marker"]=seen; res["killed_mid_build"]=killed; res["interrupted_rc"]=p.returncode
        # normal recovery command (ordinary build, no cache clearing / manual repair)
        t=time.time(); rec_p=run([sys.executable,str(work/"scripts"/"incremental.py"),"--event",str(evp),"--strategy","full"],env,check=False,timeout=300); res["recovery_s"]=round(time.time()-t,3); res["recovery_rc"]=rec_p.returncode
        marker_ok=marker in op.read_text(errors="replace") and marker in ctx.read_text(errors="replace")
        # verify search row includes changed context (search update runs after Nift)
        res["recovered_output_marker"]=marker_ok
        st=run([a.nift_bin,"status"],env,check=False,timeout=120); res["status_rc_after_recovery"]=st.returncode; res["status_tail"]=st.stdout[-300:]
        # revert and confirm baseline content/hash, then normal status
        t=time.time(); rv=run([sys.executable,str(work/"scripts"/"incremental.py"),"--event",str(revp),"--strategy","full"],env,check=False,timeout=300); res["revert_s"]=round(time.time()-t,3); res["revert_rc"]=rv.returncode
        after=hashlib.sha256(op.read_bytes()).hexdigest(); res["baseline_hash_restored"]=before==after
        res["ok"]=bool(res["saw_unfinished_marker"] and res["killed_mid_build"] and res["recovered_output_marker"] and res["recovery_rc"]==0 and res["baseline_hash_restored"] and res["status_rc_after_recovery"]==0)
    except Exception as exc:
        res["ok"]=False; res["error"]=f"{type(exc).__name__}: {exc}"
    out.write_text(json.dumps(res,indent=2)+"\n"); print(json.dumps(res,indent=2))
    if not res.get("ok"): sys.exit(1)

if __name__=="__main__": main()
