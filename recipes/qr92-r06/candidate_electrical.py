"""Run discrete-board feedback candidates with the same line, load edge and device models."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

from report_figures import digest, wave
from transient_decks import INPUTS

# R15, C15, C16. The same 100 uF low-ESR C10 is used for every candidate.
NETWORKS = {'orig':('10k','51n','5.1n'), 'fast':('10k','10n','1n'),
            'gain':('33k','15n','470p'), 'lead':('47k','4.7n','330p'),
            'low':('3.3k','15n','1n'), 'short':('15k','2.2n','220p'),
            'hf':('10k','1n','100p'),'mid':('6.8k','4.7n','330p'),
            'p54':('68k','15n','330p'),'p62':('68k','22n','330p'),
            'p49':('47k','22n','330p'),'p69':('100k','15n','330p')}


def one(source, dest, exe, name, vin, direction, maxtime):
    target=dest/f'{name}-{vin}-{direction}'
    target.mkdir(parents=True,exist_ok=True)
    for filename in INPUTS:shutil.copyfile(source/filename,target/filename)
    deck=target/'Flyback.cir'; text=deck.read_text(encoding='ascii')
    r,c,z=NETWORKS[name]
    modifications={'R15 TL_K compz 10k':f'R15 TL_K compz {r}', 'C15 compz TL_REF 51n':f'C15 compz TL_REF {c}',
        'C16 TL_K TL_REF 5.1n':f'C16 TL_K TL_REF {z}', 'C10 VCC 0 100u Rser=.31':
        'C10 VCC 0 100u Rser=.030\nB_C10LEAK VCC 0 I=25u*limit(V(VCC),0,1)'}
    for old,new in modifications.items():
        if text.count(old)!=1:raise ValueError('Unexpected board netlist '+old)
        text=text.replace(old,new)
    deck.write_text(text,encoding='ascii');inc=target/'run.inc';params=inc.read_text(encoding='ascii')
    params=params.replace('VIN=442',f'VIN={vin}')
    if direction=='down':params=params.replace('LOAD_A=0.1 LOAD_B=0.9','LOAD_A=0.9 LOAD_B=0.1')
    inc.write_text(params,encoding='ascii')
    analysis=target/'analysis.inc'; text=analysis.read_text(encoding='ascii')
    text=re.sub(r'(?m)^\.save .*$', '.save V(out60) V(sgnd) V(drain_in) V(source) V(vcc) V(xu1:q) V(xu1:fault) V(comp) V(active) V(gate) V(cs) V(rect_main) V(v60_pre) V(aux_rect) V(aux_ac) V(clamp) V(drainclamp) I(VQ) I(VS_D3)',text)
    analysis.write_text(text,encoding='ascii'); log=target/'Flyback.log';raw=target/'Flyback.raw'
    for path in (log,raw):path.unlink(missing_ok=True)
    with (target/'solver-console.log').open('wb') as f:
        subprocess.run([str(exe),'-b',str(deck)],cwd=target,stdout=f,stderr=subprocess.STDOUT,check=True,timeout=maxtime,
                       creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
    if 'Total elapsed time:' not in log.read_text(encoding='utf-8-sig',errors='replace') or not raw.is_file():raise RuntimeError('LTspice did not finish '+str(target))
    metrics=wave(target)
    metrics.update(network=NETWORKS[name],direction=direction,line_V=vin,source={k:digest(source/k) for k in INPUTS},
                   files={k:digest(target/k) for k in (*INPUTS,'Flyback.log','Flyback.raw')})
    (target/'metrics.json').write_text(json.dumps(metrics,indent=2,ensure_ascii=False,allow_nan=False),encoding='utf-8')
    print(target.name,metrics['post_V'],metrics['settle2_ms'],metrics['post_vds_V'],flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    for name in ('source','dest','exe'):parser.add_argument(name,type=Path)
    parser.add_argument('names',nargs='+',choices=NETWORKS);parser.add_argument('--lines',nargs='+',type=int,default=[442]);parser.add_argument('--directions',nargs='+',choices=['up','down'],default=['up']);parser.add_argument('--workers',type=int,default=2)
    a=parser.parse_args(); calls=[(name,vin,d) for name in a.names for vin in a.lines for d in a.directions]
    with ThreadPoolExecutor(max_workers=a.workers) as pool:
        list(pool.map(lambda row:one(a.source.resolve(),a.dest.resolve(),a.exe.resolve(),*row,1800),calls))
