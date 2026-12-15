"""Independent VCC KCL replay with the original circuit, stop time and solver.
Record actual string, clamp, capacitor and IC currents. Additional probes do
not create new sweep cases or overwrite data from the original measurement.
"""
from __future__ import annotations
import argparse, concurrent.futures, csv, io, os, re, shutil, subprocess, gc
from pathlib import Path
import numpy as np
from drive import (RUNS, OUTPUT, LOCK, SOURCES, sha, read, write, check, once)
from measure import native

ROOT=OUTPUT/'核查/辅助接管'
IDS=('BootLate-252','BootEarly-442','BootEarly-252','BootLate-442','cold252','cold442','cold442-Rplus5')
PROBES='.save V(gate) V(source) V(vcc) V(hv_bus) V(xu1:q) I(VS_D4) I(VS_IC) I(VS_D9) I(R19) I(R23) I(C10) I(C11)'
W=.005
STEP=.0005

def currents(path,doc):
    t,ch=native(path)
    orig=doc['values']
    check(abs(t[-1]-orig['window_s'][-1])<1e-7 and t[0]<1e-7,'replay incomplete')
    g=ch['v(gate)']-ch['v(source)']>3
    check(g.any(),'no drive')
    first=float(t[g.argmax()])
    # Use the same 0.5 ms search grid, with trapezoidal integrals interpolated at
    # the exact edges. The lower integration bound is never the first sample.
    a=np.arange(first,min(first+.045,float(t[-1])-W),STEP)
    b=a+W
    vcc=ch['v(vcc)'];q=ch['v(xu1:q)']
    rise=np.flatnonzero((q[1:]>.5)&(q[:-1]<=.5))+1
    ax,bx=np.searchsorted(t,a),np.searchsorted(t,b)
    nr=np.searchsorted(rise,bx)-np.searchsorted(rise,ax)
    lower=np.array([np.min(vcc[l:r]) for l,r in zip(ax,bx)])
    zone=slice(ax[0]-1,bx[-1]+1)
    x=t[zone];dt=np.diff(x)
    def integrals(axis,index,y,cum):
        left=index-ax[0]
        f=axis-x[left]
        div=np.divide(f,dt[left],out=np.zeros_like(f),where=dt[left]>0.)
        return cum[left]+f*(y[left]+.5*div*(y[left+1]-y[left]))
    def mean(y):
        cum=np.r_[0.,np.cumsum(dt*.5*(y[1:]+y[:-1]))]
        return (integrals(b,bx,y,cum)-integrals(a,ax,y,cum))/W
    def amps(name):return mean(ch['i('+name+')'][zone].astype(float))
    aux,ic,clamp,rstart,r23,c10,c11=(amps(k) for k in ('vs_d4','vs_ic','vs_d9','r19','r23','c10','c11'))
    r=328000*doc['case'].get('rstart_scale',1.)
    bus=ch['v(hv_bus)'][zone].astype(float)
    vs=vcc[zone].astype(float)
    leak=mean(25e-6*np.clip(vs,0.,1.))
    ideal=mean((bus-vs)/r)
    need=ic+clamp+leak-rstart
    spare=r23-need
    residual=spare-(c10+c11)
    validity=(lower>doc['params']['UVOFF'])&(nr>=5)&(need>0.)
    ok=validity&(spare>=0.)
    pos=int(ok.argmax()) if ok.any() else None
    def peak(x):return float(np.max(np.abs(x)))
    summary=dict(first_gate_s=first,original_gate_s=orig['first_gate_s'],original_328k_s=orig['takeover_s'],
       Rstart_ohm=r,observed_s=float(t[-1]),window_s=W,step_s=STEP,
       verified_s=float(b[pos]) if pos is not None else None,verified_window=pos,
       max_KCL_error_A=peak(residual),max_Rstart_error_A=peak(rstart-ideal),max_D4_R23_error_A=peak(r23-aux),
       reason='复测使用 R19 实际电流。辅助经 R23 充入 VCC，计入 IC、D9 和 C10 漏电，净电流并与 C10、C11 支路核对。只诊断起振后前 45 ms 的滑动窗，不代表长期自供稳定。')
    h=io.StringIO(newline='')
    wr=csv.writer(h,lineterminator='\n')
    wr.writerow(['start_s','end_s','pulses','VCC_min_V','D4_A','R23_A','start_A','IC_A','clamp_A','leak_A','net_A','capacitors_A','residual_A','enough'])
    wr.writerows(zip(a,b,nr,lower,aux,r23,rstart,ic,clamp,leak,spare,c10+c11,residual,ok.astype(int)))
    return summary,h.getvalue()

def verified(key):
    src=RUNS/key;out=ROOT/key
    data=read(out/'电荷核对.json')
    result=read(src/'result.json')
    check(data['model_id']==read(LOCK)['model_id']==result['model_id'] and data['case']==key,'replay identity')
    check(data['original_sha256']==sha(src/'result.json') and data['solver_sha256']==result['solver_sha256'],'replay link')
    check(all(sha(out/k)==v for k,v in data['files'].items()),'replay file changed')
    check(all(data['files'][s]==result['inputs'][s] for s in SOURCES if s!='analysis.inc'),'changed circuit')
    check(once((src/'analysis.inc').read_text('ascii'),r'^\.save .*$',PROBES)==(out/'analysis.inc').read_text('ascii'),'changed analysis')
    return data

def replay(key,exe,prepare):
    src=RUNS/key;out=ROOT/key
    check(out.resolve().parent==ROOT.resolve() and ROOT.resolve().is_relative_to(OUTPUT.resolve()),'unexpected output')
    out.mkdir(parents=True,exist_ok=True)
    item=read(src/'result.json')
    target=out/'电荷核对.json'
    if target.exists():
        verified(key);print('verified',key,flush=True);return
    for s in SOURCES:
        check(sha(src/s)==item['inputs'][s],'input mismatch')
        if s=='analysis.inc':
            v=once((src/s).read_text('ascii'),r'^\.save .*$',PROBES)
            (out/s).write_text(v,encoding='ascii')
        else:shutil.copyfile(src/s,out/s)
    if prepare:return
    check(sha(exe)==item['solver_sha256'] and item['mode']=='Normal','unexpected solver')
    check(shutil.disk_usage(out).free>12e9,'low disk')
    print('replay',key,flush=True)
    cmd=[str(exe),'-b',str(out/'Flyback.cir')]
    proc=subprocess.run(cmd,cwd=out,timeout=7200,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),
                        stdout=subprocess.DEVNULL,stderr=subprocess.STDOUT)
    log=(out/'Flyback.log').read_text('utf-8-sig',errors='replace')
    check(proc.returncode==0 and 'Total elapsed time:' in log and not re.search('Simulation Failed|Time step too small|Fatal Error',log,re.I),log[-500:])
    details,tables=currents(out/'Flyback.raw',item)
    (out/'电荷窗口.csv').write_text(tables,encoding='utf-8',newline='')
    hashes={x.name:sha(x) for x in out.glob('Flyback*.raw')}
    write(target,dict(case=key,model_id=item['model_id'],solver_sha256=sha(exe),original_sha256=sha(src/'result.json'),
         replay_sha256=sha(__file__),raw_sha256=hashes,files={k:sha(out/k) for k in (*SOURCES,'Flyback.log','电荷窗口.csv')},**details))
    verified(key)
    gc.collect()
    for name,h in hashes.items():
        path=out/name
        check(name in ('Flyback.raw','Flyback.op.raw') and not path.is_symlink() and path.resolve().parent==out and sha(path)==h,'unexpected scratch file')
        path.unlink()
    print(key,'328k',details['original_328k_s'],'verified',details['verified_s'],'charge drift (A)',details['max_KCL_error_A'],flush=True)

if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--exe',default=os.getenv('LTSPICE_EXE') or shutil.which('LTspice.exe') or 'LTspice.exe')
    ap.add_argument('--jobs',type=int,default=2)
    ap.add_argument('--prepare',action='store_true')
    ap.add_argument('--only',nargs='+',choices=IDS)
    a=ap.parse_args()
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1,min(4,a.jobs))) as pool:
        list(pool.map(lambda k:replay(k,Path(a.exe).resolve(),a.prepare),dict.fromkeys(a.only or IDS)))
