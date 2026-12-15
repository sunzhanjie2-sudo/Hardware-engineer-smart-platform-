"""Bounded virtual experiments. 'screen' changes are explicit hypotheses, never adopted BOM."""
from __future__ import annotations
import re
from drive import once, check

def terminal(v): return 'fra442-full-refined' if v==442 else 'fra252-full'

def fra_case(key,v,desc,**d):
    return dict(key=key,source=terminal(v),family='loop',vin=v,description=desc,**d)

def loop():
    # Always use identical grids at full and half drive. A sweep that misses a crossing is unresolved.
    items=[]
    for ratio in (2.0,1.,1.5,.8):
        for v in (442,252):
            items.append(fra_case('CTR%d-%d'%(round(ratio*100),v),v,'固定有效 CTR 的单变量敏感性',ctr=ratio))
    for v in (442,252):
        for tag,cf,esr in [('Lo',.8,1.5),('Hi',1.2,.75)]:
            items.append(fra_case(f'Cout{tag}-{v}',v,'主输出双电解电容与 ESR 工程角点',cout=cf,esr=esr))
        items.append(fra_case('HalfLoad-'+str(v),v,'50% 额定电导',load=.5))
        items.append(fra_case('LightLoad-'+str(v),v,'10% 额定电导，折返时仅作诊断',load=.1))
    items.append(fra_case('MidBus-347',347,'中点输入满载'))
    return items

def make_transient(key,v,desc,**kwargs):
    return dict(key=key,source=('cold' if kwargs.get('startup') else 'full')+str(252 if v==252 else 442),
                family='screen',description=desc,vin=v,**kwargs)

def trial():
    # Local screening at fixed 80 degC device models. Additional temperature runs are separate.
    items=[]
    for v in [442,252]:
        for tag,kv,desc in [
          ('Rhi',dict(rtol=1.05),'两颗放电电阻 +5%'),
          ('Rlo',dict(rtol=.95),'两颗放电电阻 −5%'),
          ('Clo',dict(crcd=14.25e-9),'C3 −5%'),
          ('Chi',dict(crcd=15.75e-9),'C3 +5%'),
          ('CuHi',dict(pcb=1.25),'外部换流分段寄生 +25% 灵敏度'),
          ('CuLo',dict(pcb=.75),'外部换流分段寄生 −25% 灵敏度'),
          ('Fast',dict(zdelay=150e-9),'ZCD 延时 150 ns 假设'),
          ('Slow',dict(zdelay=250e-9),'ZCD 延时 250 ns 假设'),
          ('LowCS',dict(rcs=.4653),'采样电阻 −1%'),
          ('HighCS',dict(rcs=.4747),'采样电阻 +1%'),
          ('Room',dict(temp=25),'器件温度模型 25 ℃，铜阻保持原参考'),
          ('Hot',dict(temp=100),'器件温度模型 100 ℃，铜阻保持原参考'),
          ('CountHi',dict(c22=1.05),'旁路电容 +5%'),
          ('CountLo',dict(c22=.95),'旁路电容 −5%'),
          ('CtrLo',dict(ctr=.8),'有效 CTR=0.8 探索'),
          ('CtrHi',dict(ctr=2.),'有效 CTR=2 探索'),
          ('Corner1',dict(rtol=1.05,crcd=14.25e-9,rcs=.4653,pcb=1.25,c22=.95,zdelay=250e-9),'钳位与回路联合边界 A'),
          ('Corner2',dict(rtol=.95,crcd=15.75e-9,rcs=.4747,pcb=.75,c22=1.05,zdelay=150e-9),'钳位与回路联合边界 B')]:
            items.append(make_transient(tag+'-'+str(v),v,desc,**kv))
    return items

def faults():
    # F04 and F05 share an uninterrupted run. F12 keeps the state through two outages.
    return [
        make_transient('F01-442',442,'零初值，无外接电阻负载，保留板载反馈与泄放支路',startup=True,fault='F01',load=0.),
        make_transient('F02-252',252,'低线 200 ms 线性上升，额定负载',startup=True,fault='F02',duration=2.34),
        make_transient('F03-442',442,'高线掉至 180 V 后恢复，受 D1 和输入电容影响',fault='F03',edge=.023,restore=.047,duration=.080),
        make_transient('F04-F05-442',442,'输出端并接 0.3 Ω 有限阻抗 6 ms 后解除，额定支路保留',fault='F04/F05',edge=.025,restore=.031,duration=.105),
        make_transient('F06-252',252,'输出电导升至 135% 保持 40 ms，再回额定',fault='F06',edge=.021,restore=.061,duration=.085),
        make_transient('F07-442',442,'断开光耦接收端 2 ms 后恢复',fault='F07',edge=.025,restore=.027,duration=.052),
        make_transient('F08-252',252,'R23 支路瞬时断供，140 ms 后恢复，观察 VCC 与置位',fault='F08',edge=.020,restore=.160,duration=.48),
        make_transient('F09-442',442,'启动时外部端口经限流路径施加 24 V 预偏置，输出隔离二极管保留',startup=True,fault='F09'),
        make_transient('F10-442',442,'器件模型 100 ℃ 下高线零偏置启动，铜阻保持原参考',startup=True,temp=100,fault='F10'),
        make_transient('F11-442',442,'C3 容量衰减至 10% 的故障假设',fault='F11',crcd=1.5e-9,duration=.029),
        make_transient('F12-442',442,'两次掉电，保留母线与储能状态，中间恢复 100 ms',fault='F12',edge=.018,restore=.368,duration=1.12)
    ]

def groups(name):
    if name=='loop':return loop()
    if name=='screen':return trial()
    if name=='faults':return faults()
    from extended import more
    return more(name)

def apply(deck,run,analysis,s,lock):
    # All deltas are relative to the exact frozen three-port baseline.
    def val(label,value):
        nonlocal run
        run=once(run,r'(\b'+label+r'=)\S+',lambda m:m[1]+format(value,'.13g'))
    def component(label,number,extra=None):
        nonlocal deck
        deck=once(deck,r'^('+label+r' \S+ \S+) \S+',lambda m:m[1]+' '+format(number,'.14g'))
        if extra is not None:
            deck=once(deck,r'^('+label+r' .+ Rser=)\S+',lambda m:m[1]+format(extra,'.14g'))
    keys={'vin':'VIN','ctr':'CTR','rtol':'RTOL','rcs':'RCS','crcd':'CRCD','pcb':'PCB_SCALE','zdelay':'ZDELAY',
          'uvon':'UVON','uvoff':'UVOFF','icrun':'ICCRUN','cs_max':'I_MAX_CS','czcd':'CZCD'}
    for prop,tag in keys.items():
        if prop in s:val(tag,s[prop])
    for name in ['R15','C15','C16','R12','R6','R13','R14','C10','R23']:
        if name.lower() in s:component(name,s[name.lower()])
    if 'rstart_scale' in s:
        for name in ('R19','R20','R21','R22'):
            component(name,82000*s['rstart_scale'])
    if 'temp' in s:
        deck=once(deck,r'^\.temp \S+$','.temp '+str(s['temp']))
        val('TD',s['temp']);val('TQ',s['temp'])
    if s.get('cff'):
        deck=once(deck,r'^R13 .*$',lambda m:m[0]+'\nCFF V60_PRE TL_REF '+format(s['cff'],'.12g'))
    if 'c22' in s:component('C22',lock['mounted_SI']['C22']*s['c22'])
    if 'cout' in s or 'esr' in s:
        for c in ['C4','C5']:
            component(c,lock['mounted_SI'][c]*s.get('cout',1.),.034*s.get('esr',1.))
    if s.get('load') is not None:
        if s.get('startup'):
            deck=once(deck,r'^BOUT .*$',f"BOUT OUT60 SGND I=V(OUT60,SGND)*{s['load']:.9g}/39.1304347826")
        else:
            val('LOAD_A',s['load']);val('LOAD_B',s['load'])
    if 'snubber_scale' in s:
        for part in ['R1','R2']:
            deck=once(deck,r'^('+part+r' \S+ \S+) \{39000\*RTOL\}',lambda m:m[1]+' {'+format(39000*s['snubber_scale'],'.12g')+'*RTOL}')
    if s['family']=='loop':
        # At 900-1100 Hz a 500-2000 sweep is too short for CTR corners. Keep explicit limits.
        pp=.06 if s.get('half') else .12
        inj=(f"@1 V60_PRE FB_SENSE fstart={s.get('fstart',350)} fend={s.get('fend',3000)} "
             f"oct={s.get('oct',4)} delay={s.get('delay',.022)} pp0={pp} "
             f"tavgmin={s.get('avg',.0028)} tsettle={s.get('settle',.0021)} nmax={s.get('nmax',3)}")
        deck=once(deck,r'^@1 V60_PRE FB_SENSE .+$',inj)
        analysis=once(analysis,r'^\.fra .+$','.fra dTmax=2.5e-7')
    if 'duration' in s:
        analysis=once(analysis,r'^\.tran 0 \S+ 0 \S+$',f".tran 0 {s['duration']} 0 {s.get('tmax','0')}")
    code=s.get('fault')
    if code=='F02':deck=once(deck,r'^VIN .*$', 'VIN HV_INPUT 0 PWL(0 0 200m {VIN})')
    if code=='F03':deck=once(deck,r'^VIN .*$','VIN HV_INPUT 0 PWL(0 442 23m 442 23.1m 180 47m 180 47.1m 442)')
    if code=='F12':
        deck=once(deck,r'^VIN .*$','VIN HV_INPUT 0 PWL(0 442 18m 442 18.1m 0 98m 0 99m 442 198m 442 198.1m 0 368m 0 369m 442)')
    def insert(text):
        nonlocal deck
        deck=once(deck,r'^\.include analysis\.inc$',text+'\n.include analysis.inc')
    if s.get('ramp'):
        insert('Cstart V60_PRE startcap '+format(s['ramp'],'.12g')+'\nRstart startcap SGND 100k\n'
               'Rlimit startcap startdiode 4.7k\nDstart startdiode TL_REF RAMP_D\n'
               '.model RAMP_D D(Is=4n N=1.9 Rs=.6 Cjo=4p BV=100 IBV=1u)')
        if not s.get('startup'):
            deck=once(deck,r'^\.ic .*$',lambda m:m[0]+' V(startcap)=0 V(startdiode)=0')
    if code in ('F04/F05','F06','F07','F08'):
        insert(f"VFCTRL testcmd 0 PWL(0 0 {s['edge']} 0 {s['edge']+1e-6:.8g} 1 {s['restore']} 1 {s['restore']+1e-6:.8g} 0)")
        if code=='F04/F05':insert('BFAULT OUT60 SGND I=V(OUT60,SGND)*V(testcmd)/0.3')
        if code=='F06':insert('BFAULT OUT60 SGND I=V(OUT60,SGND)*V(testcmd)*0.35/39.1304347826')
        if code=='F07':deck=once(deck,r'^Bopt .*$',lambda m:m[0]+'*(1-V(testcmd))')
        if code=='F08':
            deck=once(deck,r'^R23 .*$', 'R23 AUX_RECT vsplit 22\nBFAULT vsplit VCC I=V(vsplit,VCC)*(0.001u+10*(1-V(testcmd)))')
    if code=='F09':
        insert('VEXT bench 0 PWL(0 0 2m 24)\nRext bench external 1\nDOR external OUT60 STPST10H100SB_fit')
    if code:
        analysis=once(analysis,r'^\.save .+$',lambda m:m[0]+(' I(BFAULT)' if code in ('F04/F05','F06','F08') else '')+(' I(VEXT)' if code=='F09' else ''))
    if s.get('idle'):
        analysis=once(analysis,r'^\.save .+$',lambda m:m[0]+' V(ACTIVE)')
    if s.get('tap'):
        analysis=once(analysis,r'^\.save .+$',lambda m:m[0]+' I(VTS) I(R23) I(C4) I(C5) I(VS_D9) I(R6) I(R12) I(R13) I(R14) I(R15)')
    return deck,run,analysis
