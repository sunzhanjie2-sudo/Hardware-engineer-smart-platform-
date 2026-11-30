"""Try symmetric root blends on the two observed hotspot locations of the r07 core."""
import argparse
from pathlib import Path

import gmsh
import numpy as np

from hot_core import read, sha, write


def root_edges(model, solid, plane):
    edges=[]
    for _,tag in model.getEntities(1):
        first,last=model.getParametrizationBounds(1,tag)
        samples=np.array(model.getValue(1,tag,np.linspace(first[0],last[0],9))).reshape(-1,3)
        mid=samples[4]
        if np.ptp(samples[:,2])>1e-4 or abs(abs(mid[2])-plane)>.01:continue
        direction=samples[5,:2]-samples[3,:2];length=np.linalg.norm(direction)
        if length<1e-4:continue
        normal=np.array([-direction[1],direction[0],0])/length
        # A re-entrant root has ferrite in three of the four neighboring quadrants.
        occupancies=[model.isInside(3,solid,mid+.035*(s*normal+[0,0,v])) for v in (-1,1) for s in (-1,1)]
        if sum(occupancies)==3:edges.append((tag,samples))
    return edges


def main():
    parser=argparse.ArgumentParser();parser.add_argument('candidate',type=Path);args=parser.parse_args()
    hot=args.candidate.resolve()/'磁芯热态复核';out=hot/'圆角试算';out.mkdir(exist_ok=True)
    shape=hot/'标准网格/core.brep';plane=10.65
    markers=[read(folder/'标势复核/results.json')['centroid_mm'] for folder in (hot,hot/'标准网格')]
    targets=[np.array([x,y,z]) for x,y,_ in markers for z in (-plane,plane)]
    trials=[];gmsh.initialize();gmsh.option.setNumber('General.Terminal',0)
    try:
        for radius in (.2,.5,.8):
            gmsh.clear();model=gmsh.model;occ=model.occ;solids=occ.importShapes(str(shape));occ.synchronize()
            if len(solids)!=1 or solids[0][0]!=3:raise ValueError('输入应为装配后的封闭磁芯实体')
            edges=root_edges(model,solids[0][1],plane)
            chosen=sorted({min(edges,key=lambda e:np.linalg.norm(e[1]-point,axis=1).min())[0] for point in targets})
            row=dict(radius_mm=radius,symmetric_root_edges=chosen,concave_root_edges=len(edges))
            try:result=occ.fillet([solids[0][1]],chosen,[radius])
            except Exception as error:row.update(status='cad_rejected',message=str(error))
            else:
                occ.synchronize();name=f'root-R{radius:g}.brep';gmsh.write(str(out/name))
                row.update(status='geometry_only',solids=len(result),volume_mm3=sum(occ.getMass(*v) for v in result),
                           file=name,sha256=sha(out/name))
            trials.append(row)
    finally:gmsh.finalize()
    write(out/'results.json',dict(input_sha256=sha(shape),root_plane_mm=plane,mesh_peaks_mm=markers,
          gmsh=gmsh.__version__,trials=trials))
    print([(r['radius_mm'],r['status']) for r in trials],flush=True)


if __name__=='__main__':main()
