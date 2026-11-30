"""Generate a board-bound engineering report, with a machine-readable register of checks."""
import argparse
import csv
from pathlib import Path
import json
import shutil
import sys

import numpy as np
import matplotlib.pyplot as plt
from report_figures import core_peak_slices, digest, envelope_indices, paired_board_views, raw_contents

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from project_report import bullets, cards, esc, figure, fmt, para, table
import power_report
import power_workflow
from qr_report_annex import NATIVE,compare_boards,native_report_files

CASES={'cold252':'252 V 冷启动','cold442':'442 V 冷启动','252up':'252 V 加载','252down':'252 V 卸载',
       '442up':'442 V 加载','442down':'442 V 卸载'}
LINES=('Vinmin','Vinmax')
STATE={'pass':'通过','review':'超限／复核','fail':'超限','undefined':'待补','pending':'待补'}


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def interval(values, digits=2):
    return '–'.join(fmt(v,digits) for v in values)


def limit_text(row):
    if row.get('limit') is not None:
        return {'<=':'≤','>=':'≥'}.get(row['comparison'],row['comparison'])+' '+fmt(row['limit'],4)
    if row.get('lower') is not None or row.get('upper') is not None:
        return interval([row.get('lower'),row.get('upper')],4)
    return '待定'


def current_joint(root,out,board):
    config=root/'计算/qr-92w-r07.json'
    for path in sorted((root/'软件联合验证').glob('联合仿真-*/board-origin.json'),reverse=True):
        origin=read(path);directory=path.parent
        if origin['board_sha256']!=board or origin['config_sha256']!=digest(config):continue
        record=read(directory/'joint-record.json')
        if record['original_config']!=read(config) or record['status'] not in ('complete','partial'):continue
        parent=out/'原生附件';target=parent/'qr-report';target.mkdir(parents=True,exist_ok=True)
        reports=native_report_files(directory)
        html_href=f'联合报告/{NATIVE}.html'
        if 'joint.html' in reports:
            html=out/html_href
            html.parent.mkdir(exist_ok=True)
            shutil.copyfile(reports['joint.html'],html)
        files={}
        sources={**reports,'joint-record.json':directory/'joint-record.json','board-origin.json':path,
                 'engineering-findings.json':directory/'engineering-findings.json'}
        for name,source in sources.items():
            shutil.copyfile(source,target/name);files[name]=digest(target/name)
        (target/'index.json').write_text(json.dumps(dict(joint=True,files=files)),encoding='utf-8')
        return directory.name,read(sources['engineering-findings.json'])
    raise ValueError('r07 软件联合原件尚未生成或与本板输入不匹配')


def load_plot(root, cases, out):
    fig,axes=plt.subplots(2,2,figsize=(10,6.4),sharex=True,layout='constrained')
    for ax,key in zip(axes.flat,('252up','442up','252down','442down')):
        case=cases[key];raw,cols=raw_contents(root/'板级验证'/key/'Flyback.raw')
        t=abs(raw['time']);view=(t>=.020)&(t<=.085000001)
        y=(raw['data'][:,cols.index('v(out60)')-1]-raw['data'][:,cols.index('v(sgnd)')-1])[view]
        x=(t[view]-.025)*1000;keep=envelope_indices(x,[y],1600)
        ax.axhspan(57,63,color='#e0f0ea');ax.axhline(60,color='#629683',ls=':',lw=.8)
        ax.axvline(0,color='#57676e',ls='--',lw=.85)
        ax.plot(x[keep],y[keep],color='#086654' if key.endswith('up') else '#8c532f',lw=1)
        edge='10% → 90%' if key.endswith('up') else '90% → 10%'
        post=case['step']['post_V'];ax.set_title(f"{case['Vin_V']:g} V  ·  {edge}     {interval(post)} V",fontsize=11)
        ax.set(xlim=(-5,60),ylim=(min(56.8,min(y)-.15),max(63.2,max(y)+.15)),ylabel='J2 电压 / V')
        ax.grid(axis='y',alpha=.2)
    for ax in axes[1]:ax.set_xlabel('距负载命令 / ms')
    fig.savefig(out,dpi=155);plt.close(fig)


def main():
    p=argparse.ArgumentParser()
    for arg in ('root','baseline','annex','out'):
        p.add_argument(arg,type=lambda v:Path(v).resolve())
    p.add_argument('--draft',action='store_true',help='仅为在运行的联合求解生成明确标识的评审草稿')
    args=p.parse_args();root=args.root;out=args.out;out.mkdir(parents=True,exist_ok=True)
    charts=out/'图表';charts.mkdir(exist_ok=True)
    from board_identity import exact_solver_inputs
    board,model_boards=exact_solver_inputs(root)
    cases={k:read(root/'板级验证'/k/'result.json') for k in CASES}
    heat=read(root/'板级热源.json');winding=read(root/'T1热阻预算.json')
    refined=root/'散热直解/xy-2.6mm'
    if not (refined/'results.json').is_file() or len(read(refined/'results.json')['cases'])!=4:refined=root/'散热验证/xy-2.6mm'
    grids={'3.6':read(root/'散热验证/xy-3.6mm/results.json'),'2.6':read(refined/'results.json')}
    sources=[*cases.values(),heat,winding,*grids.values(),read(root/'loops.json')]
    if heat['preliminary'] or any(x['board_sha256'] not in model_boards for x in sources):raise ValueError('输入板次或热源不一致')
    for key,case in cases.items():
        folder=root/'板级验证'/key
        if any(digest(folder/name)!=checksum for name,checksum in case['deck_sha256'].items()):raise ValueError('网表变更 '+key)
        if digest(folder/'Flyback.raw')!=case['raw_sha256'] or digest(folder/'Flyback.log')!=case['log_sha256']:raise ValueError('电气证据变更 '+key)
    checks=[]
    def check(group,name,corner,value,criterion,ok):
        state='待补' if ok is None else '通过' if ok else '超限'
        checks.append(dict(group=group,name=name,condition=corner,value=value,criterion=criterion,state=state))
    native={tag:read(root/'计算'/(tag+'-acceptance.json'))['rows'] for tag in ('nominal','cap_min')}
    tests={row['id']:row for row in native['nominal']}
    calc_rows={}
    for tag,rows in native.items():
        display=[]
        for row in rows:
            cells=[]
            for label in LINES:
                obj=row['cases'][label];state=obj['states']['calculation'];value=obj['calculation']
                ok=True if state=='pass' else False if state in ('fail','review') else None
                check('设计计算',row['name'],f'{tag}/{label}',value,limit_text(obj),ok)
                cells.append(fmt(value,4)+' · '+STATE.get(state,state))
            display.append([row['name'],row.get('unit') or '—',limit_text(row),*cells])
        calc_rows[tag]=table(['计算器原项目','单位','项目限值','252 V','442 V'],display)
    def nominal(key,line):
        return tests[key]['cases'][line]['calculation']
    peaks=[]
    for name,first in cases['cold252']['voltage_margin'].items():
        values=[]
        for key,c in cases.items():
            item=c['voltage_margin'][name];value=item['peak'];lim=item['limit']
            check('原生电路应力',name,CASES[key],value,f'≤ {lim:g} V',value<=lim)
            values.append((value,key,lim))
        value,key,lim=max(values)
        peaks.append([name.replace('_peak_V','').replace('_reverse',' 反压').replace('_',' '),CASES[key],
                      fmt(value,3),fmt(lim,2),fmt(lim-value,3)])
    sensitivity=[]
    worst_q=max(c['voltage_margin']['Q1_VDS_peak_V']['peak'] for c in cases.values())
    for scale in (0.5,1.5):
        for key in ('442up','442down'):
            folder=root/'寄生敏感性'/f'倍数-{scale:g}'/key;c=read(folder/'result.json')
            if c['board_sha256'] not in model_boards or digest(folder/'Flyback.raw')!=c['raw_sha256'] or c['deck_sha256']['pcb_parasitics.inc'] not in {digest(root/'签核图板/pcb_parasitics.inc'),digest(root/'pcb_parasitics.inc')}:raise ValueError('寄生灵敏度板卡或波形变更')
            condition=f'{CASES[key]} · 寄生 ×{scale:g}'
            for name,item in c['voltage_margin'].items():
                check('寄生敏感性',name,condition,item['peak'],f"≤ {item['limit']:g} V",item['peak']<=item['limit'])
            q=c['voltage_margin']['Q1_VDS_peak_V']
            worst_q=max(worst_q,q['peak'])
            sensitivity.append([condition,interval(c['step']['post_V']),fmt(c['step']['post_vds_V']),fmt(q['peak']),fmt(q['margin'])])
    resolution=read(root/'峰值步长复核/results.json')
    if sorted(v['step_ns'] for v in resolution)!=[10,50,200]:raise ValueError('缺最不利尖峰的完整步长复核')
    for v in resolution:
        probe=root/'峰值步长复核'/(str(v['step_ns'])+'ns')
        if (v['board_sha256']!=board or v['raw_sha256']!=digest(probe/'Flyback.raw')
                or any(digest(probe/n)!=h for n,h in v['deck_sha256'].items())):raise ValueError('尖峰复核输入不符')
        check('早期尖峰积分步长','Q1 VDS',str(v['step_ns'])+' ns',v['vds_V'],'≤ 807.5 V',v['vds_V']<=807.5)
        worst_q=max(worst_q,v['vds_V'])
    dynamic=[]
    for key,c in cases.items():
        if 'step' not in c:continue
        step=c['step'];lo,hi=step['post_V'];ok=lo>=57 and hi<=63
        dynamic.append([CASES[key],interval(c['pre5ms_J2_range_V']),interval([lo,hi]),fmt(step['settle5_ms'],3),
                        fmt(step['pre_vds_V']),fmt(step['post_vds_V']),'带内' if ok else '出带'])
    cold=[]
    for key in ('cold252','cold442'):
        c=cases[key];s=c['startup'];v=c['steady'];last=c['final10ms'];u=c['voltage_margin']
        cold.append([CASES[key],fmt(s['first_gate_s'],3),fmt(s['auxiliary_takeover_s'],3),fmt(s['main_output_max_V']),
                     interval(v['vcc_range_V']),str(s['uvlo_restart_count']),fmt(last['energy_ratio']*100)])
        pp=last['output_V'][1]-last['output_V'][0]
        check('额定稳态','J2 最后 10 ms 峰峰纹波',CASES[key],pp,'≤ 0.600 V',pp<=.6)
        check('额定稳态','最后 10 ms 输出与母线平均功率之比',CASES[key],last['energy_ratio'],'≥ 0.92',last['energy_ratio']>=.92)
        check('启动','供电接管及保护',CASES[key],[s['auxiliary_takeover_s'],s['uvlo_restart_count'],s['ocp_latch_seen']],
              '取得辅助供电，UVLO 重启 0 次，OCP 未锁存',s['auxiliary_takeover_s'] is not None and not s['uvlo_restart_count'] and not s['ocp_latch_seen'])
    thermal={};missing=set();abs_pending=set();mesh=[]
    for grid,data in grids.items():
        if len(data['cases'])!=4:raise ValueError('温度场角点缺失')
        for corner,c in data['cases'].items():
            cond=corner+'/'+grid+' mm'
            e=c['relative_energy_error'];check('热场数值','对流散热与施加功率的相对误差',cond,e,'≤ 0.015',e<=.015)
            mesh.append([cond,f"{data['nodes']:,}",fmt(c['heat_W'],3),fmt(c['exterior_heat_W'],3),fmt(100*e,4)])
            for ref,obj in c['ratings'].items():
                if ref=='T1cap':continue
                rise=obj['rise_K']
                if ref=='T1':
                    record=next(x for x in winding['cases'] if x['case']==corner and x['grid_mm']==float(grid))
                    rise=record['hotspot_rise_K'];kind='绕组热点模型'
                else:
                    kind='估算结温' if obj['estimated_junction_C'] is not None else '体温代理'
                if rise is None:
                    missing.add(ref);continue
                check('温升',ref,cond,rise,'≤ 40 K',rise<=40)
                peak=rise+c['ambient_C'];lim=obj['temp_limit_C']
                if lim is None:abs_pending.add(ref)
                elif ref!='T1':check('绝对温度',ref,cond,peak,f'≤ {lim:g} °C',peak<=lim)
                if ref not in thermal or rise>thermal[ref][0]:thermal[ref]=(rise,peak,cond,kind,lim)
    erc=read(root/'签核图板/ERC.json');drc=read(root/'签核图板/DRC.json')
    counts={'原理图 ERC':sum(len(s['violations']) for s in erc['sheets']),'PCB DRC':len(drc['violations']),
            '未连接项':len(drc['unconnected_items']),'图板差异':len(drc['schematic_parity']),
            'ERC／DRC 忽略规则':len(erc['ignored_checks'])+len(drc['ignored_checks'])}
    for name,n in counts.items():check('KiCad',name,'全部严重度',n,'= 0',n==0)
    mag=read(root/'磁芯线性场复核.json')
    for k,value in mag['rated_current_checks'].items():
        if value['result_sha256']!=digest(root/'板级验证'/k/'result.json'):raise ValueError('磁芯应力与本板电流输入不一致')
        check('磁件额定工作点','最小截面平均磁密',CASES[k],value['B_section_T'],
              f"≤ {value['B_design_T']:.2f} T",value['B_section_T']<=value['B_design_T'])
    hot=None;hot_folder=root/'磁芯热态复核'
    if (hot_folder/'核查.json').is_file():
        hot=read(hot_folder/'核查.json');hot_inputs=read(hot_folder/'inputs.json')
        if (any(digest(hot_folder/n)!=h for n,h in hot['files'].items())
                or hot_inputs['field_input_sha256']!=mag['field_input_sha256']
                or hot_inputs['case_sha256']!=digest(root/'板级验证'/hot['case']/'result.json')):
            raise ValueError('热态磁场与板级工况或原始输出不一致')
        qualified_peaks=[hot[key]['peak_T'] for key in ('coarse','refined')]
        if hot['vector']['accepted']:qualified_peaks.append(hot['vector']['peak_T'])
        peak=max(qualified_peaks)
        check('磁芯热态非线性场','T1 局部单元峰值磁密','100 °C，低线额定峰值电流，按项目原边源场取网格包络',
              peak,'≤ 0.400 T 设计筛查',peak<=.4)
        checks[-1]['id']='T1.local-flux.100C'
    elif not args.draft:raise ValueError('热态磁芯角点尚未完成')
    evidence_name='磁芯热态复核/核查.json'
    evidence={evidence_name:digest(root/evidence_name)} if hot else {}
    decisions=power_workflow.apply_dispositions(checks,root/'项目处置.json','QR-Flyback-92W-Hardware',board,'r07',evidence)
    flux_waived=any(d['check_id']=='T1.local-flux.100C' for d in decisions)
    evaluated=[x for x in checks if x['state']!='待补'];failed=[x for x in evaluated if x['state']=='超限']
    passed=sum(x['state']=='通过' for x in checks);missing_count=len(checks)-len(evaluated)
    compared=sum(c['step']['post_V'][0]>=57 and c['step']['post_V'][1]<=63 for c in cases.values() if 'step' in c)
    pending_rows=[r['name'] for r in native['nominal'] if any(c['states']['calculation']=='undefined' for c in r['cases'].values())]
    maximum_rise=max(max(data[0] for data in thermal.values()),*[nominal('temp_rise',k) for k in LINES])
    reserve=40-maximum_rise
    thermal_rows=[[ref,data[3],data[2],fmt(data[0]),fmt(40-data[0]),fmt(data[1]),fmt(data[4],1)]
                  for ref,data in sorted(thermal.items(),key=lambda x:-x[1][0])]
    old_path=args.baseline/'calculation/r06-fixed-review/acceptance.json'
    old={r['id']:r for r in read(old_path)['rows']}
    curve=read(args.baseline/'thermal/r06-elmer/results.json')['grids']['xy-2.6mm']['cases']
    oldq=max(c['ratings']['Q1']['rise_K'] for c in curve.values())
    changes=[['Q1 最不利温升 / K',fmt(oldq),fmt(thermal['Q1'][0]),'≤ 40 K'],
             ['T1 绕组低线／高线 / K','／'.join(fmt(old['temp_rise']['cases'][k]['calculation']) for k in LINES),
              '／'.join(fmt(max(x['hotspot_rise_K'] for x in winding['cases'] if x['case'].startswith(k))) for k in LINES),'≤ 40 K'],
             ['辅助绕组计算纹波，低线／高线 / mV','／'.join(fmt(old['out2_ripple']['cases'][k]['calculation']*1000) for k in LINES),
              '／'.join(fmt(nominal('out2_ripple',k)*1000) for k in LINES),'≤ 135.42 mV'],
             ['442 V 加载后 J2 全窗 / V','52.36–65.12',interval(cases['442up']['step']['post_V']),'57–63 V 设计对照']]
    native_available=any((p.parent/'engineering-findings.json').is_file()
                         for p in (root/'软件联合验证').glob('联合仿真-*/board-origin.json'))
    if args.draft and not native_available:
        native_joint=para('r07 开关电源设计软件的磁场、电路与设计计算联合求解仍在执行。完整联合原件及其独立验收判定将随定稿发布。')
        independent={'exceeded':None};joint_state='联合软件判定待返回。'
    else:
        native_joint,independent=current_joint(root,out,board)
        joint_state=f'联合软件工程验收登记了 {len(independent["exceeded"])} 项超限，{independent["pending"]} 个表行仍缺规格或结果。'
    outstanding=f'T1 局部磁密 {peak:.3f} T，原设计对照值为 0.400 T，项目负责人已豁免本版该项。' if flux_waived else (
        f'T1 局部磁密 {peak:.3f} T，超过 0.400 T 设计对照 {peak-.4:.3f} T。' if hot and peak>.4 else '')
    decision_class='decision exceeded' if failed else 'decision'
    intro=f'<p class="{decision_class}">板级模型与固定硬件端点的 {len(evaluated)} 项有结果核查中，{passed} 项通过，{len(decisions)} 项项目豁免，{len(failed)} 项待处理超限。另有 {missing_count} 个设计计算工况待补。{outstanding}4 个负载阶跃中有 {compared} 个全程位于 57–63 V。{joint_state}样机验收与生产放行仍待实物证据。</p>'
    intro+=cards([('待处理超限',str(len(failed))+' 项'),('四个阶跃在对照带内',f'{compared} / 4'),
                  ('最小模型温升裕量',fmt(reserve)+' K'),('样机实测','待登记')])
    if failed:intro+=table(['超限项目','工况','模型结果','判据'],[(x['name'],x['condition'],
        (fmt(x['value'],5)+' T') if x['group']=='磁芯热态非线性场' else str(x['value']),x['criterion']) for x in failed])
    intro+=table(['与 r06 同一指标','r06','r07','判据'],changes)
    intro+=para(f"将同一保守热阻回填两端点时，T1 的最高预测温升为 {max(nominal('temp_rise',k) for k in LINES):.2f} K。计入 PCB 寄生 ×1.5 及积分步长复核后，Q1 漏源电压最高 {worst_q:.2f} V，距 807.5 V 降额线仅 {807.5-worst_q:.2f} V。")
    if hot:
        c,h=hot['coarse'],hot['refined']
    if hot and not flux_waived:
        intro+=para(f"额定低线电流和 100 °C 典型材料曲线下，原参考网格局部最高 {c['peak_T']:.4f} T，{c['above_cells']} 个单元高于 0.40 T。处理名义 CAD 微小边并重新划分网格后，局部最高 {h['peak_T']:.4f} T，{h['above_cells']} 个单元高于 0.40 T。实际磁件的局部饱和仍需结合供应商几何和直流偏置电感验证。")
    intro+=para('同一指标在不同工况、网格和电容容差下分别计数。没有取得计算值、缺失限值、缺实测和产品动态规格待定的项目见文末。')
    design=para('20 ms 母线上升，额定工作点为 60 V、92 W、1.533 A，额定等效电阻 39.13 Ω。输出在防反管 D5 后的 J2 对 SGND 取样。原副边和辅助绕组为 60:30:7 匝。')
    design+=table(['改动位置','r07 实装或装配要求','验证对象'],[
        ['辅助偏置 C10','EEHZA1E101XP，100 µF／25 V，30 mΩ，模型计入 25 µA 漏电','额定与 80 µF 两组端点'],
        ['TL431／光耦补偿','R15 = 68 kΩ，C15 = 22 nF，C16 = 330 pF','小信号相位裕度、非线性双向阶跃'],
        ['Q1 漏极散热焊盘','29 个 0.30 mm 钻孔、0.65 mm 焊盘，树脂填孔、盖铜','按最终 PCB 重提取电气寄生与热几何'],
        ['散热组件','原、副边使用分开的铝基板及板底绝缘导热垫，T1 单独设置导热盖及翅片','环境 40 °C，h = 5 或 8 W/(m²·K)']])
    design+=para('低线／高线的解析环路相位裕度为 '+ '／'.join(fmt(nominal('phase_margin',k))+'°' for k in LINES)+'，要求 ≥ 45°。'+
                 '额定效率为 '+'／'.join(fmt(nominal('eta',k)*100)+'%' for k in LINES)+'，要求 ≥ 92%。环路模型按本板阻容线性化，CTR、器件温度与批次分散仍需在样机上测量。')
    design+=table(['KiCad 10 原生审查','检出数'],counts.items())
    design+=para('交付图板已经写入 51 个位号的采购料号。对照原数值求解输入，重新提取的全板网络、铜层几何、回路矩阵以及热几何完全相同。寄生网表更新了版次注释，全部电路语句逐字节一致。工程包保留两次提取摘要及本次图板检查记录。')
    design+=para(f"按计算器有效截面，低线、高线额定峰值磁密分别为 {nominal('B_sat','Vinmin'):.3f} T、{nominal('B_sat','Vinmax'):.3f} T。再用 PQ32/30 厂家最小截面 {mag['minimum_section_mm2']:.0f} mm²、场解原边自感 {mag['primary_self_H']*1e6:.2f} µH 和板级实算的开通峰值电流复核。截面平均磁密按 B = L I / (N A) 估算，N = 60 匝。截面设计目标为 0.30 T，项目饱和对照值为 0.40 T。")
    design+=table(['额定端点','原边峰值 / A','最小截面平均 / T','线性场 99.9 分位 / T','线性场高于 0.40 T 的体积占比'],[
        [CASES[k],fmt(v['primary_peak_A'],3),fmt(v['B_section_T'],3),fmt(v['linear_p999_T'],3),fmt(v['volume_above_0p4T_percent'],3)+'%']
        for k,v in mag['rated_current_checks'].items()])
    if flux_waived:design+='<details><summary>T1 局部磁密原始复核记录 · 本版已豁免</summary>'
    design+=para(f"线性场的单位电流局部峰值为 {mag['peak_T']:.3f} T/A。上表只在原边导通、副边截止时按额定电流缩放线性场。尖角附近的磁导率随场强变化，线性外推只用来定位要复核的区域。")
    design+=para(f"软件生成的名义实体参考 TDK PC95PQ32/30Z 外形，采用 {mag['gap_mm']:.3f} mm 中柱磨隙。线性峰值单元的 z 坐标为 {mag['peak_centroid_mm'][2]:.2f} mm，中柱气隙中心为 z = {mag['gap_center_z_mm']:.2f} mm。目标材料为横店东磁 DMR44。定制磁件几何与材料批次仍待确认。")
    if hot:
        design+=para(f"两次核算采用横店东磁 100 °C 典型磁滞回线两支的中线，按低线额定开通峰值 {hot['current_A']:.3f} A 求解。500 A/m 以上接厂家 1194 A/m 的 0.40 T 数据点，再用真空磁导率外推。项目以 0.40 T 对局部单元做设计筛查。原边源场由 Elmer 矢势法求得，非线性修正采用磁标势有限元和能量回溯。")
        design+=table(['100 °C 额定原边峰值电流','原始名义模型','独立几何与网格复核'],[
            ['网格节点数',f"{c['nodes']:,}",f"{h['nodes']:,}"],
            ['磁芯四面体数',f"{c['cells']:,}",f"{h['cells']:,}"],
            ['全网格最小／中位形状质量 minSICN',
             f"{hot['coarse_quality']['minSICN']:.2g}／{hot['coarse_quality']['quality_quantiles'][-1]:.3f}",
             f"{hot['refined_quality']['minSICN']:.2g}／{hot['refined_quality']['quality_quantiles'][-1]:.3f}"],
            ['标势求解相对残差',f"{c['relative_residual']:.2g}",f"{h['relative_residual']:.2g}"],
            ['局部单元峰值 / T',fmt(c['peak_T'],5),fmt(h['peak_T'],5)],
            ['体积加权 99.9 分位 / T',fmt(c['p999_T'],5),fmt(h['p999_T'],5)],
            ['峰值中心 (x, y, z) / mm','，'.join(fmt(v,3) for v in c['centroid_mm']),'，'.join(fmt(v,3) for v in h['centroid_mm'])],
            ['高于 0.40 T 的单元数',str(c['above_cells']),str(h['above_cells'])],
            ['高于 0.40 T 的磁芯体积 / %',f"{c['above_percent']:.4g}",f"{h['above_percent']:.4g}"]])
        core_plot=charts/'core.png';core_peak_slices(root,Path(mag['field_root']),hot,core_plot)
        design+=figure(charts,core_plot.name,digest(core_plot),'图 1　穿过各自峰值单元中心的磁芯截面。两图采用同一磁密色标，十字标出峰值位置，白色区域为该高度的磁芯外部。')
        design+=para('原网格的峰值在外柱边缘，复核网格的峰值移到中柱边缘。两个截面分别靠近上、下磁轭，在名义模型中距磁柱接入磁轭的平面均不到 0.2 mm。厂家的 PQ32/30 型录给出俯视轮廓圆角与窗口高度。要复核这两个交界处的局部场，还需定制件的三维过渡形状和公差。')
        attempts=hot['root_blends']['trials']
        if all(a['status']=='cad_rejected' for a in attempts):
            radii='、'.join(f"{a['radius_mm']:g}" for a in attempts)
            design+=para(f'在两处峰值对应的磁柱根部、上下对称位置试作半径 {radii} mm 的过渡圆角。三种半径在现有三视图生成的实体上均未构成有效圆角，无法据此量化改动后的磁密。工程包保留了所选边、输入实体摘要和 CAD 内核返回结果。')
        g=hot['geometry'];vector=hot['vector']
        design+=para(f"原几何最短边为 {g['before']['min_edge_mm']*1e6:.1f} nm。按 {g['tolerance_mm']*1000:g} µm 修复微小边，原轮廓离散公差为 {g['native_outline_tolerance_mm']*1000:g} µm。修复前后磁芯实体体积相差 {abs(100*(g['after']['volume_mm3']/g['before']['volume_mm3']-1)):.5f}%，原边场解自感变化 {100*hot['relative_L_change']:+.3f}%。两套模型使用相同绕组、电流、气隙和材料曲线。")
        independent_source=hot['winding_source'];excitation=independent_source['excitation'];wc=independent_source['coarse'];wf=independent_source['refined']
        design+=para(f"为检查峰值对激励方式的敏感性，另从 60 匝原边逐匝施加环向电流，在 {excitation['grid_um']} µm 网格上独立计算空气源场，再在同两张三维网格上求解磁标势。绕组总安匝为 {excitation['ampere_turns']:.4f} A·匝，闭合环路积分为 {excitation['contour_A']:.4f} A，相对误差 {excitation['relative_error']*100:.5f}%。")
        design+=table(['独立绕组源场对比','原始网格','复核网格'],[
            ['项目矢势法线性自感 / µH',fmt(mag['primary_self_H']*1e6,2),fmt(hot['refined_L_H']*1e6,2)],
            ['独立源场标势法线性自感 / µH',fmt(wc['linear_L_H']*1e6,2),fmt(wf['linear_L_H']*1e6,2)],
            ['100 °C 局部单元峰值 / T',fmt(wc['peak_T'],5),fmt(wf['peak_T'],5)],
            ['体积加权 99.9 分位 / T',fmt(wc['p999_T'],5),fmt(wf['p999_T'],5)],
            ['高于 0.40 T 的磁芯体积 / %',f"{wc['above_percent']:.4g}",f"{wf['above_percent']:.4g}"],
            ['非线性相对残差',f"{wc['relative_residual']:.2g}",f"{wf['relative_residual']:.2g}"]])
        design+=para(f"复核网格的两种激励在线性区给出的原边自感相差 {abs(100*(wf['linear_L_H']/hot['refined_L_H']-1)):.1f}%。独立源场结果只能说明局部数值对模型敏感，单列为对照。设计核查采用能复现本项目电感矩阵的源场，并保留两张网格的较高峰值。厂家图纸与实物的偏置电感可用来判别哪种模型能代表交付磁件。")
        if vector['accepted']:
            design+=para(f"原网格上，直接非线性矢势算法也收敛，单元峰值为 {vector['peak_T']:.5f} T。")
        else:
            design+=para(f"原网格的直接非线性矢势算法迭代 {vector['iterations']} 次，末次相对变化 {vector['relative_change']:.3g}，高于 1×10⁻⁵ 收敛公差。此次数值不参与局部磁密判定。")
    design+='<p>'+f'<a class="source" href="{esc(mag["section_drawing"])}">横店东磁 PQ32/30 尺寸与截面</a>　<a class="source" href="{esc(mag["material_curve"])}">DMR44 磁化曲线及测试条件</a>'+'</p>'
    if flux_waived:design+='</details>'
    load_plot(root,cases,charts/'step.png')
    step=para('各工况只施加一次负载命令。25 ms 时在 1 µs 内切换额定电导的 10% 与 90%，保持至 85 ms。零点为命令边沿。按 60 V 折算，两档分别为 0.153 A 和 1.380 A。每个角点独立运行。')
    step+=table(['母线与方向','命令前 5 ms / V','命令后 60 ms / V','末次入带 / ms','命令前 Q1 / V','命令后 Q1 / V','±5% 对照'],dynamic)
    step+=figure(charts,'step.png',digest(charts/'step.png'),'图 2　最终 PCB 四个负载阶跃的 J2 原始电压包络，虚线标出单次负载命令，绿带为 57–63 V。')
    step+=para('0 ms 表示命令后所有采样点均在对照带内。r06 图中的后段锯齿约每 2.22 ms 重复，负载命令在这段时间保持恒定；同期栅极脉冲存在间歇。把 r06 的负载边沿放慢到 100 µs，谷值仍为 52.36 V。产品允许的瞬态偏差、恢复时间及启动过冲限值另定。')
    numeric=[CASES[k]+' '+c.get('solver','standard') for k,c in cases.items() if c.get('solver','standard')!='standard']
    if numeric:step+=para('以下工况对积分步长或求解器作了收敛复核，网表元件和工程限值相同。'+'、'.join(numeric)+'。精确参数随网表存档。')
    startup=table(['工况','首次驱动 / s','辅助接管 / s','启动最高 J2 / V','稳态 VCC / V','UVLO 重启次数','末 10 ms 功率比 / %'],cold)
    startup+=para('两次冷启动均采用额定等效电阻。末 10 ms 功率比用 J2 端口平均功率除以母线平均输入功率，各工况储能漂移见工程包。预偏置试验的最初充电段单独保留在全窗应力中。')
    startup+=table(['器件／节点','六工况最不利工况','全窗峰值 / V','工程限值 / V','余量 / V'],peaks)
    startup+=table(['442 V 布线寄生敏感性','命令后 J2 / V','命令后 Q1 / V','全窗 Q1 / V','距 807.5 V / V'],sensitivity)
    startup+=para('最靠近降额线的尖峰出现在预偏置建立后的前 1 ms，早于 25 ms 的负载命令。按相同 442 V、寄生 ×1.5 的网表，从相同初始状态独立重算前 2 ms。')
    startup+=table(['最大积分步长 / ns','峰值时刻 / ms','Q1 峰值 / V','距 807.5 V / V'],[[v['step_ns'],fmt(v['time_ms'],4),fmt(v['vds_V'],3),fmt(v['margin_V'],3)] for v in resolution])
    paired=paired_board_views(root/'board.json',root/'签核图板/copper.json',refined/'Vinmax_h5/temperature_t0001.vtu',charts)
    if paired['board_sha256']!=board:raise ValueError('热图板卡不匹配')
    thermal_section=para('每个位号取 r07 开关模型、设计器件曲线和 r06 两套归档损耗的上包络，再加 5%。两种网格均计算低线、高线及两种换热系数。Q1 使用焊盘温度加结到焊盘温升。')
    thermal_section+=compare_boards(figure(charts,'pcb.png',digest(charts/'pcb.png'),'图 3a　元件面及顶层铜。Q1 指向漏极散热焊盘。'),figure(charts,'heat.png',digest(charts/'heat.png'),'图 3b　同坐标 PCB 顶面温度。442 V、h = 5 W/(m²·K)，色标为 °C。'))
    thermal_section+=para('两图采用相同的 196 × 120 mm 板边、元件标号、顶视方向和坐标比例。下表在全部八个温度场中逐一取最高值，温升相对 40 °C 环境计算。')
    thermal_section+=table(['位号','评价位置','最差工况／网格','温升 / K','距 40 K / K','绝对温度 / °C','器件上限 / °C'],thermal_rows)
    if missing:
        pad_rows=[]
        for ref in sorted(missing):
            temp,power,point=max((case['ratings'][ref]['body_peak_C'],case['ratings'][ref]['loss_W'],corner+' / '+g+' mm')
                                  for g,record in grids.items() for corner,case in record['cases'].items())
            pad_rows.append([ref,point,fmt(temp),fmt(power,3),fmt(80-temp),fmt((80-temp)/power,1) if power>0 else '—'])
        thermal_section+=para('下列 IC 的模型把热源放在封装焊盘。以 40 °C 环境、40 K 温升为目标，结温应不高于 80 °C。表中末列是该模型要满足目标所允许的最大结到指定焊盘热阻。需要相应热参数或实测才能判定结温。')
        thermal_section+=table(['待确认 IC','最热焊盘工况','焊盘 / °C','模型功率 / W','留给芯片内部 / K','所需热阻 ≤ K/W'],pad_rows)
    thermal_section+=para(f"T1 热点模型规定有效接触面积 ≥ 560 mm²、两片非金属化氧化铝导热件以及含浸绕组至独立散热盖的接触与粘接条件。内部热阻预算 {winding['internal_K_W']:.2f} K/W。各角点以散热盖最高温度加绕组内部梯度求热点；统一回填计算器的保守等效热阻为 {winding['upper_K_W']:.2f} K/W。装配材料、实际接触、绝缘和样机测温均须验证。")
    thermal_section+=para('绕组损耗同时施加到绕组等效块体和独立散热盖，保守覆盖两个测点。板底散热片最低处距板底 21 mm，T1 翅片最高处距板底约 52.6 mm，成机空间与绝缘配合待核实。')
    thermal_section+='<details><summary>材料数据与热阻预算</summary>'+table(['热路','厚度 / mm','有效面积 / mm²','有效导热系数 / W/(m·K)','热阻 / K/W'],[
        [s['label'],fmt(s['thickness_m']*1000,2),fmt(s['area_m2']*1e6,0),fmt(s['k_W_mK'],2),fmt(s['resistance_K_W'])] for s in winding['heat_path']])
    thermal_section+=para(f"接触与扩散另计 {winding['contacts_K_W']:.2f} K/W。表中的数值是成品装配需要满足的有效值，材料手册给出基材或树脂的条件。")+'<p>'+'　'.join(
        f'<a class="source" href="{esc(url)}" target="_blank" rel="noopener noreferrer">{esc(label)}厂家资料</a>' for label,url in winding['sources'].items())+'</p></details>'
    thermal_section+='<details><summary>两种网格的能量平衡</summary>'+table(['工况／网格','节点数','注入 / W','对流散出 / W','相对差 / %'],mesh)+'</details>'
    calculation=para('下表保留设计软件每一行及两个母线端点。分数单位的效率以 0.92 表示 92%。辅助绕组的计算端口与板上实际 VCC 测点分别列示。三个有二极管反压限值而解析量缺失的项目，可在六工况电路应力表中交叉核对 D1、D2 和 D5。')
    for tag,title in [('nominal','C10 标称 100 µF'),('cap_min','C10 容差下限 80 µF')]:
        calculation+='<details><summary>'+title+' · 完整计算器核查表</summary>'+calc_rows[tag]+'</details>'
    with (root/'装配BOM.csv').open(encoding='utf-8-sig') as stream:
        missing_mpn=[row['ref'] for row in csv.DictReader(stream) if not row['ref'].startswith('TP') and not row['MPN'].strip()]
    export_record=read(root/'制造与装配复核/签核记录.json')
    if export_record['board_sha256']!=board or sorted(export_record['parts']['missing_mpn'])!=sorted(missing_mpn):
        raise ValueError('制造资料板次或装配清单不一致')
    fab=export_record['fabrication'];mech=export_record['mechanical']
    manufacturing=para('已从本版 KiCad 工程重新导出原理图 PDF、Gerber、Excellon 钻孔、贴装坐标及正反面装配图。工程验证包中的“制造与装配”目录同时保留电路板 STEP、GLB 与 Blender 场景，散热组件另附 STEP。')
    manufacturing+=para('原理图标题栏为 r07，日期栏沿用基础图纸的 2026-11-22。本次工程验证日期为 2026-11-29，报告按签核图板的 SHA-256 匹配。')
    manufacturing+=table(['制造输出','数量／结果'],[
        ['Gerber 图层',str(fab['gerbers'])],['钻孔文件',str(fab['drill_files'])],
        ['采购位号／原生贴装坐标',f"{len(fab['purchase_refs'])}／{len(fab['position_refs'])}"],
        ['装配 BOM 采购料号',f"{len(fab['purchase_refs'])-len(missing_mpn)}／{len(fab['purchase_refs'])}"],
        ['STEP 缺器件外形','、'.join(mech['missing_model_refs']) or '无']])
    manufacturing+=para('板框尺寸为 196 × 120 mm。坐标及制造图层均可在评审包中检查。缺少的实物外形和整机安装空间仍会影响干涉及装配公差判断。')
    manufacturing+=para('工程验证包的“证据清单.json”逐项记录文件摘要。完整 LTspice RAW 波形保存在本机工程数据目录，可从清单中的 full_native_outputs 查到每个工况的路径及 SHA-256。')
    wind=read(root/'KiCad/circuit.json')['winding']
    manufacturing+=para('R13 是 V60_PRE 至 FB_REF 的 58.2 kΩ 上臂电阻，封装 1206。按 Vishay PTN 厂家编码，PTN1206E5822BST1 可作为精确阻值的询价配置，对应 ±0.1%、±25 ppm/°C 和无铅镀锡端头。供应商确认订货编码及可供性后才可录入采购 BOM。')
    manufacturing+='<p><a class="source" href="https://www.vishay.com/docs/60026/ptn.pdf">Vishay PTN 厂家选型与编码</a>　<a class="source" href="https://www.vishay.com/docs/49880/49880_ms6280.pdf">Vishay 定阻值服务说明</a></p>'
    manufacturing+=para('T1 的定制输入为 PQ32/30、DMR44、原边 60 匝、原边电感目标 800 µH，对应配对磁芯的电感系数目标为 222.2 nH/匝²。厂家公开的该型号 DMR44 目录值为 5000 nH/匝²、容差 ±25%。询样时应指定磨隙后的电感系数及其公差。主输出与原边隔离，辅助绕组位于原边，用于偏置和 ZCD。图纸需匹配本版骨架引脚、绝缘结构及散热盖接触面。')
    manufacturing+='<p><a class="source" href="https://dmegc.de/uploads/20230330/353529227aa1a9b641282644134debc8.pdf">横店东磁 PQ32/30 型录及电感系数测量条件</a></p>'
    manufacturing+=table(['绕组','匝数','PCB 脚位','同名端'],[
        [label,str(turns),'—'.join(map(str,wind['pin_pairs'][key])),str(dot)]
        for (key,label),turns,dot in zip([('P','原边'),('OUT1','60 V 主输出'),('OUT2','原边辅助')],wind['turns'],wind['dots'])])
    pending=bullets(['规格与样机。60 V 输出的 ±5% 目前用于负载阶跃设计对照。启动最高电压、动态偏差及恢复时间的正式判据待确认；冷启动最高值见上表。',
        *([] if flux_waived else ['磁芯。取得 T1 定制磁芯的实际配对气隙、圆角与公差图，并核对热态偏置电感。']),
        '数字模型。尚缺结温换算的位号为 '+'、'.join(sorted(missing))+'。缺绝对温度上限的位号为 '+'、'.join(sorted(abs_pending))+'。其焊盘／块体温度及功率均保存在温度场结果中。',
        '设计软件。以下行在至少一个端点缺判据或缺解析量：'+'、'.join(pending_rows)+'。',
        '采购及工艺。工程包装配 BOM 随附新增选型的厂家资料。尚缺采购或定制图号的位号为 '+'、'.join(missing_mpn)+'。需确认散热垫、绝缘导热件、含浸与树脂填孔盖铜工艺，复核实物爬电距离和外壳公差。',
        '整机放行。归档同版样机序号及原始波形，核对冷启动、Q1 和 D3 最坏应力、两向阶跃、T1 热点与 Q1 结温。EMC、绝缘、板厂能力和首件仍需同版记录。'])
    sections=[('decision','设计结论',intro),('design','电路与改板',design),('step','双向负载阶跃',step),('electrical','冷启动与器件应力',startup),
              ('heat','PCB 与温度场',thermal_section),('calc','软件端点核查',calculation)]
    sections.append(('fabrication','制造与装配',manufacturing))
    disposition_table=table(['本版处置','项目负责人决定','日期','原始比较结果'],[
        [d['check_id'],d['reason'],d['date'],f"{peak:.5f} T，设计对照 ≤ 0.400 T"] for d in decisions]) if decisions else ''
    sections.append(('open','项目处置与待闭环事项',disposition_table+pending))
    workflow_files=power_workflow.freeze(out)
    guide=read(out/power_workflow.SNAPSHOT)
    sections.append(('sources','版本与证据索引',table(['证据','本次记录'],[
        ['图板 SHA-256',board],['电源设计流程','v'+guide['version']],['工作流 SHA-256',workflow_files[power_workflow.SNAPSHOT]],
        ['逐项结果与处置','核查记录.json'],['工程包逐文件索引','证据清单.json'] ])))
    data=power_report.blank(guide,{"project_name":"92 W QR 反激电源","revision_code":"r07","board_sha256":board})
    data.update(date='2026-11-29',input='252–442 V DC',outputs='60 V / 92 W，原边辅助供电')
    native={p["id"]:''.join(body for key,_,body in sections if key in {p["id"],*p["matches"]}) for p in guide["report_sections"]}
    if not args.draft or native_available:
        for ref,name in (("joint-html",f"联合报告/{NATIVE}.html"),("joint-input","原生附件/qr-report/joint-record.json")):
            if (out/name).is_file():data["evidence"][ref]={"path":name,"sha256":digest(out/name)}
        if "joint-html" in data["evidence"]:
            data["joint"]=dict(html="joint-html",input="joint-input",run=native_joint,revision="r07",board_sha256=board)
    data["sections"]["sources"]["missing"]="历史核查实值及其当时的判定见下表。正式模板逐项记录待按对应原件补齐。"
    native["sources"]+=table(["历史核查项","工况","原值","原判据","原状态"],
                             [(c["name"],c["condition"],c["value"],c["criterion"],c["state"]) for c in checks])
    page,_=power_report.render(guide,data,out,native=native)
    head='92 W QR 反激电源（r07）工程验证报告'+('草稿' if args.draft else '')
    report=out/(head+'.html');report.write_text(page,encoding='utf-8')
    summary=dict(board_sha256=board,report_sha256=digest(report),counts=dict(evaluated=len(evaluated),passed=passed,failed=len(failed),waived=len(decisions),raw_failed=sum(x.get('observed_state',x['state'])=='超限' for x in evaluated),pending=missing_count,step_in_band=compared,joint_findings=independent['exceeded']),checks=checks,
                 dispositions=decisions,workflow_files=workflow_files,
                 thermal=thermal,step={k:c['step'] for k,c in cases.items() if 'step' in c},paired_figure=paired,hot_core=hot,missing_junction=sorted(missing),physical_release=False)
    (out/'核查记录.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    print(report,summary['counts'],flush=True)


if __name__=='__main__':main()
