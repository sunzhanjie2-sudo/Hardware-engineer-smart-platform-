"""Draw the registered r08 report panels. The report itself keeps the finished images offline."""
from io import BytesIO
from math import dist

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib import rc_context, rcParamsDefault, tri
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import FancyBboxPatch, Rectangle
import numpy as np
from PIL import Image, ImageOps
from power_board_figures import draw_top_copper

BLUE, ORANGE, GREEN = "#205a80", "#a65319", "#39675b"
STYLE = {**{k:v for k,v in rcParamsDefault.items() if k!="backend"}, "font.family": "sans-serif", "font.sans-serif": ["Microsoft YaHei", "DejaVu Sans"],
         "font.size": 10, "axes.unicode_minus": False, "axes.spines.top": False, "axes.spines.right": False,
         "axes.edgecolor": "#74858b", "xtick.color": "#455962", "ytick.color": "#455962", "axes.labelcolor": "#233d4c"}


def canvas(width, height, *, constrained=True):
    fig = Figure(figsize=(width,height), layout="constrained" if constrained else None)
    FigureCanvasAgg(fig)
    return fig


def raster(fig, dpi):
    stream = BytesIO()
    fig.savefig(stream, format="png", dpi=dpi, facecolor="white")
    stream.seek(0)
    with Image.open(stream) as image:
        return image.convert("RGB")


def paths_diagram(model):
    lanes = model["lanes"]
    if len(lanes) != 3 or any(len(row) != 4 for row in lanes):
        raise ValueError("图 3-1 需要功率、辅助、反馈三行，每行四个节点。")
    fig = canvas(10.5,3.75)
    ax = fig.subplots()
    ax.set(xlim=(0,10.5), ylim=(0,3.75))
    ax.axis("off")
    for i, (lane, title, color) in enumerate(zip(lanes, ("功率","辅助","反馈"), (BLUE,GREEN,ORANGE))):
        y=3.08-i*1.15
        ax.text(.03,y,title,va="center",weight="bold",color=color,fontsize=12)
        for j, label in enumerate(lane):
            x=.78+j*2.46
            ax.add_patch(FancyBboxPatch((x,y-.38),2.12,.76,boxstyle="round,pad=.025,rounding_size=.05", ec=color,fc="#f7fafb",lw=1))
            ax.text(x+1.06,y,label,ha="center",va="center",fontsize=10.5)
            if j and not (i==1 and j==3 and "aux_branch" in model):
                ax.annotate("",(x-.025,y),(x-.32,y),arrowprops={"arrowstyle":"->","lw":1.4,"color":color})
        if i==1 and "aux_branch" in model:
            branch=model["aux_branch"]
            if branch not in (0,1,2): raise ValueError("辅助分支起点应为第 1 至 3 个节点。")
            origin=.78+2.46*branch+2.12+.17
            ax.plot([origin,origin,9.21,9.21],[y,y-.5,y-.5,y-.39],color=color,lw=1)
            ax.annotate("",(9.21,y-.39),(9.21,y-.54),arrowprops={"arrowstyle":"->","color":color,"lw":1})
    return raster(fig,155)


def board_loops(config,copper,parts,loops):
    groups=loops["groups"]
    def line(leg):
        edges=leg["edges"]
        return np.array([edges[0]["a"],*(e["b"] for e in edges)])[:,:2]
    def branch(items):
        return [(groups[group][i]["ports"],line(groups[group][i])) for group,i in items]
    primary, clamp=branch(config["primary"]),branch(config["clamp"])
    xyz=np.concatenate([xy for _,xy in primary+clamp])
    zoom=[*(xyz.min(axis=0)-8),*(xyz.max(axis=0)+8)]
    fig=canvas(12,5.6,constrained=False)
    axes=fig.subplots(1,2,gridspec_kw={"width_ratios":[1,1.25]})
    fig.subplots_adjust(left=.055,right=.985,bottom=.15,top=.88,wspace=.24)
    blue,amber="#175c85","#a74916"
    titles=config.get("titles",["同版 PCB 与放大范围","初级输入与 RCD 充电回路"])
    for i,(ax,box) in enumerate(zip(axes,[parts["bounds_mm"],zoom])):
        draw_top_copper(ax,copper)
        for fp in parts["footprints"].values():
            x,y,r,b=fp["bounds_mm"]; ax.add_patch(Rectangle((x,y),r-x,b-y,fill=False,ec="#53675e",lw=.45,alpha=.55))
        for group,color in ((primary,blue),(clamp,amber)):
            for _,xy in group:
                ax.plot(*xy.T,color="white",lw=4 if i else 2,solid_capstyle="round")
                ax.plot(*xy.T,color=color,lw=2.5 if i else 1.3,solid_capstyle="round")
                if i:
                    a,b=max(zip(xy,xy[1:]),key=lambda pair:dist(*pair))
                    mid=(a+b)/2
                    ax.annotate("",mid,mid*.65+a*.35,arrowprops={"arrowstyle":"-|>","color":color,"lw":1.1,"mutation_scale":13})
                    ax.plot(*xy[[0,-1]].T,ls="none",marker="o",mec=color,mfc="white",ms=3.3)
            if i:
                for (_,a),(_,b) in zip(group,group[1:]+group[:1]):
                    ax.plot(*np.stack([a[-1],b[0]]).T,ls=":",color=color,lw=1.1)
        if not i:
            for key,col in (("rectifier","#277766"),("auxiliary","#795691")):
                for leg in groups.get(key,[]): ax.plot(*line(leg).T,color=col,lw=1.5)
            ax.add_patch(Rectangle(zoom[:2],zoom[2]-zoom[0],zoom[3]-zoom[1],fill=False,ec="#233e4b",ls="--"))
        refs=config["overview_labels" if not i else "detail_labels"]
        for name,offset in refs.items():
            ax.annotate(name,parts["footprints"][name]["at_mm"],offset,textcoords="offset points",ha="center",va="center",
                        bbox=dict(boxstyle="round,pad=.14",ec="#9eada3",fc="white",alpha=.95,lw=.6),arrowprops=dict(arrowstyle="-",lw=.7),fontsize=8.8,weight="bold")
        if i:
            for label,point,offset in ((primary[0][0][0],primary[0][1][0],(12,15)),(primary[-1][0][-1],primary[-1][1][-1],(-20,-12)),
                                        (primary[0][0][-1],primary[0][1][-1],(18,8)),(primary[1][0][0],primary[1][1][0],(18,-8))):
                ax.annotate(label,point,offset,textcoords="offset points",color=blue,fontsize=8.5,
                            bbox=dict(fc="white",ec="none",alpha=.95,pad=1),arrowprops=dict(arrowstyle="-",color=blue,lw=.7))
        ax.set(xlim=(box[0],box[2]),ylim=(box[3],box[1]),aspect="equal",xlabel="KiCad X / mm",ylabel="KiCad Y / mm")
        ax.set_title(titles[i],loc="left",weight="bold")
    names=config.get("legend",["初级输入回路","RCD 充电回路","主整流","辅助供电","器件内部示意"])
    handles=[Line2D([],[],lw=2,color=c,label=n,ls=":" if k==4 else "-") for k,(n,c) in enumerate(zip(names,(blue,amber,"#277766","#795691","#526174")))]
    fig.legend(handles=handles,loc="lower center",bbox_to_anchor=(.5,.012),ncol=5,frameon=False)
    return raster(fig,155)


def startup(cases):
    fig=canvas(10.25,7.7); axes=fig.subplots(4,2,sharex="col")
    detail=canvas(10.25,2.15); close=detail.subplots(1,2)
    for j,(key,color,ls) in enumerate((("low",BLUE,"-"),("high",ORANGE,"--"))):
        c=cases[key]
        # Long soft starts are read in seconds, short starts in milliseconds.
        scale=.001 if max(cases[k]["time_ms"][-1] for k in ("low","high"))>=1000 else 1.
        unit="s" if scale==.001 else "ms"
        t=np.asarray(c["time_ms"])*scale
        first,take=c["first_drive_ms"]*scale,c["takeover_ms"]*scale
        out,vcc=c["output_V"],c["vcc_V"]
        axes[0,j].set_title(c["case"])
        for ax,value,label in zip(axes[:3,j],(c["bus_V"],out,vcc),("母线 / V","J2 / V","供电 / V")):
            ax.plot(t,value,color=color,ls=ls,lw=1.2);ax.set_ylabel(label)
        axes[1,j].text(.02,.91,f"峰值 {max(out):.2f} V",transform=axes[1,j].transAxes,va="top",fontsize=9)
        ax=axes[3,j]; ax.set(ylim=(0,1),yticks=[],ylabel="日志事件",xlabel="自母线上升起点 / "+unit)
        ax.scatter([first,take],[.68,.3],c=[color,GREEN],s=25)
        ax.text(.02,.94,f"首次驱动 {first:.4g} {unit}\n辅助接管 {take:.4g} {unit}",transform=ax.transAxes,va="top",fontsize=9)
        zoom=close[j]
        zoom.plot(t,out,c=color,ls=ls,lw=1,label="J2");zoom.plot(t,vcc,c=GREEN,lw=1,label="VCC")
        zoom.set(xlim=np.array(c["zoom_ms"])*scale,ylabel="电压 / V",xlabel="自母线上升起点 / "+unit,title=c["case"]+" · 驱动至输出建立局部")
        zoom.legend(fontsize=8,ncol=2)
        for ax in list(axes[:,j])+[zoom]:
            ax.grid(axis="y",alpha=.2);ax.axvline(first,color="#8f5632",ls=":",lw=.9);ax.axvline(take,color="#336c67",ls="-.",lw=.8)
        axes[0,j].set_xlim(t[0],t[-1])
    top,bottom=raster(fig,145),raster(detail,145)
    image=Image.new("RGB",(top.width,top.height+bottom.height),"white")
    image.paste(top);image.paste(bottom,(0,top.height))
    return image


def steps(cases, rows):
    fig=canvas(10.4,7.6);grid=fig.add_gridspec(4,2,height_ratios=(.68,1.65,.68,1.65))
    for n,key in enumerate(("low_up","low_down","high_up","high_down")):
        i,j=divmod(n,2)
        c=cases[key];x=np.asarray(c["time_ms"]);v=np.asarray(c["voltage_V"]);load=np.asarray(c["load"])
        color,ls=(BLUE,"-") if not i else (ORANGE,"--")
        # Share the reference time origin without discarding the pre-edge trace or any excursion.
        right=x[-1];left=max(x[0],-right/15)
        top=fig.add_subplot(grid[2*i,j]);bot=fig.add_subplot(grid[2*i+1,j],sharex=top)
        percent=c["load_unit"].startswith("%")
        unit="%" if percent else c["load_unit"]
        direction=f"{load[0]:g}{unit} → {load[-1]:g}{unit}"
        top.plot(x,load,c=color,ls=ls);top.set(ylabel="负载 / "+unit,title=c["case"]+"　"+direction)
        top.tick_params(labelbottom=False)
        if percent:top.set(ylim=(0,max(105,float(max(load)))),yticks=sorted([load[0],load[-1]]))
        bot.plot(x,v,c=color,ls=ls,lw=1.05)
        if c.get("band_V"): bot.axhspan(*c["band_V"],color="#dfeaf0",zorder=-1)
        bot.axvline(0,lw=.8,ls=":",color="#3f5660");bot.grid(axis="y",alpha=.24)
        bot.set(xlim=(left,right),ylabel="J2 / V" if "J2" in c["point"] else "输出 / V",xlabel="相对单次负载命令 / ms")
        settled=rows[n][4].rsplit("，",1)[-1]
        recovery=("保持在带内 "+settled+" 起") if settled.endswith(" ms") else "恢复时间待确认"
        excursion=rows[n][2].removesuffix(" V")+"–"+rows[n][3]
        bot.text(.022,.96,"命令后 "+excursion+"\n"+recovery,va="top",fontsize=8.5,transform=bot.transAxes)
        inset=bot.inset_axes([.61,.58,.35,.30]);win=(max(left,-right*.0025),min(right,max(c["edge_us"]*.004,right*.025)))
        inset.plot(x,v,c=color,ls=ls,lw=.85);inset.axvline(0,color="#687879",ls=":",lw=.55);inset.set_xlim(*win)
        subset=v[(x>=win[0])&(x<=win[1])]
        if subset.size>1:
            margin=max(float(np.ptp(subset))*.09,.001);inset.set_ylim(float(min(subset))-margin,float(max(subset))+margin)
        inset.tick_params(labelsize=6,length=2,pad=1);inset.locator_params(axis="y",nbins=2);inset.set_title("边沿放大（ms，V）",fontsize=7,pad=1)
    return raster(fig,155)


def thermal(config,copper,parts,table):
    from power_board_figures import draw_board_pair
    from tempfile import TemporaryDirectory
    from pathlib import Path
    nodes=np.loadtxt(table,delimiter=",",skiprows=1,ndmin=2)
    if nodes.shape[1]!=3 or not np.isfinite(nodes).all():raise ValueError("热场 CSV 须为 x_mm,y_mm,T_C 三列有限数值。")
    l,t,r,b=parts["bounds_mm"]
    x=np.linspace(l,r,451);y=np.linspace(t,b,max(3,round(451*(b-t)/(r-l))))
    X,Y=np.meshgrid(x,y);field=tri.LinearTriInterpolator(tri.Triangulation(nodes[:,0],nodes[:,1]),nodes[:,2])(X,Y).filled(np.nan)
    with TemporaryDirectory() as tmp:
        draw_board_pair(copper,parts["footprints"],[l,t,r,b],x,y,field,config["labels"],config["pad"],tmp)
        images=[]
        for name in ("pcb","heat"):
            with Image.open(Path(tmp)/(name+".png")) as image: images.append(image.convert("RGB"))
        return images


def sized(image,size):
    # Retain the same physical aspect ratio even if backend pixel rounding differs by a pixel.
    return ImageOps.pad(image,tuple(size),method=Image.Resampling.LANCZOS,color="white")
