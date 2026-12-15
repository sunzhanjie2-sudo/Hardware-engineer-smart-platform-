"""Bind the actual board and simulation inputs to a new qualification plan, without a DB."""
from __future__ import annotations
import json
from copy import deepcopy
from pathlib import Path

from product_engine import inside
import power_qualification as q

def template(context=None):
    c=context or {}
    return dict(schema='hwflow.power-model.v1',revision=c.get('revision_code',''),
                board_sha256=c.get('board_sha256') or '',
                reference={role:dict(path='',sha256='') for role in ('PCB','SCH','BOM','联合输入','PCB寄生模型','端口矩阵')},
                assumptions=[],model_id='')

def bind(root,plan,model,creating=False):
    """Recompute every declared hash. A declared nonempty value is always a constraint."""
    plan,model=deepcopy(plan),deepcopy(model)
    root=Path(root).resolve()
    q.require(root.is_dir() and plan['schema']==q.SCHEMA and q.string(plan['revision']) and q.string(plan['project']),
              '请先填写项目名称、板次并指定证据源目录')
    q.require(model['revision']==plan['revision'] and model.get('project',plan['project'])==plan['project'],'模型错版')
    refs=model['reference']
    q.require(isinstance(refs,dict) and 'PCB' in refs,'至少需要 PCB 原件')
    seen=set()
    for key,ref in refs.items():
        q.require(q.string(key) and isinstance(ref,dict) and q.string(ref.get('path')),key+' 缺相对路径')
        name=q.member(ref['path'])
        p=inside(root,name)
        q.require(p.is_file() and not p.is_symlink() and 0<p.stat().st_size<=256*1024**2 and
                  p.suffix.lower()!='.raw' and name.lower() not in ('model.json','index.json','plan.lock.json'),
                  key+' 原件缺失、为空或不能用作模型输入')
        q.require(p not in seen,'同一个文件不能重复充当独立模型输入 '+name)
        seen.add(p)
        val=q.file_hash(p)
        q.require(ref.get('sha256')==val or creating and not ref.get('sha256'),key+' 冻结输入变化 '+name)
        ref['sha256']=val
    pcb=refs['PCB']['sha256']
    for doc in (model,plan):
        q.require(doc.get('board_sha256')==pcb or creating and not doc.get('board_sha256'),'图板与项目登记摘要不一致')
        doc['board_sha256']=pcb
    mid=q.identify(model)
    for doc in (model,plan):
        q.require(doc.get('model_id')==mid or creating and not doc.get('model_id'),'模型及场景参数已发生变化')
        doc['model_id']=mid
    return plan,model

def save_new(path,doc):
    blob=(json.dumps(doc,ensure_ascii=False,allow_nan=False,indent=2)+'\n').encode('utf-8')
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('xb') as f:f.write(blob)

def command(args):
    source=Path(args.source).resolve()
    entry=Path(args.input).resolve()
    lock=source/'model.json'
    create=bool(args.draft)
    q.require(create==bool(args.output),'创建时请同时指定 --draft 和 --output。只读复查时省略这两项。')
    snapshot=Path(args.draft).resolve() if create else lock
    original=q.read(entry)
    if create:
        out=Path(args.output).resolve()
        q.require(not entry.is_relative_to(source) and not snapshot.is_relative_to(source) and not out.is_relative_to(source),
                  '请将计划、模型草稿和新计划放在证据源目录外')
        q.require(not out.exists() and not lock.exists() and out.suffix.lower()=='.json' and not out.is_symlink(),
                  '模型锁与已绑定计划都需使用新路径')
        q.require(not original['package'].get('sha256'),'请复制未封包计划。不得复用已归档结果。')
    plan,model=bind(source,original,q.read(snapshot),create)
    if create:
        save_new(lock,model)
        try:
            # The second pass catches changes during the binding operation.
            bind(source,plan,q.read(lock))
            save_new(out,plan)
        except Exception:
            if lock.is_file() and not lock.is_symlink() and q.read(lock)==model:lock.unlink()
            raise
    return dict(project=plan['project'],revision=plan['revision'],model_id=plan['model_id'],
                board_sha256=plan['board_sha256'],references=list(model['reference']),
                created=create,model=str(lock),plan=str(out if create else entry),physical_release=False),0
