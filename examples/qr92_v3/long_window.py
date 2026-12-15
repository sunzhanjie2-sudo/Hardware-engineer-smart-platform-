"""Matched long-window comparison, original cold model, same DC ramp and external open load."""
from __future__ import annotations
import shutil
import argparse,concurrent.futures,csv,gc,os
from pathlib import Path
import numpy as np
from drive import RUNS,freeze,prepare,execute,read,write,check,sha
from measure import native

def cases():
    base=dict(source='cold442',family='screen',vin=442,startup=True,load=0.,duration=4.4,idle=True,long_observation=True)
    return [
        dict(key='Long-C100-442',description='442 V 空载 4.4 s。仅加 100 nF 有向前馈并将 R23 改为 10 Ω，阈值和 C10 标称',
             candidate='C100-R10',ramp=100e-9,r23=10,**base),
        dict(key='Long-uvlo-442',description='442 V 空载 4.4 s。保持原板，只在欠压期间关闭行为模型中的 COMP 电流源',
             uvlo_test=True,**base)]

def trace(folder):
    t,ch=native(folder/'Flyback.raw')
    check(t[0]<1e-10 and abs(t[-1]-4.4)<1.e-8,'missing full observation window')
    # Exact extrema from every uncompressed point, one 0.5 ms bin at a time.
    edges=np.searchsorted(t,np.arange(8801)*.0005)
    edges[-1]=len(t)
    first=None
    restart=[]
    vmax=-np.inf
    q=ch['v(xu1:q)'];active=ch['v(active)']
    vcc=ch['v(vcc)']
    low=last0=vc0=np.inf
    high=last1=vc1=-np.inf
    rows=0
    with (folder/'idle.csv').open('w',encoding='utf-8',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(['time_s','port_V','VCC_V','active'])
        for j,(a,b) in enumerate(zip(edges,edges[1:])):
            if b<=a:continue
            def v(k):return ch['v('+k+')'][a:b].astype(float)
            gas=v('source')
            gate=v('gate')-gas
            x=v('out60')-v('sgnd')
            cap=v('vcc')
            vmax=max(vmax,float(np.max(v('drain_in')-gas)))
            low=min(low,float(x.min()));high=max(high,float(x.max()))
            if j>=8790:
                last0=min(last0,float(x.min()));last1=max(last1,float(x.max()))
                vc0=min(vc0,float(cap.min()));vc1=max(vc1,float(cap.max()))
            if first is None and (gate>3).any():first=float(t[a+(gate>3).argmax()])
            start=max(0,a-1)
            on=active[start:b]>.5
            steps=np.flatnonzero(on[1:]!=on[:-1])+1+start
            restart.extend(dict(time_s=float(t[k]),active=bool(active[k]>.5),VCC_V=float(vcc[k])) for k in steps)
            keep={a,b-1,a+int(x.argmax()),a+int(x.argmin()),a+int(cap.argmin()),a+int(cap.argmax()),*steps}
            for i in sorted(keep):
                writer.writerow([t[i],x[i-a],cap[i-a],int(active[i]>.5)])
                rows+=1
    cut=max(1,int(edges[-11]))
    count=int(np.sum((q[cut:]>.5)&(q[cut-1:-1]<=.5)))
    check(first is not None and rows>8800,'long sweep invalid')
    return dict(window_s=[float(t[0]),float(t[-1])],first_gate_s=first,uvlo_edges=restart,uvlo_edge_count=len(restart),
                switches_last=count,VDS_window_V=vmax,output_V=[low,high],output_last5_V=[last0,last1],
                VCC_last5_V=[vc0,vc1],points=len(t),decimation_s=.0005)

def solve(case,lock,exe,clean):
    folder,item=prepare(case,lock)
    execute(case,lock,exe)
    source=read(folder/'solve.json')
    check(all(source[k]==v for k,v in item.items()),'source binding')
    result=folder/'result.json'
    if not result.exists():
        raw={k:sha(folder/k) for k in source['raw_sizes']}
        rec=trace(folder)
        write(result,{**source,'derived':{'idle.csv':sha(folder/'idle.csv')},'raw_sha256':raw,
                   'reducer_sha256':sha(__file__),'values':rec})
    logged=read(result)
    check(all(logged[k]==v for k,v in source.items()) and sha(folder/'idle.csv')==logged['derived']['idle.csv'],'review changed')
    if clean:
        gc.collect()
        for name,h in logged['raw_sha256'].items():
            file=folder/name
            if not file.exists():continue
            check(name in ('Flyback.raw','Flyback.op.raw') and not file.is_symlink() and file.resolve().parent==folder and sha(file)==h,'unexpected scratch file')
            file.unlink()
    print('reviewed',folder.name,logged['values'],flush=True)

if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--exe',default=os.getenv('LTSPICE_EXE') or shutil.which('LTspice.exe') or 'LTspice.exe')
    ap.add_argument('--jobs',type=int,default=2)
    ap.add_argument('--clean',action='store_true')
    args=ap.parse_args()
    lock=freeze()
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1,min(2,args.jobs))) as pool:
        list(pool.map(lambda spec:solve(spec,lock,Path(args.exe).resolve(),args.clean),cases()))
