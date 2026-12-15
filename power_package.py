"""Portable R&D review, independent of the platform DB and current delivery.

The outer ZIP contains only the declared evidence, the data, the regenerated
report, a reader note and an integrity manifest. It cannot issue a release.
"""
from __future__ import annotations
import hashlib, json, os, tempfile
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile,ZIP_DEFLATED,ZipInfo
from power_workflow import GUIDE
from power_qualification import read,decode,require,member,digest,file_hash
from power_report import render,verify_html
from power_report_data import evidence_paths
from current_delivery import unpack_report,REPORT

SCHEMA='hwflow.research-package.v1'
INDEX='复核索引.json'
INPUT='report.json'
START='先读我.md'

def files(data):
    out={}
    for name,e in data['evidence'].items():
        k=member(e['path'].replace('\\','/'))
        require(not any(os.path.isreserved(w) for w in k.split('/')) and Path(k).suffix.lower()!='.raw',
                '复核包不接受独立 RAW 或保留路径 '+k)
        if k in out:require(out[k]==e['sha256'],'同一证据有不同摘要 '+name)
        out[k]=e['sha256'].lower()
    paths=[*out,INPUT,REPORT,INDEX,START]
    require(len(paths)==len({p.casefold() for p in paths}),'复核包文件名重复')
    return out

def summary(a,entries):
    qa=a.get('qualification') or {}
    return dict(schema=SCHEMA,project=a['project'],revision=a['revision'],status=a['status'],
       board_sha256=a['board_sha256'],workflow_version=a['workflow_version'],template_version=a['template_version'],
       model_id=qa.get('model_id'),plan_sha256=qa.get('plan_sha256'),document_sha256=a['document_sha256'],
       complete=a['complete'],physical_release=False,planned=qa.get('planned'),observed=qa.get('observed'),
       open_count=qa.get('pending'),missing_bench=qa.get('missing_bench'),files=entries)

def note(a,entries):
    qa=a.get('qualification') or {}
    parts=[f"# {a['project']} · {a['revision']}　{a['status']}","",
           "解压完整目录。先读 [工程验证报告](工程验证报告.html) 的第 01 章与第 09 章，附录 B 可展开核查记录。"]
    for k,m in [('验证明细.html','交互复验明细'),('待闭环清单.csv','待闭环清单'),('工况与裕量.csv','量值及裕量'),
                ('同版样机待测.csv','空白采集表'),('预测与实测对照.csv','同版预测与实测对照'),('冻结/范围变更.json','范围变化')]:
        if k in entries:parts.append(f"- [{m}]({k})")
    if qa:
        parts.extend(["",f"本次取得 {qa['observed']}/{qa['planned']} 组记录。验证矩阵待闭环 {qa['pending']} 项，待实测 {qa['missing_bench']} 条。"
           "同一问题可能在报告、验证规则和行动清单中分别出现，不能相加。"])
    parts.extend(["","## 复核","",f"使用同版硬件工程师智能平台，设计流程 V{a['workflow_version']}，报告模板 V{a['template_version']}。"
       "在平台目录运行以下命令并填入实际文件路径。复核不联网，不调用求解器，不改变当前交付或签发状态。","",
       "~~~powershell",r'.\hwflow.exe power-package --verify "复核包完整路径.zip"',
       r'.\hwflow.exe power-report --input "解压目录\report.json" --output "复现.html"',"~~~","",
       "复核索引列出每个文件的摘要。通过一致性检查仅表示报告可由包内数据复现，不证明试验真实性、产品合格或已签发。"
       "本包只含报告输入所列证据，原生工程软件及其许可另备。"])
    return ('\n'.join(parts)+'\n').encode('utf-8')

def verify(path):
    guide=read(GUIDE)
    with ZipFile(path) as z:
        names=[member(p.filename) for p in z.infolist()]
        require(4<=len(names)<=50000 and len(set(v.casefold() for v in names))==len(names),'复核包文件名或数量')
        require(max(p.file_size for p in z.infolist())<=3*1024**3 and sum(p.file_size for p in z.infolist())<=6*1024**3,
                '复核包超过容量限制')
        for k in (REPORT,INDEX,INPUT,START):
            require(z.getinfo(k).file_size<=(256 if k==REPORT else 64)*1024**2,'报告或索引体积异常')
        data=decode(z.read(INPUT))
        expected=files(data)
        require(set(names)=={*expected,REPORT,INDEX,INPUT,START},'缺少登记证据或存在未登记文件')
        meta=decode(z.read(INDEX))
        hashes={}
        for k in sorted(set(names)-{INDEX}):
            with z.open(k) as stream:hashes[k]=hashlib.file_digest(stream,'sha256').hexdigest()
        require(hashes==meta['files'] and all(hashes[k]==v for k,v in expected.items()),'复核包内容摘要不符')
        raw=z.read(REPORT)
        audit=verify_html(raw.decode('utf-8-sig'),guide,data['board_sha256'],data['revision'])
        require(meta==summary(audit,hashes) and z.read(START)==note(audit,expected),'报告与复核索引不符')
    with tempfile.TemporaryDirectory(prefix="hw-qr-") as temp:
        # Extract only declared, checked evidence, never run embedded programs.
        actual=unpack_report(path,Path(temp))
        require(actual==data,'解包前后输入不一致')
        page,rebuilt=render(guide,data,Path(temp))
        require(rebuilt==audit and raw==page.encode('utf-8'),'原件重建的正文或判定发生变化')
    return {k:v for k,v in meta.items() if k!='files'}|dict(members=len(names),sha256=file_hash(path),file=str(Path(path).resolve()))

def build(source,dest):
    source=Path(source).resolve()
    dest=Path(dest).resolve()
    require(source.suffix.lower()=='.json' and dest.suffix.lower()=='.zip' and not dest.exists(),
            '请指定报告输入 JSON 和未使用的 ZIP 文件名')
    original=source.read_bytes()
    data=decode(original)
    expected=files(data)
    paths=evidence_paths(source.parent,data)
    lookup={data['evidence'][k]['path'].replace('\\','/'):p for k,p in paths.items()}
    page,a=render(read(GUIDE),data,source.parent)
    require(data['board_sha256'] and data['project'] and data['revision'],'报告需绑定项目、板次和图板')
    temp=dest.with_name(dest.name+'.'+uuid4().hex+'.tmp')
    dest.parent.mkdir(parents=True,exist_ok=True)
    try:
        with ZipFile(temp,'x',ZIP_DEFLATED) as z:
            hashes={}
            def put(k,v):
                entry=ZipInfo(k)
                entry.compress_type=ZIP_DEFLATED
                z.writestr(entry,v,compresslevel=4)
                hashes[k]=digest(v)
            for k in sorted(expected):
                blob=lookup[k].read_bytes()
                require(digest(blob)==expected[k],'归档时证据变化 '+k)
                put(k,blob)
            put(INPUT,original)
            put(REPORT,page.encode('utf-8'))
            put(START,note(a,expected))
            put(INDEX,(json.dumps(summary(a,hashes),ensure_ascii=False,allow_nan=False,indent=2)+'\n').encode('utf-8'))
        result=verify(temp)
        require(file_hash(source)==digest(original) and not dest.exists(),'归档时输入或目标变化')
        temp.rename(dest)
        return result|dict(file=str(dest))
    finally:temp.unlink(missing_ok=True)

def command(args):
    if args.input:
        require(args.output,'打包需要 --output')
        result=build(args.input,args.output)
    else:
        require(not args.output,'复核已有 ZIP 时不另写文件')
        result=verify(args.verify.resolve())
    return result,3 if args.require_complete and not result['complete'] else 0
