"""Portable power-design instructions, report outline, and revision-specific evidence."""
from __future__ import annotations

import hashlib
from html import escape
import json
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

from kicad_review import sha256
from product_engine import RECIPE, read


GUIDE = RECIPE.parent / "power-supply" / "workflow.json"
SNAPSHOT = "workflow/power-supply.json"
TEMPLATE = "workflow/电源工程报告模板.html"
SPEC = "workflow/开关电源工程报告格式规范-v1.2.html"
CSS = "workflow/report.css"
BRIEF = "workflow/AI设计流程.md"
DATA = "workflow/报告数据模板.json"
SCHEMA = "workflow/报告数据格式.json"
QUAL = "workflow/资格核查模板.json"
MODEL = "workflow/模型输入模板.json"
METHOD = "workflow/验证与回填.md"


def enabled(profile):
    return profile.get("workflow") == "power-supply" or profile["template"] in ("buck48-r04", "qr92-r06")


def as_markdown(guide):
    lines = ["# " + guide["title"], "", guide["scope"], "", "## 开始项目", ""]
    lines.extend("- " + item for item in guide["start"])
    for index, step in enumerate(guide["steps"], 1):
        lines.extend(["", f"## {index}. {step['title']}", "", "输入包括" + "、".join(step["inputs"]) + "。", ""])
        lines.extend("- " + action for action in step["actions"])
        lines.extend(["", "交付" + "、".join(step["evidence"]) + "。", step["decision"]])
        if step["id"] == "cad" and (pcb_review := guide.get("pcb_review")):
            lines.extend(["", f"[电源 PCB 设计要点]({pcb_review['guide']}) · "
                          f"[结构化检查项与资料来源]({pcb_review['checklist']}) · "
                          f"[可填写的 Excel 清单]({pcb_review['workbook']})"])
            if safety := pcb_review.get("safety"):
                lines.append(f"[安规审查与绝缘路径记录]({safety})")
    if iteration := guide.get('iteration'):
        lines.extend(['','## '+iteration['title'],'',iteration['trigger']])
        for stage in iteration['steps']:
            lines.extend(['','### '+stage['title'],''])
            lines.extend('- '+action for action in stage['actions'])
        lines.extend(['','本轮记录包含'+'、'.join(iteration['record_columns'])+'。',iteration['decision']])
    if guide.get("qualification"):
        lines.extend(["","## 同版验证与样机回填","",
          "按[模型输入模板](模型输入模板.json)登记 PCB、原理图、物料、计算器参数、寄生与场解原件。power-model 核实摘要后输出绑定计划，求解前再复查。",
          "按[验证与回填](验证与回填.md)填写[资格核查模板](资格核查模板.json)。新建报告保留 workflow_version 与 qualification，计划与验证 ZIP 都须列入报告证据。旧版可复现，不能替代新板的验证矩阵。",
          "读取登记样机要求，填入同版预测值。导出待测 CSV，原件和报告分别核对。外部数据预览不签发。见文末工具入口。"])
    lines.extend(["", "## 报告结构", ""])
    for part in guide["report_sections"]:
        lines.append("- " + (part.get("number","")+" "+part["title"]).strip() + "｜" + " · ".join(part["columns"]))
        lines.extend("  - " + detail for detail in part.get("details", []))
        lines.extend("  - 图 "+key+"　"+label for key,label in part.get("figures",{}).items())
    if contract:=guide.get("report_format"):
        lines.extend(["","## 正式报告模板 V"+contract["version"], *("- "+item for item in contract["rules"]),
                      "", "新项目先导出报告数据模板和 JSON Schema。sections 中 rows 的每行按上表字段次序填写。证据用相对 JSON 的文件与 SHA-256 引用。可从 plots 的低线和高线原始数组生成标准曲线。",
                      "已接入产品配置时把 report_input 填为相对项目根目录的数据 JSON。平台运行时会冻结数据、附件与模板。"])
        if contract.get("figure_profile"):
            lines.extend(["","## r08 固定图式",""])
            lines.extend("- 图 "+k+"　"+v["composition"] for k,v in contract["figure_profile"]["slots"].items())
            lines.extend(["","### 提供图式数据","",*("- "+s for s in contract["figure_input_instructions"])])
    lines.extend(["", "## 工具入口", ""])
    lines.extend("- " + item["task"] + "　`" + item["command"] + "`" + ("　" + item["tool"] if "tool" in item else "")
                 for item in guide["interfaces"])
    if "project_context" in guide:
        lines.extend(["", "## 当前项目依据", "", "```json", json.dumps(guide["project_context"], ensure_ascii=False, indent=2), "```"])
    return "\n".join(lines) + "\n"


def report_template(guide):
    if guide.get("report_format"):
        from power_report import blank, render
        return render(guide,blank(guide,guide.get("project_context")),Path.cwd(),template=True)[0]
    from project_report import STYLE, bullets, table
    from qr_report_annex import compare_boards
    context = guide.get("project_context", {})
    project = escape(context.get("project_name", "［项目名称］"))
    revision = escape(context.get("revision_code", "［板卡版次］"))
    nav, sections = [], []
    for part in guide["report_sections"]:
        key, title, columns = escape(part["id"]), escape(part["title"]), part["columns"]
        nav.append(f'<a href="#{key}">{title}</a>')
        row = ["［填写" + field + "］" for field in columns]
        instructions = bullets(part['details']) if part.get('details') else ''
        if key=='design' and (iteration := guide.get('iteration')):
            headings = iteration['record_columns']
            instructions += '<h3>'+escape(iteration['title'])+'</h3>' + table(headings, [['［填写'+item+'］' for item in headings]])
        figures = ''
        if key=='heat' and part.get('details'):
            figures = compare_boards(
                '<figure><div class="board-placeholder">［同版 KiCad 顶层铜与封装］</div><figcaption>图 3a　元件面及顶层铜</figcaption></figure>',
                '<figure><div class="board-placeholder">［同坐标板面绝对温度场］</div><figcaption>图 3b　同坐标 PCB 顶面温度</figcaption></figure>')
        sections.append(f'<section id="{key}"><h2>{title}</h2>' + instructions + figures + table(columns, [row]) + "</section>")
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" '
            'content="width=device-width,initial-scale=1"><title>' + project + ' · 电源工程报告模板</title>'
            '<style>' + STYLE + '</style></head><body><main><header><p class="meta">硬件工程师智能平台 · 待填模板</p>'
            f'<h1>{project}</h1><p>板卡 {revision}　·　［报告日期］</p></header><nav aria-label="报告目录">'
            + "".join(nav) + "</nav>" + "".join(sections)
            + '<footer>电源设计流程 v' + escape(guide["version"]) + '　·　［图板 SHA-256］</footer></main></body></html>')


def order_report(sections, guide):
    """Preserve populated native sections and their anchors; make missing coverage visible."""
    if guide.get("report_format"):
        result=[]
        for part in guide["report_sections"]:
            keys={part["id"],*part["matches"]}
            body="".join(text for key,_,text in sections if key in keys)
            result.append((part["id"],part["title"],body or "<p>待补　"+escape(part["details"][0])+"</p>"))
        return result
    result = []
    used = set()
    for part in guide["report_sections"]:
        matches = [s for s in sections if s[0] == part["id"] or s[0] in part["matches"]]
        if matches:
            result.extend(matches)
            used.update(s[0] for s in matches)
        else:
            result.append((part["id"], part["title"], '<p>本版报告尚未附入本节专门记录。</p>'))
    result.extend(s for s in sections if s[0] not in used)
    return result


def freeze(folder):
    target = folder / SNAPSHOT
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(GUIDE.read_bytes())
    guide=read(target)
    documents={TEMPLATE:report_template(guide), BRIEF:as_markdown(guide), DATA:format_guide(guide,"input"),
               SCHEMA:format_guide(guide,"schema")}
    if guide.get("qualification"):
        documents[QUAL]=format_guide(guide,"qualification")
        documents[MODEL]=format_guide(guide,"model")
        documents[METHOD]=(GUIDE.parent/"验证与回填.md").read_text("utf-8")
    for name,content in documents.items():
        (folder/name).write_text(content,encoding="utf-8")
    (folder/SPEC).write_bytes(specification(guide).read_bytes())
    (folder/CSS).write_bytes((GUIDE.parent/"report.css").read_bytes())
    from pcb_stackup import VIEW, ASSEMBLY_VIEW
    from power_report import NAVIGATION
    resources=[VIEW,ASSEMBLY_VIEW,NAVIGATION,*guide.get("pcb_review", {}).values()]
    if profile:=guide["report_format"].get("figure_profile"):
        resources.append(profile["reference"])
    for relative in resources:
        destination = folder / "workflow" / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes((GUIDE.parent / relative).read_bytes())
    return {name: sha256(folder / name) for name in (SNAPSHOT,*documents,SPEC,CSS,*("workflow/"+r for r in resources))}


def specification(guide):
    contract=guide["report_format"]
    path=GUIDE.parent/contract["specification"]
    if sha256(path)!=contract["specification_sha256"]:
        raise ValueError("正式格式规范与发布摘要不符。")
    return path


def revision_guide(flow, revision):
    from product_flow import profile
    from project_report import local_receipt, registered_dir, select_run
    info = flow.revision(revision)
    config = profile(flow, revision)
    cad = flow.plan(revision)["cad"]
    pcb = Path(cad).with_suffix(".kicad_pcb") if cad else None
    board = sha256(pcb) if pcb and pcb.is_file() else None
    context = dict(project_id=info["project"], project_name=info["project_name"], revision_id=revision,
                   revision_code=info["code"], board_sha256=board, recipe=config["template"],
                   workflow_enabled=enabled(config), requirements=flow.requirements(revision), dispositions=[])
    from project_versions import FOLDER, JSON
    history_file=Path(info["root"])/FOLDER/JSON
    if history_file.is_file():
        context["project_history"]=str(history_file)
    run = select_run(flow, revision=revision, allow_empty=True)
    cards = sorted(registered_dir(flow, revision).glob("*.json"), reverse=True)
    if cards:
        card = local_receipt(info,read(cards[0]))
        context["review"] = {"run":card["run"], "status":"图板已变化"}
        files_present=all(Path(card[key]).is_file() for key in ("report","package"))
        if not files_present:context["review"]["status"]="归档路径待重新关联"
        if board and files_present and card["board_sha256"] == board and card["revision"] == revision:
            report, package = Path(card["report"]), Path(card["package"])
            if sha256(report) != card["report_sha256"] or sha256(package) != card["package_sha256"]:
                raise ValueError("已登记报告或工程包摘要不符。")
            context["review"].update(status="已登记", report=str(report), package=str(package))
            if card.get("template_version"):
                context["review"].update(template_version=card["template_version"],report_complete=card["report_complete"])
            with ZipFile(package) as archive:
                manifest = json.loads(archive.read("证据清单.json"))
                if manifest["board_sha256"] != board or manifest["files"].get(report.name) != card["report_sha256"]:
                    raise ValueError("工程包与登记的报告版次不一致。")
                if "核查记录.json" in manifest["files"]:
                    raw = archive.read("核查记录.json")
                    if hashlib.sha256(raw).hexdigest() != manifest["files"]["核查记录.json"]:
                        raise ValueError("工程包中的核查记录摘要不符。")
                    record = json.loads(raw)
                    if record["board_sha256"] != board or record["report_sha256"] != card["report_sha256"]:
                        raise ValueError("项目处置与当前图板或报告不匹配。")
                    context["review"]["counts"] = record["counts"]
                    context["review"]["physical_release"] = record["physical_release"]
                    if record.get('iterations'):
                        context['review']['iterations'] = record['iterations']
                    context["dispositions"] = record.get("dispositions", [])
                    if context["dispositions"]:
                        context["disposition_run"] = card["run"]
    if run and (not cards or run[0].name >= cards[0].stem):
        context["review"] = {"run":run[1]["id"], "record":str(run[0] / "product.json")}
    from current_delivery import current
    entry = current(info["root"], info["project"])
    if entry and entry["revision_id"] == revision:
        if "review" in context:
            context["archived_review"] = context["review"]
        context["review"] = current(info["root"], info["project"], verify=True)
    from power_research import latest
    try:
        research=latest(Path(info["root"]),info["project"])
    except (OSError,KeyError,ValueError,TypeError) as exc:
        research=None
        context["research_issue"]="在研记录需重新核对。"+str(exc)
    if research:
        context["research"]=research
        context["research"]["same_revision"]=research["revision_id"]==revision and board==research["board_sha256"]
    if entry:
        context["current_delivery"]={k:entry[k] for k in ("revision","revision_id","report","status","board_sha256")}
    return {**read(GUIDE), "project_context":context}


def apply_dispositions(checks, decision_file, project, board, revision, evidence):
    """Read explicit decisions at the exact revision, check ID, and evidence digest."""
    if not decision_file.is_file():
        return []
    record = read(decision_file)
    if (record.get("schema") != "hwflow.check-dispositions.v1" or record["project"] != project or record["board_sha256"] != board
            or record["revision"] != revision):
        raise ValueError("项目处置记录与本版图板不匹配。")
    applied = []
    targets = {}
    for entry in record["decisions"]:
        rows = [row for row in checks if row.get("id") == entry["check_id"]]
        if (len(rows) != 1 or entry["check_id"] in targets or rows[0]["state"] != "超限" or entry["decision"] != "项目豁免"
                or entry["evidence"] not in evidence or entry["evidence_sha256"] != evidence[entry["evidence"]]
                or not all(entry.get(k) for k in ("authority", "date", "reason"))):
            raise ValueError("处置对象、原始状态或证据已变化，请核对项目决定。")
        targets[entry["check_id"]] = rows[0]
        applied.append({**entry, "project":project, "board_sha256":board, "revision":revision})
    for row in targets.values():
        row.update(observed_state=row["state"], state="项目豁免")
    return applied


def format_guide(guide, fmt):
    if fmt=="model":
        from power_model import template
        return json.dumps(template(guide.get("project_context")),ensure_ascii=False,indent=2,allow_nan=False)+"\n"
    if fmt=="qualification":
        from power_qualification import new_plan
        return json.dumps(new_plan(guide.get("project_context")),ensure_ascii=False,indent=2,allow_nan=False)+"\n"
    if fmt=="specification":return specification(guide).read_text(encoding="utf-8")
    if fmt in ("input","schema"):
        from power_report import blank,schema
        data=blank(guide,guide.get("project_context")) if fmt=="input" else schema(guide)
        if fmt=="input" and guide.get("qualification"):
            data.update(workflow_version=guide["version"],qualification=None)
        return json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+"\n"
    if fmt == "html":
        return report_template(guide)
    if fmt == "markdown":
        return as_markdown(guide)
    return json.dumps(guide, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def save_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + "." + uuid4().hex + ".tmp")
    try:
        # CSV writers have already emitted delimiters including CRLF on Windows.
        temp.write_text(text, encoding="utf-8", newline="" if path.suffix.lower()==".csv" else None)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
