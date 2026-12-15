"""Independent pre-run scope checkpoint. Results, file locations and post-run actions may change."""
from __future__ import annotations
from collections import Counter
from pathlib import Path
import json
from power_qualification import (DOMAINS,ROLES,POLICIES,SCHEMA,encode,digest,read,
                                 require,string,token,contractual)
from power_bench import finite,validate_plan

NAME='hwflow.power-scope.v1'
REGISTRY={'cases':'id','rules':'id','bench':'id','requirements':'code','objectives':'id',
          'alternatives':'id','exclusions':'domain','experiments':'group'}

def scope(plan):
    spec=contractual(plan)
    out={k:v for k,v in spec.items() if k not in ('actions','bench_file','cases')}
    out['cases']=[{k:v for k,v in c.items() if k!='record'} for c in spec['cases']]
    return out

def lookup(items,key):
    require(isinstance(items,list) and all(string(v[key]) for v in items),'计划需要非空的条目名称')
    data={v[key]:v for v in items}
    require(len(data)==len(items),'计划有重复的 '+key)
    return data

def inspect(plan):
    body=scope(plan)
    require(body['schema']==SCHEMA and all(string(body[k]) for k in ('project','revision')) and
       token(body['model_id']) and token(body['board_sha256']) and body['coverage']==list(DOMAINS),
       '计划需要同一项目、板次、板卡、模型和覆盖领域')
    reg={k:lookup(body[k],v) for k,v in REGISTRY.items()}
    cases=reg['cases']
    require(any(r['role']=='baseline' for r in cases.values()),'缺少基线工况')
    require(reg['rules'],'缺少判据')
    for c in cases.values():
        require(c['role'] in ROLES and c['domain'] in DOMAINS and c['domain'] not in reg['exclusions']
                and string(c['title']) and isinstance(c['delta'],dict) and 'key' not in c['delta'],c['id']+' 工况定义')
        if c['role']=='candidate':
            require(string(c.get('option')) and c['option']!='baseline','缺少候选编号')
            require(c['delta'].get('candidate',c['option'])==c['option'],c['id']+' 候选身份与参数不符')
        if c['role'] not in ('diagnostic','candidate'):
            require(not c.get('option') and not c['delta'].get('candidate') and not c['delta'].get('uvlo_test'),
                     c['id']+' 工况身份不符')
    for name,e in reg['exclusions'].items():
        require(name in DOMAINS and name not in ('requirements','model','bench')
                and string(e['reason']) and string(e['reviewer']) and string(e['evidence']) and token(e['sha256']),
                '不适用声明 '+name)
    used=set()
    for key,rule in reg['rules'].items():
        values=[rule[k] for k in ('min','max') if rule.get(k) is not None]
        require(all(string(rule[k]) for k in ('label','metric','unit','source')) and rule['policy'] in POLICIES
                and all(finite(v) for v in values) and values==sorted(values) and
                bool(values)==(rule['policy'] in ('limit','compare')) and
                all(type(rule.get(k,True)) is bool for k in ('include_min','include_max'))
                 and type(rule.get('selection_gate',False)) is bool and
                 (not rule.get('selection_gate') or rule['policy']=='compare'),key+' 规则')
        ids=rule['cases']
        require(isinstance(ids,list) and ids and len(ids)==len(set(ids)) and set(ids)<=cases.keys(),key+' 范围')
        used.update(ids)
        if rule.get('code') in reg['requirements'] and rule['policy']=='limit':
            req=reg['requirements'][rule['code']]
            require(rule['unit']==req['unit'] and rule.get('min')==req.get('minimum') and rule.get('max')==req.get('maximum')
                    and all(cases[n]['role'] not in ('candidate','diagnostic') for n in ids),
                    key+' 登记要求单位、用途或门槛变化')
    tests=body['regression']
    require(isinstance(tests,list) and all(string(x) for x in tests) and len(set(tests))==len(tests),'回归项须唯一')
    for key,x in reg['objectives'].items():
        require(x.get('direction') in ('min','max') and string(x.get('unit')),key+' 设计目标')
    for key,x in reg['alternatives'].items():
        links=x.get('tests')
        require(isinstance(links,dict) and links and set(links.values())<=cases.keys() and
                len(set(links.values()))==len(links),key+' 回归工况重复或缺失')
        for n in links.values():
            c=cases[n]
            require(c['role']!='diagnostic' and (c.get('option') or 'baseline')==key,key+' 不能混用候选或诊断工况')
        require(isinstance(x['scores'],dict) and x['scores'].keys()<=reg['objectives'].keys(),key+' 设计目标名称')
        for ref in x['scores'].values():
            require(isinstance(ref,list) and len(ref)==2 and ref[0] in links.values() and string(ref[1]),key+' 目标工况')
    for key,x in reg['experiments'].items():
        members=x['cases']
        require(members and isinstance(members,list) and len(members)==len(set(members)) and set(members)<=cases.keys(),
                key+' 试验组')
    for b in plan['bench']:
        if pred:=b.get('predict'):
            require(isinstance(pred,list) and len(pred)==2 and pred[0] in cases and string(pred[1]) and
                    cases[pred[0]]['role'] not in ('candidate','diagnostic'),b['id']+' 预测工况不可使用候选或诊断结果')
    validate_plan(plan)
    untested=sorted(cases.keys()-used)
    missing_domains=sorted(set(DOMAINS)-{'bench','calibration'}-{c['domain'] for c in cases.values()}-set(reg['exclusions']))
    return dict(schema=NAME,sha256=digest(encode(body)),scope=body,planned=len(cases),checks=sum(len(r['cases']) for r in plan['rules']),
                roles=dict(Counter(c['role'] for c in cases.values())),bench=len(plan['bench']),
                uncovered=untested,missing_domains=missing_domains)

def compare(before,current):
    require(before['schema']==NAME and digest(encode(before['scope']))==before['sha256'],'原计划快照自身摘要不符')
    a,b=before['scope'],current['scope']
    require(a['project']==b['project'],'计划对照须属于同一项目')
    changes={}
    for k,column in REGISTRY.items():
        left,right=lookup(a[k],column),lookup(b[k],column)
        if encode(a[k])==encode(b[k]):continue
        delta=dict(removed=sorted(left.keys()-right.keys()),added=sorted(right.keys()-left.keys()),
            changed=sorted(i for i in left.keys()&right.keys() if encode(left[i])!=encode(right[i])))
        if not any(delta.values()):delta['order_changed']=True
        changes[k]=delta
    fields=sorted(k for k in set(a)|set(b) if k not in REGISTRY and encode(a.get(k))!=encode(b.get(k)))
    return dict(unchanged=before['sha256']==current['sha256'],before=before['sha256'],after=current['sha256'],
                fields=fields,changes=changes,planned=current['planned'])

def match(plan,file):
    diff=compare(read(file),inspect(plan))
    require(diff['unchanged'],'求解前后批准范围不一致。请用 power-plan --against 查看变更。')
    return diff['before']

def command(args):
    plan=read(args.input)
    table=getattr(args,'bench_template',None)
    if table:
        require(not args.against and not table.exists() and table.suffix.lower()=='.csv' and plan['bench'],
                '用有效待测计划另存为新 CSV。对比模式不能同时导出。')
    if args.against:
        # Report a dropped baseline or relaxed threshold even when the new scope
        # would fail preflight. Comparing a change never authorizes sealing it.
        body=scope(plan)
        for k,column in REGISTRY.items():lookup(body[k],column)
        c=dict(scope=body,sha256=digest(encode(body)),planned=len(body['cases']))
        result=compare(read(args.against),c)
        return result,0 if result['unchanged'] else 3
    c=inspect(plan)
    result={k:v for k,v in c.items() if k!='scope'}
    if args.freeze:
        file=args.freeze.resolve()
        require(file!=args.input.resolve() and not file.exists() and file.suffix.lower()=='.json','快照需使用新 JSON 文件名')
        file.parent.mkdir(parents=True,exist_ok=True)
        with file.open('x',encoding='utf-8',newline='\n') as f:
            json.dump(c,f,ensure_ascii=False,allow_nan=False,indent=2)
            f.write('\n')
        result['file']=str(file)
    if table:
        from power_bench import template
        table.parent.mkdir(parents=True,exist_ok=True)
        with table.open('x',encoding='utf-8',newline='') as f:f.write(template(plan))
        result['template']=str(table.resolve())
    return result,0
