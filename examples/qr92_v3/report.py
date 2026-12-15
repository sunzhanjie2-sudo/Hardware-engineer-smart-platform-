"""Generate V1.2 engineering HTML from the audited V3 study without replacing r10."""
from __future__ import annotations
import argparse,sys,os,shutil,re
from pathlib import Path
from datetime import datetime,timezone,timedelta
from drive import PLATFORM,OUTPUT,INPUT,LOCK,BOARD,NOMINAL,RUNS,sha,read,write,check
from assemble import GROUPS,LINE
sys.path.insert(0,str(PLATFORM))
os.environ['MPLCONFIGDIR']=str(PLATFORM/'.build/v3-qr92/mpl')
os.environ['MPLBACKEND']='Agg'
os.environ['OPENBLAS_NUM_THREADS']='1'
import numpy as np
from power_workflow import GUIDE,save_text
from power_report import render_file,verify_html
from power_report_data import evidence_paths
from power_report_fixed import FixedFigures
from project_report import report_name
from power_qualification import qualify

def wave(key,file,channels,nb):
    s=np.loadtxt(RUNS/key/file,delimiter=',',skiprows=1)
    t=s[:,0];sel={0,len(s)-1}
    breaks=np.unique(np.r_[np.linspace(0,t[-1],nb+1),[.025,.025001] if file=='wave.csv' else []])
    idx=np.searchsorted(t,breaks)
    for i,j in zip(idx,idx[1:]):
        if i==j:continue
        for k in channels:
            col=s[i:j,k]
            sel.update((i,i+int(col.argmin()),i+int(col.argmax())))
    for e in idx:sel.update(k for k in (e-1,e) if 0<=k<len(s))
    s=s[sorted(sel)]
    return s[np.unique(s[:,0],return_index=True)[1]]

def make(preview=False):
    root=PLATFORM/'.build/v3-qr92/check' if preview else OUTPUT
    audit=qualify(root/'qualification.json')
    check(audit==read(root/'资格核查.json'),'qualification out of date')
    check(preview or audit['observed']==audit['planned'],'incomplete run')
    guide=read(GUIDE)
    data=read(INPUT/'报告输入.json')
    data.update(workflow_version=guide['version'],qualification=dict(plan='验证计划',package='验证包'),
                date=datetime.now(timezone(timedelta(hours=8))).date().isoformat())
    code=data['revision']
    observed=audit['observed'];planned=audit['planned']
    model=audit['model_id']
    def add(key,path,rel=None):
        path=Path(path)
        dest=root/(rel or path.relative_to(OUTPUT))
        check(path.is_file() and dest.resolve().is_relative_to(root.resolve()),key+' path')
        if path.resolve()!=dest.resolve():
            dest.parent.mkdir(parents=True,exist_ok=True)
            if not dest.exists() or sha(dest)!=sha(path):shutil.copyfile(path,dest)
        data['evidence'][key]=dict(path=dest.relative_to(root).as_posix(),sha256=sha(dest))
    original=data.pop('evidence');data['evidence']={}
    new={'DRC','ERC','Elmer','热源','热迭代','T1内部热点','T1逐点读数','T1剖面','T1热源分布','软件联合HTML','联合凭据','联合板级环路图式',
         '联合计算记录','计算快照','通用电路一致性','热场顶面节点'}
    for k,ref in original.items():
        path=ref['path']
        if k.startswith('固定图 ') or path.startswith('电路仿真/') or k in ('顶视','板温','电路复算汇总','原理图总览','板图对照'):continue
        if k in new:add(k,OUTPUT/path)
        else:
            check(sha(INPUT/path)==ref['sha256'],'changed archived evidence '+k)
            add(k,INPUT/path,path)
    # Retain the original copper, drill and layer evidence. Add only the same-board assembly.
    interp=Path(os.environ['KICAD_CLI']).with_name('python.exe')
    if interp.is_file() and data.get('pcb_stackup'):
        from pcb_stackup import extract
        key=data['pcb_stackup']
        previous=read(root/data['evidence'][key]['path'])
        fresh=extract(INPUT/original['PCB']['path'],interp)
        if fresh.get('assembly'):
            check(all(previous[x]==fresh[x] for x in ('board_sha256','outline','size_mm','nominal_mm','layers')),
                  'PCB stackup and assembly do not share the same board geometry')
            extra=root/'核查/pcb-stackup-3d.json'
            extra.write_text(json.dumps(dict(previous,assembly=fresh['assembly']),ensure_ascii=False,separators=(',',':'),allow_nan=False),encoding='utf-8')
            add(key,extra,'核查/pcb-stackup-3d.json')
    for key in NOMINAL:
        add(key,RUNS/key/'result.json')
    for k,p in [('模型锁','冻结/模型.json'),('图板复验','核查/同版图板复核.json'),('热工艺比较','核查/热工艺候选.json'),
                ('高线空载','电路仿真/Idle-restart/result.json'),('候选启动','电路仿真/Ramp-68/result.json'),
                ('欠压诊断','电路仿真/Idle-uvlo/result.json'),
                ('供电恢复','电路仿真/F08-recovery/result.json'),
                ('矩阵开关波形','电路仿真/full442/switching-last80us.csv')]:
        add(k,OUTPUT/p)
    for k,p in [('验证计划','qualification.json'),('验证包','验证证据.zip'),('核查明细','资格核查.json'),
                ('样机待测','同版样机待测.csv'),('预测对照','预测与实测对照.csv'),('全部工况','工况与裕量.csv'),
                ('包络与裕量','包络与最小裕量.csv'),('待闭环清单','待闭环清单.csv'),
                ('首轮范围','冻结/首轮复验范围.json'),('复验范围','冻结/扩展复验范围.json'),('同窗范围','冻结/同窗复验范围.json'),
                ('范围变更','冻结/范围变更.json'),('验证明细','验证明细.html')]:
        if preview and p.endswith('范围.json'):add(k,OUTPUT/p,p);continue
        if preview and not (root/p).is_file():continue
        add(k,root/p,p)
    sec=data['sections']
    for chapter in sec.values():
        chapter['figures']={}
        chapter['evidence']=[k for k in chapter['evidence'] if k in data['evidence']]
    def val(key):return read(RUNS/key/'result.json')['values']
    values={k:val(k) for k in NOMINAL}
    cold=[values[f'cold{v}'] for v in LINE];full=[values[f'full{v}'] for v in LINE]
    recorded={x['id']:x for x in audit['envelopes']}
    therm=read(OUTPUT/'核查/Elmer热核查.json')
    hot=read(OUTPUT/'核查/T1内部热点/内部热点核查.json')
    proc=read(OUTPUT/'核查/热工艺候选.json')['cases']
    refinement=[(s,read(s)) for s in (OUTPUT/'核查/T1内部热点').glob('局部加密-local*.json')]
    refinement.sort(key=lambda item:len(item[1]['rounds']))
    check(refinement,'missing mesh cases')
    def hottest(mesh,variant='adverse',signal='all_windings'):
        return max(c['measurements'][signal]['rise_K'] for c in mesh['cases'][variant]['cases'].values())
    refpath,refhot=max(refinement,key=lambda item:hottest(item[1]))
    peak=hottest(refhot)
    proposed=max(hottest(m,'p020') for _,m in refinement)
    check(abs(peak-recorded['refined-all_windings']['high'])<1.e-8,'outdated mesh data')
    add('局部加密',refpath)
    t=proc['as-built-spec'];wt=hot['results']['adverse']['worst']
    d7=max(c['ratings']['D7']['rise_K'] for c in therm['cases'].values())
    empty=val('Idle-restart');trial=val('Ramp-68')
    uvlo=val('Idle-uvlo');recover=val('F08-recovery')
    brown=val('F12-442')
    add('两次掉电',RUNS/'F12-442/result.json')
    eq=read(OUTPUT/'设计计算/通用电路核对.json')['accuracy']
    wrong=sum(x['status'].startswith('超出') for c in eq['cases'] for x in c['quantities'])
    trend=sum(x['status']=='趋势不一致' for c in eq['cases'] for x in c['trends'])
    check(wrong+trend==eq['failed'],'joint discrepancy count')
    def off(x):return sum(not e['active'] for e in x['uvlo_edges'])
    def reenabled(x):return next(e['time_s'] for e in x['uvlo_edges'] if e['active'] and e['time_s']>x['restore_s'])
    new=('Hys-base-252','Hys-base-442','Hys-R68-252','Hys-R68-442','Hys-C100-252','Hys-C100-442','Hys-C100-heavy-252','Hys-C100-heavy-442')
    comparisons={k:val(k) for k in new if (RUNS/k/'result.json').exists()}
    for k in comparisons:add(k,RUNS/k/'result.json')
    check(preview or len(comparisons)==len(new),'missing VCC comparison')
    status='迭代预览，求解未齐。' if preview else ''
    sec['decision'].update(summary=status+f"r10 裸板 119 × 75 mm。高线空载 4.4 s 的模型峰值 {empty['output_V'][1]:.2f} V，出现 {off(empty)} 次欠压关断。"
        f"双向阶跃在 ±5% 设计对照带内。T1 绕组热点从细网格 {t['worst_K']:.3f} K 升至局部加密 {peak:.3f} K，超出 40 K 工程线 {peak-40:.3f} K。暂不签发。",
        conditions=f"统一模型 {model[:12]} 覆盖 15 组基础工况。共 {observed}/{planned} 组验证记录，含边界、故障、诊断与候选。"
        f"联合软件的 1 项汇总超限由 {wrong} 条数值、{trend} 条趋势差异组成，另有 {eq['pending']} 条待补。{len(audit['bench']['missing'])} 个采集点待实测，正式启动和动态限值待确认。")
    sec['decision']['evidence']+=['模型锁','核查明细','验证计划','验证包','待闭环清单']
    sec['requirements']['rows']+=[
        ['空载与保护','U1 VCC、控制器启停、J2','空载、掉电、短路、预偏等 12 个场景','故障允许状态及恢复时限待定','虚拟故障复查'],
        ['容差与工艺','BOM、回填矩阵和额定负载','单变量、联合边界和成对分层抽样','器件沿用原降额值，抽样不推断良率','冻结计划'],
        ['效率与 EMI','输入电流、开关节点','仅记录与定位','不设效率门槛，EMC 按应用待验证','工程范围']]
    sec['requirements']['evidence']+=['验证计划']
    dr=sec['design']['rows']
    dr[1][2:4]=[f"{r['R1_avg_W']:.3f} W/颗" for r in full]
    dr[2][2:4]=[f"{r['C22_rms_A']:.3f} A RMS" for r in full]
    dr[5][4]='所有板级基准工况共用同一组 L 与 K。通用模型单列于附录 A。'
    dr[6][0]='回填后满载'
    dr[6][2:4]=[f"{x['output_last5_V'][0]:.3f}–{x['output_last5_V'][1]:.3f} V" for x in full]
    dr[7][2:4]=[f"{x['Kc']:.3f}" for x in full]
    dr[8][2:4]=[f"{x['clamp_mean_V']:.2f} / {x['reflected_plateau_V']:.2f}" for x in full]
    dr.append(['T1 副边 RMS','直接积分 I(VTS)',*[f"{val('Tap-'+str(v))['Isec_rms_A']:.3f} A" for v in LINE],'与原计算有效值逐绕组取较大者计算热态铜损'])
    sec['design']['evidence']+=['模型锁','热源']
    sec['layout']['evidence'].append('图板复验')
    sec['layout']['conditions']+=' 本轮在相同板卡摘要下重新填铜检查，包含警告和排除项，图板原件未改。'
    sec['electrical'].update(summary=f"额定冷启动 Q1 漏源峰值 {cold[0]['VDS_window_V']:.2f} / {cold[1]['VDS_window_V']:.2f} V。"
              f"J2 峰值 {cold[0]['output_V'][1]:.2f} / {cold[1]['output_V'][1]:.2f} V，启动过冲待定限。",
        conditions='三端口磁件、PCB 分段寄生、实装 78 kΩ / 15 nF 与 C22。输入 20 ms 上升，J2 额定电阻。启动按全窗、阶跃按命令后 60 ms 取应力。'
              'VGS 首次超过 3 V 标记起振，D4 供电接管按连续 5 ms 电荷平衡及驱动周期判别。启动与故障不并入稳态纹波。',rows=[])
    sec['electrical']['evidence']=[k for k in NOMINAL if not k.lower().startswith('fra')]+['高线空载','全部工况']
    retained=[]
    for x in data['checks']:
        src=x.get('evidence');cid=x['id'];chapter=x['section']
        if src in ('field252','field442'):continue
        if chapter=='electrical':
            if src.startswith('应力-'):src=x['evidence']='cold'+src[-3:]
            v=values[src]
            if cid=='VDS':x['value']=v['VDS_window_V']
            elif cid=='VGS':x['value']=v['gate_V'][1]
            elif cid=='D3':x['value']=v['D3_window_V']
            elif cid=='J2纹波':x['value']=v['output_last5_V'][1]-v['output_last5_V'][0]
            elif cid=='启动峰值':x['value']=v['output_V'][1]
            else:x['value']=v[cid]
            if cid=='VDS':
                sec[chapter]['rows'].append(['Q1 漏源 / D3 反压',x['case']+'，'+x['window'],
                   f"{v['VDS_window_V']:.2f} / {v['D3_window_V']:.2f} V",'807.5 / 1020 V',
                   f"{807.5-v['VDS_window_V']:.2f} / {1020-v['D3_window_V']:.2f} V"])
            elif cid=='启动峰值':sec[chapter]['rows'].append(['J2 启动峰值',x['case'],f"{x['value']:.2f} V",'产品限值待定','仅记录'])
            elif cid.endswith('_V'):sec[chapter]['rows'].append([x['item'],x['case'],f"{x['value']:.3f} V",f"{x['maximum']:g} V",f"{x['maximum']-x['value']:.2f} V"])
        elif chapter=='step':x['value']=values[src]['output_V']
        elif chapter=='heat':
            case=x['case']
            if cid.startswith('T1-'):
                _,probe,mode=cid.split('-')
                key=('Vinmin' if '252' in case else 'Vinmax')+'_h'+case.split('h=')[1][0]
                x['value']=hot['results'][mode]['cases'][key]['measurements'][probe]['rise_K']
            else:x['value']=therm['cases'][case]['ratings'][cid.split('-')[1]]['rise_K']
        retained.append(x)
    data['checks']=retained

    for v,label in ((252,'low'),(442,'high')):
        key='cold'+str(v)
        x=values[key]
        mat=wave(key,'startup.csv',[2,3,4],750)
        t0=x['first_gate_s']*1000
        check(x['takeover_s'] is not None,'no takeover '+key)
        reference=OUTPUT/'核查/辅助接管'/key/'电荷核对.json'
        pickup=x['takeover_s']
        if reference.exists():
            replay=read(reference)
            check(replay['original_sha256']==sha(RUNS/key/'result.json') and replay['verified_s'] is not None,key+' replay')
            pickup=replay['verified_s']
            add(key+'电流复验',reference)
            sec['electrical']['evidence'].append(key+'电流复验')
        else:check(preview,'missing auxiliary supply replay')
        data['plots']['electrical'][label].update(time_ms=(mat[:,0]*1000).tolist(),bus_V=mat[:,1].tolist(),
            output_V=mat[:,2].tolist(),vcc_V=mat[:,3].tolist(),gate_V=mat[:,4].tolist(),
            zoom_ms=[t0-12,min(t0+85,mat[-1,0]*1000)],first_drive_ms=t0,takeover_ms=pickup*1000,
            evidence=key+'波形',point='J2 与 U1，辅助接管按 VCC 各支路电荷平衡')
        add(key+'波形',RUNS/key/'startup.csv')
        add(key+'事件',RUNS/key/'启动事件.json')
        sec['electrical']['evidence'].append(key+'事件')
        for direction in ('up','down'):
            name=str(v)+direction
            a=wave(name,'wave.csv',[2,5],650)
            plot=data['plots']['step'][label+'_'+direction]
            time=a[:,0]-values[name]['command_s']
            output=a[:,2]
            check(np.allclose([output[time>=0].min(),output[time>=0].max()],values[name]['output_V'],atol=1.e-5),'step extrema '+name)
            plot.update(time_ms=(time*1e3).tolist(),load=a[:,5].tolist(),voltage_V=output.tolist(),evidence=name+'波形')
            add(name+'波形',RUNS/name/'wave.csv')
        tag='-refined' if v==442 else ''
        name=f'fra{v}-full'+tag
        fr,hf=values[name],values[f'fra{v}-half'+tag]
        op=values[f'FRA工作点-{v}']
        freq=np.log(fr['f']);test=np.log(hf['f'])
        db=max(abs(np.array(hf['db'])-np.interp(test,freq,fr['db'])))
        phase=max(abs((np.array(hf['phase'])-np.interp(test,freq,fr['phase'])+180)%360-180))
        data['plots']['fra'][label].update(frequency_Hz=fr['f'],gain_dB=fr['db'],phase_deg=fr['phase'],
            verification=f'半幅 {hf["fc"]:.2f} Hz，公共频点最大差 {db:.3f} dB、{phase:.3f}°')
        lookup={'FC':fr['fc'],'PM':fr['pm'],'半幅增益差':float(db),'半幅相位差':float(phase),
                '周期波动':op['period_span_pct'],'实际驱动':op['confirmed_power_cycles']/op['cycles'],
                'FRA无故障':op['fault_peak'],'FRA频带':fr['f'][-1]/op['minimum_switching_frequency_Hz'],'COMP':op['COMP_range_V']}
        for ch in data['checks']:
            if ch['section']=='fra' and ch['case'].startswith(str(v)):ch['value']=lookup[ch['id']]
    sec['step']['evidence']=[f'{v}{direct}波形' for v in LINE for direct in ('up','down')]
    sec['step']['summary']='单次电导阶跃。加载和卸载在命令后 60 ms 全窗的输出为 %.3f–%.3f V。'%(recorded['DYNAMIC']['low'],recorded['DYNAMIC']['high'])
    sec['step']['conditions']='每个工况在 25 ms 时按 1 µs 边沿改变一次电导。输出纹波不表示反复切载。57–63 V 仅作设计对照，产品动态指标待定。'
    sec['fra']['summary']='252 / 442 V 满载主扫 %.2f / %.2f Hz，最小相位裕度 %.2f°。'%(
                   values['fra252-full']['fc'],values['fra442-full-refined']['fc'],min(values['fra252-full']['pm'],values['fra442-full-refined']['pm']))
    envelope=recorded['SENS-FC']
    sec['fra']['conditions']+=f" 实际硬件的标称模型与边界试算分开。已完成的光耦、电容、温度与负载敏感性扫频为 {envelope['low']:.1f}–{envelope['high']:.1f} Hz，含工程假设。扩频诊断不用于原频带合格判定。"
    sec['fra']['evidence']+=['包络与裕量','核查明细']
    sec['electrical']['rows']+=[
        ['空载高线','4.4 s，J2 不接外载',f"峰值 {empty['output_V'][1]:.2f} V",'保护与恢复要求待定',f"{off(empty)} 次欠压关断"],
        ['欠压时禁用 COMP 源','仅对照功能模型，观察 3.2 s',f"峰值 {uvlo['output_V'][1]:.2f} V，关断 {off(uvlo)} 次",
          f"原模型第二次开启 {empty['uvlo_edges'][2]['time_s']:.4f} s",f"改后 {uvlo['uvlo_edges'][2]['time_s']:.4f} s，须校准"],
        ['低线辅助断供','20 ms 断供，160 ms 恢复',f"再开启 {reenabled(recover)*1000:.2f} ms",
          '恢复时限待定',f"延长至 830 ms，末 5 ms 为 {recover['output_last5_V'][0]:.2f}–{recover['output_last5_V'][1]:.2f} V"],
        ['高线 0.3 Ω 并联','持续 6 ms，恢复额定支路',f"支路瞬态峰值 {val('F04-F05-442')['fault_branch_A'][1]:.1f} A",'非实物或整流管额定值','需加入外部阻抗与 SOA'],
        ['单参数与组合筛查','满载热态预偏置，非零初值',f"Q1 最大 {recorded['WCCA-VDS']['high']:.2f} V",'807.5 V',f"{recorded['WCCA-VDS']['margin']:.2f} V"],
        ['分层样本','双端配对，探索性',f"已取 {recorded['LHS-VDS']['n']} 条，Q1 最大 {recorded['LHS-VDS']['high']:.2f} V",'807.5 V','不代表良率']]
    if 'BOOT-VDS' in recorded:
        sec['electrical']['rows'].append(['通电容差','C10、启动串与开启、关断阈值',f"Q1 最大 {recorded['BOOT-VDS']['high']:.2f} V",'807.5 V',f"{recorded['BOOT-VDS']['margin']:.2f} V"])
    sec['electrical']['evidence']+=['欠压诊断','供电恢复','两次掉电']
    band=brown['back_in_5pct_ms']
    elapsed='未保持在诊断带内' if band is None else f"恢复起点后 {band-(brown['restore_s']-brown['command_s'])*1000:.2f} ms 起保持在诊断带内"
    sec['electrical']['rows'].append(['高线两次掉电','18 与 198 ms 掉电，第二次恢复起点 368 ms',
        f"第二次恢复后 J2 峰值 {brown['post_restore_V'][1]:.3f} V",'57–63 V 只作观察',
        f"{elapsed}，观察至 {1000*brown['window_s'][1]:.0f} ms，限值待定"])
    sec['electrical']['conditions']+=' 额定启动及四组通电容差另录 R19、R23、IC、D9 和储能电容电流。用首个满足条件的 5 ms 窗口终点标记接管，不能据此判长期稳定。'
    sec['heat']['summary']=f"不利组合下，加密网格中 T1 内层最高 {recorded['refined-inner']['high']:.3f} K，全线包最高 {peak:.3f} K，气隙下沿 {recorded['refined-gap_lower']['high']:.3f} K，上沿 {recorded['refined-gap_upper']['high']:.3f} K。"
    sec['heat']['conditions']+=f" 本次回填三个绕组的有效值并保留原热源下限。图示对应原细网格。另在下端线包局部加密，沿用父单元体热源和同一裸板界面温度。不同网格下同一指标取最大值核查。粗细网格相差 {t['mesh_change_K']:.3f} K，不作为误差上界。"
    sec['heat']['evidence'].append('局部加密')
    field=OUTPUT/'核查/T1内部热点/同面温场/截面数据.json'
    if field.is_file():
        cuts=read(field)
        check(cuts['reference_sha256']==sha(refpath) and cuts['anchors']['all_windings']['bodies']==[6],'温场剖面基准')
        label=cuts['materials']['6']
        sec['heat']['conditions']+=f" 三维全绕组热点在{label}，靠近 P_D.T1。最内层原边另取 P_A。验证明细第 06 页可在相同剖面比较两种工艺，读数取三维节点，色图只供定位。"
        sec['heat']['evidence']+=['验证明细']
    rows=[]
    for case,rec in therm['cases'].items():
        if case.endswith('h5'):
            for name in ('Q1','D3','D7','R1','R2'):
                rise=rec['ratings'][name]['rise_K']
                rows.append([case+' · '+name,f"{rec['losses_W'][name]:.3f}",f'{40+rise:.2f}',f'{rise:.2f}',f'{40-rise:.2f}'])
        for mode,caption in [('nominal','标称'),('adverse','不利组合')]:
            x=hot['results'][mode]['cases'][case]
            label=('252' if case.startswith('Vinmin') else '442')+' V · h='+case[-1]+' · '+caption
            for k,alias in [('inner','最内层原边'),('gap_lower','气隙下沿'),('gap_upper','气隙上沿'),('all_windings','全部绕组')]:
                rise=x['measurements'][k]['rise_K']
                if mode=='nominal' or case==wt[k]['case']:
                    rows.append([label+' · '+alias,f"{x['loss_W']:.3f}",f'{40+rise:.2f}',f'{rise:.2f}',f'{40-rise:.2f}'])
    for key,c in refhot['cases']['adverse']['cases'].items():
        line='252 V' if key.startswith('Vinmin') else '442 V'
        for measure,caption in [('all_windings','全部绕组'),('inner','线包内层'),('gap_lower','气隙下沿'),('gap_upper','气隙上沿')]:
            v=c['measurements'][measure]['rise_K']
            check(v==max(m['cases']['adverse']['cases'][key]['measurements'][measure]['rise_K'] for _,m in refinement),'加密包络变化')
            tag=f"{line} · h={key[-1]} · 局部加密 {caption}"
            rows.append([tag,f"{c['loss_W']:.3f}",f'{40+v:.3f}',f'{v:.3f}',f'{40-v:.3f}'])
            data['checks'].append(dict(id='T1-refined-'+measure,section='heat',item='T1 加密复核 · '+caption,
                case=tag,level='板级',use='正式判据',point=caption+'最高节点',window='92 W 满载不利工艺稳态',unit='K',
                source='相对环境温升工程线',value=v,minimum=None,maximum=40.,evidence='局部加密',
                next='更改浸渍与接触工艺后重新冻结，进行同批试片和内部热点验证' if v>40 else ''))
    sec['heat']['rows']=rows
    sec['heat']['evidence'].append('热工艺比较')
    sec['iteration']['rows']=sec['iteration']['rows'][:3]
    sec['iteration']['rows'][2][4]=f'D7 最高温升 {d7:.2f} K，需实测'
    sec['iteration']['summary']='原板缩板记录与本轮模型、工艺和候选电路分列。未获实装验证的更改未写入 r10 图板。'
    sec['iteration']['conditions']+=' 三端口矩阵用于全部板级基准工况，候选器件只存在于仿真网表。'
    sec['iteration']['rows']+=[
        ['统一回填','旧冷启动使用简化磁件','核对网表和端口矩阵','保持原实装值，采用 1.20 倍漏感裕量',f"高线冷启动 Q1 {values['cold442']['VDS_window_V']:.2f} V，余量 {807.5-values['cold442']['VDS_window_V']:.2f} V",'模型锁、15 组基线'],
        ['高线空载','J2 峰值 %.2f V'%empty['output_V'][1],'VCC 降至关断阈值，回充后重启','C15 从 120 nF 降至 15 nF 的试算',f"峰值 {val('AW-15')['output_V'][1]:.2f} V，仍有欠压关断",'原补偿不变，保留失败'],
        ['启动前馈候选','关断后等待启动串回充','正斜率期间向 TL_REF 注入电流','68 nF、100 kΩ、4.7 kΩ 和二极管支路',
          f"高线原窗峰值 {trial['output_V'][1]:.2f} V，末窗 VCC 最低 {trial['VCC_last5_V'][0]:.2f} V",'延长窗口、阈值与动态回归见验证明细，未采用'],
        ['线包工艺',f"浸渍不足 {hot['original_dry_worst']['rise_K']:.2f} K，现行工艺下限加密后 {peak:.3f} K",'层间热阻和局部离散使热点处于临界状态',
          '等效导热系数试算 0.20 W/(m·K)，保持原接触条件',f"局部加密最高 {proposed:.3f} K，仍需同批试片确认",'热工艺比较、三维 P1 热模型'],
        ['模型一致性',f"原软件对照未达标 {eq['failed']} 项",'实装钳位、局部旁路、控制器供电与辅助绕组负载不同','逐项替换钳位、矩阵与输入支路','原计算与通用网表结果保留，不以板级合格抵扣','附录 A 与模型对照']]
    sec['iteration']['evidence']+=['高线空载','候选启动','热工艺比较']
    if len(comparisons)==len(new):
        for i,name,reason,change in [(0,'原板空载','辅助支路供电不足风险','保持 r10 原板'),
                                   (2,'第一轮前馈','限制输出正向斜率','68 nF 前馈，R23 保留 22 Ω'),
                                   (4,'第二轮前馈','改善接管和供电余量','100 nF 前馈，R23 取 10 Ω'),
                                   (6,'附加负担','检查模型运行电流敏感性','第二轮核心支路 5 mA，另计驱动与 COMP')]:
            lo,hi=[comparisons[k] for k in new[i:i+2]]
            sec['iteration']['rows'].append([name,'252 / 442 V，空载，C10 为 80 µF',reason,change,
                f"J2 峰值 {lo['output_V'][1]:.2f} / {hi['output_V'][1]:.2f} V。欠压关断 {off(lo)} / {off(hi)} 次。",
                f"末 5 ms 最低 VCC {lo['VCC_last5_V'][0]:.3f} / {hi['VCC_last5_V'][0]:.3f} V。未采纳。"])
        sec['iteration']['evidence']+=list(new)
        sec['iteration']['conditions']+=' 追加空载对照按 14.0 / 10.3 V 开关阈值，迟滞 3.7 V。早期 12.5 / 10.3 V 组合低于器件的 3.65 V 最小迟滞，仅作额外压力试算。'
    if all((RUNS/f'C100-R10-{v}-{kind}/result.json').exists() for v in LINE for kind in ('fra','half','up','down','rated')):
        pair=[val(f'C100-R10-{v}-fra') for v in LINE]
        steps=[val(f'C100-R10-{v}-{sense}')['output_V'] for v in LINE for sense in ('up','down')]
        sec['iteration']['rows'].append(['第二轮回归','标称满载、双向阶跃','复查反馈和动态是否退化','双端口主扫与半幅复验，冷启动与加载卸载',
            f"主扫 {pair[0]['fc']:.1f} / {pair[1]['fc']:.1f} Hz，最小相位裕量 {min(x['pm'] for x in pair):.2f}°。",
            f"双向阶跃 {min(x[0] for x in steps):.3f}–{max(x[1] for x in steps):.3f} V。器件及实装未验证。"])
    sec['fabrication']['evidence']+=['样机待测','预测对照']
    sec['fabrication']['rows'].append(['校准与验证','拟合与留出样机独立',f"{len(audit['bench']['missing'])} 条待采集。未回填实测。",'核对样机、仪器、测点、时窗和原件摘要，登记复核后重新封包'])
    sec['sources']['evidence']+=['图板复验','验证包','核查明细','首轮范围','复验范围','同窗范围','范围变更','待闭环清单']
    if '验证明细' in data['evidence']:sec['sources']['evidence'].append('验证明细')
    sec['joint']['evidence']+=['核查明细']
    sec['joint']['conditions']+=' 本版重新导出同次计算软件原生 HTML，嵌入全矩阵回填后的板级主扫与半幅曲线。'
    for v in LINE:
        f=OUTPUT/f'核查/边沿分解/{v}/核对.json'
        if f.is_file():
            diag=read(f)
            ident=f'边沿分解-{v}'
            add(ident,f)
            sec['joint']['evidence'].append(ident)
            if v==442:
                fraction=diag['measurement']['C_O2B']['windows']['250']
                sec['joint']['conditions']+=f" 442 V 原通用网表另做无压缩复核，驱动上升和下降沿前后各 250 ns 合计占 {100*fraction['time_frac']:.2f}% 时长，包含辅助小电容 C_O2B 交流电流平方积分的 {100*fraction['square_frac']:.2f}%。未据此删去尖峰或修订原生结果。"
        else:check(preview,'missing supplementary edge evidence')
    for k,label in [('Long-C100-442','第二轮同窗'),('Long-uvlo-442','控制器同窗')]:
        if not (RUNS/k/'result.json').is_file():
            check(preview,'missing long window '+k)
            continue
        add(label,RUNS/k/'result.json')
        sec['iteration']['evidence'].append(label)
        value=val(k)
        if k=='Long-C100-442':
            sec['decision']['summary']+=f" 同样观察 4.4 s，100 nF 有向前馈、R23 取 10 Ω 的候选峰值 {value['output_V'][1]:.2f} V，欠压关断 {off(value)} 次。尚未装板。"
            sec['decision']['evidence'].append(label)
        sec['iteration']['rows'].append([label,'442 V，空载，4.4 s 标称参数','与原板同一启动斜率和观察终点',
                 '仅更改前馈与辅助串阻' if k=='Long-C100-442' else '仅在欠压期间禁用 COMP 源',
                 f"峰值 {value['output_V'][1]:.2f} V，欠压关断 {off(value)} 次",
                 f"末窗 VCC 最低 {value['VCC_last5_V'][0]:.3f} V，仅作验证"])
    for chapter in sec.values():
        for k in ['summary','conditions']:chapter[k]=chapter.get(k,'').replace('；','。')
        chapter['rows']=[[x.replace('；','，') if isinstance(x,str) else x for x in row] for row in chapter.get('rows',[])]
    # No template or archived image substitution. Build every slot from bound source data.
    FixedFigures(guide['report_format'],data,evidence_paths(root,data)).freeze(root)
    source=root/'报告输入.json'
    write(source,data)
    save=root/'全流程报告'/report_name(dict(project_name=data['project'],code=code))
    save.parent.mkdir(exist_ok=True)
    result=render_file(guide,source,save)
    result.pop('file',None)
    check(result==verify_html(save.read_text('utf-8-sig'),guide,BOARD,code),'HTML verification')
    check(result['status']=='工程评审稿' and not result['complete'] and result['qualification']['model_id']==model,'report gate')
    write(root/'报告核查.json',result)
    print(save,save.stat().st_size,result['counts'],'open',len(result['gaps']),'bound',len(data['evidence']))
if __name__=='__main__':
    arg=argparse.ArgumentParser()
    arg.add_argument('--preview',action='store_true')
    make(arg.parse_args().preview)
