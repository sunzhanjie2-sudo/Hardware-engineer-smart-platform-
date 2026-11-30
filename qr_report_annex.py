"""Bind optional native reports and aligned figures to their exact frozen r06 inputs."""
import base64
import shutil
from pathlib import Path
from urllib.parse import quote

from kicad_review import sha256
from product_engine import inside, read, write

PREFIX='qr-report'
NATIVE='电磁仿真，电路仿真，设计计算联合报告'


def native_report_files(directory):
    reports = {f'joint.{ext}': directory / f'{NATIVE}.{ext}' for ext in ('docx', 'xlsx')}
    html = directory / f'{NATIVE}.html'
    if html.is_file():
        reports['joint.html'] = html
    return reports


def html_report_section(source, href):
    """Keep the native report readable when only the parent HTML is copied."""
    payload = base64.b64encode(source.read_bytes()).decode('ascii')
    # A srcdoc page inherits the parent's base URL. Handle fragment links inside the frame.
    frame_navigation = '''<template><script>
document.addEventListener('click', event => {
    const link = event.target.closest('a[href^="#"]');
    if (!link) return;
    event.preventDefault();
    location.hash = link.hash;
});
</script></template>'''
    if href is None:
        actions = '''<p><button type="button" onclick="const root=this.closest('details');const u=URL.createObjectURL(new Blob([Uint8Array.from(atob(root.querySelector('script[type=&quot;application/octet-stream&quot;]').textContent), c=>c.charCodeAt(0))],{type:'text/html;charset=utf-8'}));const a=document.createElement('a');a.href=u;a.download='本版软件联合报告.html';a.click();setTimeout(()=>URL.revokeObjectURL(u),60000)">保存本版联合 HTML 以单独打印</button></p>'''
    else:
        actions = f'<p><a href="{quote(href)}" target="_blank" rel="noopener">在新标签页打开原件</a></p>'
    return ('''<details class="joint-html" ontoggle="if (!this.open) return;
const frame = this.querySelector('iframe');
if (frame.hasAttribute('srcdoc')) return;
const source = atob(this.querySelector('script').textContent);
const bytes = new Uint8Array(source.length);
for (let i = 0; i &lt; source.length; i++) bytes[i] = source.charCodeAt(i);
frame.srcdoc = new TextDecoder().decode(bytes) + this.querySelector('template').innerHTML;"><summary>查看 HTML 联合报告</summary>'''
            + actions +
            '<iframe title="原生 HTML 联合报告" sandbox="allow-scripts"></iframe>'
            f'{frame_navigation}<script type="application/octet-stream">{payload}</script></details>')


def compare_boards(pcb,heat):
    return ('''<div class="board-comparison"><div class="board-tools"><button type="button" aria-pressed="false"
onclick="const box=this.closest('.board-comparison');const enabled=box.classList.toggle('overlay');this.setAttribute('aria-pressed',String(enabled));this.textContent=enabled?'分图对照':'叠加对照';box.querySelector('label').hidden=!enabled">叠加对照</button>
<label hidden>热图不透明度 <input type="range" min="0" max="100" value="55" aria-label="热图不透明度" oninput="this.closest('.board-comparison').style.setProperty('--map-opacity',this.value/100);this.nextElementSibling.value=this.value+'%'"><output>55%</output></label></div><div class="board-pair">'''
            +pcb+heat+'</div><p class="overlay-note">叠加视图与分图采用相同板边和坐标。调节滑块可对照铜层、位号和顶面温度。</p></div>')


def stage(folder, data):
    folder=Path(folder); info=data['revision']
    store=folder.parents[3]; figures=store/'报告材料'/str(info['project'])/str(info['id'])/'图表'
    joints=store/'联合仿真'/str(info['project'])/str(info['id'])
    target=folder/PREFIX; entries={}; summary={}
    def attach(path,filename):
        target.mkdir(exist_ok=True)
        dest=target/filename
        if not dest.is_file() or sha256(dest)!=sha256(path):shutil.copyfile(path,dest)
        entries[filename]=sha256(dest)
    if (figures/'figures.json').is_file():
        meta=read(figures/'figures.json')
        if meta['board_sha256']!=data['stages']['validation']['result']['board_sha256']:
            raise ValueError('PCB 对照图与图板不匹配')
        for name,checksum in [('qr/copper/geometry.json',meta['copper_sha256']),('mechanical/board.json',meta['mechanical_sha256']),
                  ('work/thermal/r06-matched-elmer/xy-2.6mm/Vinmax_h5/temperature_t0001.vtu',meta['field_sha256'])]:
            if sha256(inside(folder,name))!=checksum:raise ValueError('热图的冻结输入已变更　'+name)
        for case in meta['cases'].values():
            for name,checksum in case['native']['source_sha256'].items():
                if sha256(inside(folder/'qr/load442',name))!=checksum:raise ValueError('阶跃波形与本版网表不匹配　'+name)
        for name in ('pcb.png','heat.png','wave.png'):
            if sha256(figures/name)!=meta['files'][name]:raise ValueError('阶跃或 PCB 图像已变更　'+name)
            attach(figures/name,name)
        attach(figures/'figures.json','figures.json')
        summary['figures']=True
    unit=inside(folder/'inputs',str(Path(data['cad_relative']).parent.parent/'calculation/r06-hardware/qr-92w-smd.json'))
    original=read(unit); candidates=[]
    for path in joints.glob('联合仿真-*/joint-record.json'):
        record=read(path); folder_native=path.parent
        same=record.get('original_config')==original
        origin=None
        if not same and (folder_native/'resume-origin.json').is_file():
            origin_path=Path(read(folder_native/'resume-origin.json')['original_record']).resolve()
            if origin_path.parent.parent!=joints.resolve() or origin_path.name!='joint-record.json':continue
            origin=read(origin_path)
            same=(origin.get('original_config')==original and origin.get('prepared_config')==record.get('original_config')
                  and read(folder_native/'resume-origin.json')['original_input_id']==origin['input_id'])
        if not same or not all(source.is_file() for source in native_report_files(folder_native).values()):continue
        if record['status'] not in ('complete','partial','failed'):continue
        candidates.append(({'complete':3,'partial':2,'failed':1}[record['status']],folder_native.name,path,record,origin))
    if candidates:
        _,_,path,report,origin=max(candidates,key=lambda v:(v[0],v[1]))
        for name, source in native_report_files(path.parent).items():
            attach(source, name)
        attach(path,'joint-record.json')
        findings=path.parent/'engineering-findings.json'
        if findings.is_file() and read(findings)['record_sha256']==sha256(path):attach(findings,findings.name)
        if origin:
            attach(path.parent/'resume-origin.json','resume-origin.json')
            attach(Path(read(path.parent/'resume-origin.json')['original_record']),'joint-origin.json')
        summary.update(joint=True,joint_run=path.parent.name,config_sha256=sha256(unit))
    if not entries:return set()
    write(target/'index.json',dict(summary,files=entries))
    return {PREFIX+'/'+name for name in (*entries,'index.json')}


def render(folder,revision='r06',*,html_href=f'{PREFIX}/joint.html'):
    from project_report import esc,figure,fmt,para,table
    target=Path(folder)/PREFIX;index=target/'index.json'
    if not index.is_file():return {}
    meta=read(index); files=meta['files']
    for name,digest in files.items():
        if sha256(inside(target,name))!=digest:raise ValueError('报告附件已变更　'+name)
    def pic(name,caption):return figure(target,name,files[name],caption)
    sections={}
    if meta.get('figures'):
        diag=read(target/'figures.json');d=diag['cases'];base=d['base']
        lead=para('图中负载是受控电导。25 ms 时用 1 µs 从额定电导的 10% 加到 90%，随后保持 60 ms。按 60 V 折算为 0.153 A 至 1.380 A，实际电流随 J2 电压变化。整个窗口只有一次负载切换。')
        tail=para(f"命令后 20–60 ms 内，输出包络的中位周期为 {base['median_period_ms']:.2f} ms（约 {1e3/base['median_period_ms']:.0f} Hz）。同一时段测到 {base['late_gate_edges']} 个栅极上升沿，脉冲间隔 {base['late_gate_spacing_us'][0]:.1f}–{base['late_gate_spacing_us'][1]:.1f} µs，有 {base['gate_gaps_gt100us']} 个间隔超过 100 µs。较长间隔接近行为模型的 400 µs 再触发时间。该结果可用来安排 COMP、ZCD 和 GD 的样机同步测量。")
        controlled=table(['重算条件','J2 最低 / V','J2 最高 / V','进入并保持 57–63 V / ms'],[(label,fmt(d[k]['post_V'][0],3),fmt(d[k]['post_V'][1],3),fmt(d[k]['settle5_ms'],3)) for k,label in [('base','1 µs 边沿，自动步长'),('slow','100 µs 边沿，自动步长'),('fine','1 µs 边沿，最大步长 0.5 µs')]])
        sections['step']=lead+pic('wave.png','图 2　同一负载命令下的 J2 电压与栅极脉冲数。色带为 57–63 V。')+tail+controlled
        sections['heat']=para('两图均从元件面向下看，板边、坐标刻度及位号对应。找到 Q1、D3 或 T1 后，可切换叠加视图直接核对。单位为 mm。')+compare_boards(pic('pcb.png','图 3a　KiCad 顶层铜、焊盘与封装边框。Q1 引线指向漏极散热焊盘。'),pic('heat.png','图 3b　442 V、h = 5 W/(m²·K) 的 Elmer PCB 顶面温度，叠加相同封装。色标为绝对温度，器件结温见表。'))
    if meta.get('joint'):
        report=read(target/'joint-record.json');st={'complete':'完成','partial':'部分完成','failed':'失败','pending':'未执行','skipped':'未执行'}
        text=para('本节使用开关电源设计软件导出的电磁仿真、电路仿真与设计计算联合报告。')
        if 'joint.html' in files:
            text+=html_report_section(target/'joint.html', html_href)
        links=[]
        for ext,kind,label in [('docx','wordprocessingml.document','Word 联合报告'),('xlsx','spreadsheetml.sheet','Excel 联合报告')]:
            binary=base64.b64encode((target/('joint.'+ext)).read_bytes()).decode('ascii')
            links.append(f'<a download="{esc(revision)} {esc(NATIVE)}.{ext}" href="data:application/vnd.openxmlformats-officedocument.{kind};base64,{binary}">{label}</a>')
        text+='<p class="downloads">'+''.join(links)+'</p>'
        text+=table(['联合工作流','本次状态'],[(s['label'],st.get(s['status'],s['status'])) for s in report['stages']])
        events=[]
        for case in (report.get('circuit',{}).get('evidence') or {}).get('cases',[]):
            transient=case.get('load_transient') or {}
            if not transient.get('complete') or transient.get('reference_v')!=60:continue
            for e in transient.get('events',[]):
                if e.get('rail')!=transient.get('feedback_output') or None in (e.get('min_v'),e.get('max_v')):continue
                events.append([fmt(case['voltage'],0),f"{e['before']:.0%} → {e['after']:.0%}",fmt(e['time_s']*1e3,1),
                               fmt(e['observed_s']*1e3,1),fmt(e['min_v']),fmt(e['max_v']),
                               '带内' if e['min_v']>=57 and e['max_v']<=63 else '出带'])
        if events:
            text+=para('联合软件使用通用控制器，在同一条仿真中先加载再卸载。下表用 60 V ±5% 对照软件记录的整个事件窗口。板级瞬态见“双向负载阶跃”或“高线负载阶跃”，其中每条曲线各有一个独立的负载命令。')
            text+=table(['母线 / V','软件负载命令','命令时刻 / ms','观察 / ms','最低 / V','最高 / V','±5% 对照'],events)
        margin=report.get('margin',{})
        if margin:text+=para(f"场解原边自感 {margin['primary_self_H']*1e6:.2f} µH，全部副边理想短接的原边漏感 {margin['original_primary_short_H']*1e6:.2f} µH。加入 {margin['factor']:g} 倍漏感裕量后为 {margin['adopted_primary_short_H']*1e6:.2f} µH。")
        metrics=report.get('calculation',{}).get('endpoint_metrics',[])
        if metrics:text+=table(['母线 / V','开关频率 / kHz','开关峰值 / A','开关应力 / V','效率 / %'],[(fmt(c['vin_V'],0),fmt(c['frequency_Hz']/1000),fmt(c['switch_peak_A']),fmt(c['switch_stress_V']),fmt(c['efficiency']*100)) for c in metrics])
        circuit=report.get('circuit',{}).get('summary',{})
        if 'successful' in circuit and 'total' in circuit:text+=para(f"联合电路仿真实际完成 {circuit['successful']} / {circuit['total']} 个工况。各通道的取样窗口及其与计算结果的差异见联合原件。")
        if 'engineering-findings.json' in files:
            findings=read(target/'engineering-findings.json')
            text+=para(f"联合软件的独立判定为“{findings['verdict']}”。缺输入或证据的表行有 {findings['pending']} 项。软件内每个超过判据或需进一步解释的结果如下。")
            if findings['exceeded']:text+=table(['软件原生判据','超限观察'],findings['exceeded'])
            if findings['review_rows']:text+=table(['联合对比项','待复核原因'],findings['review_rows'])
        if report.get('error'):text+=para('原生流程记录的异常　'+str(report['error']).splitlines()[0])
        if (target/'resume-origin.json').is_file():
            origin=read(target/'resume-origin.json')
            text+=para('首次电磁求解在电流密度投影步达到迭代上限。复算沿用同一冻结输入和磁芯，采用粗网格与直接投影求解。独立网格收敛及样机磁件参数仍待验证。')
            if origin.get('patched_integrator_sha256'):text+=para('本次复算在项目副本中修正二极管电流下降过零的定位。场解电感、器件参数和验收限值均沿用冻结输入。通用算法原版与修正版均通过 8/9 项原测试，余下 1 项属于理想全耦合退化分支，两版均有相同的 0.20 V 单测差异。本次采用有限漏感的耦合矩阵。')
        if 'board-origin.json' in files:
            text+=para('本版从签核电路的冻结参数独立运行原生流程。磁场使用粗网格和直接电流投影求解，耦合模型在项目副本中使用二极管电流下降过零定位修正。既有通用理想全耦合单测在修改前后均存在 0.20 V 差异。本板联合算例采用有限漏感。')
        text+=para('软件端按其多绕组模型和已保存的电路工况计算。板级章节则在防反管 D5 后的 J2 取样，并按实装辅助支路核对 VCC。')
        sections['joint']=text
    return sections
