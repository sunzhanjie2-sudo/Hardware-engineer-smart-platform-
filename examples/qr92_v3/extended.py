"""Follow-up probes and reproducible engineering samples, kept separate from the baseline."""
from scenarios import make_transient, fra_case
import random

def more(name):
    if name=='matched':
        # VCCOn - VCCOff must also respect L6565 hysteresis of 3.65 to 4.3 V.
        # 14.0/10.3 is inside that envelope. 5 mA is an additive model stress, not
        # a measured low-load quiescent current. Keep the gate and COMP loads explicit.
        out=[]
        for label,extra in [('base',{}),('R68',dict(candidate='Ramp-68',ramp=68e-9)),
                            ('C100',dict(candidate='C100-R10',ramp=100e-9,r23=10)),
                            ('C100-heavy',dict(candidate='C100-R10',ramp=100e-9,r23=10,icrun=.005))]:
            for v in (442,252):
                out.append(make_transient(f'Hys-{label}-{v}',v,
                    '迟滞约束内的空载复验，C10 取下限，UVLO 14.0 / 10.3 V'+('，另加 5 mA 核心电流压力' if 'heavy' in label else ''),
                    startup=True,idle=True,tap=True,load=0.,uvon=14.,uvoff=10.3,c10=80e-6,
                    duration=1.275 if v==442 else 2.105,**extra))
        return out
    if name=='recheck':
        out=[]
        for v in (442,252):
            tag='C100-R10-'+str(v)
            common=dict(candidate='C100-R10',ramp=100e-9,r23=10)
            out.append(make_transient(tag+'-rated',v,'第二轮候选，满载冷启动及辅助支路损耗',startup=True,idle=True,tap=True,**common))
            for half in (False,True):
                out.append(fra_case(tag+('-half' if half else '-fra'),v,'第二轮候选，按原频点复核环路',
                        fstart=500,fend=2000,oct=4,delay=.025,half=half,**common))
            for sense in ('up','down'):
                out.append(dict(key=tag+'-'+sense,source=str(v)+sense,family='step',vin=v,
                        description='第二轮候选，双向电导阶跃回归',**common))
        return out
    if name=='supply':
        # Two-factor comparison at the same capacitance/UVLO/startup-resistor corner.
        # Probe R23 and D9 directly. The earlier R68-uv pair provides the first corner.
        out=[]
        for c,res in [(100,10),(68,10),(100,22)]:
            for v in (252,442):
                out.append(make_transient(f'C{c}-R{res}-uv-{v}',v,
                     '空载接管复验，启动正斜率支路与辅助串阻交叉对照，C10 下限、关断阈值上限',
                     startup=True,idle=True,load=0.,tap=True,candidate=f'C{c}-R{res}',
                     ramp=c*1e-9,r23=res,uvon=12.5,uvoff=10.3,c10=80e-6,rstart_scale=1.01,
                     duration=1.18 if v==442 else 1.93))
        return out
    if name=='boot':
        import math
        out=[]
        for v in [442,252]:
            for side,cv,rs,uv,off in [('Late',120e-6,1.01,14.5,10.3),('Early',80e-6,.99,12.5,8.7)]:
                r=328000*rs
                t=-r*(cv+.1e-6)*math.log1p(-uv/(v-1-r*95.e-6))+.01
                out.append(make_transient(f'Boot{side}-{v}',v,'VCC 起动极值组合，控制器预启动电流 70 µA、漏电 25 µA',
                        startup=True,idle=True,duration=round(t+.095,5),uvon=uv,uvoff=off,c10=cv,rstart_scale=rs))
        for v in (442,252):
            out.append(make_transient('R68-uv-'+str(v),v,'有向前馈，VCC 关断阈值上限与最小电容，空载接管检查',
                startup=True,idle=True,load=0.,candidate='Ramp-68',ramp=68e-9,uvon=12.5,uvoff=10.3,
                c10=80e-6,rstart_scale=1.01,duration=1.18 if v==442 else 1.93))
        return out
    if name=='regress':
        data=[]
        for v in (252,442):
            tag='R68-'+str(v)
            props=dict(candidate='Ramp-68',ramp=68e-9)
            data.append(make_transient(tag+'-rated',v,'有向前馈候选，额定电阻冷启动',startup=True,idle=True,**props))
            data.append(make_transient(tag+'-idle',v,'有向前馈候选，空载延长观察',startup=True,idle=True,
                        load=0.,duration=2.43 if v==252 else 1.52,**props))
            for phase in ('up','down'):
                data.append(dict(key=tag+'-'+phase,source=str(v)+phase,family='step',vin=v,
                                 description='有向前馈候选，双向动态回归',**props))
            for half in (False,True):
                data.append(fra_case(tag+('-half' if half else '-fra'),v,'有向前馈候选，分压器串联注入，复核额定工作点',
                         fstart=500,fend=2000,oct=4,delay=.025,half=half,**props))
        return data
    if name=='hold':
        return [make_transient('F08-recovery',252,'延长 R23 断供试验至 830 ms，检查欠压解除后是否重新接管',
                fault='F08',edge=.020,restore=.160,duration=.830,idle=True)]
    if name=='robust':
        items=[]
        for v in (252,442):
            items.append(fra_case('Wide-'+str(v),v,'扩展频带，检查相位交越及重复交点',fstart=150,fend=14000,oct=4))
            for deg in (25,100):
                items.append(fra_case(f'Temp{deg}-{v}',v,'器件温度灵敏度，CTR 与铜阻不随温度联动',temp=deg))
            for tag,ratio,cf,esr in [('Lo',1.,1.2,.75),('Hi',2.,.8,1.5)]:
                for half in (False,True):
                    items.append(fra_case('Mix'+tag+'-'+str(v)+('-half' if half else ''),v,
                                 '光耦、电容与 ESR 联合边界，双幅交叉复核',ctr=ratio,cout=cf,esr=esr,
                                 fstart=350,fend=4500,oct=4,half=half))
        items.extend([fra_case('CTR80-252-half',252,'最小值角点半幅复核',ctr=.8,half=True),
                      fra_case('CTR200-442-half',442,'最大值角点半幅复核',ctr=2.,half=True)])
        return items
    if name=='ramp':
        # Isolated in DC and below the diode knee. The diode is an idealized design probe only.
        return [make_transient('Ramp-%d'%c,442,'有向前馈启动支路，正斜率时向 TL_REF 注入，稳态隔离',startup=True,
                 ramp=c*1.e-9,load=0.,duration=1.32,idle=True,candidate='Ramp-%d'%c)
                 for c in [68,100,47,150,220]]
    if name=='anticipate':
        return [make_transient('FF-%02d'%ix,442,'高线空载补偿前馈电容及积分时间常数对照',startup=True,
                     c15=ci*1.e-9,cff=cf*1.e-9,load=0.,duration=1.34,idle=True,
                     candidate='FF-%02d'%ix)
                for ix,(ci,cf) in enumerate([(120,15),(120,22),(47,10),(33,6.8),(33,4.7),(22,3.3),(15,2.2)],1)]
    if name=='soft':
        return [make_transient('AW-%d'%c,442,'同板候选，降低补偿积分电容，检查空载充电与欠压',startup=True,
                 c15=c*1.e-9,load=0.,duration=1.32,idle=True,candidate='C15-%dn'%c)
                 for c in [33,15,47,22,68,10]]
    if name=='restart':
        return [make_transient('Idle-restart',442,'高线空载跨多次 UVLO 的长窗观测',startup=True,
            load=0.,duration=4.4,idle=True,fault='F01-restart'),
            make_transient('Idle-uvlo',442,'功能模型对照，UVLO 时禁用 COMP 电流源，保持芯片待机支路',startup=True,
            load=0.,duration=3.2,idle=True,uvlo_test=True,fault='F01-uvlo')]
    if name=='idle':
        return [make_transient('Idle-long',442,'高线零外载，延长观察并同时采 D5 前后及 UVLO 输出',startup=True,
                          load=0.,duration=1.92,idle=True,fault='F01-long'),
                make_transient('Idle-1pct',442,'高线加 1% 额定电导作为诊断对照',startup=True,
                          load=.01,duration=1.45,idle=True,fault='F01-1pct')]
    if name=='meter':
        return [make_transient('Tap-'+str(v),v,'同参数加探针，直接积分副边绕组及无源器件损耗',tap=True) for v in (252,442)]
    if name=='lhs':
        # Space filling for diagnostics only. No process PDF or claim of statistical confidence.
        rng=random.Random(920310)
        intervals={'rtol':(.95,1.05),'crcd':(14.25e-9,15.75e-9),'c22':(.95,1.05),
            'pcb':(.75,1.25),'rcs':(.4653,.4747),'cout':(.8,1.2),'esr':(.75,1.5),
            'zdelay':(150e-9,250e-9),'ctr':(1.,2.)}
        n=16
        rows=[{} for i in range(n)]
        for key,(a,b) in intervals.items():
            vals=[float(format(a+(b-a)*(i+rng.random())/n,'.10g')) for i in range(n)]
            rng.shuffle(vals)
            for r,x in zip(rows,vals): r[key]=x
        return [make_transient('LHS-%02d-%d'%(i+1,v),v,'九变量分层空间填充，双端配对，非量产分布',**r)
                for i,r in enumerate(rows) for v in [442,252]]
    raise ValueError('unknown group '+name)
