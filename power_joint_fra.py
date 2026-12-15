"""The r08 board-loop supplement inside the power calculator's native joint report."""
import base64
from html import escape
from html.parser import HTMLParser
from io import BytesIO
import struct
import re

COLUMNS=("直流输入","交越 / Hz","最小相位裕度 / °","半幅交越 / Hz","半幅最大差值","判定")


def panel(data):
    from power_report_plots import axis,crossings,vector
    from power_report_r08 import STYLE,canvas,raster,rc_context,sized
    import numpy as np
    band=data["band_Hz"];target=data["target_Hz"];pm_limit=data["minimum_pm_deg"]
    if not 0<band[0]<=target<=band[1]:raise ValueError("环路目标与设计频带不一致。")
    rows=[]
    with rc_context(STYLE):
        fig=canvas(9.1,5.4);gain,phase=fig.subplots(2,1,sharex=True)
        gain.axhline(0,color="#647782",ls=":",lw=.9)
        phase.axhline(-180+pm_limit,color="#647782",ls=":",lw=.9)
        for ax in (gain,phase):
            ax.axvline(target,color="#647782",ls="--",lw=.8);ax.axvspan(*band,color="#e0f0ea",alpha=.58)
            ax.grid(True,which="both",axis="both",color="#d6e2e1",lw=.55)
        for key,color in (("low","#0a6559"),("high","#8a4b29")):
            case=data["cases"][key];scans=[]
            for source in ("full","half"):
                s=case[source];x=axis(s["f"]);g=vector(s["db"],len(x));p=vector(s["phase"],len(x))
                if x[0]<=0:raise ValueError("扫频需要正频率。")
                scans.append((np.asarray(x),np.asarray(g),np.asarray(p),crossings(x,g,p)))
            (x,g,p,full),(hx,hg,hp,half)=scans
            if hx[0]<x[0]*(1-1e-9) or hx[-1]>x[-1]*(1+1e-9):raise ValueError("半幅复核超出主扫频带。")
            de=float(max(abs(hg-np.interp(np.log(hx),np.log(x),g))))
            pe=float(max(abs((hp-np.interp(np.log(hx),np.log(x),p)+180)%360-180)))
            fc="、".join(f"{f:.1f}" for f,_ in full) or "待扩展频带"
            half_fc="、".join(f"{f:.1f}" for f,_ in half) or "待扩展频带"
            pm=min((ph for _,ph in full),default=None)
            verified=bool(case["working_point_valid"] and full and half and de<data["half_max_dB"] and pe<data["half_max_deg"])
            state="待复核" if not verified else "通过" if all(band[0]<=f<=band[1] for f,_ in full) and pm>pm_limit else "超出目标"
            rows.append((case["case"],fc,"待验证" if pm is None else f"{pm:.1f}",half_fc,f"{de:.2f} dB / {pe:.1f}°",state))
            gain.semilogx(x,g,c=color,marker="o",ms=3.5,lw=1.6,label=case["case"]+" · "+fc+" Hz")
            phase.semilogx(x,p,c=color,marker="o",ms=3.5,lw=1.6)
            gain.semilogx(hx,hg,ls="",marker="x",ms=5,c=color,alpha=.6)
            phase.semilogx(hx,hp,ls="",marker="x",ms=5,c=color,alpha=.6)
        gain.set(ylabel="环路增益 / dB",title="板级 LTspice 时域 FRA · 额定负载")
        phase.set(ylabel="环路相位 / °",xlabel="注入频率 / Hz")
        gain.legend(loc="best",frameon=False)
        img=sized(raster(fig,155),(1410,837));buf=BytesIO();img.save(buf,"PNG")
    payload=base64.b64encode(buf.getvalue()).decode("ascii")
    head="".join("<th>"+escape(c)+"</th>" for c in COLUMNS)
    body="".join("<tr>"+"".join("<td>"+escape(c)+"</td>" for c in row)+"</tr>" for row in rows)
    para=lambda text:"<p>"+escape(text)+"</p>"
    caption=escape(data["point"]+" 反馈环路增益、相位与 0 dB 交越")
    return (f'<section class="panel" id="{escape(data["anchor"],quote=True)}"><h2>{escape(data["revision"])} 板级环路仿真</h2><div class="module-body">'
            +para(data["conditions"]+" 主扫频用圆点实线，半幅复核用叉号。绿色区域为设计对照带。")
            +'<div class="table-wrap"><table><thead><tr>'+head+'</tr></thead><tbody>'+body+'</tbody></table></div>'
            +para(data["review"])+f'<figure><img src="data:image/png;base64,{payload}" alt="{caption}"><figcaption>{caption}</figcaption></figure>'
            +para(f"相位裕度取扫频内所有 0 dB 交越的最小值，设计判据为 >{pm_limit:g}°。相位图虚线对应该裕度。"+data["model"])
            +para(data["provenance"])+'<a href="#curves">交互式波特图与读点</a></div></section>')


class PanelShape(HTMLParser):
    def __init__(self,anchor):
        super().__init__();self.anchor=anchor;self.depth=0;self.in_head=False;self.columns=[];self.images=[];self.needed=set();self.rows=0
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=="section" and (self.depth or a.get("id")==self.anchor):
            self.depth+=1
        if not self.depth:return
        if tag=="th":self.columns.append("");self.in_head=True
        if tag=="tr":self.rows+=1
        if tag in ("h2","figure","figcaption"):self.needed.add(tag)
        if tag=="div" and "module-body" in a.get("class","").split():self.needed.add("module")
        if tag=="a" and a.get("href")=="#curves":self.needed.add("link")
        if tag=="img" and a.get("src","").startswith("data:image/png;base64,"):
            header=base64.b64decode(a["src"].split(",",1)[1][:32],validate=True)
            if len(header)==24 and header[:8]==b"\x89PNG\r\n\x1a\n":self.images.append(struct.unpack(">II",header[16:]))
    def handle_data(self,data):
        if self.depth and self.in_head:self.columns[-1]+=data
    def handle_endtag(self,tag):
        if tag=="th":self.in_head=False
        if tag=="section" and self.depth:self.depth-=1
    def verify(self):
        if (self.columns!=list(COLUMNS) or self.rows!=3 or self.images!=[(1410,837)]
                or self.needed!={"h2","figure","figcaption","module","link"}):
            raise ValueError("附录 A 的板级环路小节缺少 r08 固定六列表、内嵌双端点波特图或曲线读点入口。")


def verify_native(html,anchor,profile,audit):
    # Archived native runs predate the dedicated board-level panel. Only their exact adopted bytes can replay.
    archived=profile["archived_figures"].get(audit["board_sha256"],{})
    if (archived.get("revision")==audit["revision"] and archived.get("native_fra_archive")==audit["joint_sha256"]):
        return
    if re.search(r'''<select\b[^>]*\bid\s*=\s*["']chart-choice["']''',html,re.I):
        shape=PanelShape(anchor);shape.feed(html);shape.verify()
