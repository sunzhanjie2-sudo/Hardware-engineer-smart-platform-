"""Re-observe the two original calculator exports, without waveform compression.
No parameter, topology, integration tolerance or timing changes. The ±edge
windows partition existing integrals, never filter or replace the actual peaks.
"""
from __future__ import annotations
import argparse, concurrent.futures, io, csv, gc, os, re, shutil, subprocess
from pathlib import Path
import numpy as np
from drive import OUTPUT,read,write,sha,check,once,params
from measure import native
from alignment import BASE,NAMES
ROOT=OUTPUT/'核查/边沿分解'
CURRENTS={'LP':'lp','Q1':'xq1:smain','Coss':'xq1:coss','sn_D':'xd_sn1:dmain','sn_C':'xd_sn1:cj',
          'body':'xq1:xbody:dmain','LS1':'ls1','D1':'xd_o1:dmain','CJ1':'xd_o1:cj',
          'LS2':'ls2','D2':'xd_o2:dmain','CJ2':'xd_o2:cj','C_O1C':'xc_o1_3:cmain','C_O2B':'xc_o2_2:cmain'}
WINS=(100,250,500)
def extract(folder,raw):
    t,d=native(raw)
    p=params((folder/'design_params.inc').read_text('utf-8'))
    a,b=p['TLOAD']-200/p['FSW'],p['TLOAD']-10/p['FSW']
    check(t[0]<a<b<t[-1] and abs(t[-1]-p['TSTOP'])<1e-7,'incomplete time trace')
    i,j=np.searchsorted(t,[a-2e-6,b+2e-6])
    t=t[i:j]
    def ch(k):return d[k][i:j].astype(float)
    currents={k:ch('i('+v+')') for k,v in CURRENTS.items()}
    # For this exported behavioral switch the stored trace has the opposite
    # reference to current leaving the drain. Keep the sign test independent.
    currents['Q1']*=-1
    gate=ch('v(gate)')-ch('v(sense)')
    edge=np.flatnonzero((gate[1:]>=p['VG']/2)!=(gate[:-1]>=p['VG']/2))
    e=t[edge]+(p['VG']/2-gate[edge])/(gate[edge+1]-gate[edge])*(t[edge+1]-t[edge])
    check(len(e)>10 and np.min(np.diff(e))>1e-6,'edge windows would overlap')
    ab=np.array([a,b])
    dt=np.diff(t)
    keep=(t>=a)&(t<=b)
    def prefix(y):
        cum=np.r_[0.,np.cumsum(.5*dt*(y[:-1]+y[1:]))]
        def val(at):
            ix=np.searchsorted(t,at,side='right')-1
            offset=at-t[ix]
            return cum[ix]+offset*(y[ix]+(y[ix+1]-y[ix])*.5*offset/dt[ix])
        return val
    windows={}
    for n in WINS:
        u=n*1e-9
        left,right=[np.clip(e+offset,a,b) for offset in (-u,u)]
        time=np.sum(right-left)
        rest=keep&(np.searchsorted(right,t,side='right')==np.searchsorted(left,t,side='right'))
        windows[n]=(left,right,float(time/(b-a)),rest)
    measurements={}
    for name,vals in currents.items():
        mean=float(np.diff(prefix(vals)(ab))[0]/(b-a))
        offset=mean if name.startswith('C_') else 0.
        integrator=prefix((vals-offset)**2)
        total=float(np.diff(integrator(ab))[0])
        stats={}
        for n,(left,right,frac,rest) in windows.items():
            part=np.sum(integrator(right)-integrator(left))
            stats[str(n)]=dict(time_frac=frac,square_frac=float(part/total) if total>0 else None,
                               peak_outside_A=float(vals[rest].max()))
        peak=int(np.argmax(np.where(keep,vals,-np.inf)))
        nearest=int(np.argmin(np.abs(e-t[peak])))
        measurements[name]=dict(mean_A=mean,rms_A=float(np.sqrt(max(total,0)/(b-a))),rms_type='AC' if offset!=0 else 'total',
            max_A=float(vals[peak]),min_A=float(vals[keep].min()),peak_time_s=float(t[peak]),nearest_edge='rise' if gate[edge[nearest]+1]>p['VG']/2 else 'fall',
            offset_ns=float(1e9*(t[peak]-e[nearest])),at_peak={k:float(v[peak]) for k,v in currents.items()},
            windows=stats)
    def maxabs(x):return float(np.max(np.abs(x[keep])))
    c=currents
    drain_res=maxabs(c['LP']+c['body']-c['Q1']-c['Coss']-c['sn_D']-c['sn_C'])
    opposite=maxabs(c['LP']+c['body']+c['Q1']-c['Coss']-c['sn_D']-c['sn_C'])
    rect_res=maxabs(c['LS1']-c['D1']-c['CJ1'])
    check(max(drain_res,rect_res)<1e-4 and drain_res<opposite/1000,'probe orientation or missing current path')
    # Keep the complete samples of two illustrative edge intervals, with original time and gate reference.
    for ref in ('Q1','LS1'):
        at=measurements[ref]['peak_time_s']-measurements[ref]['offset_ns']*1e-9
        mask=(t>=at-400e-9)&(t<=at+1.2e-6)
        with (folder/(ref+'-edge.csv')).open('w',encoding='utf-8',newline='') as stream:
            writer=csv.writer(stream)
            writer.writerow(['time_s','edge_ns','VGS_V',*(k+'_A' for k in currents)])
            writer.writerows(zip(t[mask],(t[mask]-at)*1.e9,gate[mask],*(v[mask] for v in currents.values())))
    return dict(window_s=[a,b],gate_threshold_V=p['VG']/2,edges=int(np.sum((e>=a)&(e<=b))),samples=int(keep.sum()),
         measurement=measurements,drain_residual_A=drain_res,main_rect_residual_A=rect_res,
         alternate_drain_residual_A=opposite,Q1_direction='D 至 S 取正。本次导出网表的开关保存列取负，独立按漏极节点电流和验证。',
         note='同原通用分析窗口。栅源过半幅定义边沿，±100、250、500 ns 互不重叠地分解平方积分。输出电容扣全窗均值。其余为总有效值。窗口外峰值只描述时间分布，不代替器件应力。')

def prepare(v):
    src=BASE/f'{v}-export';dest=ROOT/str(v)
    check(dest.resolve().is_relative_to(OUTPUT.resolve()),'unexpected output')
    dest.mkdir(parents=True,exist_ok=True)
    item=read(src/'result.json')
    for k in NAMES:
        check(sha(src/k)==item['inputs'][k],k)
        blob=(src/k).read_bytes()
        if k=='analysis.inc':
            check(blob.count(b'plotwinsize=300')==1,k)
            blob=blob.replace(b'plotwinsize=300',b'plotwinsize=0')
        if (dest/k).exists():check((dest/k).read_bytes()==blob,'changed '+k)
        else:(dest/k).write_bytes(blob)
    return dest,item

def verified(v):
    dest,item=prepare(v)
    doc=read(dest/'核对.json')
    check(doc['original_sha256']==sha(BASE/f'{v}-export'/'result.json') and doc['solver_sha256']==item['solver_sha256'] and
          all(sha(dest/k)==h for k,h in doc['files'].items()) and doc['model_id']==item['model_id'],'changed edge probe')
    return doc

def run(v,exe,prepare_only):
    dest,item=prepare(v)
    target=dest/'核对.json'
    if target.is_file():verified(v);return
    if prepare_only:return
    check(sha(exe)==item['solver_sha256'] and shutil.disk_usage(dest).free>10e9,'solver or free space')
    print('probe',v,flush=True)
    raw=dest/'Flyback.raw';log=dest/'Flyback.log'
    if not (raw.exists() and log.exists() and 'Total elapsed time:' in log.read_text('utf-8-sig',errors='replace')):
        p=subprocess.run([str(exe),'-b',str(dest/'Flyback.cir')],cwd=dest,timeout=2400,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),
                         stdout=subprocess.DEVNULL,stderr=subprocess.STDOUT)
        check(p.returncode==0,'LTspice failed')
    body=log.read_text('utf-8-sig',errors='replace')
    check('Total elapsed time:' in body and not re.search('Simulation Failed|Time step too small|Fatal Error',body,re.I),body[-500:])
    data=extract(dest,raw)
    hashes={f.name:sha(f) for f in dest.glob('Flyback*.raw')}
    write(target,dict(model_id=item['model_id'],board_sha256=item['board_sha256'],voltage=v,original_sha256=sha(BASE/f'{v}-export'/'result.json'),
                      solver_sha256=sha(exe),reducer_sha256=sha(__file__),raw_sha256=hashes,
                      files={k:sha(dest/k) for k in (*NAMES,'Flyback.log','Q1-edge.csv','LS1-edge.csv')},**data))
    verified(v)
    gc.collect()
    for k,h in hashes.items():
        path=dest/k
        check(k in ('Flyback.raw','Flyback.op.raw') and path.resolve().parent==dest and not path.is_symlink() and sha(path)==h,'unexpected scratch')
        path.unlink()
    print(v,data['samples'],data['measurement']['LS1']['max_A'],data['measurement']['C_O2B']['rms_A'],flush=True)

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--prepare',action='store_true')
    cli.add_argument('--exe',default=os.getenv('LTSPICE_EXE') or shutil.which('LTspice.exe') or 'LTspice.exe')
    args=cli.parse_args()
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda v:run(v,Path(args.exe).resolve(),args.prepare),(252,442)))
