"""Distribute the Windows applications and the exact human/machine power workflow."""
from pathlib import Path
import argparse
import hashlib
import json
import re
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

import power_workflow as workflow
from product_engine import read


def reader_files(source):
    """Opt-in: only the QR92 numerical reader, never local job directories or model libraries."""
    from product_engine import inside
    from power_scope import match
    from power_qualification import require,qualify,decode
    source=Path(source).resolve()
    data=decode(source.read_bytes())
    require(data['project']=='92 W QR 反激电源' and data['revision']=='r10' and data['workflow_version']=='3.0',
            '示例应为 r10 本轮报告')
    entries=data['evidence']
    def blob(key):
        item=entries[key]
        f=inside(source.parent,item['path'])
        require(f.is_file() and f.stat().st_size<=16*1024**2,'明细文件或大小异常')
        b=f.read_bytes()
        require(hashlib.sha256(b).hexdigest()==item['sha256'],'示例内容变化 '+key)
        return b
    plan=decode(blob(data['qualification']['plan']))
    scope=Path(__file__).resolve().parent/'examples/qr92_v3/计划/同窗复验范围.json'
    match(plan,scope)
    require(plan['board_sha256']==data['board_sha256'],'板卡摘要不一致')
    q=qualify(inside(source.parent,entries[data['qualification']['plan']]['path']))
    require(q['planned']==q['observed']==222 and q==decode(blob('核查明细')),'未完成的示例或与正式核查不符')
    files={}
    for key,name in (('验证明细','验证明细.html'),('全部工况','工况与裕量.csv'),('待闭环清单','待闭环清单.csv'),
                     ('样机待测','同版样机待测.csv'),('包络与裕量','包络与最小裕量.csv')):
        b=blob(key)
        text=b.decode('utf-8-sig')
        require(not re.search(r'(?i)(?:\b[a-z]:[\\/]|file:///|\\users\\|\.codex[\\/])',text),
                '发现本地路径，请人工核对示例 '+name)
        if name.endswith('.html'):
            require(q['model_id'] in text and q['package_sha256'] in text and '"preview":false' in text,
                    '验证明细尚未绑定最终范围或证据')
        files[name]=b
    index=dict(model=q['model_id'],board=q['board_sha256'],scope=read(scope)['sha256'],
               files={k:hashlib.sha256(v).hexdigest() for k,v in files.items()})
    files['示例索引.json']=(json.dumps(index,ensure_ascii=False,indent=2)+'\n').encode('utf-8')
    return files

def build(dist,qr92_reader=None, *, public_windows=False):
    here=Path(__file__).resolve().parent
    guide=read(workflow.GUIDE)
    name="Hardware-Engineer-Smart-Platform-Windows-x64.zip" if public_windows else "硬件工程师智能平台-便携版.zip"
    target=dist/name
    tmp=dist/(name+"."+uuid4().hex+".tmp")
    try:
        with ZipFile(tmp,"w",ZIP_DEFLATED,compresslevel=4) as z:
            desktop="硬件工程师智能平台"
            z.write(dist/"hwflow.exe","hwflow.exe")
            if public_windows:
                desktop_dir=dist/desktop
                z.write(desktop_dir/(desktop+".exe"),desktop+".exe")
                for file in sorted(desktop_dir.joinpath("_runtime").rglob("*")):
                    if file.is_file():
                        z.write(file,file.relative_to(desktop_dir).as_posix())
                from distribution_notices import add_notices
                add_notices(z,here)
            else:
                z.write(dist/(desktop+".exe"),desktop+".exe")
            z.write(here/"AGENTS.md","AGENTS.md")
            z.write(workflow.GUIDE.parent/"便携版说明.md","README.md")
            z.write(workflow.GUIDE,workflow.SNAPSHOT)
            if guide.get("qualification"):
                z.writestr(workflow.QUAL,workflow.format_guide(guide,"qualification").encode("utf-8"))
                z.writestr(workflow.MODEL,workflow.format_guide(guide,"model").encode("utf-8"))
                z.write(workflow.GUIDE.parent/"验证与回填.md",workflow.METHOD)
                z.write(workflow.GUIDE.parent/"v2.0/workflow.json","workflow/v2.0/workflow.json")
                example=here/"examples/qr92_v3"
                z.write(example/'README.md','示例/92W-QR/README.md')
                if qr92_reader:
                    for filename,contents in reader_files(qr92_reader).items():
                        z.writestr('示例/92W-QR/'+filename,contents)
            for relative in guide.get("pcb_review", {}).values():
                z.write(workflow.GUIDE.parent / relative, "workflow/" + relative)
            z.write(workflow.specification(guide),workflow.SPEC)
            z.write(workflow.GUIDE.parent/"report.css",workflow.CSS)
            from power_report import NAVIGATION
            z.write(workflow.GUIDE.parent/NAVIGATION,"workflow/"+NAVIGATION)
            if profile:=guide["report_format"].get("figure_profile"):
                z.write(workflow.GUIDE.parent/profile["reference"],"workflow/"+profile["reference"])
            for fmt,path in (("markdown",workflow.BRIEF),("html",workflow.TEMPLATE),("input",workflow.DATA),("schema",workflow.SCHEMA)):
                z.writestr(path,workflow.format_guide(guide,fmt).encode("utf-8"))
            z.write(here/"power_board_figures.py","workflow/绘图/power_board_figures.py")
            z.write(workflow.GUIDE.parent/"kicad_board_view.py","workflow/绘图/kicad_board_view.py")
            z.write(workflow.GUIDE.parent/"export_stackup.py","workflow/绘图/export_stackup.py")
            z.write(workflow.GUIDE.parent/"stackup_components.py","workflow/绘图/stackup_components.py")
            z.write(workflow.GUIDE.parent/"stackup-view-v2.js","workflow/stackup-view-v2.js")
            z.write(workflow.GUIDE.parent/"stackup-view-v1.js","workflow/stackup-view-v1.js")
        with ZipFile(tmp) as z:
            if bad:=z.testzip():raise ValueError("便携包校验失败　"+bad)
        tmp.replace(target)
    finally:tmp.unlink(missing_ok=True)
    return target


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument('distribution',type=Path)
    p.add_argument('--qr92-reader',type=Path,help='附带脱离工程目录可看的 92 W 数值示例，指定已核对的报告输入')
    p.add_argument('--public-windows',action='store_true',help='附带独立 Qt 运行时和第三方许可')
    args=p.parse_args()
    print(build(args.distribution.resolve(),args.qr92_reader,public_windows=args.public_windows))
