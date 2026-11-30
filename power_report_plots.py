"""Render the approved electrical figure layouts directly from project samples."""
from html import escape
from math import isfinite, log10


BLUE, ORANGE = "#205A80", "#A65319"
ENDPOINTS = ("low","high")
STEP_CASES = ("low_up","low_down","high_up","high_down")


def vector(values, size=None):
    if not isinstance(values,list) or len(values)<2 or size is not None and len(values)!=size:
        raise ValueError("波形点数不足或通道长度不一致。")
    if any(type(x) not in (int,float) or not isfinite(x) for x in values):
        raise ValueError("曲线含无效数值。")
    return values


def axis(data):
    values=vector(data)
    if any(b<=a for a,b in zip(values,values[1:])):
        raise ValueError("频率或时间轴必须严格递增。")
    return values


def text(x,y,s,size=13):
    return f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="#233b49">{escape(str(s))}</text>'


def panel(x,y,w,h,title,xlabel,series,*,band=None,level=None,log=False,markers=()):
    """One labelled axis. Thin the display with min/max bins, keeping numeric data for decisions."""
    xmin=min(t[0][0] for t in series); xmax=max(t[0][-1] for t in series)
    ymin=min(min(t[1]) for t in series); ymax=max(max(t[1]) for t in series)
    bounds=[ymin,ymax,*(band or ())]
    if level is not None:bounds.append(level)
    ymin,ymax=min(bounds),max(bounds)
    pad=(ymax-ymin)*.08 or max(abs(ymin)*.005,.01)
    ymin-=pad; ymax+=pad
    left,top,width,height=x+65,y+30,w-88,h-75
    def xpos(v):return left+width*(v-xmin)/(xmax-xmin)
    def ypos(v):return top+height*(ymax-v)/(ymax-ymin)
    body=[text(x+4,y+17,title,15)]
    if band:
        body.append(f'<rect x="{left}" y="{ypos(band[1]):.2f}" width="{width}" height="{ypos(band[0])-ypos(band[1]):.2f}" fill="#e1ebee"/>')
    for i in range(4):
        f=i/3; k=ymin+(ymax-ymin)*f; t=xmin+(xmax-xmin)*f
        body.extend((f'<path d="M{left},{ypos(k):.2f}h{width}" stroke="#d5dfe3"/>',
                     text(x+1,ypos(k)+4,f"{k:.4g}",12),text(xpos(t)-12,top+height+16,f"{10**t if log else t:.4g}",12)))
    body.append(text(left+width*.4,y+h-3,xlabel,12))
    if level is not None:body.append(f'<path d="M{left},{ypos(level):.2f}h{width}" stroke="#61757d" stroke-dasharray="4 4"/>')
    for xs,ys,color,dash in series:
        stride=max(1,len(xs)//max(1,int(width)))
        indices={0,len(xs)-1}
        for start in range(0,len(xs),stride):
            block=range(start,min(start+stride,len(xs)))
            indices.update((min(block,key=ys.__getitem__),max(block,key=ys.__getitem__)))
        coords=" ".join(f"{xpos(xs[i]):.2f},{ypos(ys[i]):.2f}" for i in sorted(indices))
        body.append(f'<polyline points="{coords}" fill="none" stroke="{color}" stroke-width="1.8" stroke-dasharray="{dash}"/>')
    for at,label in markers:
        if xmin<=at<=xmax:
            body.append(f'<path d="M{xpos(at):.1f},{top}v{height}" stroke="#647784" stroke-dasharray="2 4"/>')
            if label:body.append(text(xpos(at)+2,top+12,label,11))
    return "".join(body)


def crossings(freq, gain, phase):
    result=[]
    for i,db in enumerate(gain):
        if db==0:
            if i and gain[i-1]==0:raise ValueError("0 dB 平台需要增加扫频点以确定穿越。")
            result.append((freq[i],180+phase[i]))
        elif i and gain[i-1]*db<0:
            ratio=-gain[i-1]/(db-gain[i-1])
            hz=10**(log10(freq[i-1])+ratio*(log10(freq[i])-log10(freq[i-1])))
            result.append((hz,180+phase[i-1]+ratio*(phase[i]-phase[i-1])))
    return result


def draw(kind, plots):
    series=[]; labels=[]; parts=[]; rows=[]; values={}; notes=[]
    if kind=="fra":
        for k,color,dash in zip(ENDPOINTS,(BLUE,ORANGE),("none","7 4")):
            case=plots[k]; x=axis(case["frequency_Hz"])
            if x[0]<=0:raise ValueError("扫频必须从正频率开始。")
            gain=vector(case["gain_dB"],len(x)); phase=vector(case["phase_deg"],len(x))
            fc=crossings(x,gain,phase); logs=list(map(log10,x))
            series.append((logs,gain,phase,color,dash,fc))
            labels.append(case["case"]); notes.append(case["injection"]+"，"+case["verification"])
            for key,pm in fc:rows.append([case["case"],case["injection"],f"{key:.4g}",f"{pm:.4g}",case["verification"]])
            if not fc:rows.append([case["case"],case["injection"],"待扩展频带","待验证",case["verification"]])
            if len(fc)==1:values[k+".fc_Hz"]=fc[0][0]
            if fc:values[k+".pm_deg"]=min(b for _,b in fc)
        marks=[(log10(f),f"{f:.4g}") for *_,c in series for f,_ in c]
        for n,title in enumerate(("环路增益 / dB","展开相位 / °")):
            parts.append(panel(0,190*n,900,190,title,"频率 / Hz",[(s[0],s[n+1],s[3],s[4]) for s in series],
                               level=(0,-180)[n],log=True,markers=marks if n==0 else ()))
        height=380
    elif kind=="step":
        for i,k in enumerate(STEP_CASES):
            case=plots[k]; x=axis(case["time_ms"]); load=vector(case["load"],len(x)); v=vector(case["voltage_V"],len(x))
            if not x[0]<0<x[-1]:raise ValueError("阶跃曲线须覆盖命令前及命令后。")
            band=case.get("band_V")
            if band and (len(band)!=2 or band[0]>=band[1]):raise ValueError("负载阶跃对照带无效。")
            post=next(i for i,t in enumerate(x) if t>=0)
            if (load[-1]-load[0])*(1 if k.endswith("up") else -1)<=0:raise ValueError("负载轨迹与加载／卸载方向不符　"+k)
            extremes=min(v[post:]),max(v[post:])
            bad=[i for i in range(post,len(v)) if band and not band[0]<=v[i]<=band[1]]
            recovered=None if not band or bad and bad[-1]==len(v)-1 else (x[bad[-1]+1] if bad else 0)
            direction="加载" if k.endswith("up") else "卸载"
            caption=case["case"]+" "+direction
            left,top=(i%2)*450,(i//2)*370
            color,dash=(BLUE,"none") if i<2 else (ORANGE,"7 4")
            parts+= [panel(left,top,450,177,caption+"　负载 / "+case["load_unit"],"命令相对时间 / ms",[(x,load,color,dash)],markers=[(0,"")]),
                     panel(left,top+177,450,177,case["point"]+" / V","命令相对时间 / ms",[(x,v,color,dash)],band=band,markers=[(0,"")])]
            rows.append([caption,f"{case['edge_us']:g} µs，{x[-1]:g} ms",f"{extremes[0]:.5g} V",f"{extremes[1]:.5g} V",
                         ("—" if not band else f"{band[0]}–{band[1]} V")+"，"+("待确认" if recovered is None else f"{recovered:.5g} ms")])
            values[k+".min_V"],values[k+".max_V"]=extremes
            if recovered is not None:values[k+".recovery_ms"]=recovered
            notes.append(caption+" "+case["repetition"])
        height=740
    else:
        height=0
        for k,color,dash in zip(ENDPOINTS,(BLUE,ORANGE),("none","7 4")):
            case=plots[k]; x=axis(case["time_ms"]); markers=[(case["first_drive_ms"],"驱动"),(case["takeover_ms"],"接管")]
            a,b=case["zoom_ms"]
            if not x[0]<=a<b<=x[-1] or not x[0]<=markers[0][0]<=markers[1][0]<=x[-1]:raise ValueError("启动放大窗或事件超出记录。")
            ix=[i for i,t in enumerate(x) if a<=t<=b]
            if len(ix)<2:raise ValueError("启动放大窗内采样点不足。")
            for key,label,unit in (("bus_V","输入母线","V"),("output_V","输出","V"),("vcc_V","控制器供电","V"),("gate_V","驱动","V")):
                y=vector(case[key],len(x)); title=case["case"]+" "+label+" / "+unit
                parts.extend((panel(0,height,450,135,title,"时间 / ms",[(x,y,color,dash)],markers=markers),
                              panel(450,height,450,135,label+"局部 / V","时间 / ms",[([x[i] for i in ix],[y[i] for i in ix],color,dash)],markers=markers)))
                height+=135
            values[k+".peak_V"]=max(case["output_V"])
            rows.append([case["point"],case["case"]+f"　{x[0]:g}–{x[-1]:g} ms",f"{values[k+'.peak_V']:.5g} V","见核查记录","见核查记录"])
            notes.append(case["case"]+f"　首次驱动 {markers[0][0]:g} ms，辅助接管 {markers[1][0]:g} ms")
    legend=("低线蓝实线，高线赭橙虚线。"+"、".join(labels)+"　" if labels else "")+"。".join(notes)
    svg=f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 {height}" role="img" aria-label="{escape(legend,quote=True)}">{"".join(parts)}</svg>'
    return svg,legend,rows,values
