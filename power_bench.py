"""Blind comparison of traceable bench files. No signature or requirement is generated here."""
from __future__ import annotations
import csv, hashlib, io, math
from collections import defaultdict
from statistics import mean
from pathlib import Path

from product_engine import inside

COLUMNS=('编号','需求号','PCB_SHA256','模型ID','工况','测点与参考端','窗口','单位','样本组','用途',
         '结果','扩展不确定度','样机号','仪器与探头','带宽与校准','原件相对路径','原件_SHA256','复核人','日期')

def required(ok, note):
    if not ok:raise ValueError('样机对照　'+str(note))

def finite(x):
    return type(x) in (float,int) and math.isfinite(x)

def header(plan, check):
    return [check['id'],check['code'],plan['board_sha256'],plan['model_id'],check['condition'],check['point'],
            check['window'],check['unit'],check.get('group',''),check.get('split','check')]

def validate_plan(plan):
    points=plan['bench']
    required(len({p['id'] for p in points})==len(points),'待测编号重复')
    for p in points:
        row=header(plan,p)
        required(all(isinstance(s,str) and s.strip() and not s.lstrip().startswith(('=', '+','-','@')) for s in row[:8]),p['id'])
        required(row[-1] in ('fit','hold','check') and isinstance(row[-2],str) and
                 not row[-2].lstrip().startswith(('=', '+','-','@')),p['id']+' 用途或样本组')
        if row[-1]!='check':
            required(row[-2] and p.get('predict') and finite(p.get('residual_limit')) and p['residual_limit']>=0,p['id']+' 校准计划')
        for k in ('min','max'):
            required((p.get(k) is None or finite(p[k])) and type(p.get('include_'+k,True)) is bool,p['id']+' 判据')
        if p.get('min') is not None and p.get('max') is not None:
            required(p['max']>=p['min'],p['id']+' 判据范围')

def template(plan):
    validate_plan(plan)
    out=io.StringIO(newline='')
    w=csv.writer(out,lineterminator='\r\n')
    w.writerow(COLUMNS)
    for check in plan['bench']:w.writerow(header(plan,check)+['']*(len(COLUMNS)-10))
    return '\ufeff'+out.getvalue()

def external(path):
    f=Path(path)
    def get(name):
        raw=inside(f.parent,name)
        required(raw.is_file() and raw.stat().st_size>0 and raw!=f.resolve(),'原件缺失或为空 '+name)
        with raw.open('rb') as src:return hashlib.file_digest(src,'sha256').hexdigest()
    return f.read_bytes(),get

def compare(plan,metrics,source=None):
    """Preserve raw verdicts. Offset fits never change the original hardware judgment."""
    validate_plan(plan)
    checks={p['id']:p for p in plan['bench']}
    unrun={x['id'] for x in plan.get('cases',()) if not x.get('record')}
    rows={};roles=defaultdict(set);tokens=defaultdict(set)
    if source is not None:
        data,get=source
        it=csv.reader(io.StringIO(data.decode('utf-8-sig'),newline=''))
        required(tuple(next(it,[]))==COLUMNS,'请使用本版导出的表头和列序')
        for line in it:
            if not line:continue
            required(len(line)==len(COLUMNS),'列数')
            key=line[0]
            required(key in checks and key not in rows,'未知或重复编号 '+key)
            p=checks[key]
            required(line[:10]==header(plan,p),key+' 板次、工况、单位或分组不一致')
            rows[key]=None
            if not any(t.strip() for t in line[10:]):continue
            required(all(t.strip() for t in line[10:]),key+' 部分填写，须有不确定度和原件')
            value,unc,serial,instrument,calibration,name,token,reviewer,date=[x.strip() for x in line[10:]]
            value,unc=float(value),float(unc)
            required(math.isfinite(value) and math.isfinite(unc) and unc>=0,key+' 数值或不确定度')
            from datetime import date as iso
            iso.fromisoformat(date)
            required(get(name)==token.lower(),key+' 实测原件摘要不符')
            if p.get('split') in ('fit','hold'):
                roles[serial.casefold()].add(p['split']);tokens[token.lower()].add(p['split'])
            rows[key]=dict(actual=value,uncertainty=unc,serial=serial,instrument=instrument,bandwidth=calibration,
                           source=name,sha256=token,reviewer=reviewer,date=date)
    required(all(len(x)==1 for x in (*roles.values(),*tokens.values())),'校准集与盲验集共用了样机或同一原件')
    result=[];groups=defaultdict(list)
    for key,p in checks.items():
        prediction=p.get('predict')
        expected=None
        if prediction and prediction[0] not in unrun:
            v=metrics.get(tuple(prediction))
            required(v is not None and v['unit']==p['unit'],key+' 预测引用或单位')
            expected=v['value']
            if isinstance(expected,list):
                required(p.get('endpoint') in ('min','max'),key+' 范围值需标明比较端点')
                expected=expected[int(p['endpoint']=='max')]
            required(expected is None or finite(expected),key+' 预测值')
        item=dict(id=key,code=p['code'],unit=p['unit'],prediction=expected,split=p.get('split','check'),state='待实测')
        if prediction and expected is None:item['missing_prediction']=True
        if (raw:=rows.get(key)):
            item.update(raw)
            x,u=raw['actual'],raw['uncertainty']
            margins=[(x-p['min'],p.get('include_min',True))] if p.get('min') is not None else []
            if p.get('max') is not None:margins.append((p['max']-x,p.get('include_max',True)))
            if margins:
                m=min(a for a,_ in margins)
                def crosses(d):return any(a<d or (a==d and not inclusive) for a,inclusive in margins)
                item.update(margin=m,guarded_margin=m-u,state='超限' if crosses(0.) else '不确定度跨界' if crosses(u) else '符合')
            else:item['state']='待定限值'
            if expected is not None:item['error']=x-expected
        result.append(item)
        if item['split']!='check':groups[p['group']].append((p,item))
    calibration=[]
    for group,data in groups.items():
        requirements={p['residual_limit'] for p,x in data}
        required(len({p['unit'] for p,x in data})==1 and len(requirements)==1,group+' 单位或盲验阈值不一致')
        limit=requirements.pop()
        record=dict(group=group,unit=data[0][0]['unit'],limit=limit,state='待独立验证')
        fit,hold=([x for p,x in data if x['split']==s and 'error' in x] for s in ('fit','hold'))
        record.update(fit_n=len(fit),hold_n=len(hold))
        if fit and hold and len(fit)+len(hold)==len(data):
            bias=mean(x['error'] for x in fit)
            mae=mean(abs(x['error']) for x in hold)
            after=mean(abs(x['error']-bias) for x in hold)
            # Without a correlation model, bound the fit offset by the mean absolute input uncertainty.
            fit_bound=mean(x['uncertainty'] for x in fit)
            worst=max(abs(x['error']-bias)+x['uncertainty']+fit_bound for x in hold)
            original=max(abs(x['error'])+x['uncertainty'] for x in hold)
            record.update(candidate_offset=bias,offset_uncertainty_bound=fit_bound,hold_mae=mae,corrected_mae=after,
                          original_bound=original,corrected_bound=worst,
                          state=('原模型符合' if original<=limit else
                                 '候选待重新冻结与回归' if worst<=limit and after<mae else '需复核模型'))
        calibration.append(record)
    return dict(rows=result,calibration=calibration,
                missing=[x['id'] for x in result if x['state']=='待实测'],
                conflicts=[x['id'] for x in result if x['state'] not in ('符合','待实测')],
                comparisons_complete=bool(result) and all(x['state']=='符合' for x in result),
                calibrated=bool(calibration) and all(x['state']=='原模型符合' for x in calibration))
