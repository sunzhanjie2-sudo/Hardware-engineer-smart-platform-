"""Validate the routed candidate with native copper, two cold starts and four load edges."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from types import SimpleNamespace

import numpy as np
from candidate_electrical import NETWORKS
from report_figures import digest, raw_contents, wave
from transient_decks import INPUTS


def module(path):
    spec=importlib.util.spec_from_file_location(path.stem,path);obj=importlib.util.module_from_spec(spec);spec.loader.exec_module(obj);return obj


def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))


def run(args,key):
    cold,vin=key.startswith('cold'),int(re.search(r'\d+',key)[0]);up=key.endswith('up')
    target=(args.out/'板级验证' if args.scale==1 else args.out/'寄生敏感性'/f'倍数-{args.scale:g}')/key
    target.mkdir(parents=True,exist_ok=True)
    base=args.run/'qr'/(key if cold else 'load442');inc=args.inc
    for n in INPUTS:shutil.copyfile(inc if n=='pcb_parasitics.inc' else base/n,target/n)
    deck=target/'Flyback.cir';text=deck.read_text(encoding='ascii');r,c,z=NETWORKS[args.network]
    for old,new in [('R15 TL_K compz 10k','R15 TL_K compz '+r),('C15 compz TL_REF 51n','C15 compz TL_REF '+c),('C16 TL_K TL_REF 5.1n','C16 TL_K TL_REF '+z),
                ('C10 VCC 0 100u Rser=.31','C10 VCC 0 100u Rser=.030\nB_C10LEAK VCC 0 I=25u*limit(V(VCC),0,1)')]:
        if text.count(old)!=1:raise ValueError(old)
        text=text.replace(old,new)
    deck.write_text(text,encoding='ascii')
    runinc=target/'run.inc';s=runinc.read_text(encoding='ascii');s=re.sub(r'\bVIN=\d+','VIN='+str(vin),s)
    s,n=re.subn(r'\bPCB_SCALE=1\b','PCB_SCALE='+str(args.scale),s);assert n==1
    if not cold and not up:s=s.replace('LOAD_A=0.1 LOAD_B=0.9','LOAD_A=0.9 LOAD_B=0.1')
    runinc.write_text(s,encoding='ascii');analysis=target/'analysis.inc';s=analysis.read_text(encoding='ascii')
    stop=2.24 if cold and vin==252 else 1.24 if cold else .085
    s,n=re.subn(r'(?m)^\.tran 0 [\d.]+ 0 0$',f'.tran 0 {stop:g} 0 0',s);assert n==1
    analysis.write_text(s,encoding='ascii');native=target/'Flyback.raw'
    log=target/'Flyback.log'
    previous_failure=log.is_file() and 'Convergence Failure' in log.read_text(encoding='utf-8-sig',errors='replace')
    attempts=[('standard',[],s),('fine',[],s.replace(f'.tran 0 {stop:g} 0 0',f'.tran 0 {stop:g} 0 0.5u')+'\n.options itl4=300\n'),
              ('alternate',['-alt'],s.replace(f'.tran 0 {stop:g} 0 0',f'.tran 0 {stop:g} 0 0.2u')+'\n.options itl4=500\n')]
    if previous_failure:
        shutil.copyfile(log,target/'initial-convergence.log')
        attempts=attempts[1:]
    for solver,flags,analysis_text in attempts:
        analysis.write_text(analysis_text,encoding='ascii')
        with (target/'console.log').open('wb') as f:
            job=subprocess.run([str(args.exe),*flags,'-b',str(deck)],cwd=target,timeout=3200,stdout=f,stderr=subprocess.STDOUT,
                               creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        message=log.read_text(encoding='utf-8-sig',errors='replace')
        if job.returncode==0 and 'Total elapsed time:' in message and 'Simulation Failed' not in message:break
        shutil.copyfile(log,target/(solver+'-convergence.log'))
        if 'Convergence Failure' not in message:raise RuntimeError('Incomplete LTspice run '+key)
    else:raise RuntimeError('LTspice convergence exhausted '+key)
    raw,columns=raw_contents(native);cols={name:i-1 for i,name in enumerate(columns) if i};t=np.abs(raw['time'])
    if t[-1]<stop-1e-8 or np.any(np.diff(t)<0):raise ValueError('时间窗不完整')
    def trace(name):return raw['data'][:,cols[name.lower()]]
    opts=SimpleNamespace(seconds=stop,rcs=.47,rcd_each=13700.,rcd_ratio=1.,rcd_parallel=True,pcb_scale=args.scale,uvoff=9.5,
                d3_vendor=True,d3_1200=False,compress=0,step_at=None if cold else .025,step_load=None if cold else (.9 if up else .1))
    original=module(args.project/'electrical/run_qr_spice.py');data=original.metrics(SimpleNamespace(time=t,names=cols,trace=trace),opts,vin,target)
    if data['device_losses_W']:
        # The original postprocessor embeds the old electrolytic ESR in its loss formula.
        data['device_losses_W']['C10']*=.03/.31
        data['device_losses_W']['C10']+=25e-6*data['startup']['vcc_max_V']
    window=t>=stop-.010;tw=t[window];out=trace('v(out60)')[window]-trace('v(sgnd)')[window]
    vp=trace('v(v60_pre)')[window]-trace('v(sgnd)')[window];vi=trace('v(hv_input)')[window];ip=-trace('i(vin)')[window]
    avg=lambda ys:float(np.trapezoid(ys,tw)/(tw[-1]-tw[0]))
    frac=1 if cold else .9 if up else .1;pin=avg(vi*ip);po=avg(out*out*frac/39.1304347826)
    data['final10ms']=dict(output_V=[float(out.min()),float(out.max())],mean_V=avg(out),power_out_W=po,power_in_W=pin,
                          energy_ratio=po/pin,output_cap_energy_change_W=.5*.00045*(float(vp[-1])**2-float(vp[0])**2)/(tw[-1]-tw[0]))
    if not cold:data['step']=wave(target);data['pre5ms_J2_range_V']=[float(f((trace('v(out60)')-trace('v(sgnd)'))[(t>=.020)&(t<.025)])) for f in (np.min,np.max)]
    data['solver']=solver
    data['board_sha256']=digest(args.out/'KiCad/QR_Flyback.kicad_pcb');data['deck_sha256']={n:digest(target/n) for n in INPUTS};data['raw_sha256']=digest(native);data['log_sha256']=digest(log)
    (target/'result.json').write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8');print(key,data['final10ms'],flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    for k in ('project','run','out','exe'):p.add_argument(k,type=lambda s:Path(s).resolve())
    p.add_argument('--network',choices=NETWORKS,default='fast');p.add_argument('--workers',type=int,default=2);p.add_argument('cases',nargs='*')
    p.add_argument('--scale',type=float,choices=(.5,1.,1.5),default=1.)
    a=p.parse_args();q=module(a.project/'calculation/prepare.py');loops=read(a.out/'loops.json')
    if (a.out/'版本核对.json').is_file():
        from board_identity import exact_solver_inputs
        exact_solver_inputs(a.out);loops=read(a.out/'签核图板/loops.json')
    if loops['board_sha256']!=digest(a.out/'KiCad/QR_Flyback.kicad_pcb'):raise ValueError('铜提取与 r07 板卡不匹配')
    a.inc=a.out/('签核图板/pcb_parasitics.inc' if (a.out/'版本核对.json').is_file() else 'pcb_parasitics.inc')
    q.export_spice(loops,a.inc)
    with ThreadPoolExecutor(max_workers=a.workers) as pool:list(pool.map(lambda k:run(a,k),a.cases or ('cold252','cold442','442up','442down','252up','252down')))
