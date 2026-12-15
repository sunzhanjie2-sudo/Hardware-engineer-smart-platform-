"""The R&D view is separate from the project's controlled current-delivery folder."""
from __future__ import annotations
from pathlib import Path
import json

from product_engine import inside
from power_qualification import read,require,file_hash
from power_workflow import GUIDE,save_text

FOLDER='研发验证'
MANIFEST='在研版本.json'
SCHEMA='hwflow.power-research.v1'

def latest(root,project,verify=True):
    directory=inside(root,FOLDER)
    source=inside(directory,MANIFEST)
    if not source.is_file():return None
    card=read(source)
    require(card['schema']==SCHEMA and card['project_id']==project,'在研记录项目不符')
    result={k:v for k,v in card.items() if k!='files'}
    for label,a in card['files'].items():
        require(label in ('report','input','dashboard','plan','bundle'),'在研文件角色')
        p=inside(directory,a['path'])
        if verify:require(p.is_file() and file_hash(p)==a['sha256'],'在研登记后文件变化 '+label)
        result[label]=str(p)
    require({'report','input','plan','bundle'}<=card['files'].keys(),'在研登记不完整')
    return result

def guard_delivery(root,project,revision,audit):
    """A registered study cannot be bypassed by republishing a legacy rendering."""
    study=latest(root,project)
    if not study or revision<study['revision_id']:return
    qa=audit.get('qualification') or {}
    require(audit.get('workflow_version')==study['workflow_version'] and qa.get('complete'),
            '已启用同版验证流程，待闭环时保留当前交付。')
    if study['revision_id']==revision:
        plan=read(study['plan'])
        require(study['complete'] and study['board_sha256']==audit['board_sha256'] and
                study['model_id']==qa['model_id'] and plan['package']['sha256']==qa['package_sha256'],
                '请先核对并登记同一图板、模型和验证证据包的完整在研结果。')

def register(flow,revision,source,dashboard=None):
    from power_report import render,verify_html
    info=flow.revision(revision)
    root=inside(info['root'],FOLDER)
    source=Path(source).resolve()
    require(source.is_relative_to(root) and source.parent!=root and source.suffix.lower()=='.json',
            '在项目的研发验证目录下为本次研究建立独立子目录')
    guide=read(GUIDE)
    data=read(source)
    cad=flow.plan(revision)['cad']
    require(cad and file_hash(Path(cad).with_suffix('.kicad_pcb'))==data['board_sha256'] and
            data['revision']==info['code'] and data['project']==info['project_name'],'登记项目、板次或图板不一致')
    require(data.get('workflow_version')==guide['version'] and data.get('qualification'),'缺少本版验证计划')
    ref=data['qualification']
    files={'input':source,**{k:inside(source.parent,data['evidence'][ref[t]]['path']) for k,t in
                             (('plan','plan'),('bundle','package'))}}
    before={key:file_hash(f) for key,f in files.items()}
    planned=read(files['plan'])['requirements']
    req={x['code']:x for x in planned}
    registered=flow.requirements(revision)
    require(len(planned)==len(req)==len(registered),'登记规格数量与验证计划不符')
    for rule in registered:
        code=rule['code']
        require(code in req and all(rule.get(k)==req[code].get(k) for k in ('unit','minimum','maximum','method','condition','point')),
                '登记规格与计划不符 '+code)
    if dashboard:
        p=Path(dashboard).resolve()
        require(p.is_file() and p.suffix.lower()=='.html' and p.is_relative_to(source.parent),'详情文件请放在当前研究目录')
        require(any(inside(source.parent,f['path'])==p for f in data['evidence'].values()),'详情页须在同版报告证据中')
        files['dashboard']=p
        before['dashboard']=file_hash(p)
    page,audit=render(guide,data,source.parent)
    require('qualification' in audit,'无法核对验证记录')
    qa=audit['qualification']
    from project_report import report_name
    report=inside(inside(source.parent,'全流程报告'),report_name(info))
    require(report not in files.values() and all(report!=inside(source.parent,e['path']) for e in data['evidence'].values()),
            '在研报告路径冲突')
    require(all(file_hash(files[k])==h for k,h in before.items()),'登记中输入变化')
    save_text(report,page)
    require(verify_html(report.read_text('utf-8-sig'),guide,data['board_sha256'],info['code'])==audit,'在研报告复核失败')
    require(all(file_hash(files[k])==h for k,h in before.items()) and
            file_hash(Path(cad).with_suffix('.kicad_pcb'))==data['board_sha256'],'登记期间图板或证据变化')
    files['report']=report
    card=dict(schema=SCHEMA,project_id=info['project'],project=info['project_name'],revision_id=revision,
              revision=info['code'],workflow_version=audit['workflow_version'],board_sha256=data['board_sha256'],
              model_id=qa['model_id'],status=audit['status'],complete=audit['complete'],physical_release=False,
              observed=qa['observed'],planned=qa['planned'],pending=qa['pending'],
              files={k:dict(path=f.relative_to(root).as_posix(),sha256=file_hash(f)) for k,f in files.items()})
    save_text(root/MANIFEST,json.dumps(card,ensure_ascii=False,indent=2)+'\n')
    return latest(info['root'],info['project'])
