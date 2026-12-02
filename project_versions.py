"""Project-owned change history backed by the platform's transactional event records."""
from datetime import datetime
from graphlib import TopologicalSorter
from hashlib import sha256
from html import escape
import json
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

from kicad_review import sha256 as file_digest
from product_engine import exclusive, inside, read, write

FOLDER = "版本管理"
JSON = "变更记录.json"
HTML = "变更记录.html"
SCHEMA = "hwflow.project-history.v1"


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def event(db, project, key, kind, code, summary, *, when=None, **details):
    body = dict(key=key, kind=kind, revision=code, summary=summary, time=when, **details)
    db.execute("INSERT OR IGNORE INTO project_changes(project,identity,body) VALUES(?,?,?)",
               (project, key, json.dumps(body, ensure_ascii=False, allow_nan=False)))


def delivery_record(card):
    receipt = card.get("publication", {})
    files = card["files"]
    key = receipt.get("key") or "baseline-" + files["工程验证报告.html"]
    return dict(key=key, kind=receipt.get("kind", "接管已有交付"), revision=card["revision"],
          summary=receipt.get("summary", "按已有版本清单登记图板、工程报告和证据。"), time=receipt.get("time"),
          board_sha256=card["board_sha256"], status=card["status"], files=files,
          previous=receipt.get("previous"), diff=receipt.get("diff", {}))


def delivery_event(db, project, card):
    item = delivery_record(card)
    db.execute("INSERT OR IGNORE INTO project_changes(project,identity,body) VALUES(?,?,?)",
               (project, item["key"], json.dumps(item, ensure_ascii=False)))


def archive_event(flow, revision, receipt):
    """Record the original identity and relative paths of a verified historical review."""
    info=flow.revision(revision)
    root=Path(info["root"]).resolve()
    report=Path(receipt["report"]).resolve()
    package=Path(receipt["package"]).resolve()
    if not all(p.is_relative_to(root) for p in (report,package)):
        raise ValueError("板级报告与证据包需保存在本项目内。")
    run=receipt["run"]
    try:
        when=datetime.strptime(run[:22],"%Y%m%d-%H%M%S-%f").isoformat(timespec="seconds")
    except ValueError:
        when=None
    with flow.db:
        event(flow.db,info["project"],"archive-"+run,"归档板级评审",info["code"],report.name,when=when,
              run=run, board_sha256=receipt["board_sha256"],
              files={report.relative_to(root).as_posix():receipt["report_sha256"],
                     package.relative_to(root).as_posix():receipt["package_sha256"]})
    return refresh(flow.db,info["project"])


def new_receipt(old, new, summary=""):
    before = old["files"] if old else {}
    after = new["files"]
    kind = "更新当前交付" if old else "首次登记当前交付"
    if old and old["revision_id"]==new["revision_id"]:
        engineering_files=(before.keys() | after.keys())-{"工程验证报告.html","报告数据与证据.zip"}
        only_report=old["board_sha256"]==new["board_sha256"] and all(before.get(k)==after.get(k) for k in engineering_files)
        kind="同版报告更新" if only_report else "同版工程交付更新"
    return dict(key="delivery-" + uuid4().hex, kind=kind, time=now(),
                summary=summary or f'{kind}，状态为{new["status"]}。',
                previous=old["revision"] if old else None,
                diff={"新增":sorted(after.keys()-before.keys()), "移除":sorted(before.keys()-after.keys()),
                      "修改":sorted(k for k in before.keys() & after.keys() if before[k]!=after[k])})


def record_change(flow, revision, summary, reason="", verification="", evidence=None):
    info = flow.revision(revision)
    if not summary.strip():
        raise ValueError("请填写具体的变更内容。")
    proof = {}
    if evidence:
        root = Path(info["root"]).resolve()
        path = (root / evidence).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError("请选择该工程目录中已保存的证据文件。")
        proof = {"path":path.relative_to(root).as_posix(), "sha256":file_digest(path)}
    details = dict(reason=reason.strip(), verification=verification.strip(), evidence=proof)
    identity = [info["code"], summary.strip(), details]
    key = "change-" + sha256(json.dumps(identity,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    with flow.db:
        event(flow.db, info["project"], key, "工程变更", info["code"], summary.strip(), when=now(), **details)
    return refresh(flow.db, info["project"])


def historical_board(db,project,code,previous,pcb,summary,verification,source):
    """Index a pre-existing native board without changing the active development revision."""
    row=db.execute("SELECT path FROM projects WHERE id=?",(project,)).fetchone()
    if not row:raise ValueError("项目未登记。")
    root=Path(row[0]).resolve()
    board=inside(root,pcb)
    proof=inside(root,source)
    code=code.strip()
    if previous==code or board.suffix.lower()!=".kicad_pcb" or not code or not summary.strip():
        raise ValueError("历史图板需要已保存的 KiCad PCB、板次和变更摘要。")
    digest=file_digest(board)
    with db:
        history=[json.loads(r[0]) for r in db.execute("SELECT body FROM project_changes WHERE project=? AND identity LIKE 'snapshot-%'",(project,))]
        bound=db.execute("""SELECT c.path FROM board_revisions b JOIN engineering_cad c ON c.revision=b.id
                            WHERE b.project=? AND b.code=?""",(project,code)).fetchone()
        if bound and Path(bound[0]).with_suffix(".kicad_pcb").is_file() and file_digest(Path(bound[0]).with_suffix(".kicad_pcb"))!=digest:
            raise ValueError("历史 PCB 摘要与该板次绑定的图板不符。")
        for item in history:
            if item["revision"]==code and (item["board_sha256"]!=digest or item.get("previous")!=previous):
                raise ValueError("该历史板次已有其他来源或 PCB 摘要。")
        order=TopologicalSorter()
        for name,parent in db.execute("""SELECT b.code,p.code FROM board_revisions b LEFT JOIN board_revisions p
                                         ON p.id=b.previous WHERE b.project=?""",(project,)):
            order.add(name,*([parent] if parent else []))
        for item in history:
            order.add(item["revision"],*([item["previous"]] if item.get("previous") else []))
        order.add(code,*([previous] if previous else []))
        order.prepare()
        event(db,project,"snapshot-"+code+"-"+digest,"归档图板",code,summary,
              previous=previous,verification=verification,board_sha256=digest,
              snapshot=board.relative_to(root.resolve()).as_posix(),
              evidence={"path":proof.relative_to(root.resolve()).as_posix(),"sha256":file_digest(proof)})
    return refresh(db,project)


def _exists(db, table):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def bench_records(db, project, root):
    if not _exists(db,"startup_results"):
        return
    rows=db.execute("""SELECT b.code,c.stage,c.output,c.vin,c.load,c.temperature,c.point,c.upper_limit,
                              s.sample,s.peak,s.csv_sha256,s.sources,s.imported_at,s.captured_at
                       FROM startup_results s JOIN startup_criteria c ON s.criterion=c.id
                       JOIN board_revisions b ON c.revision=b.id WHERE b.project=? ORDER BY s.id""",(project,))
    for r in rows:
        proof=json.loads(r["sources"])["CSV"]
        path=Path(proof["path"]).resolve()
        status="超限" if r["peak"]>r["upper_limit"] else "通过"
        item=dict(key="bench-"+r["csv_sha256"],kind="登记样机实测",revision=r["code"],time=r["imported_at"],
                  summary=f'{r["sample"]} · {r["stage"]}，{r["vin"]:g} V 输入、{r["load"]:g} A、{r["temperature"]:g} °C。',
                  verification=f'{r["point"]}，峰值 {r["peak"]:g} V，上限 {r["upper_limit"]:g} V，{status}。',
                  captured_at=r["captured_at"],waveform_sha256=r["csv_sha256"])
        if path.is_relative_to(root):
            item["evidence"]={"path":path.relative_to(root).as_posix(),"sha256":r["csv_sha256"]}
        yield item


def _page(data, root):
    def e(value): return escape(str(value), quote=True)
    def digest(value): return f'<code title="{e(value)}">{e(value[:14])}…</code>' if value else "—"
    def proof_link(proof):
        if not proof:return ""
        name=proof["path"]
        p=inside(root,name)
        valid=p.is_file() and file_digest(p)==proof["sha256"]
        title=e(name) if not valid else f'<a href="../{quote(name,safe="/")}">{e(name)}</a>'
        return f'<p>依据　{title}　{digest(proof["sha256"])}'+('' if valid else '　原件待核对')+'</p>'
    versions=[]
    from pcb_stackup import view_name
    for rev in reversed(data["versions"]):
        active=rev["code"]==data["current_revision"]
        state=("当前交付 · "+data["current_status"]) if active else "历史图板" if rev.get("archived") else "已登记"
        preview="—"
        if active and data.get("current_stackup"):
            preview='<a href="../'+quote("当前版/工程验证报告.html")+'#pcb-stackup">打开预览</a>'
        elif rev.get("board_sha256") and (root/FOLDER/view_name(rev["board_sha256"])).is_file():
            preview='<a href="'+quote(view_name(rev["board_sha256"]))+'">打开预览</a>'
        versions.append("<tr>"+"".join(f"<td>{x}</td>" for x in (e(rev["code"]),e(rev.get("previous") or "—"),e(state),
                         e(rev.get("note") or "—"),digest(rev.get("board_sha256")),preview))+"</tr>")
    items=[]
    for item in reversed(data["changes"]):
        text=f'<article><h3>{e(item["revision"] or "项目")} · {e(item["kind"])}</h3><small>{e("登记时间　"+item["time"] if item["time"] else "原记录未注明时间")}</small><p>{e(item["summary"])}</p>'
        for key,label in (("reason","原因"),("verification","验证")):
            if item.get(key):text+=f'<p>{label}　{e(item[key])}</p>'
        text+=proof_link(item.get("evidence"))
        if item.get("snapshot"):
            text+=proof_link({"path":item["snapshot"],"sha256":item["board_sha256"]})
        if item.get("board_sha256"):text+='<p>PCB　'+digest(item["board_sha256"])+'</p>'
        if item.get("diff"):
            text+='<details><summary>交付文件差异</summary>'
            for label,names in item["diff"].items():
                if names:text+='<p>'+e(label)+'　'+'、'.join(e(n) for n in names)+'</p>'
            text+='</details>'
        if item.get("requirements"):
            text+='<details><summary>规格修改前后</summary>'
            for delta in item["requirements"]:
                old, new = delta["before"], delta["after"]
                for field,value in new.items():
                    if field!="code" and (not old or old.get(field)!=value):
                        text+=f'<p>{e(new["code"])} · {e(field)}　{e(old.get(field) if old else "—")} → {e(value)}</p>'
            text+='</details>'
        if item.get("run"):
            text+='<p>归档运行　'+e(item["run"])+'</p>'
            for name,sha in item.get("files",{}).items():
                text+=proof_link(dict(path=name,sha256=sha))
        items.append(text+"</article>")
    return ('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta name="hwflow-page" content="project-history-v1"><link rel="icon" href="data:,"><title>'+e(data["project"])+
            ' · 版本与变更</title><style>body{margin:4vh auto;padding:0 1rem;max-width:58rem;color:#1a363b;font:16px/1.6 system-ui,"Microsoft YaHei",sans-serif}'
            'h1{font-size:1.6rem}h2{font-size:1.25rem;margin-top:1.5rem}h3,p{margin:.3rem 0}article{padding:1rem 0;border-top:1px solid #cfdddd}'
            'small{color:#4e6467}table{border-collapse:collapse;width:100%}th,td{padding:.45rem;text-align:left;border-bottom:1px solid #d0dcdc}'
            'th{background:#e9f1f2}a,summary{color:#08655e}summary{cursor:pointer}.scroll{overflow:auto}article p{overflow-wrap:anywhere}</style><main>'
            '<h1>'+e(data["project"])+' · 版本与变更</h1><h2>板次关系</h2><div class="scroll"><table><thead><tr><th>版次</th><th>基于</th>'
            '<th>状态</th><th>版次说明</th><th>PCB SHA-256</th><th>PCB 层叠</th></tr></thead><tbody>'+"".join(versions)+'</tbody></table></div>'+
            ('<p>等待登记首个板次。</p>' if not versions else '')+'<h2>变更记录</h2>'+("".join(items) or '<p>等待第一条变更记录。</p>')+
            '<p><a href="'+quote(JSON)+'">机器可读记录与完整摘要</a></p></main></html>')


def refresh(db, project):
    row = db.execute("SELECT name,path FROM projects WHERE id=?", (project,)).fetchone()
    if not row:
        raise ValueError("项目未登记。")
    root = Path(row["path"]).resolve()
    if not root.is_dir():raise ValueError("项目目录不在本机，请重新关联。")
    folder = inside(root,FOLDER)
    folder.mkdir(exist_ok=True)
    with exclusive(folder/".history.lock",wait=True):
        dst=folder/JSON
        existing=read(dst) if dst.is_file() else {}
        if dst.is_file() and existing.get("schema")!=SCHEMA:
            raise ValueError("项目已有其他格式的变更记录，请核对文件。")
        out=folder/HTML
        if out.is_file() and 'content="project-history-v1"' not in out.read_text(encoding="utf-8-sig")[:650]:
            raise ValueError("项目已有同名 HTML，请核对版本管理目录。")
        archive={r["code"]:r for r in existing.get("versions",[])}
        entries={i["key"]:i for i in existing.get("changes",[])}
        if _exists(db,"board_revisions"):
            rows=db.execute("SELECT b.id,b.code,b.note,p.code AS previous FROM board_revisions b LEFT JOIN board_revisions p ON p.id=b.previous WHERE b.project=? ORDER BY b.id",(project,))
            for rev in rows:
                code=rev["code"]
                meta={"code":code,"previous":rev["previous"],"note":rev["note"]}
                board=None
                if _exists(db,"engineering_cad"):
                    cad=db.execute("SELECT path FROM engineering_cad WHERE revision=?",(rev["id"],)).fetchone()
                    if cad:board=Path(cad[0]).with_suffix(".kicad_pcb")
                if board and board.is_file():
                    meta["board_sha256"]=file_digest(board)
                elif code in archive and archive[code].get("board_sha256"):
                    meta["board_sha256"]=archive[code]["board_sha256"]
                archive[code]=meta
                key="revision-"+code
                entries.setdefault(key,dict(key=key,kind="登记板次",revision=code,summary=rev["note"] or "已有板次登记。",time=None))
        for entry, in db.execute("SELECT body FROM project_changes WHERE project=? ORDER BY id",(project,)):
            item=json.loads(entry)
            if item["key"]=="project-registered" and entries.get(item["key"],{}).get("time"):continue
            entries[item["key"]]=item
        for item in bench_records(db,project,root):
            entries[item["key"]]=item
        for item in entries.values():
            if item.get("snapshot"):
                version=archive.setdefault(item["revision"],{"code":item["revision"],"archived":True})
                if not version.get("previous"):version["previous"]=item.get("previous")
                if not version.get("note"):version["note"]=item["summary"]
                if not version.get("board_sha256"):version["board_sha256"]=item["board_sha256"]
        current_file=root/"当前版"/"版本.json"
        card=read(current_file) if current_file.is_file() else {}
        if card.get("schema")!="hwflow.current-delivery.v1":card={}
        if card and card.get("project_id")!=project:
            known=archive.get(card.get("revision"),{})
            if known.get("board_sha256")!=card.get("board_sha256"):card={}
        if card:
            item=delivery_record(card)
            entries.setdefault(item["key"],item)
            current_revision=card["revision"]
            if current_revision in archive:archive[current_revision]["board_sha256"]=card["board_sha256"]
        else:current_revision=None
        order=TopologicalSorter()
        for code,version in archive.items():
            parents=[version["previous"]] if version.get("previous") in archive else []
            order.add(code,*parents)
        data=dict(schema=SCHEMA,project=row["name"],current_revision=current_revision,current_status=card.get("status"),
                  current_stackup=bool(card.get("pcb_stackup_sha256")),
                  versions=[archive[code] for code in order.static_order()],changes=sorted(entries.values(),key=lambda i:i["time"] or ""))
        html=_page(data,root)
        from power_workflow import save_text
        if not dst.is_file() or data!=existing:write(dst,data)
        if not out.is_file() or html!=out.read_text(encoding="utf-8-sig"):save_text(out,html)
    return {"history":str(out),"json":str(dst),"versions":len(archive),"changes":len(entries)}
