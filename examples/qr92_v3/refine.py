"""Conforming bisection of the hot end of the coil; the source field is fixed by element.
Local h-refinement probes discretization sensitivity only, not error bounds or process validation.
"""
from __future__ import annotations
from thermal import SCRIPTS,WORK,OUT,PLATFORM,BOARD,LOCK,read,write,sha,check,np
from pathlib import Path
import argparse, hashlib, shutil, sys
sys.path.insert(0,str(SCRIPTS))
import internal_fem as fem

EDGE=np.array([[0,1],[0,2],[0,3],[1,2],[1,3],[2,3]])
FINE=OUT/'fine-热模型.npz'
FOCUS='Vinmin_h5'
# All edges in any tetra touched by the region enter the longest-edge tie break.
def refine(x,t,b,parents):
    n=len(x)
    radial=np.hypot(x[:,0],x[:,1])
    band=(radial>.008)&(radial<.0130)&(x[:,2]>-.0100)&(x[:,2]<-.0075)
    ii=np.flatnonzero((band[t].sum(axis=1)>=2))
    edges=np.sort(t[ii][:,EDGE],axis=-1)
    code=edges[:,:,0].astype('int64')*n+edges[:,:,1]
    ends=x[edges];length=((ends[:,:,1]-ends[:,:,0])**2).sum(axis=2)
    # Only split if the edge is longest (ties deterministic) in every incident element.
    rank=np.where(length==length.max(axis=1,keepdims=True),code,-1)
    winner=np.argmax(rank,axis=1)
    choose=np.zeros_like(code,dtype=bool)
    choose[np.arange(len(ii)),winner]=True
    good=band[edges].all(axis=2) & choose
    possible=np.setdiff1d(code[good],code[~good])
    remove=np.isin(code,possible)
    check(remove.sum()>0 and remove.sum(axis=1).max()==1,'independent edges')
    rr,cc=np.where(remove)
    which=ii[rr];a,c=EDGE[cc].T
    mid=np.searchsorted(possible,code[rr,cc]).astype(t.dtype)+n
    xx=np.vstack([x,(x[possible//n]+x[possible%n])/2])
    left=t.copy();right=t[which].copy()
    left[which,a]=mid;right[np.arange(len(which)),c]=mid
    tt=np.vstack([left,right])
    bb=np.concatenate([b,b[which]])
    pp=np.concatenate([parents,parents[which]])
    # Band-endpoints imply all incident cells were included. Check no unsplit edge remains.
    check(not np.isin((np.sort(left[ii][:,EDGE],axis=-1).astype('int64')*[n,1]).sum(-1),possible).any(),'hanging node')
    return xx,tt,bb,pp

def volume(x,t):
    v=np.empty(len(t),dtype='float64')
    for i in range(0,len(t),60000):
        j=slice(i,i+60000);w=x[t[j]]
        v[j]=np.abs(np.linalg.det(w[:,1:]-w[:,:1]))/6
    return v

def main(rounds,prepare_only):
    check(__debug__ and 1<=rounds<=84,'1..84 refinement sweeps')
    cache=WORK/('local-'+str(rounds))
    cache.mkdir(parents=True,exist_ok=True)
    original=read(OUT/'热源与模型.json')
    check(original['model_id']==read(LOCK)['model_id'] and sha(FINE)==original['meshes']['fine']['input_sha256'],'frozen mesh')
    for name in ('逐匝几何.json','裸板边界.json'):shutil.copyfile(OUT/name,cache/name)
    label='local'+str(rounds)
    probefile=cache/(label+'-热模型.npz')
    with np.load(FINE) as f:
        x=f['points'].astype('float64');t=f['tets'];b=f['body']
        parent=np.arange(len(t),dtype='int32')
        orig=volume(x,t)
        stats=[]
        for i in range(rounds):
            x,t,b,parent=refine(x,t,b,parent)
            stats.append(dict(round=i+1,nodes=len(x),tets=len(t)))
            print('mesh',stats[-1],flush=True)
        vol=volume(x,t)
        maxerr=float(np.max(abs(np.bincount(parent,weights=vol)/orig-1)))
        check(maxerr<2.e-8,'volume conservation')
        data=dict(points=x,tets=t,body=b)
        for n in f.files:
            if n not in data:data[n]=f[n][parent]
        np.savez_compressed(probefile,**data)
        del data,vol,parent,x,t,b,orig
    original['meshes'][label]=dict(original['meshes']['fine'],input_sha256=sha(probefile),
                                nodes=stats[-1]['nodes'],tetra=stats[-1]['tets'])
    write(cache/'热源与模型.json',original)
    if prepare_only:return
    fem.EVID=cache
    fem.MATERIALS['p020']=dict(fem.MATERIALS['adverse'],interlayer=.20)
    summary=dict(board_sha256=BOARD,model_id=original['model_id'],rounds=stats,
                 basis_sha256=sha(FINE),mesh_sha256=sha(probefile),max_volume_error=maxerr,
                 solver_sha256=sha(SCRIPTS/'internal_fem.py'),refine_sha256=sha(__file__),
                 boundary_sha256=sha(OUT/'裸板边界.json'),cases={},
                 scope='在下端线包 r=8～13 mm、z=−10～−7.5 mm 内对共用最长边做相容二分。沿用父单元体热源和原边界。只复核热场局部网格效应，不代表磁损或工艺误差上限。')
    for variant in ('adverse','p020'):
        fem.solve(label,variant)
        doc=read(cache/(label+'-'+variant+'.json'))
        ref=read(OUT/('fine-'+variant+'.json'))
        check(doc['material']==ref['material'] and all(abs(doc['face_areas_mm2'][k]-v)<1e-6 for k,v in ref['face_areas_mm2'].items()),'contact boundary changed')
        doc['diff_K']={}
        for tag,c in doc['cases'].items():
            check(abs(c['loss_W']-ref['cases'][tag]['loss_W'])<1.e-9,'source changed')
            doc['diff_K'][tag]={key:field['rise_K']-ref['cases'][tag]['measurements'][key]['rise_K'] for key,field in c['measurements'].items()}
        summary['cases'][variant]=doc
    write(OUT/('局部加密-'+label+'.json'),summary)
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('rounds',type=int)
    p.add_argument('--prepare-only',action='store_true')
    args=p.parse_args()
    main(args.rounds,args.prepare_only)
