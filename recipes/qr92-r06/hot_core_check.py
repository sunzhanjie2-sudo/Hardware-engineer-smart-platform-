"""Independent reduced magnetic scalar-potential solution at fixed impressed current."""
import argparse
import os
from pathlib import Path
import sys

os.environ['OPENBLAS_NUM_THREADS']='1'
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import cg,LinearOperator,splu
from hot_core import read,sha,write


def main():
    parser=argparse.ArgumentParser()
    for name in ('candidate','calculator'):parser.add_argument(name,type=lambda p:Path(p).resolve())
    parser.add_argument('--remesh',action='store_true')
    parser.add_argument('--source-um',type=int)
    args=parser.parse_args();root=args.candidate;sys.path.insert(0,str(args.calculator))
    from transformer_field_runtime.solving import load_field
    field=Path(read(root/'磁芯线性场复核.json')['field_root']);matrix=read(field/'results.json')
    hot=root/'磁芯热态复核';inputs=read(hot/'inputs.json')
    working=hot/'标准网格' if args.remesh else hot
    target=working/('绕组标势-'+str(args.source_um)+'um' if args.source_um else '标势复核');target.mkdir(exist_ok=True)
    curve=np.loadtxt(hot/'HB.dat');bb,hh=curve.T;mu0=4e-7*np.pi;current=inputs['current_A']
    if sha(hot/'HB.dat')!=inputs['HB_sha256'] or matrix['effective_input_hash']!=inputs['field_input_sha256']:
        raise ValueError('原边源场与材料曲线不匹配')
    slopes=np.diff(bb)/np.diff(hh);areas=np.r_[0.,np.cumsum(np.diff(hh)*(bb[1:]+bb[:-1])*.5)]
    primary=matrix['port_order'].index(matrix['primary_port']);b0=None
    excitation=list(zip(np.array(matrix['connection_matrix'])[:,primary]*current,[field/v for v in matrix['field_files']]))
    source_record=field/'results.json'
    if args.remesh:
        source_record=working/'linear.json';lin=read(source_record)
        if lin['case_current_A']!=current or lin['field_sha256']!=sha(working/lin['field_file']):raise ValueError('独立网格电流或源场不一致')
        excitation=[(1.,working/lin['field_file'])]
    for coefficient,path in excitation:
        if not coefficient:continue
        f=load_field(path)
        if b0 is None:
            points=f['points'];tet=f['tetra'];vol=f['volumes'];core=f['regions']==2
            b0=np.zeros_like(f['B'],dtype=float)
        elif not np.array_equal(tet,f['tetra']):raise ValueError('原边分段场的单元不一致')
        b0+=coefficient*f['B']
    del f
    n=len(points);mu=np.where(core,2400*mu0,mu0);h0=b0/mu[:,None]
    source_info=None
    if args.source_um:
        from scipy.interpolate import RegularGridInterpolator
        source_folder=hot/('绕组源场-'+str(args.source_um)+'um');source_info=read(source_folder/'源场.json')
        if (source_info['current_A']!=current or source_info.get('profile_axes')!='radial=v, axial=u'
                or sha(source_folder/'源场.npz')!=source_info['field_sha256']):
            raise ValueError('绕组安匝源场不匹配')
        grid=np.load(source_folder/'源场.npz');xyz=points[tet].mean(axis=1);radius=np.hypot(xyz[:,0],xyz[:,1])
        rz=np.column_stack((radius,xyz[:,2]));dims=(grid['r'],grid['z'])
        radial=RegularGridInterpolator(dims,grid['Hr'])(rz);axial=RegularGridInterpolator(dims,grid['Hz'])(rz)
        h0=np.column_stack((radial*xyz[:,0]/np.maximum(radius,1e-18),radial*xyz[:,1]/np.maximum(radius,1e-18),axial))
        b0=np.zeros_like(h0)
    edges=points[tet[:,1:]]-points[tet[:,:1]]
    g=np.empty((len(vol),4,3))
    g[:,1:]=np.linalg.inv(edges).transpose(0,2,1);g[:,0]=-g[:,1:].sum(axis=1);del edges
    if np.max(abs(g.sum(axis=1)))>1e-6:raise ValueError('形函数梯度不守恒')
    outer=~core;vc=vol[core];gc=g[core];tc=tet[core];go=g[outer]

    def assemble(local,ids):
        rows=np.repeat(ids,4,axis=1).ravel();cols=np.tile(ids,(1,4)).ravel()
        return coo_matrix((local.ravel(),(rows,cols)),shape=(n,n)).tocsr()
    k_air=assemble(mu0*vol[outer,None,None]*np.einsum('eic,ejc->eij',go,go),tet[outer])
    del go
    dot_core=vc[:,None,None]*np.einsum('eic,ejc->eij',gc,gc)
    pre=(k_air+assemble(2400*mu0*dot_core,tc))[1:,1:].tocsc()
    print('建立固定规范的标势预条件矩阵',n,len(vol),pre.nnz,flush=True)
    factor=splu(pre,permc_spec='MMD_AT_PLUS_A',diag_pivot_thresh=0.,options={'SymmetricMode':True})
    preconditioner=LinearOperator(pre.shape,matvec=factor.solve);del pre
    phi=np.zeros(n);history=[];linear_L=None
    if source_info:
        loc=vol[:,None]*np.einsum('eic,ec->ei',g,mu[:,None]*h0)
        rhs=np.bincount(tet.ravel(),weights=loc.ravel(),minlength=n)
        phi[1:]=factor.solve(rhs[1:])
        hlin=h0-np.einsum('ei,eic->ec',phi[tet],g)
        linear_L=float((vol*mu)@np.einsum('ec,ec->e',hlin,hlin)/current**2)
        write(target/'线性校核.json',dict(linear_L_H=linear_L,case_current_A=current,nodes=n,
              applied_source_sha256=sha(source_folder/'源场.json'),source_record_sha256=sha(source_record)))
        print('独立安匝源场线性原边自感',linear_L,'H',flush=True)

    def state(p):
        grad=np.einsum('ei,eic->ec',p[tet],g)
        h=h0-grad;hc=h[core];size=np.linalg.norm(hc,axis=1)
        # The tabulated tail already uses the vacuum slope. Retain the same
        # continuation for unconstrained Newton trials during energy backtracking.
        if not np.all(np.isfinite(size)):raise ValueError('磁场迭代产生非有限值')
        index=np.clip(np.searchsorted(hh,size,side='right')-1,0,len(slopes)-1)
        dx=size-hh[index];bc=bb[index]+dx*slopes[index]
        tangent=np.divide(bc,size,out=slopes[index].copy(),where=size>1e-12)
        b=h*mu0;b[core]=hc*tangent[:,None]
        w=.5*mu0*np.einsum('ec,ec->e',h,h);w[core]=areas[index]+dx*(bb[index]+.5*dx*slopes[index])
        e=float(vol@(w+np.einsum('ec,ec->e',b0,grad)))
        # At fixed impressed currents the H correction is curl free. Natural
        # boundaries carry zero incremental normal flux, as in the source mesh.
        loc=vol[:,None]*np.einsum('eic,ec->ei',g,b-b0)
        rhs=np.bincount(tet.ravel(),weights=loc.ravel(),minlength=n)
        return e,rhs,bc,hc,size,tangent,slopes[index]

    start=None;previous=np.inf;st=state(phi)
    for iteration in range(45):
        e,rhs,bc,hc,size,tangent,derivative=st
        residual=float(np.linalg.norm(rhs[1:]))
        if start is None:start=residual
        rel=residual/start
        history.append(dict(iteration=iteration,relative_residual=rel,coenergy_J=e,peak_T=float(bc.max())))
        print(iteration,f'相对残差 {rel:.4g}，局部最高 {bc.max():.6f} T',flush=True)
        if rel<1e-6 and abs(bc.max()-previous)<2e-5:break
        previous=bc.max()
        direction=np.divide(hc,size[:,None],out=np.zeros_like(hc),where=size[:,None]>1e-12)
        projected=np.einsum('eic,ec->ei',gc,direction)
        # Stabilize the search direction at the permeability knee. The field,
        # constitutive law, residual, and acceptance test always use the true slope.
        step_slope=np.maximum(derivative,min(.35,rel)*tangent) if source_info else derivative
        local=tangent[:,None,None]*dot_core+(vc*(step_slope-tangent))[:,None,None]*projected[:,:,None]*projected[:,None,:]
        stiffness=(k_air+assemble(local,tc))[1:,1:].tocsr()
        step,code=cg(stiffness,rhs[1:],M=preconditioner,rtol=min(.005,max(1e-8,rel*.01)),maxiter=350)
        if code:raise RuntimeError('标势线性求解未收敛 '+str(code))
        full=np.r_[0.,step];descent=float(rhs[1:]@step)
        if descent<=0:raise ValueError('标势更新未下降')
        for power in range(19):
            alpha=.5**power;trial=state(phi+alpha*full)
            if trial[0]<=e-1e-4*alpha*descent+1e-14*abs(e):
                phi+=alpha*full;st=trial;break
        else:raise RuntimeError('标势能量回溯未收敛')
    else:raise RuntimeError('标势残差未达到精度')
    idx=np.argmax(bc);order=np.argsort(bc);cdf=np.cumsum(vc[order])/vc.sum()
    result=dict(current_A=current,temperature_C=100,peak_T=float(bc[idx]),centroid_mm=(points[tc[idx]].mean(axis=0)*1000).tolist(),
                p999_T=float(np.interp(.999,cdf,bc[order])),over_0p4T_percent=float(100*vc[bc>.4].sum()/vc.sum()),
                nodes=n,core_cells=int(core.sum()),tetrahedra=len(tet),relative_residual=rel,steps=history,
                nonlinear_inputs_sha256=sha(hot/'inputs.json'),source_record_sha256=sha(source_record),
                above_0p4T_cells=int((bc>.4).sum()),assumptions='H=H_linear-grad(phi), P1 scalar correction, zero incremental normal flux, one gauge node')
    np.savez_compressed(target/'场解.npz',phi_A=phi,core_id=np.flatnonzero(core),core_B_T=bc)
    result['field_sha256']=sha(target/'场解.npz');write(target/'results.json',result)
    if source_info:
        result.update(applied_source_sha256=sha(source_folder/'源场.json'),linear_L_H=linear_L,
                      assumptions='H=H_winding-grad(phi), smooth axisymmetric winding source, P1 scalar potential, zero outer normal flux')
        write(target/'results.json',result)
    print('标势收敛',result['peak_T'],result['over_0p4T_percent'],flush=True)


if __name__=='__main__':main()
