"""Optional digital post-regulator start on the fixed r08 grid.

Original r08 electrical, load step and FRA data go through the original renderer.
An independent pre-powered DC stage has no auxiliary takeover. Use actual PWM
records and calculate the first 95% crossing on the supplied control samples.
"""
from power_report_plots import axis,vector,draw as legacy


def events(c):
    t=axis(c["time_ms"])
    for k in ("bus_V","output_V","vcc_V","pwm_duty"):
        vector(c[k],len(t))
    if min(c["pwm_duty"])<0 or max(c["pwm_duty"])>1:
        raise ValueError("PWM 占空比须在 0 到 1 之间。")
    if c["command_V"]<=0 or t[0]<0 or min(c["vcc_V"])<=0 or min(c["bus_V"])<=0:
        raise ValueError("数字级以就绪母线及控制电源为启动前提。")
    first=c["first_drive_ms"]
    start=next((i for i,d in enumerate(c["pwm_duty"]) if d>0),None)
    if start is None or not (t[max(0,start-1)]<=first<=t[start]):
        raise ValueError("首次驱动与 PWM 记录不符。")
    t95=next((x for x,y in zip(t,c["output_V"]) if y>=.95*c["command_V"]),None)
    if t95 is None or t95<first:
        raise ValueError("供电就绪启动曲线未覆盖首次驱动后的 95% 建立点。")
    a,b=c["zoom_ms"]
    if not t[0]<=a<b<=t[-1] or sum(a<=x<=b for x in t)<2:
        raise ValueError("启动放大窗无效。")
    return first,t95


def draw(kind,plots):
    if kind!="electrical" or not any("command_V" in c for c in plots.values()):
        return legacy(kind,plots)
    notes=[];rows=[];values={}
    for key in ("low","high"):
        c=plots[key]
        if "command_V" not in c:
            raise ValueError("两端点启动事件须采用同一时间基准。")
        first,t95=events(c)
        peak=max(c["output_V"]);t=c["time_ms"]
        values.update({key+".peak_V":peak,key+".t95_ms":t95,key+".first_drive_ms":first})
        rows.append([c["point"],c["case"]+f"　{t[0]:g}–{t[-1]:g} ms",f"{peak:.5g} V（采样峰值）","见核查记录","见核查记录"])
        notes.append(c["case"]+f"　首次 PWM {first:.5g} ms，输出首次达到设定值的 95% 用时 {t95:.5g} ms")
    return "","。".join(notes),rows,values


def startup_dc(cases):
    """Two columns and four strips, same sizes as r08 and the same zoom strip."""
    import numpy as np
    from PIL import Image
    from power_report_r08 import canvas,raster,BLUE,ORANGE,GREEN
    fig=canvas(10.25,7.7); axes=fig.subplots(4,2,sharex="col")
    detail=canvas(10.25,2.15); close=detail.subplots(1,2)
    for j,(key,color,ls) in enumerate((("low",BLUE,"-"),("high",ORANGE,"--"))):
        c=cases[key];t=np.asarray(c["time_ms"])
        first,t95=events(c);out,vcc=c["output_V"],c["vcc_V"]
        axes[0,j].set_title(c["case"])
        for ax,value,label in zip(axes[:3,j],(c["bus_V"],out,vcc),("母线 / V","J2 / V","控制电源 / V")):
            ax.plot(t,value,color=color,ls=ls,lw=1.2);ax.set_ylabel(label)
            if max(value)==min(value):ax.set_ylim(0,max(value)*1.32)
        axes[1,j].text(.98,.12,f"采样峰值 {max(out):.2f} V",transform=axes[1,j].transAxes,ha="right",fontsize=9)
        ax=axes[3,j]; ax.set(ylim=(0,1),yticks=[],ylabel="日志事件",xlabel="自启动命令 / ms")
        ax.scatter([first,t95],[.70,.30],c=[color,GREEN],s=25)
        ax.text(.97,.9,f"首次驱动 {first:.4g} ms\n到达 95%  {t95:.5g} ms",transform=ax.transAxes,ha="right",va="top",fontsize=9)
        zoom=close[j]
        zoom.plot(t,out,c=color,ls=ls,lw=1,label="J2");zoom.plot(t,vcc,c=GREEN,lw=1,label="VCC")
        zoom.set(xlim=c["zoom_ms"],ylabel="电压 / V",xlabel="自启动命令 / ms",title=c["case"]+" · 自检与输出起升")
        zoom.legend(fontsize=8,ncol=2,loc="lower right")
        for ax in list(axes[:,j])+[zoom]:
            ax.grid(axis="y",alpha=.2);ax.axvline(first,color="#8f5632",ls=":",lw=.9);ax.axvline(t95,color="#336c67",ls="-.",lw=.8)
        axes[0,j].set_xlim(t[0],t[-1])
    top,bottom=raster(fig,145),raster(detail,145)
    image=Image.new("RGB",(top.width,top.height+bottom.height),"white")
    image.paste(top);image.paste(bottom,(0,top.height))
    return image
