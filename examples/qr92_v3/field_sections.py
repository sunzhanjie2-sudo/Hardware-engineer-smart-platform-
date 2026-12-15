"""Thermal field reader for the 44-sweep local mesh. Never assigns a verdict from a pixel."""
from __future__ import annotations
from thermal import WORK,OUT,SCRIPTS,LOCK,BOARD,OUTPUT,read,write,sha,check,np
import argparse,base64,shutil,sys
from pathlib import Path
sys.path.insert(0,str(SCRIPTS))
import internal_fem as fem

MESH=WORK/'local-44'
TMP=WORK/'section-fields'
DOC=OUT/'局部加密-local44.json'
DEST=OUT/'同面温场'
VARIANTS=('adverse','p020')
PROBES=('all_windings','inner','gap_lower','gap_upper')

def recover_fields():
    """Ask the frozen solver to retain its node arrays. Its existing 'fine' disk slot is an export switch."""
    base=read(DOC)
    meta=read(MESH/'热源与模型.json')
    check(__debug__ and base['model_id']==read(LOCK)['model_id']==meta['model_id'] and base['board_sha256']==BOARD,
          '错版温场')
    check(sha(SCRIPTS/'internal_fem.py')==base['solver_sha256'] and sha(MESH/'裸板边界.json')==base['boundary_sha256']
          and sha(MESH/'local44-热模型.npz')==base['mesh_sha256'] and sha(MESH/'逐匝几何.json')==sha(OUT/'逐匝几何.json'),
          '温场输入已更改')
    check(TMP.resolve().parent==WORK and TMP!=MESH,'临时目录冲突')
    TMP.mkdir(parents=True,exist_ok=True)
    for filename in ('逐匝几何.json','裸板边界.json'):shutil.copyfile(MESH/filename,TMP/filename)
    # The file alias is isolated. The input mesh SHA, counts, losses, faces, residual and all
    # four original cases are checked below. No equations or coefficients are replaced.
    local=meta['meshes']['local44']
    check(all(value==meta['meshes']['fine'][k] for k,value in local.items() if k not in ('input_sha256','tetra','nodes')),
          '原细网格与局部热源不相符')
    meta['meshes']['fine']=local
    write(TMP/'热源与模型.json',meta)
    shutil.copyfile(MESH/'local44-热模型.npz',TMP/'fine-热模型.npz')
    fem.EVID=TMP
    fem.MATERIALS['p020']=dict(fem.MATERIALS['adverse'],interlayer=.20)
    for kind in VARIANTS:
        path=TMP/('fine-'+kind+'.json')
        field=TMP/('fine-'+kind+'-节点温升.npz')
        if not path.is_file() or not field.is_file():fem.solve('fine',kind)
        doc=read(path)
        orig=base['cases'][kind]
        check(doc['mesh_sha256']==base['mesh_sha256'] and all(doc[k]==orig[k] for k in
              ('active_nodes','active_tetra','material','face_areas_mm2','window_air_conduction','ambient_C')),'场解源不匹配')
        with np.load(field,allow_pickle=False) as z:
            for key,r in doc['cases'].items():
                ref=orig['cases'][key]
                check(abs(r['loss_W']-ref['loss_W'])<1e-8 and r['energy_error']<2e-5 and r['relative_matrix_residual']<2e-8,'能量平衡')
                check(len(z[key])==doc['active_nodes'] and np.isfinite(z[key]).all(),'节点场不全')
                for name,row in r['measurements'].items():
                    expect=ref['measurements'][name]
                    check(abs(row['rise_K']-expect['rise_K'])<1.e-7 and np.allclose(row['xyz_mm'],expect['xyz_mm'],rtol=0,atol=1.e-8),
                          kind+'/'+key+'/'+name+' 节点不符')
        print('复算节点',kind,doc['active_nodes'],sha(field)[:16],flush=True)
    return base

def plane(x,t,b,fields,center,lim,width=432,height=243):
    """Locate each pixel center in the actual solid mesh, without smoothing across voids."""
    xa,xb,za,zb=lim
    sx=(xb-xa)/width
    sz=(zb-za)/height
    check(abs(sz-sx)<1.e-7,'剖面坐标需要等比例')
    phi=np.arctan2(center[1],center[0])
    uv=np.array([np.cos(phi),np.sin(phi)])
    orth=np.array([-uv[1],uv[0]])
    r=x[:,:2]@uv
    dist=x[:,:2]@orth
    z=x[:,2]
    out=np.zeros((width*height,len(fields)),dtype=np.float64)
    body=np.zeros(width*height,dtype='uint8')
    eps=1.e-8
    values=np.stack(fields,axis=1)
    for off in range(0,len(t),40000):
        cells=t[off:off+40000];dim=dist[cells]
        mask=(dim.min(1)<=eps)&(dim.max(1)>=-eps)&(b[off:off+40000]!=12)
        if not mask.any():continue
        cells=cells[mask]
        mat=b[off:off+40000][mask]
        px=(r[cells]-xa)/sx-.5
        py=(zb-z[cells])/sz-.5
        l=np.maximum(0,np.ceil(px.min(1)-eps)).astype(int)
        u=np.minimum(width-1,np.floor(px.max(1)+eps)).astype(int)
        top=np.maximum(0,np.ceil(py.min(1)-eps)).astype(int)
        bottom=np.minimum(height-1,np.floor(py.max(1)+eps)).astype(int)
        lengths=np.maximum(u-l+1,0)*np.maximum(bottom-top+1,0)
        if lengths.sum()==0:continue
        idx=np.repeat(np.arange(len(cells)),lengths)
        seq=np.arange(len(idx))-(np.cumsum(lengths)-lengths)[idx]
        ix=seq%(u-l+1)[idx]+l[idx]
        iy=seq//(u-l+1)[idx]+top[idx]
        offset=xa+(ix+.5)*sx
        target=np.column_stack((offset*uv[0],offset*uv[1],zb-(iy+.5)*sz))
        pts=x[cells]
        inverse=np.linalg.inv(pts[:,1:]-pts[:,:1])
        w3=np.einsum('ij,ijk->ik',target-pts[idx,0],inverse[idx])
        weight=np.column_stack((1-w3.sum(1),w3))
        ok=(weight.min(1)>=-eps)&(weight.max(1)<=1+eps)
        if not ok.any():continue
        pos=iy[ok]*width+ix[ok]
        weights=weight[ok]; elem=idx[ok]
        centers=np.einsum('ij,ijk->ik',weights,pts[elem])
        check(np.abs(centers-target[ok]).max()<1e-7,'截面坐标残差')
        interp=np.einsum('ij,ijk->ik',weights,values[cells[elem]])
        known=body[pos]!=0
        if known.any():check(np.max(np.abs(interp[known]-out[pos[known]]))<.001,'界面温度不连续')
        out[pos]=interp
        body[pos]=mat[elem]
    active=body>0
    check(np.count_nonzero(active)>width*height*.30 and out[active].min()>=0 and out[active].max()<100,'剖面无效')
    def encode(a):return base64.b64encode(a.tobytes()).decode('ascii')
    return dict(phi_deg=float(np.rad2deg(phi)),rect_mm=lim,width=width,height=height,body=encode(body),
                rise_centiK=[encode(np.rint(v*100).astype('<u2')) for v in out.T],
                occupied=int(active.sum()),lo_K=float(out[active].min()),hi_K=float(out[active].max()))

def sections(base):
    DEST.mkdir(exist_ok=True)
    copy={'local44-热模型.npz':MESH/'local44-热模型.npz'}
    copy.update({f'local44-{k}-节点温升.npz':TMP/f'fine-{k}-节点温升.npz' for k in VARIANTS})
    for name,file in copy.items():
        target=DEST/name
        if not target.exists():shutil.copyfile(file,target)
        check(sha(target)==sha(file),'归档原场变化 '+name)
    with np.load(copy['local44-热模型.npz'],allow_pickle=False) as store:
        x=store['points'].astype(float)*1000
        t=store['tets'];b=store['body']
    geom=read(OUT/'逐匝几何.json')
    labels={2:'铁氧体',9:'气隙空气',10:'骨架',11:'层间介质'}
    sums={}
    for body,section in enumerate(geom['physical_sections'],3):
        key=section['winding_id']
        sums[key]=sums.get(key,0)+section['turns']
        labels[body]='第 '+str(body-2)+' 层 · '+{'P':'原边','OUT1':'主输出','OUT2':'辅助'}[key]+' '+str(section['turns'])+' 匝'
    check(sums==dict(P=60,OUT1=30,OUT2=7),'层与端口绑定')
    pairs=[];fields=[];hot={}
    for variant in VARIANTS:
        ref=base['cases'][variant]
        with np.load(copy[f'local44-{variant}-节点温升.npz'],allow_pickle=False) as s:
            selected=s['node_indices']
            check(len(selected)==len(np.unique(selected))==ref['active_nodes'] and
                  np.array_equal(np.unique(t[b!=12]),selected),'有效节点索引')
            for tag,u in ref['cases'].items():
                arr=np.zeros(len(x),dtype=np.float64)
                arr[selected]=s[tag]
                pairs.append(variant+'-'+tag);fields.append(arr)
                for name in PROBES:
                    item=u['measurements'][name]
                    point=item['xyz_mm']
                    distance=np.linalg.norm(x-point,axis=1)
                    j=int(np.argmin(distance))
                    check(distance[j]<1.e-6 and abs(arr[j]-item['rise_K'])<5.e-6,name+' 节点温度不符')
                    if tag=='Vinmin_h5' and variant=='adverse':
                        shared=np.unique(b[np.any(t==j,axis=1)])
                        hot[name]=dict(node=j,xyz_mm=point,bodies=[int(v) for v in shared if v!=12],
                                       rise_K=item['rise_K'])
    original=base['cases']['adverse']['cases']['Vinmin_h5']['measurements']
    # The same plane stays fixed across all drive and material choices.
    limits={'all_windings':[6.4,14.4,-11.1,-6.6],'inner':[6.4,11.2,-10.5,-7.8],
            'gap_lower':[3.6,8.4,-1.35,1.35],'gap_upper':[3.6,8.4,-1.35,1.35]}
    cuts={}
    for name,area in limits.items():
        cuts[name]=plane(x,t,b,fields,original[name]['xyz_mm'],area)
        print(name,cuts[name]['occupied'],cuts[name]['lo_K'],cuts[name]['hi_K'],hot[name]['bodies'],flush=True)
    data=dict(schema='hwflow.qr92.sections.v1',board_sha256=BOARD,model_id=base['model_id'],reference_sha256=sha(DOC),
              generator_sha256=sha(__file__),solver_sha256=base['solver_sha256'],matrix_sha256=base['mesh_sha256'],
              inputs={k:sha(v) for k,v in copy.items()},materials=labels,orientation='通过 252 V h=5 原工艺相应最高节点，正径向与轴向 z',
              algorithm='原单元内四节点重心插值，等距像元中心，空域不补。无符号小端 16 位温升，单位 0.01 K。判定直接读取三维最大节点。',
              observations=pairs,anchors=hot,planes=cuts)
    write(DEST/'截面数据.json',data)

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--fields-only',action='store_true')
    args=p.parse_args()
    data=recover_fields()
    if not args.fields_only:sections(data)

if __name__=='__main__':main()
