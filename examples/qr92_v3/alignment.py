"""Stepwise audit of the archived calculator decks. Never used for board signoff."""
from __future__ import annotations
import shutil
import argparse,concurrent.futures,os,re,subprocess,time
from pathlib import Path
from zipfile import ZipFile

from drive import INPUT,OUTPUT,BOARD,LOCK,RUNS,sha,read,write,check,once,params

SOURCE=INPUT/'设计计算/通用电路输入及日志.zip'
BASE=OUTPUT/'模型对照'
CASES=['export','rcd','matrix','feed']
NAMES=['analysis.inc','design_params.inc','parasitics.inc','support.inc','power_stage.inc',
       'coupling.inc','Flyback.cir','GenericFlybackPWM.lib','GenericQR_L6565.lib']

def stage(v,depth):
    lock=read(LOCK)
    key=f'{v}-{CASES[depth]}'
    subdir=BASE/key
    subdir.mkdir(exist_ok=True,parents=True)
    loc=('Vinmin' if v==252 else 'Vinmax')+'_标称负载/'
    with ZipFile(SOURCE) as z:files={k:z.read(loc+k).decode('utf-8-sig').replace('\r','') for k in NAMES}
    check(all(not re.search(r'(?im)^\s*\.(?:lib|include)\s+(?![A-Za-z0-9_.-]+\s*$)',s) for s in files.values()),'external dependency')
    design=files['design_params.inc']
    pars=params(design)
    check(pars['VIN']==v and abs(pars['R_SN1']-45082.6068595)<.1 and abs(pars['C_SN1']-5.6386822948e-9)<1e-11,'calculator config')
    overrides={}
    if depth>=1:
        overrides.update(R_SN1=lock['mounted_SI']['R1']+lock['mounted_SI']['R2'],C_SN1=lock['mounted_SI']['C3'])
    if depth>=2:
        L,K=lock['L_H'],lock['K']
        overrides.update(LP=L[0][0],LS1=L[1][1],LS2=L[2][2],K_0_1=K[0][1],K_0_2=K[0][2],K_1_2=K[1][2])
    for name,value in overrides.items():
        design=once(design,r'^\.param '+name+r'=\S+$','.param '+name+'='+format(value,'.15g'))
    files['design_params.inc']=design
    if depth>=3:
        stage=files['power_stage.inc']
        for part in ('LP','R_SN1','C_SN1'):
            stage=once(stage,'^'+part+r' .*$',lambda m:m[0].replace('vin_bus','local_bus'))
        p=lock['pcb_SI']
        stage+=f"\nLFEED vin_bus local_bus {p['PCB_FEED_L']:.13g} Rser={p['PCB_FEED_R']:.13g}\n"
        stage+='C22 local_bus esl22 22n Rser=.02\nL22 esl22 0 1n\n'
        files['power_stage.inc']=stage
    text=files['analysis.inc'].replace('threads=2','threads=1')
    for key_,expr in [('vds_pk','MAX V(drain,sense)'),('vds_min','MIN V(drain,sense)'),
                      ('pri_plus','MAX I(LP)'),('pri_minus','MIN I(LP)')]:
        text+='\n.meas tran audit_'+key_+' '+expr+' FROM {TLOAD-200/FSW} TO {TLOAD-10/FSW}\n'
    files['analysis.inc']=text
    info=dict(key=key,model_id=lock['model_id'],board_sha256=BOARD,source_sha256=sha(SOURCE),depth=depth,voltage_V=v,
              changed=overrides,feed_added=depth>=3,
              scope='通用控制器，独立 VCC 和等效负载。单因素递进诊断，不代替板级电路。')
    for name,txt in files.items():
        dst=subdir/name
        if dst.exists():check(dst.read_text(encoding='utf-8')==txt,'changed calculator deck '+key)
        else:dst.write_text(txt,encoding='utf-8')
    info['inputs']={n:sha(subdir/n) for n in files}
    write(subdir/'case.json',info)
    return subdir,info

def solve(job):
    folder,info,exe=job
    path=folder/'result.json';log=folder/'Flyback.log'
    if path.exists():
        prior=read(path)
        check(all(prior[k]==v for k,v in info.items()) and sha(log)==prior['log_sha256'],'prior replay')
        return
    print('running',info['key'],flush=True)
    start=time.monotonic()
    p=subprocess.run([str(exe),'-b',str(folder/'Flyback.cir')],cwd=folder,stdout=subprocess.DEVNULL,
             stderr=subprocess.STDOUT,timeout=3600,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    s=log.read_text('utf-8-sig',errors='replace')
    check(p.returncode==0 and 'Total elapsed time:' in s and 'Simulation Failed' not in s,s[-500:])
    vals={k:float(v) for k,v in re.findall(r'(?im)^(\w+): [^\n=]*=([-+.eE0-9]+)(?= FROM| at |$|\s)',s)}
    check(all(q in vals for q in ['audit_vds_pk','out1_winding_peak','out1_before','out1_winding_rms','fault_max','primary_rms']),str(vals))
    raw={p.name:sha(p) for p in folder.glob('Flyback*.raw')}
    record={**info,'solver_sha256':sha(exe),'log_sha256':sha(log),'raw_sha256':raw,'values':vals,'elapsed_s':time.monotonic()-start}
    write(path,record)
    check(read(path)==record and all(sha(folder/f)==h for f,h in info['inputs'].items()),'evidence')
    for f,h in raw.items():
        p=folder/f
        check(p.parent.parent==BASE and p.suffix=='.raw' and not p.is_symlink() and sha(p)==h,'raw reduction')
        p.unlink()
    print(info['key'],{k:round(vals[k],5) for k in ('out1_winding_peak','audit_vds_pk','out1_before')},flush=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--prepare',action='store_true')
    parser.add_argument('--jobs',type=int,default=1)
    args=parser.parse_args()
    exe=Path(os.getenv('LTSPICE_EXE') or shutil.which('LTspice.exe') or 'LTspice.exe')
    jobs=[(*stage(v,level),exe) for level in range(4) for v in (442,252)]
    if not args.prepare:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:list(pool.map(solve,jobs))
