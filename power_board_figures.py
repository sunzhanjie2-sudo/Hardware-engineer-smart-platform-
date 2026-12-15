"""Render registered top-copper and temperature views for power reports."""
from pathlib import Path

from matplotlib import rc_context
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.collections import LineCollection, PatchCollection
from matplotlib.patches import Circle, Polygon, Rectangle
from matplotlib.ticker import FuncFormatter
import numpy as np


def draw_board_pair(copper, footprints, bounds, x, y, temperature, callouts, drain_pad, output):
    """Draw two PNGs with the same canvas, board bounds and copper coordinates."""
    x, y, temperature = np.asarray(x), np.asarray(y), np.asarray(temperature, dtype=float)
    if (x.ndim!=1 or y.ndim!=1 or temperature.shape!=(len(y),len(x))
            or min(len(x),len(y))<2 or np.any(np.diff(x)<=0) or np.any(np.diff(y)<=0)
            or not np.isfinite(temperature).any()):
        raise ValueError('板面温度网格与顶视坐标不符')
    x0,y0,x1,y1 = bounds
    if (max(abs(x[0]-x0),abs(x[-1]-x1))>np.diff(x).max()
            or max(abs(y[0]-y0),abs(y[-1]-y1))>np.diff(y).max()):
        raise ValueError('PCB 与热图的实际板边不一致')
    pads = [p for p in copper['ports'] if p['ref']==drain_pad and p['layers'].get('F.Cu')]
    qpad = max(pads,key=lambda item:len(str(item['layers']['F.Cu'])))
    output = Path(output)
    output.mkdir(parents=True,exist_ok=True)
    with rc_context({'font.sans-serif':['Microsoft YaHei','DejaVu Sans'], 'font.size':10,
                         'axes.spines.top':False, 'axes.spines.right':False, 'axes.unicode_minus':False}):
        for key in ('pcb','heat'):
            fig = Figure(figsize=(8.4,5.65))
            FigureCanvasAgg(fig)
            ax = fig.add_axes([.085,.18,.89,.765])
            ax.set_aspect('equal')
            if key=='heat':
                image = ax.pcolormesh(x,y,np.ma.masked_invalid(temperature),shading='gouraud',cmap='inferno')
                scale = fig.add_axes([.22,.078,.55,.02])
                bar = fig.colorbar(image,cax=scale,orientation='horizontal')
                bar.set_label('PCB 顶面温度 / °C',labelpad=0)
            else:
                draw_top_copper(ax,copper)
            for ref,item in footprints.items():
                left,top,right,bottom = item['bounds_mm']
                strong = ref in callouts
                ax.add_patch(Rectangle((left,top),right-left,bottom-top,fc='none',
                            ec='white' if key=='heat' else '#1a4b42',lw=1.0 if strong else .42,alpha=.9 if strong else .53))
            for ref,offset in callouts.items():
                xy = qpad['at'] if ref==drain_pad.split('.')[0] else footprints[ref]['at_mm']
                ax.annotate(ref,xy,xytext=offset,textcoords='offset points',ha='center',va='center',fontsize=9,weight='bold',
                            bbox=dict(boxstyle='round,pad=.18',fc='white',ec='#647572',alpha=.94,lw=.55),
                            arrowprops=dict(arrowstyle='-',color='#293d40',lw=.9))
            ax.set(xlim=(x0,x1),ylim=(y1,y0),xlabel='X / mm',ylabel='Y / mm')
            if x0:
                ax.xaxis.set_major_formatter(FuncFormatter(lambda value,_:f'{value-x0:g}'))
            if y0:
                ax.yaxis.set_major_formatter(FuncFormatter(lambda value,_:f'{value-y0:g}'))
            ax.tick_params(labelsize=8)
            fig.savefig(output/(key+'.png'),dpi=170)
            fig.clear()
    return qpad['at']


def draw_top_copper(ax,copper):
    base = '#e9f0eb'
    ax.set_facecolor(base)
    lines, widths, pads, holes = [], [], [], []
    for shape in copper['shapes']:
        if shape.get('layer')!='F.Cu':
            continue
        if 'a' in shape:
            lines.append((shape['a'],shape['b']))
            widths.append(max(.3,shape['width']*1.9))
        elif 'shell' in shape:
            pads.append(Polygon(shape['shell']))
            holes.extend(Polygon(h) for h in shape.get('holes',[]) if len(h)>2)
        elif 'circle' in shape:
            pads.append(Circle(shape['circle'],shape['radius']))
    ax.add_collection(PatchCollection(pads,facecolor='#8fae99',edgecolor='none'))
    ax.add_collection(PatchCollection(holes,facecolor=base,edgecolor='none'))
    ax.add_collection(LineCollection(lines,linewidths=widths,color='#b57b43',alpha=.85))
    for port in copper['ports']:
        for polygon in port['layers'].get('F.Cu',[]):
            ax.add_patch(Polygon(polygon['shell'],facecolor='#c08c40',ec='#785829',lw=.25))
