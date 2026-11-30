"""Check the r07 passive cooler at the original ambient and convection coefficients."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys


# Nominal board coordinates in mm. Bottom fins have separate primary/secondary bases.
PLATES = [(6,79,5,117),(107,182,16,116)]
CONTACTS = [(21,42,6,22),(43,74,40,55),(8,62,68,85),(9,77,89,116),
            (108,134,41,64),(105+2,132,94,113),(157,180,40,67)]


def read(p):
    return json.loads(p.read_text(encoding='utf-8-sig'))


def dump(p,obj):
    p.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')


def extra(geometry):
    ox,oy = geometry['origin_kicad_mm']; boxes=[]
    def box(name,rect,z0,z1,k):
        a,b,c,d=rect
        boxes.append((name,(a-ox,b-ox,c-oy,d-oy,z0,z1),(k,k,k),None,1.0))
    for index,(a,b,c,d) in enumerate(PLATES):
        box(f'Base{index}',(a,b,c,d),-8,-6,155.)
        for i in range(7):
            x=a+4+i*(b-a-8)/6
            box(f'Fin{index}.{i}',(x,x+1.2,c,d),-21,-8,155.)
    for i,rect in enumerate(CONTACTS):
        box(f'Boss{i}',rect,-6,-1.5,155.)
        box(f'Dielectric{i}',rect,-1.5,0,1.)  # installed system value vs nominal 1.5 W/mK
    # Dedicated transformer cap sits on an electrically insulating contact above the body.
    # The full-body model retains its original anisotropy. Local winding gradients are
    # separately budgeted to the cap and never inferred from the homogenized body.
    center=geometry['footprints']['T1']['anchor_mm']; cx,cy=center[0]+ox,center[1]+oy
    block_top=geometry['thickness_mm']+1.+28.
    box('T1-interface',(cx-16,cx+16,cy-15,cy+15),block_top,block_top+1,1.)
    base=block_top+1
    box('T1-spreader',(cx-25,cx+25,cy-25,cy+25),base,base+2,155.)
    for i in range(9):
        x=cx-23+i*5.6
        box(f'T1-fin{i}',(x,x+1.2,cy-25,cy+25),base+2,base+20,155.)
    return boxes


def main():
    parser=argparse.ArgumentParser();parser.add_argument('project',type=Path);parser.add_argument('run',type=Path);parser.add_argument('out',type=Path);parser.add_argument('elmer',type=Path);parser.add_argument('--grid',type=float,default=3.6);parser.add_argument('--routed',type=Path);parser.add_argument('--jobs',type=int,default=1);parser.add_argument('--method',choices=['iterative','mumps'],default='iterative');args=parser.parse_args()
    import meshio
    import numpy as np
    sys.path.insert(0,str((args.project/'thermal').resolve()))
    import solve_thermal as thermal
    from run_smd import slug, assess
    destination=args.out/f'xy-{args.grid:g}mm';destination.mkdir(parents=True,exist_ok=True)
    geom_path=args.project/'thermal/r06-geometry.json';geom=read(geom_path);profile=read(args.project/'thermal/r06-matched-input/profile.json')
    curves=read(args.project/'thermal/r06-input/losses.json');sw=read(args.project/'thermal/r06-matched-input/losses.json')
    copper=read(args.run/'qr/copper/geometry.json')
    if len({g['board_sha256'] for g in (curves,sw,copper,geom)})!=1:raise ValueError('Board mismatch')
    candidate=None
    if args.routed:
        geom=read(args.routed/'thermal-geometry.json');copper=read(args.routed/'copper.json');candidate=read(args.routed/'板级热源.json')
        if len({g['board_sha256'] for g in (geom,copper,candidate)})!=1:raise ValueError('Candidate loss/copper mismatch')
        profile['parts']['C10']['model'].update(size_mm=[6.3,6.3,7.7],offset_mm=[0,0],contact=[.20,.6])
        profile['parts']['C10']['correction'].update(source='Panasonic EEHZA1E101XP, SMD body proxy')
    for pin in copper['ports']:
        if not pin['drill_mm']:continue
        x,y=pin['at']
        if any(a-1<x<b+1 and c-1<y<d+1 for a,b,c,d in CONTACTS):raise ValueError('Contact near through-hole lead '+pin['ref'])
    parts,correct=slug(candidate or sw,profile['parts'],geom);base_boxes=thermal.rectangles
    added=extra(geom)
    # Inject the T1 heat both at its native body and at the dedicated cap. This
    # deliberately bounds heat deposited in neighboring PCB and the cap temperature.
    added=[(n,b,k,'T1cap' if n=='T1-spreader' else s,scale) for n,b,k,s,scale in added]
    correct['T1cap']={}
    thermal.rectangles=lambda geometry,model,thickness:base_boxes(geometry,model,thickness)+added
    native_sif=thermal.solver_input
    def iterative(*values):
        if args.method=='mumps':
            return native_sif(*values).replace('Linear System Direct Method = UMFPACK','Linear System Direct Method = MUMPS')
        return native_sif(*values).replace('Linear System Solver = Direct\n  Linear System Direct Method = UMFPACK',
            'Linear System Solver = Iterative\n  Linear System Iterative Method = BiCGStab\n  Linear System Preconditioning = ILU1\n  Linear System Max Iterations = 6000\n  Linear System Convergence Tolerance = 1e-11\n  Linear System Abort Not Converged = True')
    thermal.solver_input=iterative
    axes,bodies,materials=thermal.make_mesh(geom,dict(profile['stack'],parts=parts),args.grid)
    mesh=thermal.write_mesh(destination/'mesh',axes,bodies,materials)
    result=dict(board_sha256=geom['board_sha256'],grid_mm=args.grid,linear_solver=args.method,nodes=len(mesh['nodes']),elements=len(mesh['elements']),
                ambient_C=profile['ambient_C'],contacts_mm=CONTACTS,plates_mm=PLATES,mechanical_boxes=added,
                baseline_loss_sha256={k:hashlib.sha256((args.project/f'thermal/{k}/losses.json').read_bytes()).hexdigest() for k in ('r06-input','r06-matched-input')},cases={})
    dump(destination/'geometry.json',{k:v for k,v in result.items() if k!='cases'})
    def one(case):
        kind,h=case
        old=curves['cases'][kind]['losses_W'];new=sw['cases'][kind]['losses_W']
        loads={k:max(old.get(k,0),new.get(k,0)) for k in old.keys()|new.keys()}
        if candidate:
            loads={k:max(v,candidate['cases'][kind]['losses_W'].get(k,0)) for k,v in loads.items()}
        loads['T1cap']=loads['T1']
        name=f'{kind}_h{h}';folder=destination/name
        folder.mkdir(exist_ok=True); home=args.elmer.resolve();sif=thermal.solver_input(materials,mesh,loads,profile['ambient_C'],h)
        case=folder/'case.sif';fieldfile=folder/'temperature_t0001.vtu'
        reusable=fieldfile.is_file() and case.is_file() and case.read_text(encoding='ascii')==sif and 'ELMER SOLVER FINISHED' in (folder/'Elmer.log').read_text(encoding='utf-8',errors='replace')
        if not reusable:
            case.write_text(sif,encoding='ascii');env=dict(os.environ,ELMER_HOME=str(home),ELMER_LIB=str(home/'share/elmersolver/lib'),OMP_NUM_THREADS='1',PATH=os.pathsep.join([str(home/'bin'),str(home/'lib'),os.environ['PATH']]))
            with (folder/'Elmer.log').open('wb') as log:
                subprocess.run([str(home/'bin/ElmerSolver.exe'),'case.sif'],cwd=folder,env=env,stdout=log,stderr=subprocess.STDOUT,check=True,timeout=1500,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        res,nodal=thermal.run_case(folder,axes,bodies,materials,mesh,loads,profile['ambient_C'],h,home,resume=True)
        res['ratings']=assess(res,correct)
        field=meshio.read(next(folder.glob('temperature*.vtu')));xyz=field.points*1000
        _,bounds,*_=next(b for b in added if b[0]=='T1-spreader'); a,b,c,d,e,f=bounds
        select=(xyz[:,0]>=a-1e-4)&(xyz[:,0]<=b+1e-4)&(xyz[:,1]>=c-1e-4)&(xyz[:,1]<=d+1e-4)&(xyz[:,2]>=e-1e-4)&(xyz[:,2]<=f+1e-4)
        if select.sum()<10:raise ValueError('T1 cap missing')
        cap=float(field.point_data['temperature'].ravel()[select].max());res['T1_cap_C']=cap
        res['losses_W']=loads
        print(name,'cap',round(cap,2),'max assessed',max((round(v['rise_K'],2),k) for k,v in res['ratings'].items() if v['rise_K'] is not None),flush=True)
        return name,res
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for name,res in pool.map(one,[(k,h) for h in (5,8) for k in ('Vinmin','Vinmax')]):
            result['cases'][name]=res;dump(destination/'results.json',result)


if __name__=='__main__':main()
