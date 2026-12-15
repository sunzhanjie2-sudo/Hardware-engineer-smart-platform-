"""Rebind the r10 bare-board and T1 thermal model to the metered three-port solution.

The retained tetrahedral field fixes the eddy/core spatial basis. There is no claim of
transient nonlinear magnetic co-simulation. A conservative floor is applied per winding.
"""
from __future__ import annotations
import argparse, hashlib, os, re, shutil, subprocess, sys, zipfile
from pathlib import Path
from drive import PLATFORM, OUTPUT, INPUT, RUNS, LOCK, BOARD, read, write, check, sha
for k in ('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS','NUMEXPR_NUM_THREADS'):
    os.environ[k]='1'
import numpy as np

S=Path('核查/T1内部热点')
OLD=INPUT/S
OUT=OUTPUT/S
WORK=Path(os.getenv('QR92_THERMAL_DIR', PLATFORM/'.build/v3-qr92/thermal')).resolve()
os.environ['T1_THERMAL_WORK']=str(WORK)
os.environ['MPLCONFIGDIR']=str(WORK/'mpl')
os.environ.setdefault('THERMAL_JOBS','2')
os.environ['MPLBACKEND']='Agg'
SCRIPTS=OUTPUT/'复算'
LINES={252:'Vinmin',442:'Vinmax'}

def clone(relative):
    src=INPUT/relative;dest=OUTPUT/relative
    dest.parent.mkdir(parents=True,exist_ok=True)
    if dest.is_file():check(sha(dest)==sha(src),'different file: '+str(relative))
    else:shutil.copyfile(src,dest)

def prepare():
    check(INPUT!=OUTPUT and __debug__,'thermal checks require an isolated study and python without -O')
    lock=read(LOCK)
    OUT.mkdir(parents=True,exist_ok=True);(OUTPUT/'图表').mkdir(exist_ok=True)
    for rel in ['KiCad/QR_Flyback.kicad_pcb','图板复核/thermal-geometry.json','设计计算/03-电路设计计算快照.json',
                S/'逐匝几何.json',S/'绕组复核前损耗下限.json']:
        clone(rel)
    for name in ['internal_board','internal_fem','internal_results','thermal_design','prepare_internal']:
        clone('复算/'+name+'.py')
    oldmeta=read(OLD/'热源与模型.json')
    prior=read(OLD/'内部热点核查.json')
    check(sha(OLD/'内部热点核查.json')==lock['reference']['T1内部热点']['sha256'] and
          all(sha(OLD/k)==v for k,v in prior['inputs'].items()),'T1 basis')
    meta=read(OLD/'热源与模型.json')
    geom=read(OUT/'逐匝几何.json')
    snapshot=OUTPUT/'设计计算/03-电路设计计算快照.json'
    check(sha(snapshot)==meta['calculation_sha256'],'T1 calculation input')
    check(meta['board_sha256']==BOARD==sha(OUTPUT/'KiCad/QR_Flyback.kicad_pcb'),'thermal board')
    calc={int(x['V_in']):x['result']['mag']['transformer'] for x in read(snapshot)['cases']}
    budget=read(INPUT/'核查/板级热源.json')
    check(sha(INPUT/'核查/板级热源.json')==lock['reference']['热源']['sha256'],'prior heat')
    budget['model_id']=lock['model_id']
    budget['note']='无机壳。取曲线及既有保守预算与本轮板级损耗的上包络。Q1 采用端口有符号平均功率并保留曲线下限，R1、R2、C22 用本轮积分。T1 不重复计热。'
    meta['model_id']=lock['model_id']
    meta['winding_basis']='逐绕组取三端口仿真有效值及原设计值的较大者，80 ℃ 电阻。邻近与磁芯损耗保留原场解分布和预算，不利边界另乘 1.5、1.25。'
    meta['meter']={}
    for v,mode in LINES.items():
        paths=[RUNS/a/'result.json' for a in [f'full{v}',f'Tap-{v}']]
        normal,probe=map(read,paths)
        check(all(r['model_id']==lock['model_id'] and r['params']['VIN']==v for r in (normal,probe)),'meter')
        check({k:x for k,x in normal['inputs'].items() if k!='analysis.inc'}==
              {k:x for k,x in probe['inputs'].items() if k!='analysis.inc'},'probe changed deck')
        baseline=normal['values'];obs=probe['values']
        diff={k:float(abs(obs[k]-baseline[k])/abs(baseline[k])) for k in ('VDS_window_V','Ipri_rms_A','D3_rms_A','Iaux_rms_A')}
        check(max(diff.values())<.01,'meter disturbance '+str(diff))
        tr=calc[v]
        reference={'P':tr['I_rms_p'],**{f"OUT{w['id']}":w['I_rms'] for w in tr['windings']}}
        rms=dict(P=obs['Ipri_rms_A'],OUT1=obs['Isec_rms_A'],OUT2=obs['Iaux_rms_A'])
        meta['meter'][mode]=dict(probe_sha256=sha(paths[1]),nominal_sha256=sha(paths[0]),relative_probe_error=diff,
                simulated_rms_A=rms,calculator_rms_A=reference,heating_rms_A={k:max(x,rms[k]) for k,x in reference.items()},
                switching_kHz=obs.get('switching_kHz'))
        record=budget['cases'][mode]
        record.update(same_board_full_load=sha(paths[0]),same_board_probe=sha(paths[1]))
        watts=record['losses_W']
        real={k[:-7]:p for k,p in obs.items() if k.endswith('_loss_W')}
        real['Q1']=obs['Q1_signed_W']
        record['port_estimates_W']=real
        for k,w in real.items():
            if k in watts:
                check(np.isfinite(w) and w>=-1e-7,'device heat '+k+' '+str(w))
                watts[k]=max(watts[k],w)
        watts.update(R1=obs['R1_avg_W'],R2=obs['R1_avg_W'],C22=obs['C22_rms_A']**2*.020)
    for level,model in meta['meshes'].items():
        f=OLD/(level+'-热模型.npz')
        check(sha(f)==model['input_sha256'],level)
        with np.load(f,allow_pickle=False) as z: dat={k:z[k] for k in z.files}
        xyz=dat['points'].astype(float)[dat['tets']]
        vol=np.abs(np.einsum('ij,ij->i',np.cross(xyz[:,1]-xyz[:,0],xyz[:,2]-xyz[:,0]),xyz[:,3]-xyz[:,0]))/6
        for mode,record in model['cases'].items():
            m=meta['meter'][mode]
            dc=dat[mode+'_dc'].astype(float)
            check(abs(dc@vol-record['hot_DC_W'])<1e-5,'volumes '+level)
            for w,desc in record['windings'].items():
                factor=(m['heating_rms_A'][w]/m['calculator_rms_A'][w])**2
                indices=[i for i,s in enumerate(geom['physical_sections'],3) if s['winding_id']==w]
                mask=np.isin(dat['body'],indices)
                check(mask.any() and abs(dc[mask]@vol[mask]-desc['hot_DC_W']*record['guard_multiplier'])<1e-5,w)
                dc[mask]*=factor
                desc.update(hot_DC_W=desc['hot_DC_W']*factor,RMS_ratio_sq=factor)
            dat[mode+'_dc']=dc
            a,b,c=[float(dat[mode+'_'+k]@vol) for k in ('dc','eddy','core')]
            record.update(hot_DC_W=a,proximity_W=b,ferrite_W=c,total_W=a+b+c,stress_W=a+1.5*b+1.25*c)
            print(level,mode,'updated T1',round(a+b+c,5),'stress',round(record['stress_W'],5),flush=True)
        np.savez_compressed(OUT/f.name,**dat)
        model['input_sha256']=sha(OUT/f.name)
    contract=read(OLD/'板级判据输入.json')
    root=WORK/'board'
    check(contract['board_sha256']==BOARD,'mesh board')
    def stage(path,data):
        dst=root/path
        check(dst.resolve().is_relative_to(root),'bad mesh path')
        dst.parent.mkdir(parents=True,exist_ok=True)
        dst.write_bytes(data)
        return sha(dst)
    with zipfile.ZipFile(OLD/'裸板求解输入.zip') as z:
        for file,stamp in contract['mesh_hashes'].items():
            check(file in ('mesh.header','mesh.nodes','mesh.elements','mesh.boundary','mesh.names'),'unexpected mesh')
            name='mesh/'+file
            check(stage(name,z.read(name))==stamp,'original mesh')
        for tag,target in contract['targets'].items():
            mode=tag.split('_')[0]
            was=dict(target['losses_W'])
            new=dict(budget['cases'][mode]['losses_W'],T1cap=0.)
            new['T1']=meta['meshes']['fine']['cases'][mode]['total_W']
            check(set(new)==set(was),'budget coverage')
            for k,rating in target['ratings'].items():
                x=rating['junction_offset_K']
                if x is not None and was[k]>0:rating['junction_offset_K']=x*new[k]/was[k]
            for label,sign in target['sif'].items():
                name=label+'/case.sif'
                raw=z.read(name)
                check(hashlib.sha256(raw).hexdigest()==sign,name)
                text=raw.decode('ascii').replace('\r','')
                field='stress_W' if label.endswith('_loss') else 'total_W'
                orig=dict(was,T1=oldmeta['meshes']['fine']['cases'][mode][field])
                updated=dict(new,T1=meta['meshes']['fine']['cases'][mode][field])
                names={i:('T1cap' if n=='T1-spreader' else n) for n,i in re.findall(
                     r'Body \d+\n  Name = "([^"]+)"\n  Equation = 1\n  Material = \d+\n  Body Force = (\d+)',text)}
                check(set(names.values())==set(updated),str(set(names.values())^set(updated)))
                def scale(match):
                    k=names[match[2]]
                    a=orig[k];b=updated[k]
                    check(a>0 or a==b==0,k)
                    return match[1]+format(float(match[3])*b/a if a>0 else 0,'.15e')
                text,count=re.subn(r'(Body Force (\d+)\n  Heat Source = Real )([-+eE0-9.]+)',scale,text)
                check(count==len(names),'unmapped heat source')
                target['sif'][label]=stage(name,text.encode('ascii'))
            target['losses_W']=new
    write(OUT/'板级判据输入.json',contract)
    write(OUT/'热源与模型.json',meta)
    write(OUTPUT/'核查/板级热源.json',budget)

def run(stage):
    sys.path.insert(0,str(SCRIPTS))
    if stage=='board':
        import internal_board
        internal_board.main()
        path=OUTPUT/'核查/Elmer热核查.json'
        doc=read(path)
        doc['model_id']=read(LOCK)['model_id']
        doc['solver_sha256']=sha(Path(os.environ['ELMER_HOME'])/'bin/ElmerSolver.exe')
        write(path,doc)
        history=read(OUTPUT/'核查/热迭代.json')
        history[-1].update(source_sha256=sha(path),iteration='r10 · 统一三端口矩阵回填与满载损耗重算')
        write(OUTPUT/'核查/热迭代.json',history)
    if stage=='fem':
        import internal_fem
        for mesh in ('coarse','fine'):
            for case in ('nominal','adverse','dry'):
                internal_fem.solve(mesh,case)
        import internal_results
        internal_results.main()

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('stage',choices=['all','prepare','board','fem'],default='all',nargs='?')
    stage=parser.parse_args().stage
    if stage in ('all','prepare'):prepare()
    if stage in ('all','board'):run('board')
    if stage in ('all','fem'):run('fem')
