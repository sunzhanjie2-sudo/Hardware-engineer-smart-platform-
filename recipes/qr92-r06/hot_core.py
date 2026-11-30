"""Solve the hot DMR44 primary-current corner on the same native magnetic mesh."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import sys

import numpy as np
import pymupdf


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def write(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')


def hot_curve(pdf):
    # Source fingerprint pins the graph and its vector path coordinates on page 2.
    if sha(pdf)!='4a897df13164522513cff702696c26786d4182420d0657b6f18b2dc0d633a794':
        raise ValueError('DMR44 厂家资料版次变化')
    with pymupdf.open(pdf) as doc:
        paths=doc[1].get_drawings()
    if any(paths[j]['color']!=(1.0,0.0,0.0) for j in (134,135)):
        raise ValueError('无法识别 100 °C 磁滞回线')
    lines=paths[134]['items']+paths[135]['items']
    x0,x1=333.159423828125,523.9928588867188
    y0,y1=247.22589111328125,91.72085571289062
    curve=[(0.,0.)]
    for h in [2,5,10,15,20,30,40,50,60,80,100,120,150,180,220,260,300,350,400,450,500]:
        x=x0+(x1-x0)*h/500
        branches=[]
        for kind,a,b in lines:
            if kind!='l' or not min(a.x,b.x)<=x<max(a.x,b.x):continue
            y=a.y+(b.y-a.y)*(x-a.x)/(b.x-a.x)
            branches.append(.6*(y0-y)/(y0-y1))
        if len(branches)!=2:raise ValueError('磁滞回线插值缺少分支')
        curve.append((float(np.mean(branches)),float(h)))
    # Datasheet point at 1194 A/m, then a vacuum-slope tail. No field is clipped.
    curve.append((.4,1194.))
    for flux in (.405,.42,.45,.6,1.,2.):
        curve.append((flux,1194+(flux-.4)/(4e-7*math.pi)))
    if np.any(np.diff(np.array(curve),axis=0)<=0):raise ValueError('磁化曲线不单调')
    return curve


def main():
    parser=argparse.ArgumentParser()
    for arg in ('candidate','calculator'):parser.add_argument(arg,type=lambda s:Path(s).resolve())
    parser.add_argument('--reuse',action='store_true')
    args=parser.parse_args();root=args.candidate;calculator=args.calculator
    ref=read(root/'磁芯线性场复核.json');field=Path(ref['field_root']);dest=root/'磁芯热态复核'
    dest.mkdir(exist_ok=True);os.environ['POWER_DESIGN_FIELD_WORKDIR']=str(dest/'runtime')
    sys.path.insert(0,str(calculator))
    from transformer_field_runtime.runtime import prepare_solver,run_logged
    from transformer_field_runtime.sif_writer import sif
    from transformer_field_runtime.solving import load_field
    source=calculator/'参考资料/DMR44 Material Characteristics.pdf'
    cfg=read(field/'inputs/project.json');geometry=read(field/'inputs/resolved-geometry.json')['effective_geometry']
    matrix=read(field/'results.json');i=matrix['port_order'].index(matrix['primary_port'])
    case=max(ref['rated_current_checks'],key=lambda k:ref['rated_current_checks'][k]['primary_peak_A'])
    current=ref['rated_current_checks'][case]['primary_peak_A']
    currents=np.array(matrix['connection_matrix'])[:,i]*current
    name='rated100C';(dest/name).mkdir(exist_ok=True)
    curve=hot_curve(source)
    (dest/'HB.dat').write_text(''.join(f'{b:.12g} {h:.12g}\n' for b,h in curve),encoding='ascii')
    mesh=dest/'mesh';mesh.mkdir(exist_ok=True)
    for source_mesh in (field/'mesh').iterdir():
        if not source_mesh.is_file():continue
        target=mesh/source_mesh.name
        if not target.is_file():shutil.copyfile(source_mesh,target)
        elif sha(target)!=sha(source_mesh):raise ValueError('网格已变化')
    text=sif(cfg,geometry,currents,name)
    replacements={
        'Relative Permeability = 2400':'H-B Curve = Variable "dummy"\n    Real\n      Include HB.dat\n    End',
        'Fix Input Current Density = True':'Fix Input Current Density = True\n  Jfix: Linear System Solver = Direct\n  Jfix: Linear System Direct Method = MUMPS',
        'Nonlinear System Max Iterations = 1':'Newton-Raphson Iteration = Logical True\n  Nonlinear System Max Iterations = 32\n  Nonlinear System Convergence Tolerance = 1e-5\n  Nonlinear System Relaxation Factor = 0.8',
        'Max Output Level = 4':'Max Output Level = 5',
    }
    for old,new in replacements.items():
        if text.count(old)!=1:raise ValueError('磁场求解模板不匹配 '+old)
        text=text.replace(old,new)
    path=dest/(name+'.sif');path.write_text(text,encoding='ascii')
    elmer=cfg['solver']['elmer_home'];solver,provenance=prepare_solver(elmer)
    inputs=dict(current_A=current,source_case=case,case_sha256=ref['rated_current_checks'][case]['result_sha256'],
                material_C=100,curve_pdf_sha256=sha(source),HB_sha256=sha(dest/'HB.dat'),model_sha256=sha(path),
                source_curve_url=ref['material_curve'],mesh_source=str(field/'mesh'),mesh_sha256={p.name:sha(p) for p in mesh.iterdir() if p.is_file()},
                field_input_sha256=ref['field_input_sha256'],solver=provenance)
    if args.reuse:
        if read(dest/'inputs.json')!=inputs:raise ValueError('复用结果时输入不符')
        log=(dest/'Elmer.log').read_text(encoding='utf-8',errors='replace')
    else:
        write(dest/'inputs.json',inputs)
        log,_=run_logged([solver,path.name],dest,'Elmer.log',elmer,7200)
    if 'ALL DONE' not in log or re.search(r'ERROR::|FATAL|NOT CONVERGED',log,re.I):
        raise RuntimeError('热态非线性求解没有收敛')
    changes=re.findall(r'ComputeChange:\s*NS \(ITER=(\d+)\)\s*\(NRM,RELC\):\s*\(\s*\S+\s+([0-9.eEdD+-]+)\s*\)\s*:: mgdynamics\s*$',log,re.M|re.I)
    if not changes:raise ValueError('缺少热态非线性迭代的收敛记录')
    iterations=[(int(n),float(v.replace('D','E'))) for n,v in changes]
    if iterations[-1][0]<=1 or iterations[-1][1]>1e-5:raise ValueError('热态非线性迭代未达到收敛公差 '+str(iterations[-1]))
    result=dest/name/'field_t0001.vtu';data=load_field(result);mask=data['regions']==2
    norm=np.linalg.norm(data['B'][mask],axis=1);vol=data['volumes'][mask];order=np.argsort(norm);cdf=np.cumsum(vol[order])/vol.sum()
    if np.any(~np.isfinite(norm)) or len(norm)!=ref['core_tetrahedra']:raise ValueError('热态场结果无效')
    ix=np.argmax(norm);pos=data['points'][data['tetra'][mask][ix]].mean(axis=0)*1000
    results=dict(current_A=current,case=case,temperature_C=100,core_cells=len(vol),peak_T=float(norm[ix]),centroid_mm=pos.tolist(),
        weighted_p999_T=float(np.interp(.999,cdf,norm[order])),volume_above_0p4T_percent=float(100*vol[norm>.4].sum()/vol.sum()),
        last_iteration=iterations[-1],inputs_sha256=sha(dest/'inputs.json'),field_sha256=sha(result),log_sha256=sha(dest/'Elmer.log'))
    write(dest/'results.json',results);print(results,flush=True)


if __name__=='__main__':main()
