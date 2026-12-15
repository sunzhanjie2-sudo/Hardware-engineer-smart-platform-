"""Publish a board, its reproducible power report and evidence as one current delivery."""
from __future__ import annotations

from contextlib import contextmanager
from html import escape
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import shutil
from tempfile import TemporaryDirectory
from urllib.parse import quote
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from kicad_review import sha256
from power_report import guide_for_version, render, verify_html
from power_report_data import evidence_paths
from power_workflow import GUIDE
from product_engine import exclusive, inside, read, source_files, write


CURRENT = "当前版"
REPORT = "工程验证报告.html"
EVIDENCE = "报告数据与证据.zip"
CARD = "版本.json"
CONTROL = ".hwflow-交付"
SCHEMA = "hwflow.current-delivery.v1"


def local_dir(parent, name):
    folder = parent / name
    if folder.resolve() != parent.resolve() / name:
        raise ValueError(f"交付目录不能重定向到其他位置　{folder}")
    return folder


def manifest(folder, project):
    if not (folder / CARD).is_file():
        raise ValueError(f"目录已存在且没有平台的交付清单，请先整理其中的资料　{folder}")
    card = read(folder / CARD)
    if (card.get("schema") != SCHEMA or card.get("project_id") != project
            or not {REPORT, EVIDENCE, card.get("cad")} <= card.get("files", {}).keys()):
        raise ValueError(f"当前版目录中的版本清单与项目不符　{folder}")
    return card


def check_files(folder, card):
    expected = card["files"]
    present = set()
    for path in folder.rglob("*"):
        if path.is_symlink() or path.is_junction():
            raise ValueError(f"当前版内有外部链接　{path.name}")
        if path.is_file() and path != folder / CARD:
            present.add(path.relative_to(folder).as_posix())
    if present != expected.keys():
        raise ValueError("当前版的文件列表已改变，请先把新增或修改的工程资料保存到工作目录。")
    for name, digest in expected.items():
        if sha256(inside(folder, name)) != digest:
            raise ValueError(f"当前版文件与登记摘要不符　{name}")


def current(project_root, project, *, verify=False):
    root = Path(project_root)
    folder = local_dir(root, CURRENT)
    previous = root / CONTROL / "替换前"
    if not folder.exists() and previous.exists():
        control = local_dir(root, CONTROL)
        with exclusive(control / "publish.lock"):
            previous = local_dir(control, "替换前")
            if not folder.exists() and previous.exists():
                check_files(previous, manifest(previous, project))
                previous.rename(folder)
    if not (folder / CARD).is_file():
        return None
    card = manifest(folder, project)
    if verify:
        check_files(folder, card)
    return {"revision_id": card["revision_id"], "revision": card["revision"], "status": card["status"], "run": card.get("run"),
            "complete": card["complete"], "board_sha256": card["board_sha256"], "folder": str(folder),
            **({"template_version": card["template_version"]} if "template_version" in card else {}),
            "has_stackup": bool(card.get("pcb_stackup_sha256")),
            "report": str(folder / REPORT), "evidence": str(folder / EVIDENCE),
            "cad": str(inside(folder, card["cad"])), "sha256": card["files"][REPORT]}


def make_evidence(source, target):
    if source.suffix.lower() == ".zip":
        shutil.copyfile(source, target)
        return
    if source.suffix.lower() != ".json":
        raise ValueError("请选择报告数据 JSON 或含 report.json 的证据 ZIP。")
    data = read(source)
    names = {Path(data["evidence"][key]["path"]).as_posix(): path
             for key, path in evidence_paths(source.parent, data).items()}
    if "report.json" in names:
        raise ValueError("证据文件名与 report.json 重复。")
    with ZipFile(target, "w", ZIP_DEFLATED, compresslevel=4) as archive:
        archive.write(source, "report.json")
        for name, path in names.items():
            archive.write(path, name)


def unpack_report(archive_path, work):
    # Only materialize the report data and its declared evidence. All ZIP members must pass CRC.
    with ZipFile(archive_path) as archive:
        seen = set()
        for member in archive.infolist():
            name = member.filename.rstrip("/")
            path = PureWindowsPath(name)
            if (not name or "\\" in name or path.anchor or ":" in name or
                    any(part in ("", ".", "..") or part.endswith((".", " ")) or os.path.isreserved(part)
                        for part in name.split("/")) or name.casefold() in seen):
                raise ValueError(f"证据 ZIP 内的路径无效或重复　{name}")
            seen.add(name.casefold())
        if bad := archive.testzip():
            raise ValueError(f"证据 ZIP 校验失败　{bad}")
        data = json.loads(archive.read("report.json").decode("utf-8-sig"))
        for name in {item["path"] for item in data["evidence"].values()}:
            name = PurePosixPath(name.replace("\\", "/")).as_posix()
            target = inside(work, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(name) as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)
    return data


def verify_pair(folder, work, board, revision):
    guide = read(GUIDE)
    audit = verify_html((folder / REPORT).read_text(encoding="utf-8-sig"), guide, board, revision)
    data = unpack_report(folder / EVIDENCE, work)
    _, rebuilt = render(guide_for_version(guide, audit["template_version"],audit["workflow_version"]), data, work)
    if rebuilt["document_sha256"] != audit["document_sha256"]:
        raise ValueError("报告与证据包中的数据重新生成的正文不一致。")
    return audit


def replace_current(db, project, folder, stage, previous, old, card, summary=""):
    from project_versions import delivery_event, new_receipt
    card["publication"] = new_receipt(old, card, summary)
    write(stage / CARD, card)
    if old:
        with db:
            delivery_event(db, project, old)
        folder.rename(previous)
    try:
        stage.rename(folder)
    except OSError:
        if old:
            previous.rename(folder)
        raise
    with db:
        delivery_event(db, project, card)
    if old:
        try:
            previous.rename(stage.parent / "已替换")
        except PermissionError:
            pass


def recover_current(folder, previous, project):
    if previous.exists():
        check_files(previous, manifest(previous, project))
        if folder.exists():
            check_files(folder, manifest(folder, project))
            with TemporaryDirectory(prefix="已替换-", dir=previous.parent, ignore_cleanup_errors=True) as trash:
                previous.rename(Path(trash) / CURRENT)
        else:
            previous.rename(folder)


def native_inputs(flow, revision, stage):
    """A native run has a frozen engineering manifest instead of an external report.json."""
    with ZipFile(stage / EVIDENCE) as archive:
        if "report.json" in archive.namelist() or "manifest.json" not in archive.namelist():
            return None
    from project_report import render as render_run, select_run
    from product_release import verify_zip
    index = verify_zip(stage / EVIDENCE)
    if (index.get("schema") != "hwflow.package.v1" or index["revision"]["id"] != revision
            or index["files"].get(index.get("report")) != sha256(stage / REPORT)):
        raise ValueError("工程评审包与所选板次或报告不一致。")
    folder, run = select_run(flow, revision=revision, run=index["run"])
    release = run["stages"]["release"]["result"]
    if (release["archive_sha256"] != sha256(stage / EVIDENCE)
            or read(folder / "manifest.json") != index):
        raise ValueError("工程评审包与本机冻结运行不一致。")
    guide = read(GUIDE)
    audit = verify_html((stage / REPORT).read_text("utf-8-sig"), guide, index["board_sha256"], index["revision"]["code"])
    if verify_html(render_run(folder, run), guide)["document_sha256"] != audit["document_sha256"]:
        raise ValueError("原生工程报告与冻结运行重新生成的正文不一致。")
    work = folder / "work"
    return work, inside(work, run["cad_relative"]), audit, index


def publish(flow, revision, report, evidence, *, initial_review=False):
    info = flow.revision(revision)
    project, root = info["project"], Path(info["root"])
    folder = local_dir(root, CURRENT)
    control = local_dir(root, CONTROL)
    if not root.is_dir():
        raise ValueError("登记的工程目录不存在。")
    control.mkdir(exist_ok=True)
    # The project lock also covers separate platform installations sharing this project.
    with exclusive(control / "publish.lock"):
        previous = local_dir(control, "替换前")
        recover_current(folder, previous, project)
        old = manifest(folder, project) if folder.exists() else None
        if old and revision < old["revision_id"]:
            raise ValueError("这个板次登记早于当前版。请在历史版次中查看。")
        with TemporaryDirectory(prefix="准备-", dir=control, ignore_cleanup_errors=True) as temp:
            stage = Path(temp) / CURRENT
            stage.mkdir()
            shutil.copyfile(report, stage / REPORT)
            make_evidence(Path(evidence), stage / EVIDENCE)
            native = native_inputs(flow, revision, stage)
            if native:
                source_root, cad, audit, run_index = native
                if old and old["revision_id"] == revision and old.get("run", "") > run_index["run"]:
                    raise ValueError("该归档运行早于当前交付。")
            else:
                bound = flow.plan(revision)["cad"]
                if not bound:
                    raise ValueError("请先绑定本版的 KiCad 工程。")
                source_root, cad = root, Path(bound).resolve()
                if cad.is_relative_to(folder.resolve()) or cad.is_relative_to(control.resolve()):
                    raise ValueError("请把工作图板绑定到项目的研发目录。")
            sources = source_files({**info, "root": str(source_root)}, {"design": "bound", "template": "kicad"}, cad)
            origin = Path(os.path.commonpath([cad.parent, *sources.values()]))
            snapshot = {}
            for name, src in sources.items():
                dest = stage / "图板" / src.relative_to(origin)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dest)
                snapshot[src] = sha256(dest)
                if native and run_index["files"].get("work/" + name) != snapshot[src]:
                    raise ValueError(f"图板文件与原生工程包不一致　{name}")
            board = snapshot[cad.with_suffix(".kicad_pcb")]
            if native:
                if audit["board_sha256"] != board:
                    raise ValueError("冻结图板与原生工程报告摘要不符。")
            else:
                audit = verify_pair(stage, Path(temp) / "核对", board, info["code"])
            card = {"schema": SCHEMA, "project_id": project, "project": audit["project"],
                    "revision_id": revision, "revision": info["code"], "board_sha256": board,
                    "complete": audit["complete"], "status": audit["status"],
                    "cad": (Path("图板") / cad.relative_to(origin)).as_posix(),
                    "files": {p.relative_to(stage).as_posix(): sha256(p)
                              for p in stage.rglob("*") if p.is_file()}}
            if native:
                card["run"] = run_index["run"]
            if "pcb_stackup_sha256" in audit:
                card["pcb_stackup_sha256"] = audit["pcb_stackup_sha256"]
            if audit["template_version"] != "1.0":
                card["template_version"] = audit["template_version"]
            if old:
                check_files(folder, old)
                if audit["project"] not in (old["project"], info["project_name"]):
                    raise ValueError("本版报告的项目名称与当前交付不一致。")
            if old and card == {k:v for k,v in old.items() if k!="publication"}:
                from project_versions import refresh
                refresh(flow.db, project)
                return current(root, project)
            if audit["template_version"]!=read(GUIDE)["report_format"]["version"] and not (initial_review and not old):
                raise ValueError("新交付须使用当前固定模板。可先从原证据生成新版报告。")
            if not audit["complete"] and (old or not initial_review or audit["status"] != "工程评审稿"):
                raise ValueError("本版仍有待关闭事项，已保留当前版。首次接管已有评审稿可用 --initial-review。")
            from power_research import guard_delivery
            guard_delivery(root,project,revision,audit)
            latest = source_files({**info, "root": str(source_root)}, {"design": "bound", "template": "kicad"}, cad)
            if ((not native and Path(flow.plan(revision)["cad"] or "").resolve() != cad)
                    or sources != latest or any(sha256(src) != digest for src, digest in snapshot.items())):
                raise ValueError("核对期间绑定图板或工程文件发生变化，请用同一版资料重试。")
            replace_current(flow.db, project, folder, stage, previous, old, card)
    from project_versions import refresh
    refresh(flow.db, project)
    return current(root, project)


@contextmanager
def locked_current(info):
    project, root = info["project"], Path(info["root"])
    folder, control = local_dir(root, CURRENT), local_dir(root, CONTROL)
    if not control.exists() and not folder.is_dir():
        raise ValueError("本工程尚无当前交付。")
    control.mkdir(exist_ok=True)
    with exclusive(control / "publish.lock"):
        previous = local_dir(control, "替换前")
        recover_current(folder, previous, project)
        old = manifest(folder, project)
        if info["id"] != old["revision_id"]:
            raise ValueError("所选板次与当前交付不符。")
        check_files(folder, old)
        yield folder, previous, old


def refresh_report_layout(flow, revision):
    """Republish a report from its original evidence with the current presentation contract."""
    from project_versions import refresh
    info = flow.revision(revision)
    project, root = info["project"], Path(info["root"])
    guide = read(GUIDE)
    version = guide["report_format"]["version"]
    with locked_current(info) as (folder, previous, old):
        board, code = old["board_sha256"], info["code"]
        audit = verify_html((folder/REPORT).read_text(encoding="utf-8-sig"), guide, board, code)
        if audit["template_version"] != version:
            if old.get("run"):
                raise ValueError("该原生工程包按归档时的模板签发。请从新一次工程运行生成新版报告。")
            with TemporaryDirectory(dir=previous.parent, prefix="排版-", ignore_cleanup_errors=True) as temp:
                work = Path(temp)/"核对原证据"
                data = unpack_report(folder/EVIDENCE, work)
                original_guide = guide_for_version(guide, audit["template_version"])
                if render(original_guide,data,work)[1] != audit:
                    raise ValueError("原报告无法从同版证据复现。")
                html, updated = render(guide,data,work)
                def engineering_result(value):
                    return {k:v for k,v in value.items() if k not in ("template_version","document_sha256","figure_profile","figure_sources","joint_fra_anchor")}
                if engineering_result(updated) != engineering_result(audit):
                    raise ValueError("更新模板会改变工程核查记录。")
                stage = Path(temp)/CURRENT
                shutil.copytree(folder,stage)
                (stage/REPORT).write_text(html,encoding="utf-8")
                card = dict(old, template_version=version, files={**old["files"], REPORT:sha256(stage/REPORT)})
                check_files(stage,card)
                if verify_pair(stage, Path(temp)/"复核交付", board, code) != updated:
                    raise ValueError("新版报告与交付证据不符。")
                check_files(folder,old)
                summary = f'工程报告模板由 V{audit["template_version"]} 更新至 V{version}，采用左侧章节导航。已比对同版工程判定与全部证据摘要。'
                replace_current(flow.db,project,folder,stage,previous,old,card,summary)
    refresh(flow.db,project)
    return current(root,project)


def add_current_stackup(flow, revision):
    """Add only a derived PCB view to a verified delivery, retaining all prior engineering evidence."""
    from pcb_stackup import from_board
    from project_versions import refresh
    info = flow.revision(revision)
    project, root = info["project"], Path(info["root"])
    with locked_current(info) as (folder, previous, old):
        control = previous.parent
        board, code = old["board_sha256"], old["revision"]
        guide = read(GUIDE)
        audit = verify_html((folder / REPORT).read_text(encoding="utf-8-sig"), guide, board, code)
        guide = guide_for_version(guide, audit["template_version"])
        if "pcb_stackup_sha256" in audit:
            refresh(flow.db, project)
            return current(root, project)
        if old.get("run"):
            raise ValueError("该归档运行已冻结，可用 --output 导出层叠或重新执行工程流程生成新版报告。")
        pcb = inside(folder, old["cad"]).with_suffix(".kicad_pcb")
        model = from_board(flow, revision, pcb)
        if model["board_sha256"] != board:
            raise ValueError("当前图板与交付摘要不符。")
        with TemporaryDirectory(dir=control, prefix="层叠-", ignore_cleanup_errors=True) as temp:
            work = Path(temp) / "原始证据"
            data = unpack_report(folder / EVIDENCE, work)
            if render(guide,data,work)[1] != audit:
                raise ValueError("原报告无法从本版冻结证据复现。")
            ref, name = "PCB 层叠三维预览", "pcb-stackup/geometry-v1.json"
            if ref in data["evidence"] or "pcb_stackup" in data:
                raise ValueError("原报告已有同名层叠证据，请核对其来源。")
            geometry = inside(work, name)
            write(geometry, model)
            data["evidence"][ref] = {"path":name, "sha256":sha256(geometry)}
            data["pcb_stackup"] = ref
            stage = Path(temp) / CURRENT
            shutil.copytree(folder, stage, ignore=shutil.ignore_patterns(CARD, REPORT, EVIDENCE))
            html, updated = render(guide, data, work)
            if {k:v for k,v in updated.items() if k not in ("document_sha256","pcb_stackup_sha256")} != {
                    k:v for k,v in audit.items() if k!="document_sha256"}:
                raise ValueError("补充层叠预览会改变原工程核查结果。")
            (stage / REPORT).write_text(html, encoding="utf-8")
            with ZipFile(folder / EVIDENCE) as before, ZipFile(stage / EVIDENCE, "w", ZIP_DEFLATED) as after:
                if name.casefold() in {n.casefold() for n in before.namelist()}:
                    raise ValueError("原证据包已有同名几何文件。")
                for member in before.infolist():
                    if member.filename != "report.json":
                        with before.open(member) as src, after.open(member, "w") as dst:
                            shutil.copyfileobj(src, dst)
                after.writestr("report.json",json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False).encode("utf-8"))
                after.write(geometry,name)
            if verify_pair(stage,Path(temp)/"复验",board,code) != updated:
                raise ValueError("层叠补充后的交付未能复现。")
            card = dict(old, files={**old["files"], REPORT:sha256(stage/REPORT), EVIDENCE:sha256(stage/EVIDENCE)})
            card["pcb_stackup_sha256"] = updated["pcb_stackup_sha256"]
            check_files(stage,card)
            check_files(folder,old)
            replace_current(flow.db,project,folder,stage,previous,old,card,
                            "第 04 章增加同版 PCB 层叠 3D 预览。已复核图板、原始证据、工程判定和联合报告摘要。")
    refresh(flow.db,project)
    return current(root, project)


def publish_finished_run(data_root, folder, run):
    """Called after the release stage has archived a completed fixed-format report."""
    from acceptance import Acceptance
    from engineering import Engineering
    from hub import Library
    release = run["stages"]["release"]["result"]
    index = read(folder / "manifest.json")
    if not index.get("report_complete"):
        return None
    from power_workflow import QUAL
    if QUAL in run.get('workflow_files',{}):
        proof=verify_html(inside(folder,index['report']).read_text('utf-8-sig'),read(GUIDE),
                          index['board_sha256'],run['revision']['code'])
        if not proof.get('qualification',{}).get('complete'):return None
    lib = Library(Path(data_root))
    try:
        flow = Engineering(lib, Acceptance(lib.db))
        entry = publish(flow, run["revision"]["id"], inside(folder, index["report"]), inside(folder, release["archive"]))
        catalog(lib)
        return entry
    finally:
        lib.db.close()


def catalog(lib):
    root = lib.root / "工程"
    root.mkdir(exist_ok=True)
    def link(path, title):
        try:
            href = quote(Path(os.path.relpath(path, root)).as_posix(), safe="/")
        except ValueError:  # Another Windows drive.
            href = Path(path).as_uri()
        return f'<a href="{escape(href, quote=True)}">{escape(title)}</a>'

    rows = []
    for project in lib.projects():
        path = Path(project["path"])
        try:
            item = current(path, project["id"])
            state = "已登记" if path.is_dir() else "工程目录待关联"
        except (OSError, ValueError, KeyError, TypeError):
            item, state = None, "当前版待核对"
        location = link(path, "工程目录")
        from power_research import latest
        try:
            study=latest(path,project["id"])
            research=""
            if study:
                research=link(study["report"],study["revision"]+" · "+study["status"])
                if study.get("dashboard"):
                    research+="　"+link(study["dashboard"],"验证明细")
                research+=f'<br><small>有据 {study["observed"]}/{study["planned"]} 组 · 待闭环 {study["pending"]} 项</small>'
        except (ValueError,KeyError,OSError,TypeError):
            research="研发证据待核对"
        from project_versions import FOLDER, HTML
        if (path / FOLDER / HTML).is_file():
            location += "　" + link(path / FOLDER / HTML, "版本与变更")
        if item:
            state = escape(item["revision"] + " · " + item["status"])
            files = "　".join((link(item["report"], "工程报告"), link(Path(item["cad"]).parent, "图板"),
                               link(item["evidence"], "报告证据")))
        else:
            archive = lib.root / "项目报告" / str(project["id"])
            saved = next((p for row in lib.files(project["id"]) if (p := Path(row["path"])).is_relative_to(archive)
                          and p.suffix.lower() == ".html" and p.is_file()), None)
            files = link(saved, "归档报告") if saved else ""
            if saved and state == "已登记":
                state = "已有归档"
        rows.append(f'<tr><th scope="row">{escape(project["name"])}</th><td class="files">{research}</td><td>{state}</td><td class="files">{files}</td><td>{location}</td></tr>')
    doc = ('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
           '<title>硬件工程项目目录</title><link rel="icon" href="data:,"><style>body{font:16px/1.6 system-ui,"Microsoft YaHei",sans-serif;color:#18333a;'
           'max-width:62rem;margin:6vh auto;padding:0 1rem}h1{font-size:1.65rem}table{border-collapse:collapse;width:100%}'
           'th,td{text-align:left;padding:.8em;border-bottom:1px solid #ccd9dc}thead{background:#e9f1f3}a{color:#08685b}'
           '.files:empty::before{content:"—"}@media(max-width:640px){body{margin:1.6rem auto}thead{display:none}'
           'table,tbody{display:block}tr{display:grid;grid-template-columns:1fr auto;gap:.15rem .5rem;padding:.8rem 0;'
           'border-top:1px solid #ccd9dc}th,td{border:0;padding:0}th,td:nth-child(2){grid-column:1/-1}'
           'td:nth-child(2){color:#4c6268;font-size:.9rem}td a{display:inline-block;padding:.3rem 0}'
           '.files:empty::before{content:none}}</style>'
           '<h1>硬件工程项目目录</h1><p>研发验证保留在研结果和未决项。当前交付单独登记，样机放行以签发记录为准。</p>'
           '<table><thead><tr><th>项目</th><th>研发验证</th><th>交付状态</th><th>当前交付</th><th>工程与记录</th>'
           '</tr></thead><tbody>' + "".join(rows) + '</tbody></table></html>')
    target = root / "项目目录.html"
    tmp = root / (uuid4().hex + ".tmp")
    try:
        tmp.write_text(doc, encoding="utf-8")
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)
    return target
