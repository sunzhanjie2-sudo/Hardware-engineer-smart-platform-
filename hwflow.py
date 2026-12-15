"""Machine-readable local interface to the hardware workbench."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3
import sys
from zipfile import BadZipFile

from acceptance import Acceptance
from engineering import Engineering, FIELDS, METHODS, STEPS
from hub import Library, app_folder
from kicad_review import current_result, run_review
import product_flow
import power_workflow
from product_engine import RECIPE, history, read
from product_records import register
from product_release import compact_diff, production, verify_zip


def parser():
    cli = argparse.ArgumentParser(description="硬件工程师智能平台 · 本机工程流程 JSON 接口")
    cli.add_argument("--data", type=Path, default=app_folder() / "平台数据", help="平台数据目录")
    actions = cli.add_subparsers(dest="action", required=True)
    actions.add_parser("capabilities", help="列出支持的任务和规格字段")
    guide=actions.add_parser("power-workflow",help="读取 AI 电源设计流程或导出可填写的 HTML 报告模板")
    guide.add_argument("--revision",type=int,help="附上该版的规格、核查结果及项目处置")
    guide.add_argument("--format",choices=("json","markdown","html","specification","input","schema","qualification","model"),default="json",help="流程、阅读版、HTML 模板、正式规范、数据模板、JSON Schema、验证计划或模型输入")
    model=actions.add_parser("power-model",help="从项目原件计算 PCB 及模型标识，或在求解前复查已冻结的输入")
    model.add_argument("--input",type=Path,required=True,help="验证计划 JSON")
    model.add_argument("--source",type=Path,required=True,help="工程证据源目录")
    model.add_argument("--draft",type=Path,help="新建时提供模型输入草稿")
    model.add_argument("--output",type=Path,help="另存绑定后的新计划 JSON")
    plan=actions.add_parser("power-plan",help="在求解前锁定工况、角色、限值与校准分组，或检查范围的变化")
    plan.add_argument("--input",type=Path,required=True,help="验证计划 JSON")
    action=plan.add_mutually_exclusive_group()
    action.add_argument("--freeze",type=Path,help="保存一份新的范围快照 JSON")
    action.add_argument("--against",type=Path,help="比对原工况快照，有变更返回 3")
    plan.add_argument("--bench-template",type=Path,help="仿真前从通过结构检查的计划导出空白样机表")
    qa=actions.add_parser("power-qualify",help="独立核对验证包、量值、覆盖率和实测对照")
    qa.add_argument("--expect-plan",type=Path,help="范围须匹配指定快照，核对失败不封包")
    qa.add_argument("--input",type=Path,required=True,help="验证计划 JSON")
    qa.add_argument("--output",type=Path,help="全量核查结果 JSON")
    qa.add_argument("--matrix",type=Path,help="按工况导出判据、量值、裕量与证据路径 CSV")
    qa.add_argument("--actions",type=Path,help="导出待闭环清单 CSV，保留原因、变更和复验栏")
    qa.add_argument("--bench-template",type=Path,help="导出空白采集 CSV，保留核查编号")
    qa.add_argument("--bench",type=Path,help="预览实测 CSV 及其原件，无签发或写库操作")
    qa.add_argument("--seal-source",type=Path,help="从含 model.json 的目录生成全新验证包，更新计划中的 ZIP 摘要")
    qa.add_argument("--require-complete",action="store_true",help="未闭环则返回 3")
    study=actions.add_parser("research-report",help="登记项目内已核对的研发报告，与当前交付分开")
    study.add_argument("--revision",type=int,required=True)
    study.add_argument("--input",type=Path,required=True,help="研发验证子目录内的报告输入 JSON")
    study.add_argument("--dashboard",type=Path,help="同子目录下的离线详细对照 HTML")
    guide.add_argument("--output",type=Path,help="保存到文件，默认输出到标准输出")
    use_guide=actions.add_parser("use-power-workflow",help="为已有板卡版次启用电源设计流程和报告模板")
    use_guide.add_argument("--revision",type=int,required=True)
    render=actions.add_parser("power-report",help="用正式模板生成单项目 HTML 或检查已有 HTML")
    src=render.add_mutually_exclusive_group(required=True)
    src.add_argument("--input",type=Path,help="报告数据 JSON，证据文件相对此文件")
    src.add_argument("--check-html",type=Path,help="检查已生成的报告版本、目录及审核记录")
    render.add_argument("--output",type=Path,help="保存单文件 HTML，省略时仅检查")
    render.add_argument("--freeze-input",type=Path,help="将固定图写入证据目录，并另存同目录 JSON，供异机逐字节复现")
    render.add_argument("--require-complete",action="store_true",help="资料待补或有未关闭超限时返回 3")
    package=actions.add_parser("power-package",help="打包或脱离数据库重建复核电源工程资料，不签发")
    op=package.add_mutually_exclusive_group(required=True)
    op.add_argument("--input",type=Path,help="本版报告输入 JSON")
    op.add_argument("--verify",type=Path,help="提取登记证据，重算并逐字节核对原报告")
    package.add_argument("--output",type=Path,help="生成新的研发复核 ZIP")
    package.add_argument("--require-complete",action="store_true",help="未闭环返回 3")
    joint_panel=actions.add_parser("power-joint-fra",help="为计算软件的原生联合报告生成固定格式的板级环路小节")
    joint_panel.add_argument("--input",type=Path,required=True,help="板次、项目限值、两端点的主扫和半幅数据 JSON")
    joint_panel.add_argument("--output",type=Path,required=True,help="生成供原生导出器嵌入的 HTML 片段")
    actions.add_parser("projects", help="列出本机项目及板卡版次")
    actions.add_parser("project-library", help="更新并返回统一工程目录的离线索引")
    layout = actions.add_parser("refresh-report-layout", help="用原报告数据与证据更新当前交付的 HTML 模板")
    layout.add_argument("--revision", required=True, type=int)
    journal = actions.add_parser("project-history", help="更新项目内的版本与变更 HTML、JSON 记录")
    journal.add_argument("--project", required=True, type=int)
    archive = actions.add_parser("archive-board", help="按工程内原件补录历史 PCB 与变更依据")
    archive.add_argument("--project", required=True, type=int)
    archive.add_argument("--code", required=True)
    archive.add_argument("--from-code")
    archive.add_argument("--pcb", required=True, help="PCB 相对工程根目录的路径")
    archive.add_argument("--summary", required=True)
    archive.add_argument("--verification", default="")
    archive.add_argument("--evidence", required=True, help="改版依据相对工程根目录的路径")
    change = actions.add_parser("record-change", help="登记当前板次的改动、原因、验证与工程内证据")
    change.add_argument("--revision", required=True, type=int)
    change.add_argument("--summary", required=True)
    change.add_argument("--reason", default="")
    change.add_argument("--verification", default="")
    change.add_argument("--evidence", type=Path)
    stack = actions.add_parser("pcb-stackup", help="从同版 PCB 导出离线层叠预览或补入当前报告")
    stack.add_argument("--revision", required=True, type=int)
    dest = stack.add_mutually_exclusive_group()
    dest.add_argument("--output", type=Path, help="独立 HTML 或用于报告的几何 JSON")
    dest.add_argument("--update-current", action="store_true", help="为本版当前报告补充已核对的层叠视图")
    publish = actions.add_parser("publish-current", help="核对同版图板、工程报告和证据，整套替换项目当前版")
    publish.add_argument("--revision", required=True, type=int)
    publish.add_argument("--report", required=True, type=Path)
    publish.add_argument("--evidence", required=True, type=Path, help="报告数据 JSON 或包含 report.json 的 ZIP")
    publish.add_argument("--initial-review", action="store_true", help="首次接管项目时允许登记已核对的工程评审稿")
    project = actions.add_parser("new-project", help="登记已有工程，或新建工程目录")
    project.add_argument("--name", required=True)
    project.add_argument("--folder", default="")
    version = actions.add_parser("new-revision", help="建立新的板卡版次")
    version.add_argument("--project", required=True, type=int)
    version.add_argument("--code", required=True)
    version.add_argument("--note", default="", help="本版的目的与主要变化")
    version.add_argument("--from-revision", type=int)
    version.add_argument("--power-supply",action="store_true",help="普通 KiCad 电源项目采用正式电源流程")
    for command, help_text in (("bind-cad", "绑定本版 KiCad 工程"), ("requirements", "批量导入或更新规格"),
                               ("plan", "列出该版的步骤和缺失输入"), ("run", "执行图板审查并导出设计 BOM"),
                               ("status", "核对输入及证据，读取规格、结果和历史路径")):
        action = actions.add_parser(command, help=help_text)
        action.add_argument("--revision", type=int, required=True)
        if command in ("bind-cad", "requirements"):
            action.add_argument("--file", required=True, type=Path)
    create=actions.add_parser("new-product",help="新建可生成可编辑图板的 BUCK 产品")
    create.add_argument("--name",required=True)
    create.add_argument("--code",default="A01")
    template=actions.add_parser("product-template",help="输出产品配置模板")
    template.add_argument("--template",choices=["buck48-r04","qr92-r06","kicad"],default="kicad")
    template.add_argument("--mode",choices=["bound","generate"],default="bound")
    for key,title in (("configure-product","导入本版产品配置"),("develop","执行或续跑工程流程"),
                      ("product-status","核实本版产品流程和交付物"),("bench-import","导入实测波形及工况"),
                      ("review-import","登记带原件的工程评审"),("feedback","登记首件、批次及售后反馈"),
                      ("refresh-evidence","复用数字结果，重新评定本版实测和放行条件"),
                      ("compare-product","比较同一项目的两版运行"),("export-design","把可编辑图板加入项目文件"),
                      ("release-product","签发本地生产包")):
        cmd=actions.add_parser(key,help=title)
        cmd.add_argument("--revision",type=int,required=True)
        if key in ("configure-product","bench-import","review-import","feedback"):cmd.add_argument("--file",type=Path,required=True)
        if key=="develop":
            cmd.add_argument("--until",choices=list(product_flow.STAGES),default="release")
            cmd.add_argument("--resume",metavar="RUN")
        if key in ("refresh-evidence","release-product","export-design"):cmd.add_argument("--run",required=True)
        if key=="refresh-evidence":cmd.add_argument("--recheck",action="store_true",help="复用原生输出，重新检查验收条件并建新包")
        if key=="release-product":cmd.add_argument("--approved-by",required=True)
        if key=="compare-product":cmd.add_argument("--from-revision",type=int,required=True)
    verify=actions.add_parser("verify-package",help="逐文件校验工程评审包")
    verify.add_argument("--file",type=Path,required=True)
    report=actions.add_parser("project-report",help="从本项目已归档的运行导出离线单文件 HTML")
    scope=report.add_mutually_exclusive_group(required=True)
    scope.add_argument("--project",type=int)
    scope.add_argument("--revision",type=int)
    report.add_argument("--run",help="指定归档运行，默认取最近完成的一次")
    report.add_argument("--output",type=Path,help="另存为 .html，默认登记在项目文件列表")
    board=actions.add_parser("register-board-report",help="为已绑定图板登记经摘要核对的板级报告及工程包")
    board.add_argument("--revision",type=int,required=True)
    board.add_argument("--report",type=Path,required=True)
    board.add_argument("--package",type=Path,required=True)
    return cli


def dispatch(args, lib):
    acceptance = Acceptance(lib.db)
    flow = Engineering(lib, acceptance)
    if args.action=="research-report":
        from power_research import register
        from current_delivery import catalog
        result=register(flow,args.revision,args.input,args.dashboard)
        result["index"]=str(catalog(lib))
        return result,0
    if args.action == "refresh-report-layout":
        from current_delivery import refresh_report_layout
        return refresh_report_layout(flow,args.revision),0
    if args.action == "project-history":
        from project_versions import refresh
        return refresh(lib.db,args.project),0
    if args.action == "archive-board":
        from project_versions import historical_board
        return historical_board(lib.db,args.project,args.code,args.from_code,args.pcb,args.summary,args.verification,args.evidence),0
    if args.action == "record-change":
        from project_versions import record_change
        return record_change(flow,args.revision,args.summary,args.reason,args.verification,args.evidence),0
    if args.action == "pcb-stackup":
        if args.update_current:
            from current_delivery import add_current_stackup
            return add_current_stackup(flow,args.revision),0
        from pcb_stackup import export
        return export(flow,args.revision,args.output),0
    if args.action == "project-library":
        from current_delivery import catalog
        return {"folder": str(lib.root / "工程"), "index": str(catalog(lib))}, 0
    if args.action == "publish-current":
        from current_delivery import catalog, publish
        item = publish(flow, args.revision, args.report, args.evidence, initial_review=args.initial_review)
        item["index"] = str(catalog(lib))
        return item, 0
    if args.action=="power-workflow":
        return power_workflow.revision_guide(flow,args.revision),0
    if args.action=="use-power-workflow":
        config=product_flow.use_power_workflow(flow,args.revision)
        return {"revision":args.revision,"workflow":config["workflow"],"template":config["template"]},0
    if args.action=="project-report":
        from project_report import export
        return export(flow,revision=args.revision,project=args.project,run=args.run,output=args.output),0
    if args.action=="register-board-report":
        from project_report import register_board_report
        return register_board_report(flow,args.revision,args.report,args.package),0
    if args.action=="new-product":
        if not args.code.strip():raise ValueError("需填写板卡版次。")
        project=lib.add_project(args.name)
        rev=acceptance.new_revision(project,args.code)
        product_flow.set_generator(flow,rev)
        return {"project":project,"revision":rev,"configuration":str(product_flow.profile_path(flow,rev))},0
    if args.action=="configure-product":
        return product_flow.configure(flow,args.revision,read(args.file)),0
    if args.action in ("bench-import","review-import","feedback"):
        return register(flow,args.revision,{"bench-import":"bench","review-import":"review","feedback":"feedback"}[args.action],args.file),0
    if args.action=="release-product":
        return production(flow,args.revision,args.run,args.approved_by),0
    if args.action=="export-design":
        return product_flow.export_design(flow,args.revision,args.run),0
    if args.action=="product-status":return product_flow.status(flow,args.revision,deep=True),0
    if args.action=="compare-product":
        def recent(rev):
            for p in sorted(history(flow,rev).glob("*/product.json"),reverse=True):
                if read(p)["stages"].get("design",{}).get("state")=="done":return p.parent
            raise ValueError(f"版本 {rev} 尚无设计记录。")
        return compact_diff(recent(args.from_revision),recent(args.revision)),0
    if args.action in ("develop","refresh-evidence"):
        a=product_flow.arguments(flow,args.revision)
        record=(product_flow.execute(a,resume=args.resume,until=args.until) if args.action=="develop" else
                product_flow.refresh_evidence(a,args.run,force=args.recheck))
        d=read(record)
        faults={k:s.get("error") for k,s in d["stages"].items() if s["state"]!="done"}
        gate=d["stages"].get("validation",{}).get("result",{})
        release=d["stages"].get("release",{}).get("result",{})
        return {"run":d["id"],"state":d["state"],"record":str(record),"faults":faults,
                "production_ready":release.get("production_ready",gate.get("production_ready")),"open_gates":gate.get("gaps",[])},(
                130 if d["state"]=="cancelled" else 2 if faults else 0)
    if args.action == "projects":
        from current_delivery import current
        return [{"id": p["id"], "name": p["name"], "path": p["path"],
                 "current": current(p["path"], p["id"]),
                 "revisions": [dict(b) for b in acceptance.revisions(p["id"])]} for p in lib.projects()], 0
    if args.action == "new-project":
        return {"project_id": lib.add_project(args.name, args.folder)}, 0
    if args.action == "new-revision":
        revision=acceptance.new_revision(args.project,args.code,args.note,previous=args.from_revision)
        if args.power_supply:product_flow.use_power_workflow(flow,revision)
        return {"revision_id":revision},0
    if args.action == "requirements":
        items = json.loads(args.file.read_text(encoding="utf-8-sig"))
        return {"saved": flow.put_requirements(args.revision, items if isinstance(items, list) else [items])}, 0
    if args.action == "bind-cad":
        flow.bind(args.revision, args.file.resolve())
        return flow.plan(args.revision), 0
    if args.action == "plan":
        plan=flow.plan(args.revision)
        if power_workflow.enabled(product_flow.profile(flow,args.revision)):
            plan["design_workflow"]=f"hwflow power-workflow --revision {args.revision}"
        return plan, 0
    if args.action == "status":
        return flow.status(args.revision), 0
    arguments = flow.run_arguments(args.revision)
    record = run_review(*arguments)
    result = current_result(record, arguments[0], flow.plan(args.revision)["cad"])
    return result, {"ok": 0, "review": 3, "findings": 3, "stale": 3, "cancelled": 130}.get(result["state"], 2)


def main(argv=None):
    args = parser().parse_args(argv)
    if args.action == "capabilities":
        result, code = {"schema": "hwflow.capabilities.v1", "tasks": [{"id": "kicad-review", "steps": STEPS},
                        {"id":"power-workflow","version":read(power_workflow.GUIDE)["version"],"formats":["json","markdown","html","specification","schema","input","qualification","model"],
                         "read":"hwflow power-workflow","per_revision":"hwflow power-workflow --revision <ID>",
                         "enable":"hwflow use-power-workflow --revision <ID>","html":"待填单项目报告模板"},
                        {"id":"power-report","template_version":read(power_workflow.GUIDE)["report_format"]["version"],"render":"hwflow power-report --input report.json --output 工程验证报告.html","verify":"hwflow power-report --check-html 文件.html --require-complete"},
                        {"id":"power-model","bind":"hwflow power-model --input plan.json --source evidence --draft inputs.json --output qualification.json","verify":"hwflow power-model --input qualification.json --source evidence"},
                        {"id":"power-plan","freeze":"hwflow power-plan --input qualification.json --freeze scope.json","compare":"hwflow power-plan --input qualification.json --against scope.json"},
                        {"id":"power-qualify","verify":"hwflow power-qualify --input qualification.json --expect-plan scope.json --require-complete"},
                         {"id":"power-package","build":"hwflow power-package --input report.json --output study.zip","verify":"hwflow power-package --verify study.zip"},
                        {"id":"research-report","register":"hwflow research-report --revision <ID> --input <JSON>"},
                        {"id":"develop","stages":{k:{"name":v[0],"requires":v[1]} for k,v in product_flow.STAGES.items()},
                         "templates":["buck48-r04","qr92-r06","kicad"]},{"id":"project-report","format":"standalone-html"},
                        {"id":"project-library","publish":"hwflow publish-current --revision <ID> --report <HTML> --evidence <JSON/ZIP>",
                         "refresh_report":"hwflow refresh-report-layout --revision <ID>"},
                        {"id":"project-history","record":"hwflow record-change --revision <ID> --summary <变更>",
                         "archive":"hwflow archive-board --help"},
                        {"id":"pcb-stackup","current":"hwflow pcb-stackup --revision <ID> --update-current"}],
                        "requirement_fields": FIELDS, "methods": METHODS,
                        "run_exit_codes": {"0": "检查通过", "2": "输入或执行错误", "3": "有问题或需复核", "130": "已取消"}}, 0
    elif args.action=="product-template":
        result,code=product_flow.preset(args.template,args.mode),0
    elif args.action=="power-workflow" and args.revision is None:
        result,code=read(power_workflow.GUIDE),0
    elif args.action in ("power-model","power-plan","power-qualify","power-package"):
        if args.action=="power-model":
            from power_model import command
        elif args.action=="power-plan":
            from power_scope import command
        elif args.action=="power-package":
            from power_package import command
        else:
            from power_qualification import command
        try:
            result,code=command(args)
        except (ValueError,OSError,KeyError,TypeError,RuntimeError,IndexError,AttributeError,BadZipFile) as error:
            result,code={"state":"failed","error":str(error)},2
    elif args.action=="power-joint-fra":
        from power_joint_fra import panel,PanelShape
        try:
            source=read(args.input)
            if args.output.suffix.lower() not in (".html",".htm") or args.input.resolve()==args.output.resolve():
                raise ValueError("联合环路小节请另存为 HTML。")
            body=panel(source);proof=PanelShape(source["anchor"]);proof.feed(body);proof.verify()
            power_workflow.save_text(args.output,body)
            result,code={"file":str(args.output.resolve()),"anchor":source["anchor"]},0
        except (ValueError,OSError,KeyError,TypeError) as error:
            result,code={"state":"failed","error":str(error)},2
    elif args.action=="power-report":
        from power_report import render_file,verify_html
        try:
            guide=read(power_workflow.GUIDE)
            if args.input:
                source=args.input
                if args.freeze_input:
                    from power_report_fixed import freeze_input
                    source=freeze_input(guide,source,args.freeze_input)
                result=render_file(guide,source,args.output,args.require_complete)
            else:
                if args.output or args.freeze_input:raise ValueError("--check-html 只校验报告。")
                result=verify_html(args.check_html.read_text(encoding="utf-8-sig"),guide)
            code=3 if args.require_complete and not result["complete"] else 0
        except (ValueError,OSError,KeyError,TypeError) as error:
            result,code={"state":"failed","error":str(error)},2
    elif args.action=="verify-package":
        import zipfile
        try:
            manifest=verify_zip(args.file)
            result,code={"verified":True,"entries":len(manifest["files"])},0
            if "run" in manifest:result["run"]=manifest["run"]
            else:result.update(board_sha256=manifest["board_sha256"],report=manifest["report"])
        except (OSError,ValueError,KeyError,zipfile.BadZipFile) as e:
            result,code={"verified":False,"error":str(e)},2
    else:
        lib = None
        try:
            lib = Library(args.data)
            result, code = dispatch(args, lib)
        except (ValueError, OSError, sqlite3.Error, TypeError, KeyError, RuntimeError, BadZipFile) as error:
            result, code = {"state": "failed", "error": str(error)}, 2
        finally:
            if lib is not None:
                lib.db.close()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if args.action=="power-workflow" and code==0:
        content=power_workflow.format_guide(result,args.format)
        if args.output is None:
            print(content,end="" if content.endswith("\n") else "\n")
            return 0
        try:
            power_workflow.save_text(args.output,content)
            result={"file":str(args.output.resolve()),"format":args.format,"version":result["version"]}
        except OSError as error:
            result,code={"state":"failed","error":str(error)},2
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
