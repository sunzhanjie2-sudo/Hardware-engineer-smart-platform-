"""Replay the real QR92 board in isolated, checksum-addressed LTspice case directories.

Requires the r10 design files. Input files are only read. Output excludes raw files after
verified reduction. No hardware, communication or instrument operations.
"""
from __future__ import annotations
import argparse
import concurrent.futures as pool
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

PLATFORM = Path(__file__).resolve().parents[2]
BASE = Path(os.getenv('QR92_ROOT', PLATFORM/'平台数据/工程/92W-QR反激')).resolve()
INPUT = BASE/'改版/r10'
OUTPUT = Path(os.getenv('QR92_STUDY', BASE/'研发验证/r10-V3')).resolve()
RUNS = OUTPUT/'电路仿真'
LOCK = OUTPUT/'冻结/模型.json'
BOARD = '55a61a4a39afa7b56f710211d53aedabcaa796be6c84a4870a5d8c81f539dfa7'
LIBS = ('parts.lib','qr_core.lib','STB20N95K5_V2.LIB','STPSC10H12G2Y-TR.LIB','pcb_parasitics.inc')
SOURCES = (*LIBS,'analysis.inc','run.inc','Flyback.cir')
NOMINAL = ('cold442','cold252','cold442-Rplus5','442up','252up','442down','252down',
           'fra442-full-refined','fra442-half-refined','fra252-full','fra252-half',
           'FRA工作点-252','FRA工作点-442','full252','full442')
SI = {'f':1e-15,'p':1e-12,'n':1e-9,'u':1e-6,'m':1e-3,'k':1e3,'meg':1e6,'r':1.,'':1.}

def read(p):
    return json.loads(Path(p).read_text(encoding='utf-8-sig'))

def write(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    part = path.with_suffix(path.suffix+'.writing')
    part.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    part.replace(path)

def sha(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

def digest(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()).hexdigest()

def check(condition, message):
    if not condition:
        raise ValueError(message)

def number(val):
    m=re.match(r'^([0-9.]+(?:e[-+]?\d+)?)(meg|[fpnumkr]?)(?:$|[ /])',val.lower())
    check(m,'unrecognised quantity '+val)
    return float(m[1])*SI[m[2]]

def bound(p, name):
    p=Path(p).resolve()
    path=(p/name).resolve()
    check(path.is_relative_to(p) and path.is_file(),'bad input '+str(name))
    return path

def once(s,pattern,to):
    out,n=re.subn(pattern,lambda m:to(m) if callable(to) else to,s,flags=re.M)
    check(n==1,pattern+' count='+str(n))
    return out

def params(s):
    return {m[1]:float(m[2]) for m in re.finditer(r'\b(\w+)=([+-]?[.\d]+(?:[Ee][+-]?\d+)?)(?=\s|$)',s)}

def template(name):
    f=INPUT/'电路仿真'/name
    item=read(f/'result-r10.json')
    check(item['board_sha256']==BOARD and set(item['inputs'])==set(SOURCES),name+' board mismatch')
    for key,h in item['inputs'].items():
        check(sha(f/key)==h,'input changed '+name+'/'+key)
    return f,item

def matrix_text(deck,L,K):
    for i,part in enumerate(('LP','LS1','LS2')):
        deck=once(deck,'^('+part+r' \S+ \S+) \S+ ',lambda m:m[1]+' '+format(L[i][i],'.15g')+' ')
    for name,i,k in [('Kp1',0,1),('Kp2',0,2),('K12',1,2)]:
        deck=once(deck,'^('+name+r' \S+ \S+) \S+$',lambda m:m[1]+' '+format(K[i][k],'.15g'))
    return deck

def freeze():
    check(not OUTPUT.is_relative_to(INPUT) and not OUTPUT.is_relative_to(BASE/'当前版'),'invalid study location')
    doc=read(INPUT/'报告输入.json')
    check(doc['board_sha256']==BOARD and doc['revision']=='r10','not the registered r10')
    sources={}
    def pin(key):
        e=doc['evidence'][key]
        src=bound(INPUT,e['path'])
        check(sha(src)==e['sha256'],'changed '+key)
        sources[key]=e
        return src
    check(sha(pin('PCB'))==BOARD,'board mismatch')
    for key in ['SCH','端口矩阵','板框与间距','改板对照','联合凭据','原生模型对照明细','热源','T1内部热点']:
        pin(key)
    matrix=read(pin('裕量矩阵'))['__transformer_simulation']['joint_margin']
    L,K=matrix['adopted_L_ports_H'],matrix['adopted_k_ports']
    check(matrix['port_order']==['P','OUT1','OUT2'] and len(L)==len(K)==3,'unexpected winding order')
    for i in range(3):
        check(L[i][i]>0 and K[i][i]==1,'diagonal')
        for k in range(3):
            check(math.isclose(L[i][k],L[k][i],rel_tol=1e-10)
                  and math.isclose(L[i][k],K[i][k]*math.sqrt(L[i][i]*L[k][k]),rel_tol=1e-10),'inconsistent L and k')
    a,b,c=K[0][1],K[0][2],K[1][2]
    check(abs(a)<1 and 1+2*a*b*c-a*a-b*b-c*c>0,'non-positive inductance matrix')
    parasitic=pin('PCB寄生模型')
    pcb_text=parasitic.read_text('ascii')
    check(BOARD in pcb_text,'parasitic mismatch')
    pcb=params(pcb_text)
    calc=read(pin('联合输入'))
    par=calc['parasitic_config']
    for suffix,rail in [('P',par),('MAIN',par['rails']['OUT1']),('AUX',par['rails']['OUT2'])]:
        for prop in ('L','R'):
            check(math.isclose(pcb['PCB_'+suffix+'_'+prop],rail[prop.lower()+('p' if suffix=='P' else '')+'_pcb'],rel_tol=1e-8),suffix+' parasitic mismatch')
    with pin('BOM').open(encoding='utf-8-sig') as f:
        bom={v['ref']:v for v in csv.DictReader(f)}
    check(all(v['board_sha256']==BOARD for v in bom.values()),'BOM revision')
    check(bom['U1']['MPN']=='L6565D' and bom['U2']['MPN']=='VO617A-3X018T' and '60:30:7' in bom['T1']['value'],'control/magnetics')
    vals={k:number(bom[k]['value']) for k in ('C1','C2','R1','R2','C3','R5','R15','C15','C16','C22','C4','C5','C10')}
    source,meta=template('full442')
    check(sha(parasitic)==meta['inputs']['pcb_parasitics.inc'],'different copper')
    master=matrix_text((source/'Flyback.cir').read_text('ascii'),L,K)
    runs=params((source/'run.inc').read_text('ascii'))
    for name,v in vals.items():
        tok=re.search('^'+name+r' \S+ \S+ (\S+)',master,re.M)[1]
        if name in ('R1','R2'):
            check(tok=='{39000*RTOL}',tok)
            applied=39000*runs['RTOL']
        elif name in ('R5','C3'):
            applied=runs[tok.strip('{}')]
        else: applied=number(tok)
        check(math.isclose(v,applied,rel_tol=1e-10),'BOM disagreement '+name)
    templates={}
    for name in NOMINAL:
        src,receipt=template(name)
        check(all(receipt['inputs'][k]==meta['inputs'][k] for k in LIBS),name+' differing library')
        cir=matrix_text((src/'Flyback.cir').read_text('ascii'),L,K)
        ref=master
        if name.startswith('cold'):
            ref=ref.replace('VIN HV_INPUT 0 {VIN}','VIN HV_INPUT 0 PWL(0 0 20m {VIN})').replace('LOAD_A','1')
            ref=once(ref,r'^\.ic .*$', '')
        elif name.startswith(('fra','FRA')):
            ref=ref.replace('R13 V60_PRE','R13 FB_SENSE')
            cir=once(cir,r'^(?:@1 V60_PRE FB_SENSE .+|Vprobe V60_PRE FB_SENSE 0)$','')
        tidy=lambda s:[x.strip() for x in s.splitlines() if x.strip() and not x.startswith('*')]
        check(tidy(ref)==tidy(cir),'unapproved topology delta '+name)
        p=params((src/'run.inc').read_text('ascii'))
        check(all(v==runs[k] for k,v in p.items() if k not in ('VIN','TSTEP','LOAD_A','LOAD_B','RTOL')),'param mismatch '+name)
        templates[name]=receipt['inputs']
    doc=dict(schema='hwflow.qr92.hardware.v3',revision='r10',board_sha256=BOARD,reference=sources,
             ports=matrix['port_order'],L_H=L,K=K,margin_factor=matrix['factor'],Lshort_H=matrix['adopted_primary_short_H'],
             mounted_SI=vals,pcb_SI=pcb,nominal=runs,templates=templates,
             master_sha256=hashlib.sha256(master.encode('ascii')).hexdigest(),
             scope='r10 裸板，分体散热，场解线性三端口漏感裕量 1.20。非线性、工艺离散和芯片内部行为须另验证。')
    doc['model_id']=digest(doc)
    if LOCK.exists():
        check(doc==read(LOCK),'freeze changed, select a new study directory')
    else:write(LOCK,doc)
    return doc

def prepare(spec,lock):
    name=spec['key']
    check(re.fullmatch(r'[A-Za-z0-9_工作点-]+',name),name)
    srcname=spec.get('source',name)
    src,rec=template(srcname)
    check(rec['inputs']==lock['templates'][srcname],'template mismatch')
    out=RUNS/name
    check(out.resolve().is_relative_to(OUTPUT.resolve()) and not out.is_symlink(),'invalid output')
    out.mkdir(parents=True,exist_ok=True)
    files={f:(src/f).read_bytes() for f in SOURCES}
    if spec.get('uvlo_test'):
        lib=files['qr_core.lib'].decode('ascii').replace('\r','')
        lib=once(lib,r'^BCOMP .+$',lambda m:m[0]+'*if(V(ACTIVE,COM)>.5,1,0)')
        files['qr_core.lib']=lib.replace('\n','\r\n').encode('ascii')
    deck=matrix_text((src/'Flyback.cir').read_text('ascii'),lock['L_H'],lock['K'])
    run=(src/'run.inc').read_text('ascii')
    analysis=(src/'analysis.inc').read_text('ascii')
    if 'source' in spec:
        from scenarios import apply
        deck,run,analysis=apply(deck,run,analysis,spec,lock)
    if '.tran ' in analysis and not srcname.startswith('FRA'):
        extra='V(xu1:q) V(xu1:fault) V(comp) I(VS_LED) I(VTA) V(aux_rect) V(start_d4) V(start_d2) V(cs) V(c22esl) V(drain) V(p_dot_s) V(start_d9) I(VS_D2) I(VS_D4) I(VS_D7) V(bias12) V(aux_ac) V(wind_main) V(tl_ref) V(zcd) I(VS_IC)'.split()
        new=' '.join(v for v in extra if v.lower() not in analysis.lower().split())
        analysis=once(analysis,r'^\.save [^\n]+$',lambda m:m[0]+' '+new).rstrip()+'\n'
    if spec.get("long_observation"):
        check(srcname=='cold442' and spec.get('idle') and spec['duration']==4.4,'not a matched long window')
        analysis=once(analysis,r'^\.save .+$','.save V(out60) V(sgnd) V(vcc) V(ACTIVE) V(gate) V(source) V(drain_in) V(xu1:q)')
    for f,txt in [('Flyback.cir',deck),('run.inc',run),('analysis.inc',analysis)]:
        files[f]=txt.replace('\r\n','\n').replace('\n','\r\n').encode('ascii')
    proof=dict(board_sha256=BOARD,model_id=lock['model_id'],case=spec,params=params(run),
               inputs={k:hashlib.sha256(v).hexdigest() for k,v in files.items()})
    if (out/'case.json').exists():
        check(read(out/'case.json')==proof and all(sha(out/k)==v for k,v in proof['inputs'].items()),'case changed '+name)
    else:
        check(not any(out.iterdir()),'not an empty output '+name)
        for key,data in files.items():(out/key).write_bytes(data)
        write(out/'case.json',proof)
    return out,proof

def execute(spec, lock, exe):
    out,item=prepare(spec,lock)
    name=spec['key']
    log=out/'Flyback.log'
    if (out/'solve.json').exists():
        done=read(out/'solve.json')
        check(done['inputs']==item['inputs'] and sha(log)==done['log_sha256'] and done['model_id']==lock['model_id'],'stale '+name)
        print('reused',name,flush=True)
        return
    check(shutil.disk_usage(out).free>12e9,'low disk')
    start=time.monotonic()
    print('running',name,flush=True)
    for alt in (False,True):
        cmd=[str(exe),*(['-alt'] if alt else []),'-b',str(out/'Flyback.cir')]
        p=subprocess.run(cmd,cwd=out,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),timeout=21600 if spec.get("long_observation") else 7200,
                         stdout=subprocess.DEVNULL,stderr=subprocess.STDOUT)
        body=log.read_text('utf-8-sig',errors='replace') if log.is_file() else ''
        if p.returncode==0 and 'Total elapsed time:' in body and not re.search('Simulation Failed|Time step too small|Fatal Error',body,re.I):
            break
        if not alt and body:shutil.copyfile(log,out/'normal-attempt.log')
    else:raise RuntimeError(name+' LTspice '+body[-500:])
    check(all(sha(out/k)==v for k,v in item['inputs'].items()),'input changed in-flight')
    raw={f.name:f.stat().st_size for f in out.glob('Flyback*.raw')}
    check(raw and all(v>0 for v in raw.values()),'no native samples')
    write(out/'solve.json',{**item,'elapsed_s':time.monotonic()-start,'log_sha256':sha(log),'solver':body.splitlines()[0],
          'mode':'Alternate' if alt else 'Normal','raw_sizes':raw,'solver_sha256':sha(exe)})
    print('solved',name,round(time.monotonic()-start,2),flush=True)

def get_cases(group):
    if group=='follow':
        from long_window import cases
        return cases()
    if group=='nominal':return [dict(key=k) for k in NOMINAL]
    from scenarios import groups
    return groups(group)

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('group',nargs='?',default='nominal')
    ap.add_argument('--jobs',type=int,default=6)
    ap.add_argument('--exe',default=os.getenv('LTSPICE_EXE') or shutil.which('LTspice.exe') or 'LTspice.exe')
    ap.add_argument('--prepare',action='store_true')
    ap.add_argument('--only',nargs='+')
    args=ap.parse_args()
    cases=get_cases(args.group)
    if args.only:
        cases=[s for s in cases if s['key'] in args.only]
        check({s['key'] for s in cases}==set(args.only),'unknown case')
    frozen=freeze()
    print('Model',frozen['model_id'],flush=True)
    for c in cases:prepare(c,frozen)
    if args.prepare:
        print('Prepared',len(cases))
        return
    errors=[]
    with pool.ThreadPoolExecutor(max_workers=min(max(1,args.jobs),12)) as workers:
        futures={workers.submit(execute,s,frozen,Path(args.exe).resolve()):s['key'] for s in cases}
        for f in pool.as_completed(futures):
            try:f.result()
            except Exception as exc:
                print('ERROR',futures[f],str(exc),flush=True)
                errors.append(futures[f])
    check(not errors,'failed: '+','.join(errors))

if __name__=='__main__': main()
