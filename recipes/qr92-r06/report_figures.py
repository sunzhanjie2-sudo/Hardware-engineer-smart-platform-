"""Build aligned diagnostic figures from native LTspice samples and an Elmer board field."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.collections import PolyCollection
import meshio
import numpy as np
from scipy.signal import find_peaks

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/'buck48-r04'/'03_LTspice'))
sys.path.insert(0, str(HERE.parents[1]))
from run_cases import raw_contents, envelope_indices
from power_board_figures import draw_board_pair

plt.rcParams.update({'font.sans-serif':['Microsoft YaHei','DejaVu Sans'], 'axes.unicode_minus':False,
                    'axes.spines.top':False, 'axes.spines.right':False, 'font.size':10})


def read(p):
    return json.loads(p.read_text(encoding='utf-8-sig'))


def digest(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def core_peak_slices(root, field, record, output):
    hot=root/'磁芯热态复核';fine=hot/'标准网格';native=read(field/'results.json')
    port=native['port_order'].index(native['primary_port'])
    first=next(name for name,row in zip(native['field_files'],native['connection_matrix']) if row[port])
    meshes=[(field/first,hot,'coarse','原始网格'),(fine/read(fine/'linear.json')['field_file'],fine,'refined','复核网格')]
    fig,axes=plt.subplots(1,2,figsize=(9.1,3.8),layout='constrained',sharex=True,sharey=True)
    limit=max(.4,*(record[k]['peak_T'] for k in ('coarse','refined')))
    for ax,(path,folder,key,label) in zip(axes,meshes):
        grid=meshio.read(path);tet=grid.cells_dict['tetra'];mask=grid.cell_data_dict['GeometryIds']['tetra'].ravel()==2
        with np.load(folder/'标势复核/场解.npz') as values:
            if not np.array_equal(np.flatnonzero(mask),values['core_id']):raise ValueError('局部磁密图与网格不匹配')
            b=values['core_B_T']
        nodes=grid.points[tet[mask]]*1000;peak=np.argmax(b);center=nodes[peak].mean(axis=0)
        if not np.allclose(center,record[key]['centroid_mm'],rtol=0,atol=1e-8):raise ValueError('局部磁密图峰值位置不匹配')
        z=center[2];coords=nodes[:,:,2];selection=np.flatnonzero((coords.min(axis=1)<z)&(coords.max(axis=1)>z))
        patches=[];colors=[]
        for i in selection:
            cell=nodes[i];vertices=[]
            for a,k in ((0,1),(0,2),(0,3),(1,2),(1,3),(2,3)):
                za,zk=cell[a,2],cell[k,2]
                if (za>z)==(zk>z):continue
                vertices.append(cell[a,:2]+(z-za)/(zk-za)*(cell[k,:2]-cell[a,:2]))
            xy=np.array(vertices);offset=xy-xy.mean(axis=0)
            patches.append(xy[np.argsort(np.arctan2(offset[:,1],offset[:,0]))]);colors.append(b[i])
        layer=PolyCollection(patches,array=np.array(colors),cmap='viridis',edgecolors='face',linewidths=.15,antialiaseds=False)
        layer.set_clim(0,limit);ax.add_collection(layer)
        for color,width in [('white',4),('#172c35',1.6)]:ax.plot(*center[:2],marker='+',ms=13,mew=width,color=color)
        ax.set(xlim=(nodes[:,:,0].min()-1,nodes[:,:,0].max()+1),ylim=(nodes[:,:,1].min()-1,nodes[:,:,1].max()+1),
               aspect='equal',xlabel='x / mm',title=f'{label}　z = {z:+.2f} mm\n峰值 {b[peak]:.3f} T')
    axes[0].set_ylabel('y / mm');scale=fig.colorbar(layer,ax=axes,shrink=.82,ticks=[0,.1,.2,.3,.4]);scale.set_label('局部磁密 / T')
    fig.savefig(output,dpi=170);plt.close(fig)


def wave(case, draw=None, edge=.025):
    path = case/'Flyback.raw'
    data, cols = raw_contents(path)
    def node(n):
        return data['data'][:,cols.index('v('+n+')')-1]
    t = abs(data['time'])
    y = node('out60')-node('sgnd')
    switch = node('xu1:q')>.5
    gates = t[1:][switch[1:] & ~switch[:-1]]
    late = gates[(gates>=edge+.020) & (gates<=edge+.060)]
    intervals = np.diff(late)*1e6
    u = np.linspace(edge+.020,min(t[-1], edge+.060),8001)
    signal = np.interp(u,t,y)
    peaks, _ = find_peaks(signal,prominence=.45,distance=160)
    periods = np.diff(u[peaks])*1000
    post = t>=edge
    vds = node('drain_in')-node('source')
    def settle(lo,hi):
        ix = np.flatnonzero(post & ((y<lo)|(y>hi)))
        if not len(ix): return 0.
        i = ix[-1]
        if i+1>=len(y): return None
        threshold = lo if y[i]<lo else hi
        frac = (threshold-float(y[i]))/(float(y[i+1])-float(y[i]))
        return float((t[i]+frac*(t[i+1]-t[i])-edge)*1000)
    def span(a): return [float(np.min(a)),float(np.max(a))] if len(a) else []
    out = dict(samples=len(t),time_s=span(t),post_V=span(y[post]),last5_V=span(y[t>=t[-1]-.005]),
               settle5_ms=settle(57,63),settle2_ms=settle(58.8,61.2),post_vds_V=float(vds[post].max()),
               pre_vds_V=float(vds[~post].max()),post_vcc_V=span(node('vcc')[post]),
               late_peak_count=len(peaks),late_period_ms=span(periods),median_period_ms=float(np.median(periods)) if len(periods) else None,
               late_gate_edges=len(late),late_gate_spacing_us=span(intervals),median_gate_spacing_us=float(np.median(intervals)) if len(intervals) else None,
               gate_gaps_gt100us=int((intervals>100).sum()),fault_peak=float(node('xu1:fault').max()),
               maximum_sample_gap_us=float(np.diff(t).max()*1e6))
    if draw:
        left, right = -.005, .060
        view = (t>=edge+left)&(t<=edge+right+1e-9)
        x = (t[view]-edge)*1000
        trace = y[view]
        keep = envelope_indices(x,[trace],1700)
        fig, axes = plt.subplots(3,1,sharex=True,figsize=(9.1,5.5),height_ratios=(1,2.6,1.4),layout='constrained')
        axes[0].plot([-5,0,.001,60],[10,10,90,90],color='#24485e',lw=1.65)
        axes[0].set(ylabel='负载命令 / %',yticks=[10,90],ylim=(-8,110))
        axes[1].axhspan(57,63,color='#e0f0ea');axes[1].axhline(60,color='#60998a',ls=':',lw=.8)
        axes[1].plot(x[keep],trace[keep],color='#087260',lw=1.55)
        i = int(np.argmin(trace)); axes[1].annotate(f'{trace[i]:.2f} V',(x[i],trace[i]),xytext=(10,6),textcoords='offset points',color='#86381d')
        axes[1].set_ylabel('J2 输出 / V')
        bins=np.arange(edge+left,edge+right+.000001,.00025)
        counts,_=np.histogram(gates,bins); axes[2].stairs(counts,(bins-edge)*1000,color='#83522e',lw=1.05)
        axes[2].set(ylabel='驱动脉冲数\n每 0.25 ms',xlabel='相对负载命令的时间 / ms')
        for ax in axes:
            ax.axvline(0,color='#53667c',ls='--',lw=.8);ax.grid(axis='y',alpha=.18);ax.set_xlim(-5,60)
        fig.savefig(draw,dpi=150);plt.close(fig)
    return out


def board_views(run, out):
    return paired_board_views(run/'mechanical/board.json',run/'qr/copper/geometry.json',
                              run/'work/thermal/r06-matched-elmer/xy-2.6mm/Vinmax_h5/temperature_t0001.vtu',out)


def paired_board_views(boardfile, copperfile, fieldfile, out):
    board,copper=read(boardfile),read(copperfile)
    W,H=board['size_mm']; vtu=meshio.read(fieldfile); xyz=vtu.points*1000
    temperature=vtu.point_data['temperature'].ravel()
    mask=np.isclose(xyz[:,2],board['thickness_mm'],rtol=0,atol=1e-6)
    x,y=xyz[mask,:2].T
    if not np.allclose([x.max()-x.min(),y.max()-y.min()],[W+.05,H+.05],atol=.002):
        raise ValueError('KiCad 与 Elmer 的板边尺寸不一致')
    x=x-(x.min()+x.max()-W)/2;y=y-(y.min()+y.max()-H)/2
    xs,ix=np.unique(x.round(5),return_inverse=True);ys,iy=np.unique(y.round(5),return_inverse=True)
    grid=np.full((len(ys),len(xs)),np.nan);grid[iy,ix]=temperature[mask]
    if not np.isfinite(grid).all():raise ValueError('PCB 顶面温度网格不完整')
    refs={'J1':(8,11),'D1':(1,-19),'Q1':(-12,-18),'T1':(-2,-20),'D3':(11,-15),'D5':(-8,18),'J2':(10,-15),'R21':(-9,15),'R26':(7,-14)}
    qpad=draw_board_pair(copper,board['footprints'],(0,0,W,H),xs,ys,grid,refs,'Q1.2',out)
    return dict(board_sha256=copper['board_sha256'],mechanical_sha256=digest(boardfile),copper_sha256=digest(copperfile),field_sha256=digest(fieldfile),
                top_nodes=int(mask.sum()),board_surface_range_C=[float(grid.min()),float(grid.max())],coordinates='KiCad 顶视，X 向右、Y 向下，单位 mm',q1_pad_xy_mm=qpad)


if __name__ == '__main__':
    parser=argparse.ArgumentParser();parser.add_argument('run', type=Path);parser.add_argument('source',type=Path);parser.add_argument('out',type=Path)
    args=parser.parse_args();args.out.mkdir(exist_ok=True,parents=True)
    meta=board_views(args.run,args.out);meta['cases']={}
    for name in ('base','slow','fine'):
        case=args.source/name; proof=read(case/'native.json')
        if digest(case/'Flyback.raw')!=proof['raw_sha256']:raise ValueError('LTspice 原始波形摘要不一致')
        meta['cases'][name]=dict(wave(case,args.out/'wave.png' if name=='base' else None),native=proof)
    meta['files']={p.name:digest(p) for p in sorted(args.out.glob('*.png'))}
    (args.out/'figures.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
