"""Portable, offline HTML for one project and one immutable board review."""
import base64
from html import escape
from pathlib import Path
import re
from uuid import uuid4

from engineering import METHODS, range_text
from hub import REPORT_GROUP
from kicad_review import sha256
from product_engine import history, inside, read, run_id, write


NAME = "项目报告.html"
STYLE = """
:root{color-scheme:light;--ink:#162f39;--teal:#096457;--line:#cfdddf;--pale:#e9f2ef}
*{box-sizing:border-box}html{scroll-behavior:smooth}body{margin:0;background:#edf2f2;color:var(--ink);
font:16px/1.7 "Source Sans 3","Microsoft YaHei",system-ui,sans-serif}main{background:white;max-width:1060px;
margin:28px auto 48px;padding:38px clamp(18px,5vw,66px) 48px;border-top:6px solid var(--teal)}
header{border-bottom:1px solid var(--line);padding-bottom:16px}h1,h2,h3{line-height:1.35;overflow-wrap:anywhere}
h1{font-size:clamp(29px,4.4vw,46px);margin:8px 0 12px;letter-spacing:-.025em}h2{font-size:24px;margin:34px 0 12px;
border-bottom:1px solid var(--line);padding-bottom:8px}h3{font-size:18px;margin:20px 0 8px}
p,ul,ol{margin:9px 0}nav{display:flex;flex-wrap:wrap;gap:6px 22px;padding:12px 0;border-bottom:1px solid var(--line)}
a{color:var(--teal);text-underline-offset:4px}a:focus-visible,summary:focus-visible{outline:3px solid #c07823}
.downloads{display:flex;flex-wrap:wrap;gap:4px 18px}.joint-html summary{font-weight:600}
.joint-html iframe{display:block;width:100%;height:min(76vh,880px);min-height:360px;border:1px solid var(--line);background:white}
.meta,figcaption,footer{color:#4a6268;font-size:14px}.meta{margin:0}.decision{background:var(--pale);
padding:12px 16px;border-left:4px solid var(--teal)}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,170px),1fr));gap:10px;margin:16px 0}
.card{border:1px solid var(--line);border-radius:4px;padding:10px 14px}.card strong{display:block;font-size:22px;color:var(--teal);
font-variant-numeric:tabular-nums}.card span{font-size:14px}.scroll{overflow-x:auto;margin:10px 0 16px}
table{width:100%;border-collapse:collapse;line-height:1.55;font-variant-numeric:tabular-nums;font-size:14px}td,th{
padding:8px 10px;text-align:left;vertical-align:top;border-bottom:1px solid var(--line)}th{background:#e6edef;color:#294952;
white-space:nowrap}tbody tr:nth-child(even){background:#f8fafa}td{min-width:56px;overflow-wrap:anywhere}
figure{margin:16px 0}figure img{display:block;width:100%;height:auto;max-height:570px;object-fit:contain;
border:1px solid var(--line);background:white}figcaption{padding-top:6px}code{font-family:Consolas,monospace;
overflow-wrap:anywhere}details{margin:12px 0}summary{cursor:pointer;color:var(--teal)}li{padding:2px 0}
footer{border-top:1px solid var(--line);margin-top:24px;padding-top:12px;overflow-wrap:anywhere}
.board-pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}.board-pair figure{margin:8px 0}
.board-placeholder{aspect-ratio:8.4/5.65;display:grid;place-items:center;background:#e9f0eb;border:1px solid var(--line);text-align:center;padding:12px}
.board-pair figure:last-child .board-placeholder{background:#f5dfab}
.board-tools{display:flex;align-items:center;gap:16px;flex-wrap:wrap}.board-tools button{font:inherit;color:var(--teal);background:white;
border:1px solid var(--teal);border-radius:4px;padding:3px 12px;cursor:pointer}.board-tools input{vertical-align:middle;accent-color:var(--teal)}
.board-comparison.overlay .board-pair{display:grid;grid-template-columns:1fr}.overlay .board-pair figure{grid-area:1/1}
.overlay .board-pair figure:last-child :is(img,.board-placeholder){opacity:var(--map-opacity,.55)}.overlay .board-pair figure:last-child figcaption{visibility:hidden}
.overlay .board-pair figure:first-child figcaption{visibility:hidden}.board-comparison:not(.overlay) .overlay-note{display:none}
@media(max-width:760px){.board-pair{grid-template-columns:1fr}}
@media print{.board-tools,.overlay-note{display:none!important}.board-comparison.overlay .board-pair{display:grid;grid-template-columns:1fr 1fr}
.overlay .board-pair figure{grid-area:auto}.overlay .board-pair figure:last-child :is(img,.board-placeholder){opacity:1}.overlay .board-pair figure figcaption{visibility:visible!important}}
@media(max-width:640px){body{background:white}main{margin:0;padding:20px 15px 32px}h2{font-size:21px;margin-top:26px}
td,th{padding:7px}.cards{grid-template-columns:repeat(2,minmax(0,1fr))}.card{padding:8px}.card strong{font-size:19px}nav{gap:4px 15px}}
@media print{@page{size:A4;margin:14mm}body{font-size:10pt;background:white}main{margin:0;padding:0;border:0;max-width:none}
nav,.joint-html{display:none!important}h1{font-size:24pt}h2,h3,figcaption{break-after:avoid}tr,figure,.card{break-inside:avoid}
.scroll{overflow:visible}td,th{padding:4px;min-width:0}table{font-size:8pt}figure img{max-height:125mm}
details{display:block}details>summary{display:none}header,th,.decision,.card{print-color-adjust:exact}}
"""


def esc(value):
    return escape(str(value),quote=True)


def fmt(value, digits=2):
    return "—" if value is None else f"{value:.{digits}f}"


def table(headers, rows):
    header = "".join(f'<th scope="col">{esc(h)}</th>' for h in headers)
    body = "".join("<tr>"+"".join(f"<td>{esc(v)}</td>" for v in row)+"</tr>" for row in rows)
    return f'<div class="scroll"><table><thead><tr>{header}</tr></thead><tbody>{body}</tbody></table></div>'


def para(text):
    return "<p>"+esc(text)+"</p>"


def bullets(items):
    return "<ul>"+"".join("<li>"+esc(i)+"</li>" for i in items)+"</ul>"


def cards(items):
    return '<div class="cards">'+"".join(f'<div class="card"><span>{esc(k)}</span><strong>{esc(v)}</strong></div>'
                                         for k,v in items)+'</div>'


def result(data, key):
    return data["stages"].get(key,{}).get("result",{})


def figure(folder, rel, fingerprint, caption):
    if not fingerprint:return ""
    path = inside(folder,rel)
    if sha256(path)!=fingerprint:raise ValueError(f"报告图像与冻结版不一致　{rel}")
    binary = path.read_bytes()
    if not binary.startswith(b"\x89PNG\r\n\x1a\n"):raise ValueError("图像不是有效的 PNG。")
    src = base64.b64encode(binary).decode("ascii")
    return f'<figure><img alt="{esc(caption)}" src="data:image/png;base64,{src}"><figcaption>{esc(caption)}</figcaption></figure>'


def qr_sections(folder, data, hashes):
    import product_qr as qr
    from qr_report_annex import render as render_annex
    sim, thermal = result(data,"simulation"), result(data,"thermal")
    if not sim.get("operating_points") or not thermal.get("live"):return []
    annex=render_annex(folder)
    cases = sim["operating_points"]
    low, high, load = [cases[key] for key in ("cold252","cold442","load442")]
    event, diagnosis = load["load_event"],load["diagnostic"]
    actual = thermal["live"]
    board_parent = Path(data["cad_relative"]).parent.parent
    def resource(name):
        return (board_parent/name).as_posix()
    def project_image(name,caption):
        key=resource(name)
        return figure(folder,"inputs/"+key,data["source_hashes"][key],caption)
    def stress(c,k):return c["voltage_margin"][k]["peak"]
    delta = actual["rise_K"]-thermal["limit_K"]
    temp_verdict = f"超过项目限值 {delta:.2f} K" if delta>0 else f"距项目限值 {-delta:.2f} K"
    conclusions = cards([("直流输入","252–442 V"),("主输出额定值","60 V / 92 W"),
                         ("加载后端口最低值",fmt(event["post_out_range_V"][0])+" V"),("弱散热 Q1 结温升",fmt(actual["rise_K"])+" K")])
    conclusions += bullets([
        f"20 ms 母线上升、额定电阻负载的两次冷启动中，Q1 最高漏源电压为 {stress(high,'Q1_VDS_peak_V'):.2f} V（442 V），工程降额线为 807.5 V。",
        f"442 V 热态加载后，J2 在 60 ms 窗口内为 {fmt(event['post_out_range_V'][0])}–{fmt(event['post_out_range_V'][1])} V。产品允许的偏差与恢复时间待定。",
        f"环境 {actual['ambient_C']:g} °C、等效换热 5 W/(m²·K) 时，Q1 结温升{temp_verdict}。T1 绕组热点尚需在成机条件下验证。"])
    design = para("本版使用 L6565 准谐振控制器、TL431 和光耦反馈。反馈在输出防反管 D5 前取样，输出指标在 D5 后的 J2 测量。PQ32-30 / DMR44 的原边、主输出和辅助绕组为 60:30:7 匝，励磁电感为 800 µH。7 匝绕组经 D4、R23 为控制器供电，同时向 ZCD 提供退磁信号。")
    design += para("60 V 输出对应额定电流 I = P/U = 92/60 = 1.533 A，等效额定电阻 R = U²/P = 39.13 Ω。负载阶跃按该电阻的额定电导百分比设置。主开关为 STB20N95K5，主整流管为 STPSC10H12G2Y-TR，RCD 钳位为 27.4 kΩ / 15 nF。")
    archive_metrics = {row["id"]:row for row in read(inside(folder/"inputs",resource("calculation/r06-fixed-review/acceptance.json")))["rows"]}
    estimates = [("B_sat","磁芯峰值磁密 / T",1,3,"< 0.40 T"),("phase_margin","环路相位裕度 / °",1,2,"> 45°"),
                 ("eta","转换效率 / %",100,2,"项目目标 92%"),("out1_ripple","主输出纹波 / mV",1000,2,"≤ 600 mV")]
    design += table(["原版设计计算","252 V","442 V","项目对照值"],
        [(name,*[fmt(archive_metrics[k]["cases"][vin]["calculation"]*factor,places) for vin in ("Vinmin","Vinmax")],limit)
         for k,name,factor,places,limit in estimates])
    design += para("以上为同版计算器的额定工作点。计算器 OUT2 保留辅助绕组的纹波检查，板上该绕组承担控制器偏置，实际 VCC 的启动和接管见冷启动结果。")
    audit = read(inside(folder/"inputs",resource("layout/board-audit.json")))
    design += para(f"四层 PCB 的设计外形为 196 × 120 mm，每层铜厚 70 µm。板上有 {audit['counts']['parts']} 个封装，{len(audit['smd_semiconductors'])} 个半导体均为贴片。布局审查记录的原副边铜沿 X 方向最小投影间距为 {audit['x_separation']['projected_gap_mm']:.3f} mm。实际绝缘路径还取决于磁件、器件、材料及成机装配。")
    loops = result(data,"parasitics")["loops"]
    names = {"P":"原边功率","SRC":"公共源极","MAIN":"主整流","AUX":"辅助绕组","GATE":"栅极驱动","CLAMP":"RCD 钳位"}
    design += table(["本次铜路径重提取","等效电感 / nH","80 °C 铜阻 / mΩ"],
                    [(v,fmt(loops[k]["inductance_H"]*1e9),fmt(loops[k]["resistance_80_ohm"]*1e3)) for k,v in names.items()])
    design += project_image(qr.PHOTOS[0],"图 1　r06 原工程的 PCB 装配预览，适用于核对布局与器件位置。")
    startup = para("本次两端均从零偏置启动。Q1 和 D3 使用原工程冻结的 ST 器件模型，L6565 及光耦反馈采用行为模型。峰值用全记录，输出均值与开关频率取末端 16 个完整周期。")
    vals = []
    def line(label,fn,digits=2):vals.append([label,fmt(fn(low),digits),fmt(fn(high),digits)])
    line("首个驱动脉冲 / s",lambda c:c["startup"]["first_gate_s"],4)
    line("辅助供电接管延时 / ms",lambda c:None if c["startup"]["auxiliary_takeover_s"] is None else
         (c["startup"]["auxiliary_takeover_s"]-c["startup"]["first_gate_s"])*1000)
    line("启动后首 20 ms 最低 VCC / V",lambda c:c["startup"]["startup_vcc_min_V"],3)
    line("启动全过程 J2 最高输出 / V",lambda c:c["startup"]["main_output_max_V"])
    line("末 16 周期 J2 平均输出 / V",lambda c:c["steady"]["main_output_V"],3)
    line("末 16 周期平均开关频率 / kHz",lambda c:c["steady"]["mean_frequency_Hz"]/1000)
    line("Q1 电模型平均损耗 / W",lambda c:c["device_losses_W"]["Q1"],3)
    line("D3 电模型平均损耗 / W",lambda c:c["device_losses_W"]["D3"],3)
    line("UVLO 重启次数",lambda c:c["startup"]["uvlo_restart_count"],0)
    vals.append(["二级过流锁定",*["触发" if c["startup"]["ocp_latch_seen"] else "未触发" for c in (low,high)]])
    startup += table(["原生 LTspice 重算","252 V 冷启动","442 V 冷启动"],vals)
    checks = [("Q1 漏源峰值","Q1_VDS_peak_V"),("Q1 栅源绝对峰值","Q1_VGS_peak_V"),("D2 钳位二极管反压","D2_reverse_peak_V"),
              ("D3 主整流管反压","D3_reverse_peak_V"),("D4 辅助整流管反压","D4_reverse_peak_V"),("CS 滤波后峰值","U1_CS_peak_V")]
    startup += table(["端电压 / V","252 V 峰值","442 V 峰值","筛查线","最小裕量"],
        [(label,fmt(stress(low,k),3),fmt(stress(high,k),3),fmt(high["voltage_margin"][k]["limit"],3),
          fmt(min(c["voltage_margin"][k]["margin"] for c in (low,high)),3)) for label,k in checks])
    startup += para("供电接管以首个驱动脉冲为时间零点，要求连续三个 16 周期窗口内，辅助支路平均电流均超过启动电阻支路。短窗口输出均值供工作点比较，持续稳压与纹波需要采用产品规定的观察时间和带宽。")
    step = para("加载工况沿用高线热态预偏置模型。25 ms 时负载从 10% 增至 90%，仿真运行到 85 ms。表中应力从命令边沿起算，初始偏置建立阶段单列。")
    step += table(["本次 442 V 加载窗口","输出 / V","Q1 峰值 / V","VCC / V"],[
        ["命令后 60 ms", "–".join(fmt(x) for x in event["post_out_range_V"]),fmt(event["post_vds_peak_V"]),
         "–".join(fmt(x) for x in event["post_vcc_range_V"])],["最后 5 ms","–".join(fmt(x) for x in diagnosis["last_5ms_range_V"]),"—","—"]])
    recovery = diagnosis["last_reentry_ms"]
    step += para(f"Q1 最高值距 807.5 V 降额线 {807.5-event['post_vds_peak_V']:.2f} V。初始偏置建立阶段记录到 {event['prebias_or_startup_vds_peak_V']:.2f} V。"
                 +(f"输出在命令后 {recovery:.2f} ms 起持续留在 57–63 V，直至本次观察结束。" if recovery is not None else "截至观察窗口末，输出仍在 57–63 V 诊断带外。")
                 +"本项目按 60 V 的 ±5%（57–63 V）做负载阶跃设计对照，产品动态偏差与恢复时间的正式限值另定。")
    step += annex.get('step') or figure(folder,"qr/load442/load.png",hashes.get("qr/load442/load.png"),"图 2　J2 端口的原生加载波形。横轴以负载命令为零点，阴影为 ±5% 诊断带。")
    step += table(["同版归档卸载工况","命令后窗口 / ms","Q1 峰值 / V","J2 最低 / V","J2 最高 / V"],
                  [(f"90%→10%，PCB 寄生 ×{c['scale']:g}",fmt((c['time_span_s'][1]-c['edge_s'])*1000,1),
                    fmt(c["post_vds_peak_V"]),*[fmt(x) for x in c["post_out_range_V"]]) for c in sim["unload_archive"]])
    heat = para(f"Q1 高线弱散热工况在本机重跑 Elmer，读取 {actual['nodes']:,} 个温度节点，按坐标匹配 Q1 散热焊盘的 {actual['pad_nodes']} 个节点。冻结的开关损耗为 {actual['loss_W']:.3f} W，焊盘最高温度为 {actual['pad_C']:.2f} °C。按结到焊盘热阻 {actual['rth_jc_K_W']:.2f} K/W 折算，结温为 {actual['junction_C']:.2f} °C，较环境温升 {actual['rise_K']:.2f} K。")
    heat += table(["同版开关损耗温升 / K","252 V · h=8","442 V · h=8","252 V · h=5","442 V · h=5"],
        [[ref if ref!="T1" else "T1 等效块体",*[fmt(thermal["archive"][k][ref]) for k in ("Vinmin_h8","Vinmax_h8","Vinmin_h5","Vinmax_h5")]] for ref in ("Q1","D1","D3","D5","R21","R26","T1")])
    heat += para(f"表中四工况来自 r06 已校验的温度记录，环境均为 40 °C，h 的单位为 W/(m²·K)。用较高的曲线模型损耗代替开关损耗时，高线 h=8 的 Q1 温升达 {thermal['curve_highline_rise_K']:.2f} K。损耗和散热边界都会改变判定。")
    curves=read(inside(folder/'inputs',resource('thermal/r06-elmer/results.json')))['grids']['xy-2.6mm']['cases']
    exceeded=[]
    for key in ('Vinmin_h8','Vinmax_h8','Vinmin_h5','Vinmax_h5'):
        pts=[(v['rise_K'],ref) for ref,v in curves[key]['ratings'].items() if v.get('rise_K') is not None and v['rise_K']>thermal['limit_K']]
        pts.sort(reverse=True)
        exceeded.append((key.replace('Vinmin','252 V').replace('Vinmax','442 V').replace('_h',' · h='),'、'.join(ref for rise,ref in pts) or '无', f'{pts[0][1]}　{pts[0][0]:.2f}' if pts else '—'))
    heat+=table(['器件曲线损耗工况','超过 40 K 的全部已评估位号','最高温升 / K'],exceeded)
    winding = thermal["winding_budget_K"]
    heat += para(f"T1 原设计把铜损与磁芯损耗合计后乘以 100 K/W 的整体热阻，低线和高线预测温升分别为 {winding['Vinmin']:.2f} K 和 {winding['Vinmax']:.2f} K。低线计算损耗约 {winding['Vinmin']/100:.3f} W，要满足 40 K 上限，等效热阻应不高于 {40/(winding['Vinmin']/100):.1f} K/W。绕组内部热点需要实物测量。")
    heat += annex.get('heat') or project_image(qr.PHOTOS[2],"图 3　r06 已归档的高线弱散热温度图。上文本次复算的焊盘节点与结温用于数值对照。")
    bench = bullets(["低线与高线冷启动同步记录母线、GD、VCC 和 J2 输出，核对供电接管、最高输出及保护状态。",
        "在 442 V 双向加载、卸载时同步记录 J2、电流和 Q1 漏源电压，记录差分探头、带宽、负载边沿和参考端。按确认的偏差带和持续时间判恢复。",
        "在实际外壳与规定环境下记录 Q1 热焊盘、T1 绕组热点及环境温度，核对热稳态、功耗与 40 K 温升线。",
        "将样机序号、PCB 版次、仪器设置、原始波形和单位随结果登记到这一版，再更新验收。"])
    sections=[("decision","设计结论",conclusions),("design","电路、磁件与版图",design)]
    if annex.get('joint'):sections.append(('joint','开关电源设计软件联合报告',annex['joint']))
    return sections+[("startup","冷启动与器件应力",startup),("step","高线负载阶跃",step),("heat","电热与绕组热点",heat),("bench","样机验证",bench)]


def common_sections(folder,data,hashes):
    sections = []
    profile = data["profile"]
    rails = profile.get("rails",[])
    if rails:
        sections.append(("design","供电与接口",table(["节点","上游","标称电压 / V","本地负载 / W"],
            [(s["id"],s.get("parent","输入"),s["voltage_V"],s.get("local_W",0)) for s in rails])
            +bullets([i.get("connector","")+"　"+i.get("role","") for i in profile.get("interfaces",[])])))
    sim = result(data,"simulation")
    metrics = sim.get("metrics",{})
    if metrics:
        sections.append(("electric","电气仿真",table(["指标","测点","工况","结果","单位"],
            [(k,v["point"],v["case"],fmt(v["value"],6),v["unit"]) for k,v in metrics.items()])))
    v = result(data,"validation")
    if v.get("snubber"):
        part=v["snubber"]
        sections.append(("snubber","开关节点与吸收候选",table(["热态装配","SW 正峰值 / V","SW 负峰值 / V","U1 损耗 / W"],
            [(name,fmt(c["SW_max_V"],3),fmt(c["SW_min_V"],3),fmt(c["U1_W"],4)) for name,c in
             (("基线",part["baseline"]),(f"{part['R_ohm']:g} Ω / {part['C_pF']:g} pF",part["candidate"]))])
            +para(part["recommendation"]+"。"+part["assembly_change"])))
    thermal = result(data,"thermal")
    if thermal.get("rises_K"):
        pic = "work/04_热仿真/upper_h5.png"
        sections.append(("heat","热模型与温升",para(f"上界模型环境温度 {thermal['ambient_C']:g} °C，网格尺寸 {thermal['mesh_mm']:g} mm。")
            +table(["位号","预计温升 / K","上限 / K","裕量 / K"],[(k,fmt(v["value"]),fmt(v["maximum"]),fmt(v["margin"]))
                     for k,v in thermal["rises_K"].items()])+figure(folder,pic,hashes.get(pic),"弱散热上界工况的板上温度分布。")))
    return sections


def render(folder,data):
    folder=Path(folder)
    info=data["revision"]
    v=result(data,"validation")
    if not v or not v.get("board_sha256"):raise ValueError("该运行尚无绑定图板的验收结果。")
    stages=data["stages"]
    hashes={p:h for k,s in stages.items() if k!="release" for p,h in s.get("hashes",{}).items()}
    qr=data["profile"]["template"]=="qr92-r06"
    guide=None
    if data.get("workflow_files"):
        from power_workflow import SNAPSHOT, order_report
        source=folder/SNAPSHOT
        if sha256(source)!=data["workflow_files"].get(SNAPSHOT):raise ValueError("本次电源设计流程摘要不符。")
        guide=read(source)
    if guide and guide.get("report_format"):
        from power_report_native import from_run
        native=[] if data["profile"].get("report_input") else (qr_sections(folder,data,hashes) if qr else common_sections(folder,data,hashes))
        html,_=from_run(guide,folder,data,native)
        return html
    specific=qr_sections(folder,data,hashes) if qr else []
    sections=specific or common_sections(folder,data,hashes)
    failed=[s["title"] for k,s in stages.items() if k not in ("release","validation") and s["state"]!="done"]
    unresolved=[g for g in v["gates"] if g["state"]=="待关闭"]
    disposition=("工程环节尚待重跑　"+"、".join(failed)) if failed else ("本版放行条件已齐备，待查阅签发记录。" if v["production_ready"] else
        f"本版已完成数字工程评审，仍有 {len(unresolved)} 项放行条件待关闭。")
    samples={row["sample"] for entry in v["matrix"] for row in entry["physical"]}
    text=f"已关联 {len(samples)} 个样机的指标测量记录。" if samples else "本次验收矩阵尚无同版样机的实测记录。"
    overview='<p class="decision">'+esc(disposition+" "+text)+'</p>'
    if sections and sections[0][0]=="decision":
        first=sections[0]
        sections[0]=(*first[:2],overview+first[2])
    else:
        sections.insert(0,("decision","工程结论",overview))
    cad=result(data,"cad")
    cad_text=para(f"KiCad {cad.get('kicad_version','—')}　{cad.get('summary','未取得完整图板检查')}。")
    for key,c in cad.get("coverage",{}).items():
        ignored="、".join(c["ignored"]) or "无"
        cad_text+=para(f"{key.upper()} 忽略规则为 {ignored}。显式豁免 {c['exclusions']} 项。")
    config=cad.get("project_settings",{})
    if config and config["current"]!=config["archive"]:
        cad_text+=para("当前 KiCad 工程设置文件与原归档的文件指纹不同。本次 ERC 与 DRC 使用当前设置，原理图、PCB 和自定义规则已与 r06 原归档核对。")
    stage_rows=[(s["title"],{"done":"已执行","blocked":"前置未完成","failed":"失败","cancelled":"已取消","running":"执行中"}.get(s["state"],s["state"]),
                 s.get("result",{}).get("summary") or s.get("error","—")) for k,s in stages.items() if k!="release"]
    cad_text+=table(["工程环节","状态","交付结果"],stage_rows)
    sections.append(("workflow","图板审查与工程交付",cad_text))
    matrix=[]
    for x in v["matrix"]:
        q=x["requirement"]
        measured="、".join(f"{s['sample']} · {s['value']:.6g}" for s in x["physical"] if s["value"] is not None)
        matrix.append((q["title"],q["point"]+" · "+q["condition"],range_text(q),
                       METHODS.get(q["method"],q["method"]),fmt(x["simulation"]["value"],5) if x["simulation"] else "—",
                       measured or "—",x["assessment"]["state"]))
    sections.append(("criteria","规格与放行条件",table(["指标","测点与工况","项目判据","验收方法","仿真值¹","实测值¹","状态"],matrix)
        +para("¹ 数值单位见本行项目判据。")+table(["放行事项","状态"],[(g["description"],g["state"]) for g in v["gates"]])))
    basis=[("PCB SHA-256",v["board_sha256"]),("工作台运行",data["id"])]
    if config:
        basis.extend([("当前 KiCad 工程设置 SHA-256",config["current"]),("原归档工程设置 SHA-256",config["archive"])])
    trace=[(name,hashes[name]) for name in ("cad-review/erc.json","cad-review/drc.json","cad-review/net.xml","qr/copper/loops.json",
           "qr/electrical.json","qr/weak-cooling.json","qr/thermal.json","validation/evidence.json") if name in hashes]
    if qr:
        manifest=(Path(data["cad_relative"]).parent.parent/"manifest.json").as_posix()
        if manifest in data["source_hashes"]:basis.append(("r06 原项目清单 SHA-256",data["source_hashes"][manifest]))
    sections.append(("sources","版本与证据",para("报告对应本次冻结快照。原生网表、日志、制造数据和验证矩阵可在同次工程评审包按文件名与 SHA-256 复核。")
        +table(["版本依据","标识"],basis)+table(["评审包内的证据路径","SHA-256"],trace)))
    if guide:
        sections=order_report(sections,guide)
    title=info["project_name"]+" · "+info["code"]+" 项目报告"
    nav="".join(f'<a href="#{key}">{esc(label)}</a>' for key,label,_ in sections)
    body="".join(f'<section id="{key}"><h2>{esc(label)}</h2>{content}</section>' for key,label,content in sections)
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            +'<meta name="color-scheme" content="light"><title>'+esc(title)+'</title><style>'+STYLE+'</style></head><body><main><header>'
            +'<p class="meta">硬件工程师智能平台 · 单项目工程报告</p><h1>'+esc(info["project_name"])+'</h1><p class="meta">板卡 '
            +esc(info["code"])+"　·　运行日期 "+esc(data["started"][:10])+'　·　工程评审</p></header><nav aria-label="报告目录">'+nav+'</nav>'
            +body+'<footer>'+esc(info["project_name"])+"　·　"+esc(info["code"])+"　·　"+esc(data["id"])+'</footer></main></body></html>')


def select_run(flow,*,revision=None,project=None,run=None,allow_empty=False):
    if (revision is None)==(project is None):raise ValueError("请选择一个项目或板卡版次。")
    if run and (Path(run).name!=run or run in (".","..")):raise ValueError("需要本机运行编号。")
    revisions=[revision] if revision is not None else [v["id"] for v in flow.acceptance.revisions(project)]
    records=[]
    for rev in revisions:
        base=history(flow,rev)
        options=[inside(base,run)/"product.json"] if run else base.glob("*/product.json")
        for p in options:
            if p.is_file():records.append((p,rev))
    for p,rev in sorted(records,key=lambda pair:pair[0].parent.name,reverse=True):
        data=read(p)
        if (data["id"]==p.parent.name and data["revision"]["id"]==rev and data["state"]=="finished"
                and data["stages"].get("release",{}).get("state")=="done"):
            return p.parent,data
    if allow_empty:return None
    raise ValueError("所选范围没有已完成归档的工程运行。")


def registered_dir(flow,revision):
    info=flow.revision(revision)
    return flow.library.root/'板级工程报告'/str(info['project'])/str(revision)


def local_receipt(info, receipt):
    """Rebase older absolute archive paths after a project move, using the original digests."""
    root = Path(info["root"]).resolve()
    local = dict(receipt)
    for kind in ("report", "package"):
        original = Path(receipt[kind])
        resolved = original.resolve()
        if resolved.is_file() and resolved.is_relative_to(root):
            local[kind] = str(resolved)
            continue
        parts = original.parts[1:] if original.anchor else original.parts
        if not resolved.is_relative_to(root):
            local[kind] = str(root / original.name)
        for i in range(len(parts)):
            candidate = root.joinpath(*parts[i:]).resolve()
            if candidate.is_relative_to(root) and candidate.is_file() and sha256(candidate)==receipt[kind+"_sha256"]:
                local[kind] = str(candidate)
                break
    return local


def report_name(info):
    safe=re.sub(r'[<>:"/\\|?*\x00-\x1f]',"_",info["project_name"]+"（"+info["code"]+"）")[:100]
    return safe+"工程验证报告.html"


def register_board_report(flow,revision,report,package):
    """Index an independently verified board package without manufacturing a flow or bench result."""
    from project_versions import archive_event
    info=flow.revision(revision);report=Path(report).resolve();package=Path(package).resolve()
    if not all(f.is_relative_to(Path(info['root']).resolve()) for f in (report,package)):
        raise ValueError('板级报告及验证包必须位于本项目中。')
    cad=flow.plan(revision)['cad']
    if not cad:raise ValueError('先绑定该版图板。')
    from product_release import verify_zip
    manifest=verify_zip(package)
    if (manifest.get('schema')!='hardware-workbench.board-evidence.v1' or manifest['board_sha256']!=sha256(Path(cad).with_suffix('.kicad_pcb'))
            or manifest['files'].get(report.name)!=sha256(report) or manifest['report']!=report.name):
        raise ValueError('验证包、HTML 与当前绑定的板卡不一致。')
    entry=dict(revision=revision,report=str(report),package=str(package),board_sha256=manifest['board_sha256'],
               report_sha256=sha256(report),package_sha256=sha256(package))
    folder=registered_dir(flow,revision)
    for existing in folder.glob('*.json'):
        old=local_receipt(info,read(existing))
        if (all(old.get(k) == v for k, v in entry.items() if k not in ("report", "package"))
                and all(Path(old[k]).resolve() == Path(entry[k]) for k in ("report", "package"))):
            archive_event(flow,revision,old)
            return old
    from product_flow import profile
    from power_workflow import GUIDE,enabled
    if enabled(profile(flow,revision)):
        from power_report import verify_html
        audit=verify_html(report.read_text(encoding="utf-8-sig"),read(GUIDE),entry["board_sha256"],info["code"])
        if audit.get("project")!=info["project_name"]:raise ValueError("报告项目与登记的项目名称不一致。")
        entry.update(template_version=audit["template_version"],report_complete=audit["complete"])
    entry['run']=run_id();write(folder/(entry['run']+'.json'),entry)
    flow.library.associate(info['project'],[(REPORT_GROUP,report),(REPORT_GROUP,package)])
    archive_event(flow,revision,entry)
    return entry


def export(flow,*,revision=None,project=None,run=None,output=None):
    if run is None and (revision is None) != (project is None):
        from current_delivery import current
        if revision is not None:
            info = flow.revision(revision)
            owner, root = info["project"], info["root"]
        else:
            record = flow.library.db.execute("SELECT path FROM projects WHERE id=?", (project,)).fetchone()
            owner, root = project, record["path"] if record else None
        entry = current(root, owner) if root else None
        if entry and (revision is None or entry["revision_id"] == revision):
            entry = current(root, owner, verify=True)
            source = Path(entry["report"])
            details = flow.revision(entry["revision_id"])
            if output is None or Path(output).resolve() == source.resolve():
                return {**entry, "project": details["project_name"], "bytes": source.stat().st_size,
                        "production_ready": False}
            if Path(output).resolve().is_relative_to(Path(entry["folder"]).resolve()):
                raise ValueError("另存的 HTML 请选择当前版目录之外的位置。")
            return save_export(flow, details, "当前版", source.read_bytes(), output, False)
    selected=select_run(flow,revision=revision,project=project,run=run,allow_empty=True)
    revisions=[revision] if revision is not None else [item['id'] for item in flow.acceptance.revisions(project)]
    candidates=[(p,rev) for rev in revisions for p in registered_dir(flow,rev).glob('*.json') if run is None or p.stem==run]
    if candidates:
        candidate,rev=max(candidates,key=lambda item:item[0].stem)
        if selected is None or candidate.stem>selected[0].name:
            info=flow.revision(rev);card=local_receipt(info,read(candidate));source=Path(card['report'])
            if (card['revision']!=rev or card['run']!=candidate.stem or sha256(source)!=card['report_sha256']
                    or sha256(Path(card['package']))!=card['package_sha256']):raise ValueError('已登记板级报告或验证包发生变化。')
            if output is None:return dict(report=str(source),project=info['project_name'],revision=info['code'],run=card['run'],
                                          bytes=source.stat().st_size,sha256=card['report_sha256'],production_ready=False)
            return save_export(flow,info,card['run'],source.read_bytes(),output,False)
    if selected is None:raise ValueError("所选范围没有已完成归档的工程运行。")
    folder,data=selected
    info=data["revision"]
    release=data["stages"]["release"]
    manifest=folder/"manifest.json"
    if sha256(manifest)!=release["hashes"].get("manifest.json"):raise ValueError("评审包清单与归档指纹不一致。")
    manifest_data=read(manifest)
    if (manifest_data["run"]!=data["id"] or manifest_data["board_sha256"]!=result(data,"design").get("board_sha256")):
        raise ValueError("报告来源与所选运行不一致。")
    filename=manifest_data.get("report",NAME)
    digest=manifest_data["files"].get(filename)
    if digest:
        source=inside(folder,filename)
        if sha256(source)!=digest:raise ValueError("项目 HTML 已变化，请从本次评审包恢复。")
        content=source.read_bytes()
    else:
        # Older review packages carry validated native evidence but no portable HTML.
        context="run-inputs.json"
        if sha256(folder/context)!=manifest_data["files"].get(context):raise ValueError("运行输入与归档不符。")
        frozen=read(folder/context)
        if any(data.get(k)!=frozen.get(k) for k in ("id","revision","profile","requirements","source_hashes")):
            raise ValueError("历史运行的版本或配置与归档不一致。")
        evidence="validation/evidence.json"
        if sha256(folder/evidence)!=manifest_data["files"].get(evidence):raise ValueError("验收矩阵与原始评审包不一致。")
        archived=read(folder/evidence)
        saved=result(data,"validation")
        if any(saved.get(k)!=value for k,value in archived.items()):raise ValueError("运行记录中的验收值与归档不符。")
        content=render(folder,data).encode("utf-8")
    if output and digest and Path(output).resolve()==source:return {"report":str(source),"revision":info["code"],"run":data['id']}
    return save_export(flow,info,data['id'],content,output,manifest_data['production_ready'])


def save_export(flow,info,run,content,output,production_ready):
    default=output is None
    safe=re.sub(r'[<>:"/\\|?*\x00-\x1f]',"_",info["project_name"]+"（"+info["code"]+"）")[:100]
    filename=report_name(info) if b'name="hwflow-power-template"' in content[:1024] else safe+"项目报告.html"
    target=(flow.library.root/"项目报告"/str(info["project"])/run/filename if default else Path(output)).resolve()
    if target.suffix.lower()!=".html":raise ValueError("请选择 .html 文件。")
    if output and info.get("root"):
        from current_delivery import CURRENT
        if target.is_relative_to((Path(info["root"]) / CURRENT).resolve()):
            raise ValueError("请通过发布已完成版更新当前交付。")
    if target.is_relative_to((flow.library.root/"产品流程").resolve()):
        raise ValueError("请将导出文件保存在冻结运行目录之外。")
    target.parent.mkdir(parents=True,exist_ok=True)
    temp=target.with_name(uuid4().hex+".tmp")
    try:
        temp.write_bytes(content)
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    if default:flow.library.associate(info["project"],[(REPORT_GROUP,target)])
    return {"report":str(target),"project":info["project_name"],"revision":info["code"],"run":run,
            "bytes":len(content),"sha256":sha256(target),"production_ready":production_ready}
