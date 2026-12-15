"""Portable review rows for every V3 topology. Inputs are the sealed plan and re-evaluated audit."""
from __future__ import annotations
from collections import defaultdict
import csv
import io

ROLES=dict(baseline="基准",boundary="边界",sample="分层抽样",fault="故障",diagnostic="诊断",candidate="候选")
USE=dict(limit="正式判据",compare="设计对照",observe="仅记录",pending="待定限值")
SPLIT=dict(check="核查",fit="拟合",hold="独立留出")

def text(x):
    if x is None:return "—"
    if isinstance(x,(tuple,list)):return " 至 ".join(text(v) for v in x)
    if isinstance(x,float):return f"{x:.9g}"
    return str(x)

def limits(rule):
    low=rule.get('min')
    high=rule.get('max')
    if low is None and high is None:return "—"
    if low is not None and low==high:return "= "+text(low)
    a=("≥ " if rule.get('include_min',True) else "> ")+text(low) if low is not None else ""
    b=("≤ " if rule.get('include_max',True) else "< ")+text(high) if high is not None else ""
    return "，".join(filter(None,(a,b)))

def csv_text(head,rows):
    out=io.StringIO(newline="")
    w=csv.writer(out,lineterminator="\r\n")
    def cell(v):
        if isinstance(v,(tuple,list)):v=text(v)
        if isinstance(v,str) and v.lstrip().startswith(("=","@","-","+")):return "'"+v
        return v
    w.writerow(head)
    w.writerows([cell(v) for v in row] for row in rows)
    return "\ufeff"+out.getvalue()

def matrix(plan,a):
    cases={c["id"]:c for c in plan["cases"]}
    labels={d["domain"]:d["title"] for d in a["domains"]}
    keys={r["id"]:r for r in plan["rules"]}
    def rows():
        for x in a["results"]:
            c=cases[x["case"]];r=keys[x["id"]]
            v=x["value"]
            lo,hi=v if isinstance(v,list) else (v,v)
            yield (x["case"],labels[x["domain"]],ROLES[x["role"]],c["title"],x["id"],x["label"],
                   r.get('code'),USE[x["policy"]],lo,hi,x["unit"],r.get("min"),r.get("max"),limits(r),
                   x["margin"],x["state"],r["source"],c.get("record"),a["revision"],a["model_id"])
    return csv_text(["工况","领域","角色","条件","规则号","指标","规格号","用途","最小值","最大值","单位","下限",
                     "上限","边界含义","裕量","结论","判据来源","包内记录","板次","模型 SHA-256"],rows())

def tasks(plan,a):
    labels={d["domain"]:d["title"] for d in a["domains"]}
    follow={(x["domain"],x["issue"]+'。'+x["next"]):x for x in plan["actions"]}
    failed={(x["domain"],x["id"]+' · '+x["case"]+' · '+x["state"]):x for x in a["results"]
            if x['role'] not in ('candidate','diagnostic') and x['state'] in ('超限','缺数','限值待定')}
    case={c['id']:c for c in plan['cases']}
    def rows():
        for x in a["open"]:
            key=x["domain"],x["issue"]
            t=follow.get(key,{})
            r=failed.get(key,{})
            reason=t.get("issue",x["issue"])
            kind=r.get("state","处置" if t else "复核")
            suggestion=t.get("next") or dict(超限="核对适用条件和原记录。定位原因，另建候选后复验。",缺数="补齐对应原记录或重跑。",限值待定="登记正式条件与允许值后重新核查。").get(kind,"")
            yield (a['revision'],labels[key[0]],kind,r.get('case'),r.get('id'),reason,r.get('value'),
                   r.get('unit'),r.get('margin'),suggestion,case.get(r.get('case'),{}).get('record'),
                   "","","","","",a['plan_sha256'])
    return csv_text(["板次","领域","类型","工况","规则","问题","量值","单位","裕量","建议动作","包内记录",
                     "责任人","原因","变更","复验依据","复核结论","计划 SHA-256"],rows())

def chapter(plan,a,table,esc):
    """The fixed report keeps its original non-collapsible tables and navigation."""
    keys={r["id"]:r for r in plan["rules"]}
    rows=defaultdict(list);important=[]
    for r in a["results"]:
        line=[r["case"],ROLES[r['role']],r['label'],text(r["value"]),r['unit'],limits(keys[r["id"]]),
              text(r['margin']),USE[r["policy"]],r["state"]]
        rows[r["domain"]].append(line)
        if r['state']=='超限' and r['role'] not in ('candidate','diagnostic'):important.append(line)
    def section(title,inner):
        return '<details class="native-records"><summary>'+esc(title)+'</summary>'+inner+'</details>'
    head=['工况','角色','指标','量值','单位','界限','裕量','用途','状态']
    # A fragment on a descendant opens its enclosing details element in browsers.
    contents=['<p id="power-qa-matrix">实装基线、边界、分层抽样及故障按各自判据判断。候选与诊断仅供对照。汇总规则可能与正文引用同一证据，超限数不相加。完整精度见核查记录。</p>']
    if important:contents.append(table('需处置的正式判据',head,important,wide=True))
    unresolved=defaultdict(list)
    for x in a['open']:unresolved[x['domain']].append(x['issue'])
    for d in a['domains']:
        domain=d['domain'];lines=rows[domain]
        if domain=='bench':
            lookup={r['id']:r for r in plan['bench']}
            lines=[[r["id"],SPLIT[r["split"]],lookup[r["id"]]["point"],text(r["prediction"]),text(r.get('actual')),
                    text(r.get('uncertainty')),r["unit"],limits(lookup[r['id']]),r["state"]] for r in a["bench"]["rows"]]
            cols=['编号','用途','测点','预测','实测','不确定度','单位','限值','判定']
        elif domain=='calibration':
            lines=[[r['group'],r['fit_n'],r['hold_n'],r['unit'],text(r.get('candidate_offset')),text(r.get('hold_mae')),
                    text(r.get('corrected_mae')),text(r.get('limit')),r['state']] for r in a['bench']['calibration']]
            cols=['校准组','拟合数','留出数','单位','候选偏置','原平均绝对误差','校正后误差','复核线','判定']
        else:cols=head
        detail='<p>'+esc(d['note'])+'</p>' if d['note'] else ''
        if unresolved[domain]:
            detail+='<ul>'+''.join('<li>'+esc(x)+'</li>' for x in unresolved[domain])+'</ul>'
        if lines:detail+=table(d["title"]+'核查',cols,lines,wide=True)
        title=f'{d["title"]}　{d["state"]}　·　有据 {d["observed"]}　·　待闭环 {d["open"]}'
        contents.append(section(title,detail))
    if a['alternatives']:
        lines=[]
        for r in a['alternatives']:
            reasons=r['missing']+r['unresolved']+r['screened_out']
            position='未入选' if not r['eligible'] else '非支配' if r['nondominated'] else '受支配'
            lines.append([r["id"],"、".join(k+' '+text(v) for k,v in r['values'].items()),position,
                          "、".join(reasons) or '—'])
        contents.append(section('候选回归与多目标筛选',table('计算筛选，不代表采纳',['方案','目标值','筛选','缺口或未通过项'],lines)))
    return ('<details class="native-records"><summary>全流程验证矩阵</summary>'+
            ''.join(contents)+'</details>')
