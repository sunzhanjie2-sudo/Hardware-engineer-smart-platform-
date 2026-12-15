"""Assemble and audit the QR92 study. --preview keeps missing cases visible and never registers them."""
from __future__ import annotations
import argparse, csv, io, math, sys, shutil, hashlib, os
from pathlib import Path
from collections import Counter, defaultdict
from drive import (PLATFORM,OUTPUT,INPUT,RUNS,LOCK,BOARD,freeze,prepare,get_cases,read,write,sha,check,bound)
sys.path.insert(0,str(PLATFORM))
import power_qualification as qa
import power_bench
import power_scope
import charge
import power_review
import edge_audit
from power_workflow import save_text

GROUPS=('nominal','meter','loop','robust','screen','lhs','faults','hold','idle','restart','soft','anticipate','ramp','regress','boot','supply','matched','recheck','follow')
EXTRA=('baseline','boundary','sample','fault','diagnostic','candidate')
GPS='r10 需求与工程降额'
ZONE='60 V ±5% 设计对照，产品动态限值待定'
LINE={252:'Vinmin',442:'Vinmax'}
NOM_ALIAS={'cold252':'低线启动','cold442':'高线启动','cold442-Rplus5':'高线 RCD 电阻 +5% 启动',
           'full252':'低线满载','full442':'高线满载','252up':'低线加载','252down':'低线卸载','442up':'高线加载','442down':'高线卸载'}

def num(x,unit,**kw):return dict(unit=unit,value=x,**kw)

def relative_error(x,y):
    return None if not y else (x-y)/abs(y)*100

def label(key,s):
    return s.get('description') or NOM_ALIAS.get(key) or ('偏置检查' if key.startswith('FRA') else '满载环路扫频')+' '+key

def case_domain(group,key,s):
    if group=='follow':return 'fault',('diagnostic' if s.get('uvlo_test') else 'candidate')
    if group=='nominal':
        if key.startswith('cold'):return 'startup','baseline'
        if key.startswith('full'):return 'steady','baseline'
        if key.endswith(('up','down')):return 'step','baseline'
        return 'loop','baseline'
    if group=='meter':return 'steady','diagnostic'
    if group in ('loop','robust'):return 'loop','boundary' if not key.startswith('Wide') else 'diagnostic'
    if group=='screen':return 'tolerance','boundary'
    if group=='lhs':return 'tolerance','sample'
    if group=='faults' or group=='hold':return 'fault','fault'
    if group in ('restart','idle'):return 'fault',('diagnostic' if s.get('uvlo_test') else 'fault')
    if group=='boot' and not s.get('candidate'):return 'startup','boundary'
    if group=='matched' and not s.get('candidate'):return 'fault','fault'
    if s.get('family')=='loop':return 'loop','candidate'
    if s.get('family')=='step':return 'step','candidate'
    return 'startup','candidate'

def metrics(v):
    out={}
    for k,x in v.items():
        if k.endswith(('_V','_A','_s','_ms','_us','_W','_kHz','_mA','_Hz')):unit=k.rsplit('_',1)[1]
        elif k in ('fc','pm','gm_db','period_span_pct','Kc','uvlo_edge_count','switches_last','switches_post_restore','fault_peak'):
            unit={'fc':'Hz','pm':'°','gm_db':'dB','period_span_pct':'%','Kc':'1','fault_peak':'V'}.get(k,'次')
        else:continue
        if isinstance(x,list) and len(x)!=2:continue
        out[k]=num(x,unit,native=k)
    if 'uvlo_edges' in v:
        check(len(v['uvlo_edges'])==v['uvlo_edge_count'],'truncated UVLO events')
        out['dropouts']=num(sum(int(not e['active']) for e in v['uvlo_edges']),'次')
        out['peak_port']=num(v['output_V'][1],'V')
    if 'VGS_all_V' in v:
        out['gate_abs']=num(max(map(abs,v['VGS_all_V'])),'V')
        out['ripple']=num(v['output_last5_V'][1]-v['output_last5_V'][0],'V')
        out['peak_port']=num(v['output_V'][1],'V')
        out['last_mid']=num(sum(v['output_last5_V'])/2,'V')
        out['vcc_late_min']=num(v['VCC_last5_V'][0],'V')
    if 'crossings' in v:out['cross_count']=num(len(v['crossings']),'次')
    if 'confirmed_power_cycles' in v:out['confirmed']=num(v['confirmed_power_cycles']/v['cycles'],'比例')
    return out

class Study:
    def __init__(self,preview):
        self.preview=preview
        self.lock=freeze()
        self.dest=PLATFORM/'.build/v3-qr92/check' if preview else OUTPUT
        self.dest.mkdir(exist_ok=True,parents=True)
        self.source=Path(os.getenv('QR92_PROOF_DIR',PLATFORM/'.build/v3-qr92/proof')).resolve()
        check(self.source.is_relative_to((PLATFORM/'.build/v3-qr92').resolve()) and self.source.name=='proof','invalid evidence staging')
        self.source.mkdir(exist_ok=True,parents=True)
        self.keys=set()
        self.plan=read(OUTPUT/'冻结/登记规格.json')
        check(self.plan['board_sha256']==BOARD and self.plan['revision']=='r10','CLI revision snapshot')
        self.plan['model_id']=self.lock['model_id']
        self.plan['package']['path']='验证证据.zip'
        self.link(LOCK,'model.json')
        for e in self.lock['reference'].values():
            check(sha(bound(INPUT,e['path']))==e['sha256'],e['path'])
            self.link(INPUT/e['path'],e['path'])
        self.groups=defaultdict(list)
        self.values={};self.by_id={};self.lookup={}
        self.src_hash={}
        for p in [*Path(__file__).resolve().parent.glob('*.py'),*Path(__file__).resolve().parent.glob('*.html'),*(OUTPUT/'复算').glob('历史/*.py')]:
            self.src_hash[sha(p)]=self.link(p,'复算程序/'+p.name)
        for p in (OUTPUT/'复算').glob('*.py'):
            self.link(p,'热场程序/'+p.name)
        for f in ('power_qualification.py','power_bench.py','power_scope.py','power_review.py'):
            self.link(PLATFORM/f,'平台程序/'+f)
        guide=Path(__file__).with_name('README.md')
        if guide.is_file():self.link(guide,'复算程序/README.md')

    def link(self,path,name=None):
        path=Path(path).resolve()
        name=name or path.relative_to(OUTPUT).as_posix()
        qa.member(name)
        dst=self.source/name
        check(dst.resolve().is_relative_to(self.source.resolve()) and path.is_file(),name)
        h=sha(path)
        if name in self.keys:check(sha(dst)==h,'conflicting '+name)
        elif not dst.exists() or sha(dst)!=h:
            dst.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(path,dst)
        self.keys.add(name)
        return name

    def add(self,key,domain,role,title,delta,obs,inputs,lt=None,option=None):
        check(key not in self.by_id,key)
        path='记录/'+key+'.json' if obs is not None else ''
        c=dict(id=key,domain=domain,role=role,title=title,delta=delta,record=path)
        if option:c['option']=option
        self.plan['cases'].append(c);self.by_id[key]=c
        if obs is None:return
        doc=dict(case_id=key,board_sha256=BOARD,model_id=self.lock['model_id'],delta=delta,
                 inputs={n:sha(self.source/n) for n in inputs},metrics=obs)
        if lt:doc['ltspice']=lt
        write(self.source/path,doc)
        self.keys.add(path)
        self.lookup[key]=obs

    def rule(self,ident,title,names,metric,unit,low=None,high=None,policy='limit',src=GPS,**extra):
        if names:
            self.plan['rules'].append(dict(id=ident,label=title,cases=list(names),metric=metric,unit=unit,
                source=src,policy=policy,min=low,max=high,**extra))

    def action(self,domain,issue,todo):
        self.plan['actions'].append(dict(domain=domain,issue=issue,next=todo))

    def native(self):
        for group in GROUPS:
            for spec in get_cases(group):
                key=spec['key']
                folder=RUNS/key
                self.groups[group].append(key)
                domain,role=case_domain(group,key,spec)
                delta={k:x for k,x in spec.items() if k!='key'}
                file=folder/'result.json'
                option=spec.get('candidate')
                if not file.exists():
                    check(self.preview,'missing '+key)
                    self.add(key,domain,role,label(key,spec),delta,None,[],option=option)
                    continue
                # Reconstruct the exact authorized perturbation before admitting a result.
                _,case=prepare(spec,self.lock)
                src=read(file)
                check(all(src[k]==p for k,p in case.items()),key+' input change')
                check(src['reducer_sha256'] in self.src_hash,key+' lost reducer')
                native=self.link(file)
                for n in [*case['inputs'],*src['derived'],'case.json','solve.json','Flyback.log']:
                    self.link(folder/n)
                if (folder/'normal-attempt.log').exists():self.link(folder/'normal-attempt.log')
                v=src['values']
                self.values[key]=v
                proof=[native,self.src_hash[src['reducer_sha256']]]
                obs=metrics(v)
                if key in charge.IDS:
                    folder2=charge.ROOT/key
                    replay=folder2/'电荷核对.json'
                    if replay.is_file():
                        extra=charge.verified(key)
                        proof.extend([self.link(replay),self.src_hash[extra['replay_sha256']]])
                        proof.extend(self.link(folder2/k) for k in extra['files'])
                        obs['takeover_328k_s']=obs['takeover_s']
                        obs['takeover_s']=num(extra['verified_s'],'s')
                        obs['kcl_error_A']=num(extra['max_KCL_error_A'],'A')
                    else:check(self.preview,'missing VCC replay '+key)
                self.add(key,domain,role,label(key,spec),delta,obs,proof,native,option)
        self.plan['experiments']=[dict(group=g,cases=keys) for g,keys in self.groups.items()]

    def domains(self):
        lock=self.lock
        sig=self.link(OUTPUT/'冻结/登记规格.json')
        self.add('REQ','requirements','baseline','同版已登记规格',{},dict(count=num(len(self.plan['requirements']),'项')),[sig])
        self.rule('coverage','登记要求数',['REQ'],'count','项',10,10,src='平台板次 9 规格快照')
        net=self.lock['mounted_SI']
        self.add('PARTS','design','baseline','实装电阻与局部旁路',{},dict(R=num(net['R1']+net['R2'],'Ω'),
             C=num(net['C3']*1e9,'nF'),bypass=num(net['C22']*1e9,'nF')),['model.json',lock['reference']['BOM']['path']])
        for name,title,goal,u in [('R','RCD 串联总阻值',78000,'Ω'),('C','钳位电容',15,'nF'),('bypass','C22',22,'nF')]:
            self.rule('PART-'+name,title,['PARTS'],name,u,goal-1e-9,goal+1e-9,src='装配 BOM 数值核对，容差另扫')
        self.add('LOCK','model','baseline','电磁与 PCB 回填锁',{},dict(count=num(len(lock['templates']),'组'),
                Lshort=num(lock['Lshort_H']*1e6,'µH'),ratio=num(lock['margin_factor'],'倍')),['model.json'])
        self.rule('nominal-coverage','冻结的基础工况数',['LOCK'],'count','组',len(self.groups['nominal']),len(self.groups['nominal']))
        self.rule('mag-factor','场解漏感采用系数',['LOCK'],'ratio','倍',1.2,1.2)
        audit=read(OUTPUT/'核查/同版图板复核.json')
        seen={k:n for group in audit['checks'].values() for k,n in group['groups'].items()}
        seen['ignored']=sum(len(g['ignored']) for g in audit['checks'].values())
        geom=read(INPUT/'核查/几何核查.json')
        self.add('CAD','layout','baseline','同版全严重级检查及四层铜边',{},dict(
              **{k:num(n,'项') for k,n in seen.items()},clearance=num(min(geom['layer_isolation_mm'].values()),'mm')),
              [self.link(OUTPUT/'核查'/s) for s in ['同版图板复核.json','DRC.json','ERC.json']]+[lock['reference']['板框与间距']['path']])
        for k in ('drc','erc','parity','unconnected','ignored'):
            self.rule('CAD-'+k,k,['CAD'],k,'项',high=0,code='QR-'+k.upper())
        self.rule('ISO','最小初次级铜边间距',['CAD'],'clearance','mm',low=8)
        self.add('DFM','manufacturing','baseline','装配孔与引脚复核',{},dict(area=num(math.prod(geom['new_size_mm']),'mm²')),
               [self.link(INPUT/'核查/布局边界与装配复核.json','图板/装配.json'),lock['reference']['板框与间距']['path']])
        self.rule('area','板框投影',['DFM'],'area','mm²',policy='observe')
        self.action('manufacturing','J1 孔径及装配工具空间、浮置金属绝缘和散热压接待确认','由板厂与装配方复核，并按适用标准确认安装条件和绝缘试验')
        self.action('requirements','四项继承的图板检查测点文案仍含旧版编号','保留原登记，以本轮 r10 图板摘要和 KiCad 记录复核，评审后统一修订')
        self.action('design','磁件采用线性矩阵，未取得大信号饱和和实物气隙证据','核对原型的电感、漏感、偏磁与热态波形，旧板处置不跨版沿用')

    def electric(self):
        def select(dom=None,roles=(),groups=()):
            return [k for k,c in self.by_id.items() if (not dom or c['domain']==dom) and
                    (not roles or c['role'] in roles) and (not groups or any(k in self.groups[g] for g in groups))]
        def limits(tag,names,policy='limit'):
            for m,code,title,maximum in [('VDS_window_V','VDS','Q1 漏源',807.5),('gate_abs','GATE','Q1 栅源绝对值',17),
                    ('D3_reverse_V','D3','D3 全记录反压',1020),('D2_V','D2','D2 反压',850),('D4_V','D4','D4 反压',170),
                    ('D9_V','D9','VCC 钳位管反压',18),('C22_V','C22','C22 端电压',1000),('CS_V','CS','控制器 CS 脚峰值',1.85),
                    ('D1_V','D1','输入防反反压',510),('D5_V','D5','输出防反反压',85),
                    ('either_resistor_peak_worst_mismatch_bound_V','RCD','单颗放电电阻电压上界',500)]:
                self.rule(tag+'-'+code,title,names,m,'V',high=maximum,policy=policy)
        cold=select('startup',('baseline',));full=select('steady',('baseline',));step=select('step',('baseline',))
        tol=self.groups['screen'];lhs=self.groups['lhs'];boot=select('startup',('boundary',))
        for tag,keys in [('START',cold),('FULL',full),('STEP',step),('WCCA',tol),('LHS',lhs),('BOOT',boot)]:
            limits(tag,keys)
        for tag,keys in [('RATED',cold+full),('SCREEN',tol+lhs+boot)]:
            self.rule(tag+'-PP','端口末 5 ms 峰峰值',keys,'ripple','V',high=.6)
            self.rule(tag+'-STEADY','稳态 60 V 对照',keys,'output_last5_V','V',57,63,'compare',ZONE)
        for tag,names in [('NOM',cold),('WCCA',boot)]:
            self.rule(tag+'-START-T','首个栅极驱动',names,'first_gate_s','s',policy='observe')
            self.rule(tag+'-TAKEOVER','辅助电流 5 ms 接管窗结束',names,'takeover_s','s',policy='observe')
            self.rule(tag+'-OUTPUT','启动端口峰值',names,'peak_port','V',policy='pending',src='尚无正式启动过冲限值')
        self.rule('START-UV','起动后欠压关断次数',boot,'dropouts','次',high=0,policy='compare',src='额定自供诊断')
        self.rule('DYNAMIC','命令后 60 ms 端口范围',step,'output_V','V',57,63,'compare',ZONE)
        self.rule('STEP-LIMIT','产品动态允许偏差',step,'output_V','V',policy='pending',src='待确认产品指标')
        self.rule('Kc','实装钳位比',full,'Kc','1',policy='observe',src='Kc=2 为选型起算点')
        self.rule('SNUBBER','R1、R2 单颗平均功率',tol+lhs+full,'R1_avg_W','W',high=5.,policy='compare',src='5 W 是标示额定值，热降额另计')
        self.rule('ADC','实装光耦平均电流',full,'Iled_avg_mA','mA',policy='observe')
        self.rule('METER','副边绕组有效值',self.groups['meter'],'Isec_rms_A','A',policy='observe')
        for v in LINE:
            tags=['full'+str(v),'cold'+str(v)]
            self.rule('IPRI-'+str(v),'初级峰值',tags,'Ipri_peak_A','A',policy='observe')
        self.rule('Q1-LOSS','Q1 端口有符号平均功率',full,'Q1_signed_W','W',policy='observe')
        self.action('tolerance','组合抽样没有批次分布及全部相关性','核对 CTR 实际工作点、极端延时与器件温度，补供应商分布与样本；不推断良率'.replace('；','。'))
        self.rule('BOARD-FC','标称板级穿越频率',[k for k in self.groups['nominal'] if k.startswith('fra')],
                  'fc','Hz',900.,1100.,code='QR-LOOP-FC')
        base=[k for k in self.groups['nominal'] if k.startswith('fra')]
        op=[k for k in self.groups['nominal'] if k.startswith('FRA')]
        self.rule('BOARD-PM','标称相位裕量',base,'pm','°',low=45.,include_min=False)
        self.rule('OP-CYCLES','偏置周期极差',op,'period_span_pct','%',high=5.)
        self.rule('OP-GATE','有效开关占比',op,'confirmed','比例',1.,1.)
        self.rule('OP-COMP','补偿电压',op,'COMP_range_V','V',2.5,5.8)
        diag=self.groups['loop']+[k for k in self.groups['robust'] if not k.startswith('Wide')]
        self.rule('SENS-FC','变参数穿越频率',diag,'fc','Hz',900,1100,'compare','对照标称目标，含轻载和假设值')
        self.rule('SENS-PM','变参数相位裕量',diag,'pm','°',low=45,policy='compare',src='偏置条件待进一步核实',include_min=False)
        self.rule('CROSSES','交越次数',diag+base,'cross_count','次',1,1,'compare','多交点转人工检查')
        self.rule('GM','已扫频带内增益裕量',[k for k in self.groups['robust'] if k.startswith('Wide')],'gm_db','dB',policy='observe')
        self.action('loop','有效 CTR、输出电容或负载变化时，部分穿越频率偏离标称区间','低高线实测 LED 电流和增量传输比，按实际边界验证环路及抖动')
        hys=[k for k in self.groups['matched'] if k.startswith('Hys-base-')]
        series=self.groups['faults']+self.groups['hold']+self.groups['idle']+self.groups['restart']+hys
        limits('FAULT',series,'compare')
        self.rule('END-FAULT','故障末窗端口',series,'output_last5_V','V',57,63,'compare',ZONE)
        self.rule('PROTECT','故障下锁存节点最大值',series,'fault_peak','V',policy='observe')
        self.rule('FAULT-RULE','产品故障恢复准则',series,'output_last5_V','V',policy='pending',src='各故障允许状态未冻结')
        self.rule('NOLOAD','空载欠压关断次数',['Idle-restart','Idle-long','Idle-1pct','Idle-uvlo']+hys,'dropouts','次',high=0,
                  policy='compare',src='诊断目标，区分欠压重启与正常跳周期')
        self.action('fault','高线空载有重复欠压重启，短路峰值受理想故障支路支配','确认最小负载、辅助供电和短路保护要求，以真实控制器、引线阻抗及器件脉冲能力复验')
        self.action('fault','未给出热态反复启停、预偏及供电中断的允许恢复时间','分别冻结允许停机、锁存与自动恢复条件，再判定故障结果')
        options=[key for key in select(roles=('candidate',)) if key not in self.groups['follow']]
        loop=[n for n in options if self.by_id[n]['domain']=='loop']
        transient=[n for n in options if n not in loop]
        idle=[n for n in transient if self.by_id[n]['delta'].get('idle')]
        limits('TRIAL',transient)
        self.rule('NEW-FC','前馈候选标称穿越频率',loop,'fc','Hz',900.,1100.)
        self.rule('NEW-PM','前馈候选标称相位裕量',loop,'pm','°',low=45.,include_min=False)
        self.rule('NEW-PEAK','候选峰值',idle,'peak_port','V',policy='pending',src='启动未定限，暂不可采纳')
        self.rule('NEW-UVLO','候选欠压关断',idle,'dropouts','次',high=0,policy='compare',src='候选筛查目标')
        self.rule('HYS-VCC','空载末 5 ms VCC',self.groups['matched'],'VCC_last5_V','V',10.3,18.,'compare','L6565 稳态供电范围来自原厂数据手册，模型另计 COMP 与栅极负荷')
        self.rule('HYS-PULSE','空载末 5 ms 控制脉冲',self.groups['matched'],'switches_last','次',policy='observe')
        metered=self.groups['matched']+self.groups['supply']+[k for k in self.groups['recheck'] if k.endswith('-rated')]
        for metric in ('R23_loss_W','D9_loss_W'):
            self.rule('SUPPLY-'+metric,metric.split('_')[0]+' 末窗耗散',metered,metric,'W',policy='observe',src='支路直接积分，未按额定值签发')
        self.action('startup','独立端点同时取 12.5 V 开启和 10.3 V 关断不满足 3.65 V 最小迟滞','仅作额外压力试算。另列 14.0 / 10.3 V 且满足迟滞的同条件对照，复核实物工作点')
        self.rule('NEW-LATE','候选末窗输出',transient,'output_last5_V','V',57,63,'compare',ZONE)
        self.rule('NEW-STEP','候选阶跃输出',[k for k in transient if self.by_id[k]['domain']=='step'],'output_V','V',57,63,'compare',ZONE)
        self.action('startup','有向前馈是功能模型候选，增加了四个未布板元件','核对 VCC 最小谷值、预偏及快速重启。完成器件选型、布局和重新提取后才可建新板次')
        follow=self.groups['follow']
        self.rule('LONG-PEAK','4.4 s 空载峰值',follow,'peak_port','V',policy='pending',src='与 Idle-restart 同窗，尚无产品空载峰值限值')
        self.rule('LONG-UVLO','4.4 s 欠压关断',follow,'dropouts','次',high=0,policy='compare',src='空载自供诊断')
        self.rule('LONG-VDS','4.4 s Q1 漏源',follow,'VDS_window_V','V',high=807.5,policy='compare',src='诊断及候选同窗对照')
        self.rule('LONG-J2','4.4 s 末窗输出',follow,'output_last5_V','V',57,63,'compare',ZONE)
        self.rule('LONG-VCC','4.4 s 末窗供电',follow,'VCC_last5_V','V',10.3,18.,'compare','供电诊断，按关断上限与工作电压上限对照')
        self.rule('LONG-PULSES','4.4 s 末窗开关',follow,'switches_last','次',policy='observe',src='最后 5 ms 置位次数')

    def heat(self):
        base=OUTPUT/'核查';t=base/'T1内部热点'
        a=read(base/'Elmer热核查.json')
        probes=read(t/'内部热点核查.json')
        source=read(t/'热源与模型.json')
        check(a['model_id']==source['model_id']==self.lock['model_id'],'thermal model')
        check(all(sha(t/k)==h for k,h in probes['inputs'].items()),'new FEM files')
        files=[]
        for f in [base/'Elmer热核查.json',base/'热工艺候选.json',base/'板级热源.json',
                  *sorted(t.glob('*.json')),*sorted(t.glob('*.npz')),t/'裸板求解输入.zip',*sorted((base/'Elmer').glob('*.*'))]:
            files.append(self.link(f,'复核/'+f.relative_to(OUTPUT).as_posix()))
        refined={}
        for src in sorted(t.glob('局部加密-local*.json')):
            m=read(src)
            check(m['model_id']==source['model_id'] and m['board_sha256']==BOARD and
                  m['refine_sha256'] in self.src_hash and m['basis_sha256']==sha(t/'fine-热模型.npz') and
                  m['solver_sha256']==sha(OUTPUT/'复算/internal_fem.py') and
                  m['boundary_sha256']==sha(t/'裸板边界.json') and m['max_volume_error']<2.e-8,'mesh provenance '+str(src))
            for variant in ('adverse','p020'):
                x=m['cases'][variant]
                check(x['mesh_sha256']==m['mesh_sha256'] and x['material']==read(t/('fine-'+variant+'.json'))['material']
                      and all(c['energy_error']<2.e-5 and c['relative_matrix_residual']<2.e-8 for c in x['cases'].values()),'mesh solve')
            refined[len(m['rounds'])]=m
        check(self.preview or set(refined)=={3,9,28,36,44},'local thermal replication incomplete')
        cuts=t/'同面温场/截面数据.json'
        if cuts.is_file():
            p=read(cuts)
            check(p['reference_sha256']==sha(t/'局部加密-local44.json') and
                  p['matrix_sha256']==refined[44]['mesh_sha256']==p['inputs']['local44-热模型.npz'] and
                  p['model_id']==source['model_id'] and p['board_sha256']==BOARD and
                  p['generator_sha256'] in self.src_hash and p['solver_sha256']==refined[44]['solver_sha256'],
                  '同面温场来源不符')
            check(len(p['observations'])==8 and set(p['planes'])=={'all_windings','inner','gap_lower','gap_upper'}
                  and p['anchors']['all_windings']['bodies']==[6],'热点节点及材料')
            files.append(self.src_hash[p['generator_sha256']])
            for path in [cuts,*[bound(cuts.parent,n) for n in p['inputs']]]:
                if path!=cuts:check(sha(path)==p['inputs'][path.name],path.name)
                files.append(self.link(path,'复核/'+path.relative_to(OUTPUT).as_posix()))
        else:check(self.preview,'missing 44-sweep nodal fields')
        thermal=[]
        for name,row in a['cases'].items():
            key='TH-'+name;thermal.append(key)
            values={ref:num(v['rise_K'],'K') for ref,v in row['ratings'].items() if v['rise_K'] is not None}
            peak=max(x['value'] for x in values.values())
            values.update(peak=num(peak,'K'),error=num(100*row['relative_energy_error'],'%'))
            for mode,d in probes['results'].items():
                for k,m in d['cases'][name]['measurements'].items():
                    values[mode+'_'+k]=num(m['rise_K'],'K')
            if refined:
                for probe in ('all_windings','inner','gap_lower','gap_upper'):
                    values['refined_'+probe]=num(max(m['cases']['adverse']['cases'][name]['measurements'][probe]['rise_K']
                                              for m in refined.values()),'K')
            self.add(key,'thermal','baseline','裸板、浸渍线包和气隙 '+name,dict(tag=name),values,files)
        self.rule('heat-pcb','板上有额定或代理测点器件最大温升',thermal,'peak','K',high=40)
        self.rule('heat-error','热功率守恒相对误差',thermal,'error','%',high=.5,include_max=False,src='原求解验算')
        for k,label_ in [('all_windings','全绕组'),('inner','线包内层'),('gap_lower','气隙下沿'),('gap_upper','气隙上沿'),
                          ('gap_upper_face','气隙上端面'),('gap_lower_face','气隙下端面')]:
            for group in ('nominal','adverse'):
                self.rule(group+'-'+k,'T1 '+label_,thermal,group+'_'+k,'K',high=40.)
            if refined and not k.endswith('face'):
                self.rule('refined-'+k,'T1 加密包络 · '+label_,thermal,'refined_'+k,'K',high=40.,src='同工况局部加密，不利材料与热源')
        candidates=read(base/'热工艺候选.json')['cases']
        self.plan.update(objectives=[dict(id='hot',unit='K',direction='min'),dict(id='k',unit='W/(m·K)',direction='min'),
                            dict(id='h',unit='W/(m²·K)',direction='min')],regression=['thermal'])
        ids=[]
        for name,c in candidates.items():
            key='Process-'+name;ids.append(key)
            ref='baseline' if name=='as-built-spec' else name
            self.add(key,'thermal','baseline' if ref=='baseline' else 'candidate','T1 热工艺 '+name,
                c['material'],dict(hot=num(c['worst_K'],'K'),k=num(c['material']['interlayer'],'W/(m·K)'),
                                  h=num(c['material']['top_H'],'W/(m²·K)'),guard=num(c['screening_margin_K'],'K')),files,option=None if ref=='baseline' else ref)
            self.plan['alternatives'].append(dict(id=ref,tests={'thermal':key},scores={k:[key,k] for k in ('hot','k','h')}))
        self.rule('process-limit','工艺复算温升',ids,'hot','K',high=40)
        self.rule('mesh-guard','40 K 减温升和最大网格差',ids,'guard','K',low=0,policy='compare',src='工艺筛查用数值敏感性，非误差界',selection_gate=True)
        if refined:
            highest=max(m['cases']['adverse']['cases'][n]['measurements']['all_windings']['rise_K'] for n in a['cases'] for m in refined.values())
            self.action('thermal',f'原工艺下限局部加密后最高温升 {highest:.3f} K，未留足数值裕量','验证层间导热系数 0.20 W/(m·K) 候选。核对同批叠层试片、接触热阻、内部测温及新工艺的电气性能')
        self.action('thermal','热模型保留原磁芯及邻近损耗场分布，边界采用等效换热','用实物安装条件和独立损耗标定确认，未设温限的器件不计作已通过')

    def comparisons(self):
        path=OUTPUT/'设计计算/通用电路核对.json'
        data=read(path)['accuracy']
        check(data['passed']+data['failed']+data['pending']==sum(len(c['quantities'])+len(c['trends']) for c in data['cases']),'software denominator')
        self.add('Calculator','joint','baseline','原计算器通用模型误差清单',{},
                 {k:num(data[k],'项') for k in ('passed','failed','pending')},
                 [self.link(path),self.lock['reference']['原生模型对照明细']['path']])
        self.rule('JOINT-failed','超出原生一致性要求',['Calculator'],'failed','项',high=0,src='原联合运行 5% 数值与 0.95 趋势要求')
        self.rule('JOINT-pending','通用模型待对照',['Calculator'],'pending','项',policy='observe',src='原联合运行待补清单')
        if data['pending']:
            self.action('joint',f"原生联合报告另有 {data['pending']} 项待对照",'按测点拆分缺失原因和适用性，取得可比数据后重新评估，不把待定算作超限')
        self.action('joint','通用控制器独立供电，辅助侧为等效负载','先统一测量对象和时窗，用分步对照辨认 RCD、矩阵和输入支路的影响，保留原始失败项')
        experiments=[]
        for v in LINE:
            for tag in ['export','rcd','matrix','feed']:
                folder=OUTPUT/'模型对照'/f'{v}-{tag}'
                key='Bridge-'+folder.name;experiments.append(key)
                path=folder/'result.json'
                if not path.exists():
                    check(self.preview,key)
                    self.add(key,'joint','diagnostic','通用网表逐项对照',dict(step=tag,vin=v),None,[])
                    continue
                raw=read(path)
                check(raw['model_id']==self.lock['model_id'] and raw['board_sha256']==BOARD and
                      raw['source_sha256']==sha(INPUT/'设计计算/通用电路输入及日志.zip'),'calculator replay')
                for n,h in {**raw['inputs'],'Flyback.log':raw['log_sha256']}.items():check(sha(folder/n)==h,n)
                keys=[self.link(folder/f) for f in [*raw['inputs'],'case.json','Flyback.log','result.json']]
                obs={k:num(raw['values'][k],u) for k,u in [('out1_winding_peak','A'),('audit_vds_pk','V'),
                     ('out1_before','V'),('out1_winding_rms','A'),('out2_winding_peak','A'),('fault_max','V')]}
                if tag=='export':
                    edge=edge_audit.ROOT/str(v)
                    if (edge/'核对.json').is_file():
                        diag=edge_audit.verified(v)
                        keys.extend([self.link(edge/'核对.json'),self.src_hash[diag['reducer_sha256']]])
                        keys.extend(self.link(edge/n) for n in diag['files'])
                        check(max(diag['drain_residual_A'],diag['main_rect_residual_A'])<1.e-4,'edge KCL')
                        for name in ('Q1','LP','LS1','LS2','C_O1C','C_O2B'):
                            branch=diag['measurement'][name]
                            obs['edge_'+name+'_rms']=num(branch['rms_A'],'A')
                            obs['edge_'+name+'_peak']=num(branch['max_A'],'A')
                            obs['edge_'+name+'_square_frac']=num(branch['windows']['250']['square_frac'],'比例')
                    else:check(self.preview,'missing uncompressed KCL replay')
                self.add(key,'joint','diagnostic','通用网表逐项对照',dict(step=tag,vin=v),obs,keys)
        self.rule('BRIDGE-D3','通用模型主绕组峰值',experiments,'out1_winding_peak','A',policy='observe')
        self.rule('BRIDGE-Q','通用模型 Q1 峰值',experiments,'audit_vds_pk','V',policy='observe')
        self.link(INPUT/'设计计算/通用电路输入及日志.zip','通用电路/导出源.zip')
        for v in LINE:
            folder=RUNS/f'full{v}'
            obs={}
            for spec in self.values[f'full{v}']['spectra']:
                for n,b in enumerate(spec['bands']):
                    obs[spec['channel']+'-'+str(n)]=num(b['line_rms'],spec['unit'])
            self.add(f'EMI-{v}','emi','baseline','开关节点和输入端口的频谱筛查',dict(vin=v),obs,
                     [self.link(folder/g) for g in ['result.json','D1.I-spectrum.csv','Q1.VDS-spectrum.csv']])
        for channel,unit in [('D1.I','A'),('Q1.VDS','V')]:
            for i in range(5):
                self.rule('EMI-'+channel+'-'+str(i),'频带 '+str(i+1)+' 最大谱线',['EMI-252','EMI-442'],channel+'-'+str(i),unit,policy='observe')
        self.action('emi','当前频谱只覆盖 D1 输入电流和 Q1 漏源电压','按目标设备补齐线缆、机壳、共模回路、适用标准和实测，不能由谱线声称合规')

    def bench(self):
        spec={r['code']:r for r in self.plan['requirements']}
        checks=self.plan['bench']
        def add(key,code,pred,window,unit=None,low=None,high=None,point=None,condition=None,group='',split='check',limit=None,endpoint=None):
            r=spec.get(code,{})
            b=dict(id=key,code=code,point=point or r['point'],condition=condition or r['condition'],window=window,
                       unit=unit or r['unit'],min=r.get('minimum',low),max=r.get('maximum',high),group=group,split=split)
            if pred:b['predict']=list(pred)
            if endpoint:b['endpoint']=endpoint
            if limit is not None:b['residual_limit']=limit
            checks.append(b)
        for v in LINE:
            for key,code,metric in [('Q','QR-VDS-COLD','VDS_window_V'),('D','QR-D3-COLD','D3_reverse_V')]:
                for side in ('fit','hold'):
                    add(f'{key}-{v}-{side}',code,('cold'+str(v),metric),f'{v} V，20 ms 上升，通电至观察结束',
                        group=key+'-cold',split=side,limit=.05*spec[code]['maximum'])
            add('START-'+str(v),'START-PORT',('cold'+str(v),'peak_port'),'启动全程，取最大值','V',point='J2 OUT60 对 SGND',condition=f'{v} V，额定电阻、零偏置')
            for arrow in ('up','down'):
                for end in ('min','max'):
                    add(f'STEP-{v}-{arrow}-{end}','STEP-PORT',(str(v)+arrow,'output_V'),'命令后 60 ms 取'+('最小值' if end=='min' else '最大值'),
                          'V',point='J2 OUT60 对 SGND',condition=f'{v} V，'+('10%→90%' if arrow=='up' else '90%→10%')+' 电导，1 µs 边沿',endpoint=end)
            fkey=f'fra{v}-full'+('-refined' if v==442 else '')
            for name,metric,unit,lo,hi in [('FC','fc','Hz',900,1100),('PM','pm','°',45,None)]:
                add(f'{name}-{v}','LOOP-'+name,(fkey,metric),'稳态串联注入，核对所有交点',unit,low=lo,high=hi,
                    point='V60_PRE 与 R13 上端',condition=f'{v} V 满载，记录实测注入电压和带宽')
                if name=='PM':checks[-1]['include_min']=False
        add('Q1-STEP','QR-VDS-LOAD',('442up','VDS_window_V'),'命令后 60 ms 内最大值')
        for side in ('fit','hold'):
            add('Q1-J-'+side,'QR-Q1-RISE',('TH-Vinmax_h5','Q1'),'热稳态，需给出测结温的方法及环境参考',group='Q1-hot',split=side,limit=2.)
            add('T1-W-'+side,'QR-T1-RISE',('TH-Vinmin_h5','nominal_all_windings'),'h=5 模型对照，热稳态，记录实装边界',group='T1-hot',split=side,limit=2.)
        for key,title,field in [('INNER','线包最内层','inner'),('GAP1','中柱气隙下沿','gap_lower'),('GAP2','中柱气隙上沿','gap_upper'),('D7','D7 结温','D7')]:
            add('HOT-'+key,'BOARD-THERM',('TH-Vinmin_h5','nominal_'+field if key!='D7' else field),'热稳态相对环境温度',
                'K',high=40,point=title,condition='252 V 满载，40 °C，实装方向和散热件留档')
        add('T1-SAMPLE','IMPREGNATION',None,'40 至 80 ℃，同批试片','W/(m·K)',low=.16,point='层间等效导热系数',condition='实际浸渍工艺及压实状态')
        add('NOLOAD','IDLE-RESTART',('Idle-restart','dropouts'),'至少覆盖 4.4 s，记录整段启停','次',point='U1 VCC 及栅极',condition='442 V，无外接负载，板载支路保留')
        add('ISOLATION','INSULATION',None,'待指定正式试验方法和限值','V',point='初次级隔离边界',condition='成品状态，按批准的试验方法')
        self.action('calibration','5% 降额线误差和 2 K 热误差仅作为校准探索阈值','由评审确定模型允许误差和测量不确定度，拟合样机和留出样机分开登记')

    def build(self,plan_only=False):
        self.native();self.domains();self.electric();self.heat();self.comparisons();self.bench()
        dest=self.dest
        if plan_only:
            check(self.preview,'plan only goes into staging')
            power_scope.inspect(self.plan)
            write(dest/'draft.json',self.plan)
            return
        first=OUTPUT/'冻结/首轮复验范围.json'
        expanded=OUTPUT/'冻结/扩展复验范围.json'
        final=OUTPUT/'冻结/同窗复验范围.json'
        if not self.preview or (first.is_file() and expanded.is_file() and final.is_file()):
            power_scope.match(self.plan,final)
            after=power_scope.inspect(self.plan)
            delta=power_scope.compare(read(first),after)
            delta['steps']=[power_scope.compare(read(first),read(expanded)),power_scope.compare(read(expanded),after)]
            changes=delta['changes']['cases']
            check(not changes['removed'] and not changes['changed'] and len(changes['added'])==26 and
                  [len(d['changes']['cases']['added']) for d in delta['steps']]==[24,2],'unexpected case history')
            delta.update(note='首轮 196 项为研发中的回溯登记。追加 6 项供电交叉、8 项迟滞与负荷对照、10 项候选复验。再追加 2 项高线 4.4 s 同窗对照。三版均保留，未删除前次异常。')
            self.link(first)
            self.link(expanded)
            self.link(final)
            history=dest/'冻结/范围变更.json'
            history.parent.mkdir(exist_ok=True)
            write(history,delta)
            self.link(history,'冻结/范围变更.json')
        zipname=self.plan['package']['path']
        staging=dest/('.'+zipname+'.tmp')
        check(not staging.exists(),'staging ZIP exists')
        try:
            self.plan['package']['sha256']=qa.seal(self.source,self.plan,self.keys,staging)
            with qa.ZipFile(staging) as z:
                audit=qa.evaluate(self.plan,qa.Bundle(z,self.plan))
            staging.replace(dest/zipname)
        finally:staging.unlink(missing_ok=True)
        write(dest/'qualification.json',self.plan)
        write(dest/'资格核查.json',audit)
        save_text(dest/'同版样机待测.csv',power_bench.template(self.plan))
        def output(name,header,rows):
            tmp=io.StringIO(newline='')
            w=csv.writer(tmp,lineterminator='\n');w.writerow(header);w.writerows(rows)
            save_text(dest/name,'\ufeff'+tmp.getvalue())
        output('预测与实测对照.csv',['编号','登记号','工况','测点','时窗','单位','预测','下限','上限','分组','状态'],
            ([c['id'],c['code'],c['condition'],c['point'],c['window'],c['unit'],w['prediction'],c['min'],c['max'],c['split'],w['state']]
              for c,w in zip(self.plan['bench'],audit['bench']['rows'])))
        save_text(dest/'工况与裕量.csv',power_review.matrix(self.plan,audit))
        save_text(dest/'待闭环清单.csv',power_review.tasks(self.plan,audit))
        output('包络与最小裕量.csv',['规则','指标','用途','有效数','计划数','最小','最小工况','最大','最大工况','单位','最小裕量','对应工况'],
               ([x.get(k) for k in ('id','label','policy','n','planned','low','low_case','high','high_case','unit','margin','worst')] for x in audit['envelopes']))
        print('plan',audit['planned'],'observed',audit['observed'],'roles',audit['roles'],'gaps',len(audit['open']),
              'checks',len(audit['results']),'unmeasured',len(audit['bench']['rows']),'bundle files',len(self.keys))
        print('metrics',audit['rules'],'formal fail',[(x['case'],x['id']) for x in audit['results'] if x['state']=='超限' and x['role']!='candidate'][:18])

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--preview',action='store_true')
    p.add_argument('--plan-only',action='store_true')
    cli=p.parse_args()
    Study(cli.preview or cli.plan_only).build(cli.plan_only)
