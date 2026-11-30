"""Export the explicit cooler solids used in Elmer in the KiCad board frame (mm)."""
import argparse
import json
from pathlib import Path

import gmsh
from candidate_thermal import extra


def main():
    p=argparse.ArgumentParser();p.add_argument('candidate',type=Path);a=p.parse_args()
    geometry=json.loads((a.candidate/'thermal-geometry.json').read_text(encoding='utf-8'))
    ox,oy=geometry['origin_kicad_mm']
    out=a.candidate/'散热组件';out.mkdir(exist_ok=True)
    gmsh.initialize(['cooler','-nopopup'])
    try:
        gmsh.option.setNumber('General.Terminal',0);gmsh.model.add('QR92_r07_cooler')
        metal={0:[],1:[],2:[]};pads=[]
        for name,bounds,_,_,_ in extra(geometry):
            a1,b,c,d,z0,z1=bounds
            tag=gmsh.model.occ.addBox(a1+ox,c+oy,z0,b-a1,d-c,z1-z0)
            obj=(3,tag)
            if name.startswith('Dielectric') or name=='T1-interface':pads.append((name,obj))
            elif name.startswith('T1-'):metal[2].append(obj)
            elif name.startswith('Boss'):metal[0 if int(name[4:])<4 else 1].append(obj)
            else:metal[int(name[4] if name.startswith('Base') else name[3])].append(obj)
        parts=list(pads)
        for i,items in metal.items():
            solids,_=gmsh.model.occ.fuse(items[:1],items[1:])
            if len(solids)!=1:raise ValueError('铝件未连为一个实体')
            parts.append((('Primary_sink','Secondary_sink','Transformer_cap')[i],solids[0]))
        gmsh.model.occ.synchronize()
        for name,(dim,tag) in parts:
            gmsh.model.setEntityName(dim,tag,name)
            gmsh.model.setColor([(dim,tag)],*( [110,149,150] if 'interface' in name or 'Dielectric' in name else [163,171,177]))
        target=out/'r07散热组件.step';gmsh.write(str(target))
        gmsh.clear();gmsh.model.add('step_readback')
        solids=gmsh.model.occ.importShapes(str(target));gmsh.model.occ.synchronize()
        if len(solids)!=len(parts):raise ValueError('STEP 回读实体数量不符')
        sizes=[gmsh.model.occ.getMass(d,t) for d,t in solids]
        (out/'机械条件.json').write_text(json.dumps(dict(solid_count=len(solids),positive_volumes_mm3=sizes,
            frame='KiCad 顶视 X、Y 坐标，以 PCB 底面为 Z = 0 mm',z_range_mm=[-21,52.6],source='candidate_thermal.extra',
            included='两组下部散热器、七块绝缘导热垫、T1 顶盖和夹层',
            requires='外壳、固定件、成品磁件内部导热陶瓷、耐压/爬电以及压缩率按实物复核'),ensure_ascii=False,indent=2),encoding='utf-8')
        print(len(solids),target,flush=True)
    finally:gmsh.finalize()


if __name__=='__main__':main()
