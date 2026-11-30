"""Rebuild the nominal transformer geometry and solve the primary field on a second mesh."""
import argparse
import os
from pathlib import Path
import re
import sys

import gmsh
import numpy as np
from hot_core import read,sha,write


def main():
    parser=argparse.ArgumentParser()
    for name in ('candidate','calculator'):parser.add_argument(name,type=lambda x:Path(x).resolve())
    parser.add_argument('--reuse-mesh',action='store_true')
    args=parser.parse_args();root=args.candidate;sys.path.insert(0,str(args.calculator))
    from transformer_field_runtime.meshing import build,remove_unused,gap_planes
    from transformer_field_runtime.sif_writer import sif
    from transformer_field_runtime.runtime import prepare_solver,run_logged
    from transformer_field_runtime.solving import load_field
    ref=read(root/'磁芯线性场复核.json');src=Path(ref['field_root']);hot=root/'磁芯热态复核'
    dest=hot/'标准网格';dest.mkdir(exist_ok=True)
    os.environ['POWER_DESIGN_FIELD_WORKDIR']=str(hot/'runtime')
    cfg=read(src/'inputs/project.json');geometry=read(src/'inputs/resolved-geometry.json')['effective_geometry']
    matrix=read(src/'results.json');met=dest/'geometry-equivalence.json';new_core=dest/'core.brep'
    src_core=src/'inputs/core.brep';cfg['core']['path']=str(new_core);cfg['solver']['mesh_profile']='standard'
    if not args.reuse_mesh:
        gmsh.initialize();gmsh.option.setNumber('General.Terminal',0)
        try:
            occ=gmsh.model.occ;original=occ.importShapes(str(src_core));occ.synchronize()
            gap=cfg['core']['total_gap_m']*1000;zc=cfg['core']['gap_center_z_m']*1000
            def metrics(solids):
                if len(solids)!=1:raise ValueError('磁芯不是单个封闭装配实体')
                surfaces=gmsh.model.getBoundary(solids,oriented=False)
                edges={tag for _,face in surfaces for _,tag in gmsh.model.getBoundary([(2,face)],oriented=False)}
                return dict(volume_mm3=occ.getMass(*solids[0]),bounds_mm=list(occ.getBoundingBox(*solids[0])),
                            faces=len(surfaces),edges=len(edges),min_edge_mm=min(occ.getMass(1,t) for t in edges),
                            matched_gap_faces=gap_planes(solids,gap,zc,.002))
            before=metrics(original)
            # The native outline generator allows a 0.025 mm discretization error.
            # Weld short edges below 0.008 mm and keep its gap, windings and outline.
            occ.healShapes(original,tolerance=.008,fixDegenerated=True,fixSmallEdges=True,fixSmallFaces=True,sewFaces=True,makeSolids=True)
            occ.synchronize();remove_unused();after=metrics(occ.getEntities(3))
            if (abs(after['volume_mm3']/before['volume_mm3']-1)>.0002
                    or np.max(abs(np.array(before['bounds_mm'])-after['bounds_mm']))>.025):
                raise ValueError('几何修复改变了外形尺寸或体积')
            gmsh.write(str(new_core))
        finally:gmsh.finalize()
        write(met,dict(original_sha256=sha(src_core),healed_sha256=sha(new_core),before=before,after=after,
                       tolerance_mm=.008,native_outline_tolerance_mm=.025,gap_mm=gap))
        build(dest,cfg,geometry)
    if sha(new_core)!=read(met)['healed_sha256'] or sha(src_core)!=read(met)['original_sha256']:
        raise ValueError('网格来源已变化')
    name='primary';(dest/name).mkdir(exist_ok=True)
    current=read(hot/'inputs.json')['current_A'];port=matrix['port_order'].index(matrix['primary_port'])
    weights=np.array(matrix['connection_matrix'])[:,port]*current
    deck=sif(cfg,geometry,weights,name).replace('Fix Input Current Density = True','Fix Input Current Density = True\n  Jfix: Linear System Solver = Direct\n  Jfix: Linear System Direct Method = MUMPS')
    (dest/'primary.sif').write_text(deck,encoding='ascii')
    elmer=cfg['solver']['elmer_home'];solver,_=prepare_solver(elmer)
    text,_=run_logged([solver,'primary.sif'],dest,'primary.log',elmer,2400)
    if 'ALL DONE' not in text or re.search(r'ERROR::|FATAL|NOT CONVERGED',text,re.I):raise ValueError('独立网格原边场未收敛')
    path=dest/name/'field_t0001.vtu';f=load_field(path)
    energy=.5*np.sum(f['volumes']*np.einsum('ei,ei->e',f['H'],f['B']))
    inductance=2*energy/current**2
    names=(dest/name/'scalars.dat.names').read_text(encoding='utf8')
    column=int(re.search(r'^\s*(\d+):.*electromagnetic field energy',names,re.M|re.I)[1])-1
    native_energy=float(np.loadtxt(dest/name/'scalars.dat',ndmin=2)[-1,column])
    if abs(energy/native_energy-1)>1e-6:raise ValueError('独立网格场能不平衡')
    result=dict(field_file=name+'/field_t0001.vtu',field_sha256=sha(path),case_current_A=current,
                relative_inductance_change=float(inductance/ref['primary_self_H']-1),primary_L_H=float(inductance),
                native_energy_J=native_energy,integrated_energy_J=float(energy),mesh=read(dest/'geometry-validation.json'),
                quality=read(dest/'mesh-quality.json'),geometry_record_sha256=sha(met),native_field_input_sha256=ref['field_input_sha256'])
    write(dest/'linear.json',result);print('独立网格原边电感',inductance,'H，变化',result['relative_inductance_change'],flush=True)


if __name__=='__main__':main()
