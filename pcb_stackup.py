"""A board-bound, self-contained interactive view for either a report or a standalone HTML."""
from base64 import b64decode
from hashlib import sha256
import struct
from html import escape
import json
from math import isfinite
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from hub import native_environment
from kicad_review import sha256 as file_digest
from product_engine import RECIPE, read

ASSETS = RECIPE.parent / "power-supply"
VIEW = "stackup-view-v1.js"
ASSEMBLY_VIEW = "stackup-view-v2.js"
SCHEMA = "hwflow.pcb-stackup.v1"


def validate(model, board):
    def number(v):
        return type(v) in (int, float) and isfinite(v)
    if (not isinstance(model, dict) or model.get("schema") != SCHEMA or not re.fullmatch("[0-9a-f]{64}", board or "")
            or model.get("board_sha256") != board):
        raise ValueError("层叠模型的图板摘要与本版 PCB 不一致。")
    size = model.get("size_mm", [])
    shapes = model.get("paths", [])
    if (len(size) != 2 or not all(number(v) and v > 0 for v in size) or not number(model.get("nominal_mm"))
            or not shapes or not all(isinstance(s, str) and re.fullmatch(r"[MZ0-9eE .,+\-]*", s) for s in shapes)):
        raise ValueError("层叠模型缺少有效的毫米尺寸或原生铜形。")
    if not model.get("outline") or not all(len(ring) >= 3 and all(len(pt) == 2 and all(number(v) for v in pt)
                        for pt in ring) for ring in model["outline"]):
        raise ValueError("层叠模型缺少有效板框。")
    rows = model.get("layers", [])
    if not rows or not any(r["kind"] == "copper" for r in rows):
        raise ValueError("层叠模型没有铜层。")
    for r in rows:
        if (r["kind"] not in ("copper", "dielectric", "surface") or not all(isinstance(r[k], str) for k in ("name","type","material"))
                or (r["thickness_mm"] is not None and not (number(r["thickness_mm"]) and r["thickness_mm"] >= 0))
                or (r["kind"] != "surface" and (type(r.get("shape")) is not int or not 0 <= r["shape"] < len(shapes)))):
            raise ValueError("层叠材料、厚度或图形索引无效。")
    if "assembly" in model:
        _check_parts(model["assembly"],board)
    return model


def _check_parts(data,board):
    if (not isinstance(data,dict) or data.get("schema")!="hwflow.pcb-parts.v1" or data.get("board_sha256")!=board
            or not isinstance(data.get("pieces"),list) or not isinstance(data.get("unresolved"),list)):
        raise ValueError("器件几何与图板不一致。")
    seen=set()
    budget=20*1024**2
    for part in data["pieces"]:
        if (not isinstance(part,dict) or part.get("side") not in ("F","B") or part.get("source") not in ("kicad","package")
                or not all(isinstance(part.get(k),str) for k in ("ref","value","footprint","mesh"))
                or not part["ref"] or part["ref"] in seen or len(part["mesh"])>4*((budget+2)//3)):
            raise ValueError("器件位号或几何信息无效。")
        seen.add(part["ref"])
        raw=b64decode(part["mesh"],validate=True)
        budget-=len(raw)
        if not raw or budget<0 or len(raw)%54 or any(not(abs(x)<1e5 and abs(y)<1e5 and abs(z)<1e5)
                for x,y,z in struct.iter_unpack("<3f6x",raw)):
            raise ValueError("器件三角网格无效。")
    for key in data["unresolved"]:
        if not isinstance(key,str) or not key or key in seen:
            raise ValueError("缺少模型的位号重复或无效。")
        seen.add(key)


def extract(pcb, interpreter):
    pcb = Path(pcb)
    if not interpreter or not Path(interpreter).is_file():
        raise ValueError("请在软件库登记带 pcbnew Python 的 KiCad，再从 PCB 导出层叠。")
    board = file_digest(pcb)
    with TemporaryDirectory() as work:
        target = Path(work) / "model.json"
        try:
            with native_environment():
                run = subprocess.run([str(interpreter), "-B", "-X", "utf8", str(ASSETS / "export_stackup.py"),
                                      str(pcb.resolve()), str(target)], capture_output=True, encoding="utf-8",
                                     errors="replace", timeout=240)
        except subprocess.TimeoutExpired as error:
            raise ValueError("本版 KiCad 图板导出层叠超过四分钟。") from error
        if run.returncode:
            raise ValueError("KiCad 层叠导出失败　" + (run.stderr or run.stdout)[-850:])
        return validate(read(target), board)


def from_board(flow, revision, pcb):
    cli = flow.plan(revision)["cli"]
    return extract(pcb, Path(cli).with_name("python.exe") if cli else None)


def view_name(board):
    return "PCB层叠-" + board + ".html"


def export(flow, revision, target=None):
    from power_workflow import save_text
    from project_versions import FOLDER, refresh
    from product_engine import inside, write
    info=flow.revision(revision)
    cad=flow.plan(revision)["cad"]
    if not cad:
        raise ValueError("本板次尚未绑定 KiCad PCB。")
    pcb=Path(cad).with_suffix(".kicad_pcb")
    model=from_board(flow,revision,pcb)
    root=Path(info["root"]).resolve()
    target=Path(target).resolve() if target else inside(root, FOLDER+"/"+view_name(model["board_sha256"]))
    if any(target.is_relative_to(root/name) for name in ("当前版",".hwflow-交付")):
        raise ValueError("当前交付由平台整套核对，请使用 --update-current。")
    if target.suffix.lower()==".html":
        save_text(target,standalone(model,info["project_name"]+" · "+info["code"]))
    elif target.suffix.lower()==".json":
        write(target,model)
    else:
        raise ValueError("层叠导出文件应使用 .html 或 .json。")
    if target.parent==root/FOLDER:
        refresh(flow.db,info["project"])
    return {"file":str(target),"board_sha256":model["board_sha256"],
            "copper_layers":sum(r["kind"]=="copper" for r in model["layers"])}


def payload(model):
    return json.dumps(model, ensure_ascii=False, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")


def component(model, board, script=None):
    validate(model, board)
    data = payload(model)
    digest = sha256(data.encode()).hexdigest()
    copper = sum(r["kind"] == "copper" for r in model["layers"])
    w, h = model["size_mm"]
    table = []
    for r in model["layers"]:
        t = r["thickness_mm"]
        role = {"copper":"铜箔", "dielectric":{"prepreg":"半固化片","core":"芯板"}.get(r["type"], "介质"),
                "surface":{"F.SilkS":"顶层丝印","B.SilkS":"底层丝印","F.Mask":"顶层阻焊","B.Mask":"底层阻焊"}.get(r["name"], r["type"])}[r["kind"]]
        table.append("<tr>" + "".join("<td>"+escape(v)+"</td>" for v in
                     (r["name"], role, r["material"] or ("铜" if r["kind"]=="copper" else "—"),
                      f"{t:g}" if t is not None else "未登记")) + "</tr>")
    extras = []
    if any(r["thickness_mm"] is None for r in model["layers"] if r["kind"] != "surface"):
        extras.append("部分结构层厚度未登记，展开视图用于查看层序。")
    if model.get("unfilled_zones"):
        extras.append(f'PCB 有 {int(model["unfilled_zones"])} 个铜区尚未填充。')
    viewer = script or ASSETS / VIEW
    group = model.get("assembly",{})
    pieces = group.get("pieces",[])
    if pieces:
        viewer = viewer.with_name(ASSEMBLY_VIEW)
        approx = [p["ref"] for p in pieces if p["source"]=="package"]
        if approx:
            extras.append(escape("、".join(approx))+" 按封装示意，高度及细节仅供定位，不能用于装配干涉校核。")
        extras.append("器件显示范围限于板载器件，不含独立散热组件。")
    if group.get("unresolved"):
        extras.append("未取得三维模型的位号有 "+escape("、".join(group["unresolved"]))+"。")
    js = viewer.read_text(encoding="utf-8")
    html = (f'<div id="pcb-stackup"><h3>PCB 层叠 3D 预览</h3><p><strong>{copper} 层铜 · {w:g} × {h:g} mm'
            f' · 标称板厚 {model["nominal_mm"]:g} mm</strong></p><div class="stackup-host"></div>'
            f'<script id="pcb-stackup-model" type="application/json">{data}</script><script>{js}</script>'
            '<p>铜层显示已保存的走线、焊盘和平面填铜。展开视图放大层间距，设计厚度见下表。'
            + "".join(extras) + '</p><details><summary>查看从顶到底的层序、材料与设计厚度</summary>'
            '<div class="scroll"><table><thead><tr><th>层名</th><th>用途</th><th>材料</th><th>设计厚度 / mm</th></tr></thead>'
            '<tbody>' + "".join(table) + '</tbody></table></div><p>层序与厚度取自本版 KiCad 图板。'
            '阻焊和丝印列在表中。压合厚度和成品铜厚以板厂资料或实测为准。</p></details></div>')
    return html, digest


def standalone(model, title):
    html, _ = component(model, model["board_sha256"])
    title = escape(title)
    return (f'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{title} · PCB 层叠</title><link rel="icon" href="data:,"><style>body{{max-width:960px;margin:3vh auto;'
            'padding:0 1rem;font:16px/1.65 system-ui,"Microsoft YaHei",sans-serif;color:#203d39}table{border-collapse:collapse;width:100%}'
            'th,td{text-align:left;padding:.4em .65em;border-bottom:1px solid #d0dedd}th{background:#eaf1ef}.scroll{overflow:auto}'
            'summary{cursor:pointer;color:#075e55}code{overflow-wrap:anywhere}</style>'
            f'<main><h1>{title}</h1>{html}<p>PCB SHA-256　<code>{model["board_sha256"]}</code></p></main></html>')
