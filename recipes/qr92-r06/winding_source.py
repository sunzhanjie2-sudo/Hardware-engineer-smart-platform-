"""Resolve the impressed circular winding current on an independent axisymmetric air grid."""
import argparse
from pathlib import Path
import numpy as np
from scipy.sparse import diags
from scipy.sparse.linalg import spsolve
from hot_core import read,sha,write


def main():
    p=argparse.ArgumentParser();p.add_argument('root',type=lambda v:Path(v).resolve());p.add_argument('--um',type=int,default=100)
    a=p.parse_args();hot=a.root/'磁芯热态复核';dest=hot/('绕组源场-'+str(a.um)+'um');dest.mkdir(exist_ok=True)
    field=Path(read(a.root/'磁芯线性场复核.json')['field_root'])
    geom=read(field/'inputs/resolved-geometry.json')['effective_geometry'];matrix=geom['connection_matrix']
    amp=read(hot/'inputs.json')['current_A'];column=matrix['column_ports'].index('P')
    ds=a.um*1e-6;count=int(np.ceil(.052/ds));r=np.arange(count+1)*ds;z=np.arange(-count,count+1)*ds
    nr,nz=len(r),len(z);density=np.zeros((nr,nz));mu0=4e-7*np.pi
    for i,section in enumerate(geom['physical_sections']):
        weight=matrix['values'][i][column]
        if not weight:continue
        polarity=(1 if section['direction']=='ccw' else -1)*(1 if section['dot_node']==section['start_node'] else -1)
        winding=next(w for w in geom['windings'] if w['id']==section['winding_id'])
        for bundle in section['bundles']:
            rc,zc=bundle['center_rz_m'];width,height=bundle['bbox_uv_m'][2:]
            # Local u measures axial width and v measures radial buildup.
            ar,az=height/2,width/2
            ri=np.flatnonzero(abs(r-rc)<=ar+ds);zi=np.flatnonzero(abs(z-zc)<=az+ds);area=np.zeros((len(ri),len(zi)))
            offsets=(np.arange(10)+.5)/10-.5
            for dr in offsets:
                for dz in offsets:
                    area+=((r[ri,None]+dr*ds-rc)/ar)**2+((z[None,zi]+dz*ds-zc)/az)**2<=1
            density[np.ix_(ri,zi)]+=amp*weight*polarity*area/(area.sum()*ds**2*winding['parallel_bundles'])
    # u=r*A_phi, -div(grad(u)/r)=mu0 J_phi. The 3-D scalar solve imposes its own outer magnetic boundary.
    ri=r[1:-1];nzi=nz-2
    wm=np.repeat(1/(ri-ds/2),nzi);wp=np.repeat(1/(ri+ds/2),nzi);wz=np.repeat(1/ri,nzi)
    edge=-wz[:-1].copy();edge[np.arange(nzi-1,len(edge),nzi)]=0.
    A=diags([-wm[nzi:],edge,wm+wp+2*wz,edge,-wp[:-nzi]],[-nzi,-1,0,1,nzi],format='csc')
    u=np.zeros_like(density);rhs=mu0*ds**2*density[1:-1,1:-1].ravel()
    u[1:-1,1:-1]=spsolve(A,rhs,permc_spec='MMD_AT_PLUS_A').reshape(len(ri),nzi)
    du_dr,du_dz=np.gradient(u,ds,ds,edge_order=2)
    hr=np.zeros_like(u);hz=np.zeros_like(u)
    hr[1:]=-du_dz[1:]/(mu0*r[1:,None]);hz[1:]=du_dr[1:]/(mu0*r[1:,None]);hz[0]=2*u[1]/(mu0*ds**2)
    il,ir=np.searchsorted(r,[.001,.020]);ib,it=np.searchsorted(z,[-.016,.016])
    intz=lambda v:np.trapezoid(v,z[ib:it+1])
    intr=lambda v:np.trapezoid(v,r[il:ir+1])
    circulation=abs(intz(hz[il,ib:it+1]-hz[ir,ib:it+1])+intr(hr[il:ir+1,it]-hr[il:ir+1,ib]))
    amps=float(density.sum()*ds**2);error=abs(circulation/amps-1)
    if abs(amps/(60*amp)-1)>1e-10 or error>.005:raise ValueError('原边绕组源场安培环路校核失败 '+str((amps,circulation,error)))
    path=dest/'源场.npz';np.savez_compressed(path,r=r,z=z,Hr=hr,Hz=hz)
    info=dict(grid_um=a.um,profile_axes='radial=v, axial=u',current_A=amp,ampere_turns=amps,contour_A=float(circulation),relative_error=float(error),
              geometry_sha256=sha(field/'inputs/resolved-geometry.json'),field_sha256=sha(path))
    write(dest/'源场.json',info);print(info,flush=True)


if __name__=='__main__':main()
