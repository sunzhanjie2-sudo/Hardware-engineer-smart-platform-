"""Portable power qualification contract, calculated from the archived cases.

JSON and ZIP are data, never executable. Only declared evidence members are read.
The static package carries no claims of laboratory accreditation or signatures.
"""
from __future__ import annotations
import hashlib, json, math, re
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath, PureWindowsPath
from zipfile import ZipFile, BadZipFile, ZIP_DEFLATED, ZipInfo
from uuid import uuid4

import power_bench
from product_engine import inside

SCHEMA='hwflow.power-qualification.v1'
DOMAINS=dict(requirements='产品规格',design='拓扑与选型',layout='图板审查',model='模型冻结',
             startup='启动与接管',steady='稳态与应力',step='双向动态',loop='控制环路',
             tolerance='容差与组合',fault='故障与恢复',joint='联合对照',thermal='电热与磁件',
             emi='EMI 风险',manufacturing='制造与绝缘',bench='同版样机',calibration='预测校准')
ROLES=('baseline','boundary','sample','fault','diagnostic','candidate')
POLICIES=('limit','compare','observe','pending')
HEX=re.compile(r'[0-9a-f]{64}')
def require(ok,msg):
    if not ok:raise ValueError('全流程验证　'+str(msg))

def token(h):
    return isinstance(h,str) and bool(HEX.fullmatch(h))

def string(x):
    return isinstance(x,str) and bool(x.strip())

def digest(data):
    return hashlib.sha256(data).hexdigest()

def encode(x):
    return json.dumps(x,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(',',':')).encode()

def identify(data):
    return digest(encode({k:v for k,v in data.items() if k!='model_id'}))

def file_hash(p):
    with Path(p).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

def distinct(pairs):
    obj={}
    for k,x in pairs:
        require(k not in obj,'JSON 键重复 '+k)
        obj[k]=x
    return obj

def decode(b):
    value=json.loads(b.decode('utf-8-sig'),object_pairs_hook=distinct)
    encode(value)
    require(isinstance(value,dict),'需要一个 JSON 对象')
    return value

def read(path):return decode(Path(path).read_bytes())

def new_plan(context=None):
    c=context or {}
    return dict(schema=SCHEMA,project=c.get('project_name',''),revision=c.get('revision_code',''),
                board_sha256=c.get('board_sha256') or '',model_id='',package={'path':'验证证据.zip','sha256':''},
                coverage=list(DOMAINS),exclusions=[],cases=[],rules=[],actions=[],bench=[],
                experiments=[],alternatives=[],objectives=[],regression=[],bench_file='',
                requirements=[{k:r.get(k) for k in ('code','title','unit','minimum','maximum','point','condition','method','source')}
                              for r in c.get('requirements',[])])

def member(name):
    require(string(name) and not PureWindowsPath(name).anchor and not any(ch in name for ch in '\\:\x00') and
            not any(p in ('','.','..') or p.endswith((' ','.')) for p in name.split('/')),'证据路径 '+str(name))
    return name

def contractual(plan):
    """Lock planned denominators, mappings and limits independently from observations."""
    return {k:plan[k] for k in ('schema','project','revision','board_sha256','model_id','coverage',
                'exclusions','cases','rules','requirements','bench','objectives','regression','alternatives',
                'actions','experiments','bench_file')}

def seal(source,plan,keys,target):
    """Build a deterministic data-only bundle. Existing evidence is never replaced."""
    target=Path(target)
    require(not target.exists(),'验证包已存在，请选新文件名')
    files={member(x) for x in keys}
    require('model.json' in files and not files.intersection(('plan.lock.json','index.json')),'模型锁或内部索引')
    target.parent.mkdir(parents=True,exist_ok=True)
    tmp=target.with_name(target.name+'.'+uuid4().hex+'.tmp')
    try:
        with ZipFile(tmp,'x',compression=ZIP_DEFLATED) as z:
            hashes={}
            def put(name,body):
                item=ZipInfo(name)
                item.compress_type=ZIP_DEFLATED
                z.writestr(item,body,compresslevel=4)
                hashes[name]=digest(body)
            for name in sorted(files):
                f=inside(source,name)
                require(f.is_file() and f.suffix.lower()!='.raw' and f!=target.resolve(),name)
                put(name,f.read_bytes())
            put('plan.lock.json',encode(contractual(plan)))
            put('index.json',encode(hashes))
        with ZipFile(tmp) as test:require(test.testzip() is None,'ZIP CRC')
        tmp.rename(target)
    finally:tmp.unlink(missing_ok=True)
    return file_hash(target)

class Bundle:
    def __init__(self,z,plan):
        self.z=z
        keys=[member(x.filename) for x in z.infolist()]
        require(1<=len(keys)<=50000 and len(keys)==len(set(k.casefold() for k in keys)),'ZIP 重名或数量')
        require(all(not name.lower().endswith('.raw') for name in keys),'验证包不能包含独立 RAW')
        require(max(i.file_size for i in z.infolist())<=256*1024**2 and
                sum(i.file_size for i in z.infolist())<=3*1024**3,'单项超过 256 MiB 或整包解压超过 3 GiB')
        self.index=decode(z.read('index.json'))
        require(set(self.index)==set(keys)-{'index.json'},'ZIP 清单与文件不一致')
        for name,h in self.index.items():
            with z.open(name) as f:
                require(token(h) and hashlib.file_digest(f,'sha256').hexdigest()==h,name+' 内容变化')
        require(encode(self.json('plan.lock.json'))==encode(contractual(plan)),'工况分母、规格、来源或限值与冻结计划不符')
        model=self.json('model.json')
        require(model['model_id']==identify(model)==plan['model_id'] and model['board_sha256']==plan['board_sha256']
                and model['revision']==plan['revision'],'模型、板次或 PCB 摘要不匹配')
        refs=model['reference']
        require('PCB' in refs and refs['PCB']['sha256']==plan['board_sha256'],'未绑定 PCB')
        for name,ref in refs.items():
            require(self.hash(ref['path'])==ref['sha256'],'冻结输入变化 '+name)
        self.model=model

    def hash(self,name):
        require(member(name) in self.index,'未登记原件 '+name)
        return self.index[name]

    def json(self,name):
        self.hash(name)
        return decode(self.z.read(name))

    def record(self,case):
        val=self.json(case['record'])
        key=case['id']
        require(val['case_id']==key and val['model_id']==self.model['model_id'] and
                val['board_sha256']==self.model['board_sha256'] and val['delta']==case['delta'],
                key+' 工况或回填基线不一致')
        require(val['inputs'] and all(self.hash(p)==h for p,h in val['inputs'].items()),key+' 数据源不符')
        if native:=val.get('ltspice'):
            require(native in val['inputs'],'未登记电路结果 '+key)
            src=self.json(native)
            parent=PurePosixPath(native).parent
            require(src['board_sha256']==val['board_sha256'] and src['model_id']==val['model_id'] and
                    src['case']=={'key':key,**case['delta']},key+' 电路记录错配')
            require(src['raw_sha256'] and all(token(h) for h in src['raw_sha256'].values()) and
                    token(src['solver_sha256']) and token(src['reducer_sha256']) and
                    src['reducer_sha256'] in val['inputs'].values(),key+' 缺求解摘要或原归约程序')
            def src_hash(name):return self.hash((parent/member(name)).as_posix())
            for name,h in {**src['inputs'],**src['derived'],'Flyback.log':src['log_sha256']}.items():
                require(src_hash(name)==h,key+' 网表、日志或派生波形不一致 '+name)
            require(self.json((parent/'case.json').as_posix())==
                    {k:src[k] for k in ('case','board_sha256','model_id','inputs','params')},key+' 输入计划')
            solve=self.json((parent/'solve.json').as_posix())
            require(all(src[k]==v for k,v in solve.items()) and set(solve['raw_sizes'])==set(src['raw_sha256']),key+' 求解记录')
            if self.model.get('templates'):
                template=src['case'].get('source',key)
                original=self.model['templates'][template]
                for name,h in original.items():
                    if name in ('Flyback.cir','run.inc','analysis.inc'):continue
                    if name=='qr_core.lib' and src['case'].get('uvlo_test'):
                        require(case['role']=='diagnostic','控制器变体只能用于诊断')
                    else:require(src['inputs'][name]==h,key+' 器件或寄生库与冻结版不同')
            require(all(src['values'][m['native']]==m['value'] for m in val['metrics'].values() if 'native' in m),
                    key+' 原生数值被改变')
        for k,m in val['metrics'].items():
            x=m['value']
            require(string(k) and string(m['unit']) and (x is None or power_bench.finite(x) or
                (isinstance(x,list) and len(x)==2 and all(power_bench.finite(n) for n in x) and x[0]<=x[1])),
                key+' 无效量值 '+k)
        return val

def judge(x,rule):
    if x is None:return '缺数',None
    if rule['policy']=='pending':return '限值待定',None
    if rule['policy']=='observe':return '记录',None
    low,high=x if isinstance(x,list) else [x,x]
    margins=[]
    if rule.get('min') is not None:margins.append(low-rule['min'])
    if rule.get('max') is not None:margins.append(rule['max']-high)
    m=min(margins)
    passed=m>=0 and (rule.get('include_min',True) or low!=rule.get('min')) and (
        rule.get('include_max',True) or high!=rule.get('max'))
    if rule['policy']=='compare':return ('带内' if passed else '带外'),m
    return ('符合' if passed else '超限'),m

def frontier(plan,measures,verdicts,by_id):
    """Hard constraints and regression coverage precede the non-dominated set."""
    metrics=plan['objectives']
    require(len({a['id'] for a in metrics})==len(metrics),'目标重复')
    result=[];scores={}
    for option in plan['alternatives']:
        key=option['id']
        require(string(key) and not any(row['id']==key for row in result),'候选编号重复')
        tests=option['tests']
        require(tests and all(v in by_id for v in tests.values()),key+' 复验工况')
        require(all((by_id[n].get('option') or 'baseline')==key for n in tests.values()),key+' 混用其他候选工况')
        require(len(set(tests.values()))==len(tests),key+' 不可重复使用同一个工况充抵多项回归')
        missing=sorted(set(plan['regression'])-tests.keys())
        failures=[k for k in tests.values() if not verdicts[k] or any(s!='符合' for s in verdicts[k])]
        values={};score=[]
        for col in metrics:
            require(col['direction'] in ('min','max'),col['id'])
            ref=option['scores'].get(col['id'])
            if not ref:missing.append(col['id']);continue
            require(ref[0] in tests.values(),key+' 目标工况')
            x=measures.get(tuple(ref))
            if not x:missing.append(col['id']);continue
            require(x['unit']==col['unit'],key+' 目标单位')
            value=x['value']
            if not power_bench.finite(value):missing.append(col['id']);continue
            values[col['id']]=value
            score.append(value*(1 if col['direction']=='min' else -1))
        # A comparison can screen alternatives without becoming a product acceptance rule.
        screens=[]
        for rule in plan['rules']:
            if not rule.get('selection_gate'):continue
            for n in sorted(set(tests.values()).intersection(rule['cases'])):
                x=measures.get((n,rule['metric']))
                state,_=judge(x['value'] if x else None,rule)
                if state!='带内':screens.append(rule['id']+' · '+n+' · '+state)
        ready=bool(metrics and plan['regression']) and not failures and not missing and not screens
        result.append(dict(id=key,values=values,missing=missing,unresolved=failures,screened_out=screens,eligible=ready))
        if ready:scores[key]=score
    for item in result:
        key=item['id']
        item['nondominated']=key in scores and not any(
            all(a<=b for a,b in zip(other,scores[key])) and any(a<b for a,b in zip(other,scores[key])) for other in scores.values())
    return result

def evaluate(plan,bundle,external_bench=None):
    # Standalone archives and embedded reports use exactly the preflight contract.
    from power_scope import inspect
    inspect(plan)
    require(plan['schema']==SCHEMA and all(string(plan[k]) for k in ('project','revision')) and
            all(token(plan[k]) for k in ('model_id','board_sha256')),'版本或摘要')
    require(plan['coverage']==list(DOMAINS),'必查领域清单不完整')
    excluded={}
    for e in plan['exclusions']:
        domain=e['domain']
        require(domain in DOMAINS and domain not in {'requirements','model','bench'} and domain not in excluded and
                string(e['reason']) and string(e['reviewer']) and bundle.hash(e['evidence'])==e['sha256'],'不适用依据')
        decision=bundle.json(e['evidence'])
        require(all(decision[k]==plan[k] for k in ('revision','board_sha256','model_id')) and
                all(decision[k]==e[k] for k in ('domain','reviewer','reason')),'不适用依据错版')
        excluded[domain]=e['reason']
    by_id={};measures={};buckets=defaultdict(set);gaps=[];observed=Counter()
    def gap(key,msg):gaps.append(dict(domain=key,issue=msg))
    for c in plan['cases']:
        key=c['id'];dom=c['domain']
        require(string(key) and key not in by_id and dom in DOMAINS and dom not in excluded and
                c['role'] in ROLES and isinstance(c['delta'],dict) and 'key' not in c['delta'] and string(c['title']),
                '工况编号、适用性或偏差 '+str(key))
        if c['role']=='candidate':require(c.get('option') and c['option']!='baseline',key+' 候选标识')
        if c['role'] not in ('diagnostic','candidate'):
            require(not c.get('option') and not c['delta'].get('candidate') and not c['delta'].get('uvlo_test'),key+' 候选不可替代基线')
        by_id[key]=c
        if not c.get('record'):
            if c['role'] not in ('diagnostic','candidate'):gap(dom,key+' 缺试验记录')
            continue
        val=bundle.record(c)
        observed[c['role']]+=1
        for metric,measurement in val['metrics'].items():
            measures[key,metric]=measurement
    require(by_id,'空工况清单')
    seen=set();results=[];verdicts=defaultdict(list);envelope=[]
    formal=defaultdict(set)
    for rule in plan['rules']:
        ref=rule['id'];policy=rule['policy'];scope=rule['cases']
        require(string(ref) and ref not in seen and policy in POLICIES and all(string(rule[k]) for k in ('label','unit','metric','source'))
                and isinstance(scope,list) and scope and len(set(scope))==len(scope),str(ref)+' 规则')
        seen.add(ref)
        require(type(rule.get('selection_gate',False)) is bool and
                (not rule.get('selection_gate') or policy=='compare'),ref+' 仅设计对照可作候选筛查')
        limits=[x for x in (rule.get('min'),rule.get('max')) if x is not None]
        require(all(power_bench.finite(x) for x in limits) and limits==sorted(limits) and
                all(type(rule.get(k,True)) is bool for k in ('include_min','include_max')) and
                bool(limits)==(policy in ('limit','compare')),ref+' 判据与上下限')
        subset=[]
        for key in scope:
            require(key in by_id,ref+' 未知工况 '+key)
            c=by_id[key];domain=c['domain']
            m=measures.get((key,rule['metric']))
            if m is not None:require(m['unit']==rule['unit'],ref+' 工况单位不一致 '+key)
            value=m['value'] if m else None
            state,margin=judge(value,rule)
            r=dict(id=ref,domain=domain,case=key,role=c['role'],metric=rule['metric'],unit=rule['unit'],label=rule['label'],
                   value=value,policy=policy,state=state,margin=margin,minimum=rule.get('min'),maximum=rule.get('max'))
            results.append(r);subset.append(r)
            if policy in ('limit','pending'):verdicts[key].append(state)
            if c['role'] not in ('diagnostic','candidate'):
                if state!='缺数':buckets[domain].add(key)
                if policy=='limit' and state!='缺数':formal[domain].add(key)
                if state in ('超限','限值待定') or (state=='缺数' and policy!='observe'):
                    gap(domain,ref+' · '+key+' · '+state)
        valid=[x for x in subset if x['value'] is not None]
        def edge(x,idx):return x['value'][idx] if isinstance(x['value'],list) else x['value']
        if valid:
            lo=min(valid,key=lambda x:edge(x,0));hi=max(valid,key=lambda x:edge(x,1))
            worst=min((x for x in valid if x['margin'] is not None),key=lambda x:x['margin'],default={})
            envelope.append(dict(id=ref,label=rule['label'],unit=rule['unit'],policy=policy,
                          n=len(valid),planned=len(scope),low=edge(lo,0),low_case=lo['case'],high=edge(hi,1),high_case=hi['case'],
                          margin=worst.get('margin'),worst=worst.get('case'),states=dict(Counter(x['state'] for x in subset))))
    for key,c in by_id.items():
        if c['role'] not in ('candidate','diagnostic') and key not in buckets[c['domain']]:
            gap(c['domain'],key+' 未取得可读量值')
    for b in plan['bench']:
        if pred:=b.get('predict'):
            require(isinstance(pred,list) and len(pred)==2 and pred[0] in by_id and
                    by_id[pred[0]]['role'] not in ('candidate','diagnostic'),b['id']+' 样机预测不得引用候选或诊断工况')
    require(any(c['role']=='baseline' for c in by_id.values()),'无标称工况')
    bench_path=plan.get('bench_file')
    src=None
    if bench_path:
        bundle.hash(bench_path)
        parent=PurePosixPath(bench_path).parent
        def get_original(name):
            path=(parent/member(name)).as_posix()
            require(path!=bench_path and bundle.z.getinfo(path).file_size>0,'原件为空或自引用')
            return bundle.hash(path)
        src=(bundle.z.read(bench_path),get_original)
    bench=power_bench.compare(plan,measures,src)
    for item in bench['rows']:
        if item.get('missing_prediction'):gap('bench',item['id']+' 缺同版预测值')
    registered={}
    for x in plan['requirements']:
        code=x['code']
        require(string(code) and code not in registered,'需求编号 '+code)
        registered[code]=x
        if x['method']=='measurement':
            bound=[p for p in plan['bench'] if p['code']==code]
            if not bound:gap('bench','登记的样机要求缺采集计划 '+code)
            for b in bound:
                require(b['unit']==x['unit'] and b.get('min')==x.get('minimum') and b.get('max')==x.get('maximum'),
                        '实测要求单位或门槛更改 '+code)
        else:
            match=[rule for rule in plan['rules'] if rule.get('code')==code and rule['policy']=='limit']
            if not match:gap('requirements','未绑定正式判据 '+code)
            for rule in match:
                require(rule['unit']==x['unit'] and rule.get('min')==x.get('minimum') and rule.get('max')==x.get('maximum')
                        and all(by_id[k]['role'] not in ('diagnostic','candidate') for k in rule['cases']),
                        '登记要求单位、用途或门槛变化 '+code)
    if not registered:gap('requirements','缺正式规格矩阵')
    if bench['rows']:buckets['bench'].update(x['id'] for x in bench['rows'] if x['state']!='待实测')
    if not bench['comparisons_complete']:gap('bench',f"待测 {len(bench['missing'])}，超限或待判 {len(bench['conflicts'])}")
    if 'calibration' not in excluded:
        buckets['calibration'].update(x['group'] for x in bench['calibration'] if x['hold_n'] and x['fit_n'])
        if not bench['calibrated']:gap('calibration','同版拟合与独立留出验证未完成或原模型偏差未闭环')
    for action in plan['actions']:
        require(action['domain'] in DOMAINS and string(action['issue']) and string(action['next']),'缺行动项信息')
        gap(action['domain'],action['issue']+'。'+action['next'])
    for k in DOMAINS:
        if k in excluded or k in ('calibration','bench'):continue
        if not buckets[k]:gap(k,'缺有效工况')
        elif not formal[k]:gap(k,'缺适用的正式判据')
    summary=[dict(domain=k,title=label,observed=len(buckets[k]),open=sum(x['domain']==k for x in gaps),
                  state='不适用' if k in excluded else '待闭环' if any(x['domain']==k for x in gaps) else '已核对',
                  note=excluded.get(k,'')) for k,label in DOMAINS.items()]
    assessment=dict(schema=SCHEMA,project=plan['project'],revision=plan['revision'],model_id=plan['model_id'],
                 board_sha256=plan['board_sha256'],package_sha256=plan['package']['sha256'],
                 plan_sha256=digest(encode(contractual(plan))),planned=len(by_id),observed=sum(observed.values()),
                 roles=dict(observed),domains=summary,results=results,envelopes=envelope,
                 rules=dict(Counter(x['state'] for x in results if x['role'] not in ('candidate','diagnostic'))),
                 alternatives=frontier(plan,measures,verdicts,by_id),bench=bench,
                 complete=not gaps,open=gaps,physical_release=False)
    if external_bench:
        assessment['preview_only']=power_bench.compare(plan,measures,power_bench.external(external_bench))
    return assessment

def qualify(path,external_bench=None,package_path=None):
    path=Path(path)
    plan=read(path)
    key=plan['package']
    package=inside(path.parent,key['path'])
    if package_path:require(package==Path(package_path).resolve(),'证据包引用不一致')
    require(file_hash(package)==key['sha256'],'验证包摘要不符')
    try:
        with ZipFile(package) as z:
            return evaluate(plan,Bundle(z,plan),external_bench)
    except (BadZipFile,IndexError,KeyError,TypeError,AttributeError,RuntimeError,OverflowError) as exc:
        raise ValueError('验证包格式错误 '+str(exc)) from exc

def compact(a):
    return {k:a[k] for k in ('project','revision','model_id','board_sha256','plan_sha256','package_sha256',
             'planned','observed','roles','rules','domains','complete','physical_release')} | {
             'pending':len(a['open']),'missing_bench':len(a['bench']['missing'])}

def for_report(data,paths,gaps,full=None):
    ref=data.get('qualification')
    if not ref:
        if data.get('workflow_version')=='3.0':gaps.append('V3.0 缺少同版全流程验证计划和证据包。')
        return None
    plan,pack=paths[ref['plan']],paths[ref['package']]
    a=qualify(plan,package_path=pack)
    require(all(a[k]==data[k] for k in ('project','revision','board_sha256')),'与工程报告错版')
    if full is not None:full.update(a)
    for x in a['domains']:
        if x['open']:gaps.append(x['title']+'　全流程验证待闭环 '+str(x['open'])+' 项，见验证矩阵。')
    return compact(a)

def command(args):
    from power_workflow import save_text
    path=args.input.resolve()
    plan=read(path)
    expected=None
    if args.expect_plan:
        from power_scope import match
        expected=match(plan,args.expect_plan)
    target=inside(path.parent,plan["package"]["path"])
    require(target.suffix.lower()=='.zip','验证证据使用 ZIP 扩展名')
    sheets=[p for p in (args.matrix,args.actions) if p]
    outputs=[f.resolve() for f in (args.output,args.bench_template,*sheets) if f]
    require(len(set(outputs))==len(outputs) and not set(outputs).intersection(
            {path,target,*([args.bench.resolve()] if args.bench else []),*([args.expect_plan.resolve()] if expected else [])}),'请将核查结果、模板和数据分别保存')
    if args.output:require(args.output.suffix.lower()=='.json','核查结果使用 JSON 扩展名')
    for p in sheets:require(p.suffix.lower()=='.csv' and not p.exists(),'请为导出表格使用新的 CSV 文件名')
    if args.bench_template:
        require(args.bench_template.suffix.lower()=='.csv' and not args.bench_template.exists(),'待测模板需要新的 CSV 文件名')
    if args.seal_source:
        source=args.seal_source.resolve()
        require(not any(f.is_relative_to(source) for f in outputs),'导出结果须放在证据源目录之外')
        require(source.is_dir() and not path.is_relative_to(source) and not target.is_relative_to(source),
                '请把计划及输出放在证据源目录以外')
        require(not target.exists(),'请为验证包选择未使用的文件名')
        keys=[p.relative_to(source).as_posix() for p in source.rglob('*') if p.is_file()]
        require(all(inside(source,key).stat().st_size<=256*1024**2 for key in keys),'单文件超过归档上限')
        staging=target.with_name(target.name+'.'+uuid4().hex+'.staging')
        try:
            plan["package"]["sha256"]=seal(source,plan,keys,staging)
            with ZipFile(staging) as z:evaluate(plan,Bundle(z,plan))
            staging.rename(target)
            save_text(path,json.dumps(plan,ensure_ascii=False,allow_nan=False,indent=2)+'\n')
        finally:staging.unlink(missing_ok=True)
    a=qualify(path,args.bench)
    if sheets:
        import power_review
        if args.matrix:save_text(args.matrix,power_review.matrix(plan,a))
        if args.actions:save_text(args.actions,power_review.tasks(plan,a))
    if args.bench_template:save_text(args.bench_template,power_bench.template(plan))
    if args.output:save_text(args.output,json.dumps(a,ensure_ascii=False,allow_nan=False,indent=2)+'\n')
    result=compact(a)
    if expected:result["scope_sha256"]=expected
    result.update(next_actions=a["open"][:8])
    if args.output:result["file"]=str(args.output.resolve())
    if args.matrix:result["matrix"]=str(args.matrix.resolve())
    if args.actions:result["actions"]=str(args.actions.resolve())
    if args.bench_template:result["bench_template"]=str(args.bench_template.resolve())
    if args.bench:result["preview_only"]=a["preview_only"]
    return result,3 if args.require_complete and not a["complete"] else 0
