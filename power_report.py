"""One data-driven document for the desktop, CLI, native runs and portable kit."""
from __future__ import annotations

import base64
from collections import Counter
from hashlib import sha256
from html import escape
from html.parser import HTMLParser
from io import BytesIO
import json
from math import isclose
from pathlib import Path

from PIL import Image

from power_report_data import assess, blank, evidence_paths, limits, number, schema, validate_shape
from power_report_digital import draw
from product_engine import RECIPE, read
from qr_report_annex import compare_boards, html_report_section


RESOURCES = RECIPE.parent / "power-supply"
STYLE = RESOURCES / "report.css"
AUDIT_TAG = '<script type="application/json" id="power-report-audit">'
NAVIGATION = "report-navigation-v1.1.js"
CHECK_COLUMNS=["指标","工况与层级","测点与窗口","结果","单位","判据","来源","裕量","用途与状态","证据","处置或下一步"]


def guide_for_version(guide, version, workflow_version=None):
    contract = guide["report_format"]
    if version=="1.2" and workflow_version=="2.0" and guide.get("qualification"):
        return read(RESOURCES/"v2.0"/"workflow.json")
    if version == contract["version"]:
        return guide
    if version in ("1.0", "1.1") and version in contract.get("compatible_inputs", []):
        return read(RESOURCES / ("v"+version) / "workflow.json")
    raise ValueError("不支持的工程报告模板版本　" + str(version))


def text_digest(text):
    return sha256(text.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")).hexdigest()


def document_digest(prefix, audit):
    canonical=prefix.replace("\r\n","\n").replace("\r","\n")+"\n"+json.dumps(audit,sort_keys=True,ensure_ascii=False,allow_nan=False)
    return sha256(canonical.encode("utf-8")).hexdigest()


def esc(value):
    return escape(str(value), quote=True)


def sidebar(parts, label="报告目录"):
    links = []
    for part in parts:
        group = ' class="toc-appendices"' if part["number"] == "附录 A" else ""
        links.append(f'<li{group}><a href="#{esc(part["id"])}"><span class="toc-number">{esc(part["number"])}</span>'
                     f' <span>{esc(part["title"])}</span></a></li>')
    return ('<a class="report-skip" href="#report-content">跳到正文</a>'
            '<aside class="report-sidebar" id="report-sidebar">'
            f'<p class="toc-title">{esc(label)}</p><button class="toc-toggle" type="button" aria-expanded="false" '
            f'aria-controls="report-toc" aria-label="{esc(label)}"><span class="toc-icon" aria-hidden="true"></span>'
            f'{esc(label)}<span class="toc-location" aria-hidden="true"></span></button>'
            f'<nav class="report-toc" id="report-toc" aria-label="{esc(label)}"><ul>{"".join(links)}</ul></nav></aside>')


def table(caption, columns, rows, *, wide=False):
    heads = "".join(f'<th scope="col">{esc(c)}</th>' for c in columns)
    cells = "".join("<tr>"+"".join(f"<td>{esc(c)}</td>" for c in row)+"</tr>" for row in rows)
    return ('<div class="scroll"><table'+(' class="wide"' if wide else '')+f'><caption>{esc(caption)}</caption>'
            f'<thead><tr>{heads}</tr></thead><tbody>{cells}</tbody></table></div>')


class Markup(HTMLParser):
    def __init__(self):
        super().__init__()
        self.sections=[]; self.ids=set(); self.frames=[]; self.references=[]; self.meta={}; self.audit=[]; self.recording=False
        self.payloads=[]; self.payload=False
        self.nav=False; self.links=[]; self.section=""; self.headings=[]; self.heading=False
        self.styles=[];self.styling=False;self.figures=[];self.inapplicable=set()
        self.stack_models=[]; self.stack_recording=False
        self.in_sidebar=False; self.tocs=[]; self.nav_scripts=[]; self.reading_nav_script=False
        self.figure_slot=None; self.figure_media={}; self.image_origins={}; self.tables=[]; self.cell_kind=None; self.details_depth=0

    def handle_starttag(self, tag, attrs):
        a=dict(attrs)
        if tag=="details":self.details_depth+=1
        if tag=="figure":self.figure_slot=a.get("data-power-figure")
        if self.figure_slot and tag in ("img","svg","div") and self.figure_slot not in self.figure_media:
            if tag=="img":
                src=a.get("src","")
                if src.startswith("data:image/png;base64,"):
                    import struct
                    header=base64.b64decode(src.split(",",1)[1][:32],validate=True)
                    if header[:8]!=b"\x89PNG\r\n\x1a\n":raise ValueError("报告的图位含无效 PNG。")
                    self.figure_media[self.figure_slot]=("img",list(struct.unpack(">II",header[16:24])))
                    if self.meta.get("hwflow-power-template")=="1.2":
                        raw=base64.b64decode(src.split(",",1)[1],validate=True)
                        with Image.open(BytesIO(raw)) as img:
                            token=img.info.get("hwflow-figure")
                            if token and img.info.get("hwflow-pixels")!=sha256(img.convert("RGB").tobytes()).hexdigest():
                                raise ValueError("固定图位像素已改变　"+self.figure_slot)
                            self.image_origins[self.figure_slot]=(token,sha256(raw).hexdigest())
            elif tag=="svg":self.figure_media[self.figure_slot]=("svg",a.get("viewbox"))
            elif a.get("class")=="board-placeholder":self.figure_media[self.figure_slot]=("missing",None)
        if not self.details_depth:
            if tag=="table":self.tables.append([self.section,"",[]])
            if self.tables and tag in ("caption","th"):
                self.cell_kind=tag
                if tag=="th":self.tables[-1][2].append("")
        if "id" in a:self.ids.add(a["id"])
        if tag=="meta":self.meta[a.get("name")]=a.get("content")
        if tag=="section":
            self.section=a.get("id")
            self.sections.append(self.section)
        if tag=="style":self.styling=True;self.styles.append("")
        if tag=="figure" and "data-power-figure" in a:self.figures.append((self.section,a["data-power-figure"]))
        if tag=="p" and a.get("data-not-applicable")=="true":self.inapplicable.add(self.section)
        if tag=="h2":self.heading=True; self.headings.append("")
        if tag=="aside" and a.get("id")=="report-sidebar":self.in_sidebar=True
        if tag=="nav" and a.get("aria-label")=="报告目录":
            self.nav=True
            self.tocs.append((a.get("id"),self.in_sidebar))
        if tag=="script" and a.get("id")=="report-navigation":
            self.reading_nav_script=True;self.nav_scripts.append("")
        if tag=="a" and self.nav:self.links.append(a.get("href"))
        if tag=="iframe":self.frames.append(self.section)
        if tag=="script" and a.get("id")=="power-report-audit":self.recording=True
        if tag=="script" and a.get("id")=="pcb-stackup-model":
            if self.section!="layout" or a.get("type")!="application/json":
                raise ValueError("PCB 层叠模型必须在第 04 章。")
            self.stack_models.append("")
            self.stack_recording=True
        if tag=="script" and a.get("type")=="application/octet-stream":
            self.payload=True;self.payloads.append("")
        src=a.get("src") if tag in ("script","img","iframe","source","video","audio","embed") else None
        if tag=="link" and a.get("rel")=="stylesheet":src=a.get("href")
        if src and not src.startswith(("data:","about:","#")):self.references.append(src)

    def handle_endtag(self, tag):
        if tag=="figure":self.figure_slot=None
        if tag=="details":self.details_depth-=1
        if tag in ("caption","th"):self.cell_kind=None
        if tag=="script":self.recording=False;self.payload=False;self.stack_recording=False
        if tag=="script":self.reading_nav_script=False
        if tag=="aside":self.in_sidebar=False
        if tag=="nav":self.nav=False
        if tag=="h2":self.heading=False
        if tag=="style":self.styling=False

    def handle_data(self, data):
        if self.cell_kind=="caption":self.tables[-1][1]+=data
        if self.cell_kind=="th":self.tables[-1][2][-1]+=data
        if self.recording:self.audit.append(data)
        if self.heading:self.headings[-1]+=data
        if self.payload:self.payloads[-1]+=data
        if self.styling:self.styles[-1]+=data
        if self.stack_recording:self.stack_models[-1]+=data
        if self.reading_nav_script:self.nav_scripts[-1]+=data


def verify_html(html, guide, board=None, revision=None):
    page=Markup();page.feed(html)
    guide=guide_for_version(guide,page.meta.get("hwflow-power-template"))
    slots=guide["report_sections"]
    ids=[s["id"] for s in slots]
    if (page.meta.get("hwflow-power-template")!=guide["report_format"]["version"] or page.sections!=ids or
            page.links!=["#"+s for s in ids] or page.headings!=[s["number"]+"　"+s["title"] for s in slots]):
        raise ValueError("工程报告的正式模板版本、章节标题、顺序或导航不符。")
    if page.references:raise ValueError("主报告含未内嵌资源　"+page.references[0])
    style_sha=guide["report_format"]["stylesheet_sha256"]
    if len(page.styles)!=1 or text_digest(page.styles[0])!=style_sha:
        raise ValueError("报告样式与冻结模板不符。")
    if navigation:=guide["report_format"].get("navigation"):
        if page.tocs!=[("report-toc", True)] or len(page.nav_scripts)!=1 or text_digest(page.nav_scripts[0])!=navigation["script_sha256"]:
            raise ValueError("报告左侧章节导航与冻结模板不符。")
    fixed_layout=bool(guide["report_format"].get("figure_profile"))
    expected_figures=[(p["id"],f) for p in slots if fixed_layout or p["id"] not in page.inapplicable for f in p["figures"]]
    if page.figures!=expected_figures:raise ValueError("规定图位数量、章节或顺序不符。")
    audit=json.loads("".join(page.audit) or "{}")
    if profile:=guide["report_format"].get("figure_profile"):
        if audit.get("figure_profile")!=profile["id"]:raise ValueError("报告缺 r08 固定图式标识。")
        original=(RESOURCES/profile["reference"]).read_bytes()
        if sha256(original).hexdigest()!=profile["reference_sha256"]:raise ValueError("r08 版式基准文件摘要不符。")
        reference=json.loads(original)
        if (page.sections!=reference["sections"] or page.headings!=reference["headings"] or page.links!=reference["navigation"]
                or style_sha!=reference["css"] or text_digest(page.nav_scripts[0])!=reference["navigation_script"]):
            raise ValueError("报告的章节、目录或外观与 r08 基准不同。")
        origins=audit.get("figure_sources",{})
        archive=profile["archived_figures"].get(audit.get("board_sha256"),{})
        if set(origins)!=set(page.image_origins):raise ValueError("报告图式来源索引不完整。")
        for slot,(token,raw_sha) in page.image_origins.items():
            if not token and archive.get("revision")==audit.get("revision") and archive.get("slots",{}).get(slot)==raw_sha:token=raw_sha
            if not token or token!=origins[slot]:raise ValueError("图 "+slot+" 未经过本版固定绘图流程。")
        for section,slot in expected_figures:
            expected=tuple(reference["figures"][slot])
            media=page.figure_media.get(slot)
            if media!=expected and not (media==("missing",None) and (not audit.get("complete") or section in page.inapplicable)):
                raise ValueError("报告图 "+slot+" 的图型或画幅与 r08 不符。")
        tables=[]
        for p in slots:
            key=p["id"]
            if key=="sources":
                tables.extend([[key,"表 B-1　逐项核查",CHECK_COLUMNS],[key,"表 B-2　证据索引",p["columns"]]])
            else:
                caption="表 1-1　正式核查范围" if key=="decision" else "表 "+p["number"].lstrip("0")+"-1　"+p["title"]
                tables.append([key,caption,p["columns"]])
        if page.tables!=tables or page.tables!=reference["tables"]:
            raise ValueError("表位、表题、表头或章节顺序与 r08 不符。")
    if (not isinstance(audit,dict) or audit.get("template_version")!=guide["report_format"]["version"] or
            audit.get("workflow_version")!=guide_for_version(guide,audit["template_version"],audit.get("workflow_version"))["version"] or not isinstance(audit.get("gaps"),list) or
            not isinstance(audit.get("counts"),dict) or set(audit["counts"])!=set(guide["report_format"]["statistics"]) or
            type(audit.get("complete")) is not bool or audit["complete"]!=(not audit["gaps"] and audit.get("status")=="工程验证报告") or
            page.frames!=(["joint"] if audit.get("joint_sha256") else []) or
            (board is not None and audit.get("board_sha256")!=board) or (revision is not None and audit.get("revision")!=revision)):
        raise ValueError("工程报告的审核记录、板次或联合原件数量不符。")
    joint_bytes=base64.b64decode(page.payloads[0],validate=True) if page.payloads else b""
    if len(page.payloads)!=len(page.frames) or (page.payloads and sha256(joint_bytes).hexdigest()!=audit["joint_sha256"]):
        raise ValueError("内嵌联合 HTML 与采用的文件摘要不符。")
    if fixed_layout and joint_bytes and "fra" not in page.inapplicable:
        from power_joint_fra import verify_native
        verify_native(joint_bytes.decode("utf-8-sig"),audit.get("joint_fra_anchor",""),profile,audit)
    if audit["complete"] and (not page.frames or not audit["board_sha256"]):raise ValueError("完整工程报告缺少联合原件或板卡摘要。")
    if audit["workflow_version"]=="3.0" and audit["complete"] and not audit.get("qualification",{}).get("complete"):
        raise ValueError("V3.0 报告缺少完整的同版验证矩阵。")
    if page.stack_models or "pcb_stackup_sha256" in audit:
        from pcb_stackup import validate
        if len(page.stack_models)!=1 or sha256(page.stack_models[0].encode()).hexdigest()!=audit.get("pcb_stackup_sha256"):
            raise ValueError("内嵌 PCB 层叠模型与登记摘要不一致。")
        validate(json.loads(page.stack_models[0]), audit["board_sha256"])
    prefix,marker,trailer=html.rpartition(AUDIT_TAG)
    if marker!=AUDIT_TAG or trailer.strip()!="".join(page.audit)+'</script></main></body></html>':
        raise ValueError("报告正文或核查记录的结束位置不符。")
    stored=audit.pop("document_sha256",None)
    if stored!=document_digest(prefix,audit):
        raise ValueError("报告正文或核查记录与导出摘要不符。")
    audit["document_sha256"]=stored
    return audit


def _png(path, digest):
    raw=path.read_bytes()
    if sha256(raw).hexdigest()!=digest.lower():raise ValueError("图像在渲染期间发生变化　"+path.name)
    with Image.open(BytesIO(raw)) as img:
        if img.format!="PNG":raise ValueError("规定图位须使用 PNG　"+path.name)
        size=img.size
        img.verify()
    return base64.b64encode(raw).decode("ascii"),size


def _facts(guide, data, paths, plot_values):
    facts=[]; seen=set()
    counts={key:Counter() for key in guide["report_format"]["statistics"]}
    for entry in data["checks"]:
        row=dict(entry)
        key=(row["id"],row["case"],row["level"])
        if key in seen:raise ValueError("重复核查项、工况与层级　"+" / ".join(key))
        seen.add(key)
        if metric:=row.get("plot_metric"):
            if metric not in plot_values:raise ValueError("找不到曲线计算值　"+metric)
            value,evidence=plot_values[metric]
            if row.get("value") is not None and (not number(row["value"]) or not isclose(row["value"],value,rel_tol=1e-9,abs_tol=1e-12)):
                raise ValueError("核查值与曲线计算值不符　"+metric)
            if row.get("evidence") and row["evidence"]!=evidence:raise ValueError("核查与曲线证据不符　"+metric)
            row.update(value=value,evidence=evidence)
        state,margin,detail=assess(row,data,paths)
        anchor="check-"+sha256(json.dumps(key,ensure_ascii=False).encode()).hexdigest()[:20]
        counts[row["level"]][state]+=1
        if row.get("waiver"):counts[row["level"]]["其中已豁免"]+=1
        facts.append((row,state,margin,detail,anchor))
    return facts,counts


def _joint(data, paths, gaps):
    joint=data["joint"]
    if not joint:
        gaps.append("附录 A 缺本版采用的联合 HTML 及输入运行记录。")
        return ""
    if (joint["revision"],joint["board_sha256"])!=(data["revision"],data["board_sha256"]):
        raise ValueError("联合报告与本版修订或 PCB 摘要不匹配。")
    for key in ("html","input","fra_evidence","receipt"):
        if ref:=joint.get(key):
            if ref not in paths:raise ValueError("联合报告引用未知证据　"+ref)
    source=paths[joint["html"]]
    if source.suffix.lower() not in (".html",".htm"):raise ValueError("联合报告原件须为 HTML。")
    page=Markup();page.feed(source.read_text(encoding="utf-8-sig"))
    if page.references:gaps.append("附录 A 原件含外部资源　"+page.references[0])
    if receipt:=joint.get("receipt"):
        record=read(paths[receipt])
        expected={"revision":data["revision"],"board_sha256":data["board_sha256"],"run":joint["run"],
                  "html_sha256":data["evidence"][joint["html"]]["sha256"],"input_sha256":data["evidence"][joint["input"]]["sha256"]}
        if not isinstance(record,dict) or any(record.get(k)!=v for k,v in expected.items()):
            raise ValueError("采用凭据与联合 HTML、输入、运行或图板不一致。")
    else:gaps.append("附录 A 待补本次软件运行的采用凭据。")
    if not data["sections"].get("fra",{}).get("not_applicable"):
        if not joint.get("fra_evidence") or joint.get("fra_anchor","").lstrip("#") not in page.ids:
            gaps.append("附录 A 缺有来源的环路扫描或原件内对应锚点。")
    return (f'<p>采用运行 {esc(joint["run"])}　·　板次 {esc(joint["revision"])}　·　输入 {esc(joint["input"])}'
            f'　·　环路证据 {esc(joint.get("fra_evidence") or "待补")}</p>'+html_report_section(source,None))


def _format_value(value):
    if isinstance(value,list):return "–".join(str(v) for v in value)
    return "—" if value is None else str(value)


def render(guide, data, root, *, template=False, native=None, css=None, stack_script=None):
    # Existing V1.2 inputs have no qualification fields. Preserve their original document digest.
    if not template and guide.get("qualification") and not ({"workflow_version","qualification"}&data.keys()):
        guide=guide_for_version(guide,guide["report_format"]["version"],"2.0")
    validate_shape(guide,data)
    paths=evidence_paths(root,data)
    parts=guide["report_sections"]; version=guide["report_format"]["version"]
    fixed=None
    if guide["report_format"].get("figure_profile"):
        from power_report_fixed import FixedFigures
        fixed=FixedFigures(guide["report_format"],data,paths)
    gaps=[]; charts={}; derived={}
    qa=None
    qa_detail={}
    if guide.get("qualification") and not template:
        from power_qualification import for_report
        if data.get("workflow_version")!=guide["version"]:
            raise ValueError("请登记全流程验证对应的设计流程版本。")
        qa=for_report(data,paths,gaps,qa_detail)
    for key,cases in data.get("plots",{}).items():
        for case in cases.values():
            if case["evidence"] not in paths:raise ValueError("曲线引用未知证据　"+case["evidence"])
        svg,note,rows,metrics=draw(key,cases)
        charts[key]=(svg,note,rows)
        derived.update({key+"."+k:(value,cases[k.split(".")[0]]["evidence"]) for k,value in metrics.items()})
        if key=="fra" and any(k+".pm_deg" not in metrics for k in cases):gaps.append("环路扫频须覆盖各输入端点的 0 dB 穿越。")
    facts,counts=_facts(guide,data,paths,derived)
    if not facts:gaps.append("附录 B 缺本版逐项核查记录。")
    elif not any(r["level"]!="样机" and st in ("通过","超限") for r,st,*_ in facts):
        gaps.append("板级与联合软件缺可判定的正式设计核查。")
    for field,label in (("project","项目名"),("revision","板次"),("board_sha256","图板摘要"),("date","日期"),("input","输入"),("outputs","输出")):
        if not data[field].strip():gaps.append("首页待补"+label+"。")
    joint=_joint(data,paths,gaps)
    chapter_body={}; ref_rows=[]; stack_digest=None; figure_sources={}
    for key,entry in data["evidence"].items():ref_rows.append((key,entry["path"],entry["sha256"]))
    for part in parts:
        key=part["id"]; sec=data["sections"].get(key,{})
        entry_rows=sec.get("rows",[])
        numbers={}; figures={}
        appendix=key in ("decision","sources","joint")
        if why:=sec.get("not_applicable"):
            if (fixed and key in data.get("figure_inputs",{})) or (key=="layout" and data.get("pcb_stackup")):
                raise ValueError("已有 PCB 层叠证据的图板章节应适用。")
            if appendix or key=="requirements" or sec.get("figures") or key in charts or entry_rows or any(r["section"]==key and st!="不适用" for r,st,*_ in facts):
                raise ValueError("不适用与必备章节或现有结果冲突　"+part["title"])
            chapter_body[key]='<p data-not-applicable="true">不适用　'+esc(why)+"</p>"
            if fixed:
                empty_figures=[f'<figure data-power-figure="{slot}"><div class="board-placeholder">图 {slot}　{esc(title)}　不适用</div></figure>'
                               for slot,title in part["figures"].items()]
                chapter_body[key]+=compare_boards(*empty_figures) if key=="heat" else "".join(empty_figures)
                chapter_body[key]+=table("表 "+part["number"].lstrip("0")+"-1　"+part["title"],part["columns"],
                                         [["不适用"]+["—"]*(len(part["columns"])-1)])
            continue
        content=""
        if sec.get("summary") or fixed:content+="<p><strong>"+esc(sec.get("summary") or "本章结论待补。")+"</strong></p>"
        if sec.get("conditions") or fixed:content+="<p>"+esc(sec.get("conditions") or "本章工况与证据范围待补。")+"</p>"
        if template:content+="<p>"+esc(" ".join(part["details"]))+"</p>"
        if not appendix and not sec.get("summary"):gaps.append(f'{part["number"]} {part["title"]} 待补结论。')
        if not appendix and not sec.get("conditions"):gaps.append(part["title"]+"待补工况、测点或核查范围。")
        if sec.get("missing"):gaps.append(part["title"]+"　"+sec["missing"])
        for slot,title in part["figures"].items():
            spec=sec.get("figures",{}).get(slot)
            if slot=="5-1" and "command_V" in data.get("plots",{}).get("electrical",{}).get("low",{}):
                title="两端母线就绪后的输出启动、95% 建立时间及峰值"
            label="图 "+slot+"　"+title
            if fixed and key!="fra":
                record=fixed.image(key,slot,charts.get(key))
                if record:
                    raw,size,coords,case,caption,source=record
                    numbers[slot]=(size,coords)
                    figure_sources[slot]=fixed.origin(key,slot)
                    note=charts[key][1] if key in charts else ""
                    caption="。".join(x for x in (label,case,caption,note,source) if x)
                    payload=base64.b64encode(raw).decode("ascii")
                    figures[slot]=f'<figure data-power-figure="{slot}"><img src="data:image/png;base64,{payload}" alt="{esc(label)}"><figcaption>{esc(caption)}</figcaption></figure>'
                else:
                    gaps.append(label+"待补。")
                    figures[slot]=f'<figure data-power-figure="{slot}"><div class="board-placeholder">{esc(label)}　待补图及数据来源</div></figure>'
            elif fixed and spec and key=="fra":
                raise ValueError("图 6-1 必须由两个端点的实扫数组生成。")
            elif key in charts:
                if spec:raise ValueError("同一图位同时填入数值曲线和外部图片　"+slot)
                svg,note,chart_rows=charts[key]
                source="、".join(dict.fromkeys(case["evidence"] for case in data["plots"][key].values()))
                figures[slot]=f'<figure data-power-figure="{slot}"><div class="plot-scroll" tabindex="0">{svg}</div><figcaption>{esc(label+"。"+note+"。数据来源　"+source)}</figcaption></figure>'
            elif spec:
                ref=spec["evidence"]
                if ref not in paths:raise ValueError("图位引用未知证据　"+ref)
                payload,size=_png(paths[ref],data["evidence"][ref]["sha256"]); numbers[slot]=(size,spec.get("coordinates"))
                caption="。".join((label,spec["case"],spec["caption"],spec["source"]+" · "+ref))
                figures[slot]=f'<figure data-power-figure="{slot}"><img src="data:image/png;base64,{payload}" alt="{esc(label)}"><figcaption>{esc(caption)}</figcaption></figure>'
            else:
                gaps.append(label+"待补。")
                figures[slot]=f'<figure data-power-figure="{slot}"><div class="board-placeholder">{esc(label)}　待补图及数据来源</div></figure>'
        if key=="heat" and figures:
            if len(numbers)==2 and (numbers["8-1a"]!=numbers["8-1b"] or not numbers["8-1a"][1]):
                raise ValueError("PCB 与温度场的像素尺寸、原点、方向及坐标登记不一致。")
            if fixed and len(numbers)==1:raise ValueError("第 08 章的同坐标 PCB 和温度场必须成对提供。")
            content+=compare_boards(figures["8-1a"],figures["8-1b"]) if fixed or len(numbers)==2 or template else "".join(figures.values())
        else:content+="".join(figures.values())
        if key=="heat" and (detail:=sec.get("hotspot_section")):
            ref=detail["image"]
            ind=detail.get("component")=="inductor"
            subject="电感内部热点剖面" if ind else "变压器内部热点剖面"
            alt="电感线包与磁芯的温升剖面" if ind else "变压器线包与中柱气隙的温升剖面"
            if ref not in paths:raise ValueError("磁件热点剖面须引用已登记的工程图片。")
            payload,_=_png(paths[ref],data["evidence"][ref]["sha256"])
            content+=('<details class="native-records" open><summary>'+subject+'</summary>'
                      '<p>'+esc(detail["caption"])+'</p><img style="max-width:100%;height:auto" alt="'+alt+'" '
                      'src="data:image/png;base64,'+payload+'"><p>'+esc(detail["method"])+'</p></details>')
        if key=="layout" and data.get("pcb_stackup"):
            from pcb_stackup import component
            ref=data["pcb_stackup"]
            if ref not in paths:
                raise ValueError("层叠模型必须引用已登记的证据。")
            widget,stack_digest=component(read(paths[ref]),data["board_sha256"],stack_script)
            content+=widget
        elif key=="layout" and fixed:
            content+="<p>PCB 层叠 3D 预览　待提供同版铜层、钻孔与介质数据。</p>"
        elif key=="layout" and template:
            content+="<p>PCB 层叠 3D 预览使用本版图板导出的铜形、钻孔、介质与设计厚度。</p>"
        rows=(charts[key][2] if key in charts else [])+entry_rows
        if fixed and key=="joint" and not rows and joint:
            j=data["joint"]
            rows=[[j["run"],j["revision"]+" · "+j["board_sha256"][:16],j.get("fra_anchor") or "实扫证据待补"]]
        if key in ("fra","step","electrical") and key not in charts and numbers and len(rows)<(4 if key=="step" else 2):
            gaps.append(part["title"]+"待补各输入端点与适用方向的量化结果。")
        if template and not rows and not appendix:rows=[["［填写］"]*len(part["columns"])]
        if rows or (fixed and key not in ("decision","sources")):
            visible_rows=rows or [["待补"]*len(part["columns"])]
            content+=table("表 "+part["number"].lstrip("0")+"-1　"+part["title"],part["columns"],visible_rows)
        refs=sec.get("evidence",[])
        for ref in refs:
            if ref not in paths:raise ValueError("章节引用未知证据　"+ref)
        if refs:content+="<p>证据　"+esc("、".join(refs))+"</p>"
        if not appendix and not (refs or key in charts or numbers or any(r["section"]==key and r.get("evidence") for r,*_ in facts)):
            gaps.append(part["title"]+"缺少同版证据引用。")
        if key in ("requirements","design","layout","electrical","fra","step","heat","fabrication") and not rows:
            gaps.append(part["title"]+"待补项目表或数值曲线。")
        if key=="iteration" and not rows and any(st=="超限" for _,st,*_ in facts):
            gaps.append("第 09 章缺超限原因、设计改动和复验记录。")
        if sec.get("missing"):content+='<p class="pending">'+esc(sec["missing"])+'</p>'
        if native and key in native and not fixed:content+=native[key]
        chapter_body[key]=content
    for row,state,margin,detail,anchor in facts:
        if state in ("待验证","待定限值"):gaps.append(f'{row["id"]} · {row["case"]} · {row["level"]}　{state}　{detail}')
        if state=="超限" and not row.get("waiver"):gaps.insert(0,f'{row["id"]} · {row["case"]}　超限，见第 09 章。')
    if facts or fixed:
        rows=[]
        for row,state,margin,detail,anchor in facts:
            cells=(row["id"]+" · "+row["item"],row["case"]+" · "+row["level"],row.get("point","")+" · "+row.get("window",""),
                   _format_value(row.get("value")),row.get("unit",""),limits(row),row.get("source",""),"—" if margin is None else f"{margin:.6g}",
                   row["use"]+" · "+state,row.get("evidence",""),detail)
            rows.append((anchor,cells))
        cols=CHECK_COLUMNS
        heads="".join("<th scope=\"col\">"+esc(c)+"</th>" for c in cols)
        cells="".join(f'<tr id="{anchor}">'+"".join("<td>"+esc(v)+"</td>" for v in line)+"</tr>" for anchor,line in rows)
        chapter_body["sources"]+=f'<div class="scroll"><table class="wide"><caption>表 B-1　逐项核查</caption><thead><tr>{heads}</tr></thead><tbody>{cells}</tbody></table></div>'
    if ref_rows or fixed:chapter_body["sources"]+=table("表 B-2　证据索引",parts[-1]["columns"],ref_rows or [["待补"]*len(parts[-1]["columns"])])
    if fixed and native:
        chapter_body["sources"]+='<details class="native-records"><summary>同版原生计算与工程记录</summary>'+''.join(native.get(p["id"],"") for p in parts)+'</details>'
    chapter_body["joint"]+=joint or '<p class="pending">待补本版采用的原生联合 HTML、输入及运行编号。</p>'
    summary_rows=[(level,c["通过"],c["超限"],c["其中已豁免"],c["待定限值"]+c["待验证"]) for level,c in counts.items()]
    summary=table("表 1-1　正式核查范围",parts[0]["columns"],summary_rows)
    diagnostics=[f'{k}　带内 {c["带内"]}，带外 {c["带外"]}，仅记录 {c["仅记录"]}，不适用 {c["不适用"]}' for k,c in counts.items() if any(c[s] for s in ("带内","带外","仅记录","不适用"))]
    if diagnostics:summary+="<p>"+esc("。".join(diagnostics))+"</p>"
    worst={}
    for row,state,margin,detail,anchor in facts:
        if margin is None or row["use"]!="正式判据":continue
        unit=row.get("unit","")
        if unit not in worst or margin<worst[unit][0]:worst[unit]=(margin,row,anchor)
    if worst:
        summary+="<p>各单位最小裕量　"+"　".join(f'<a href="#{a}">{esc(r["item"])} {m:.5g} {esc(u)}（{esc(r["case"])}）</a>' for u,(m,r,a) in worst.items())+"</p>"
    if qa:
        from power_review import chapter
        from power_qualification import read as read_plan
        summary+=f'<p>全流程验证　已取得 {qa["observed"]}/{qa["planned"]} 组记录，待闭环 {qa["pending"]} 项。模型 {esc(qa["model_id"][:12])}，<a href="#power-qa-matrix">展开附录 B 逐项复核</a>。</p>'
        chapter_body["sources"]+=chapter(read_plan(paths[data["qualification"]["plan"]]),qa_detail,table,esc)
    gaps=list(dict.fromkeys(gaps))
    if gaps:chapter_body["sources"]+="<h3>待闭环事项</h3><ul>"+"".join("<li>"+esc(g)+"</li>" for g in gaps)+"</ul>"
    count_exceeded=sum(c["超限"] for c in counts.values())
    status="待填模板" if template else "工程评审稿" if gaps else "工程验证报告"
    sample="见第 10 章同版记录与平台签发决定" if counts["样机"]["通过"] else "待同版实测与放行决定"
    assessed=sum(c["通过"]+c["超限"] for c in counts.values())
    scope=(f"各层级已按正式判据核查 {assessed} 项，其中 {count_exceeded} 项超限。" if assessed else "待取得可按正式判据核查的结果。")
    if count_exceeded:
        waived=sum(c["其中已豁免"] for c in counts.values())
        scope+=f"其中 {waived} 项已获本版豁免，仍有 {count_exceeded-waived} 项超限待闭环。"
    overview=f'<p class="decision">数字设计　{esc(status)}。{scope}<br>样机放行　{esc(sample)}。</p>'
    if gaps and not template:overview+="<p>优先复核　"+esc("　".join(gaps[:3]))+'　<a href="#sources">查看全部待办</a></p>'
    chapter_body["decision"]=overview+summary+chapter_body["decision"]
    navigation=guide["report_format"].get("navigation")
    behavior=""
    if navigation:
        layout='<body class="report-page">'+sidebar(parts)+'<main id="report-content" tabindex="-1">'
        section_attrs=' tabindex="-1"'
        style_path=css or STYLE
        frozen=Path(style_path).with_name(NAVIGATION)
        script=(frozen if frozen.is_file() else RESOURCES/NAVIGATION).read_text(encoding="utf-8")
        behavior=f'<script id="report-navigation">{script}</script>'
    else:
        layout="<body><main>"
        section_attrs=""
        style_path=css or RESOURCES/"v1.0"/"report.css"
        nav='<nav aria-label="报告目录">'+"".join(f'<a href="#{p["id"]}">{p["number"]}　{esc(p["title"])}</a>' for p in parts)+"</nav>"
        chapter_body["decision"]+=nav
    body="".join(f'<section id="{p["id"]}"{section_attrs}><h2>{p["number"]}　{esc(p["title"])}</h2>{chapter_body[p["id"]]}</section>' for p in parts)
    audit={"template_version":version,"workflow_version":guide["version"],"project":data["project"],"revision":data["revision"],
           "board_sha256":data["board_sha256"],"complete":not gaps and not template,"status":status,"counts":counts,"gaps":gaps,
           "joint_sha256":data["evidence"][data["joint"]["html"]]["sha256"] if joint else None}
    if qa:audit["qualification"]=qa
    if stack_digest:audit["pcb_stackup_sha256"]=stack_digest
    if fixed:
        audit.update(figure_profile=fixed.profile["id"],figure_sources=figure_sources)
        if joint:audit["joint_fra_anchor"]=data["joint"].get("fra_anchor","").lstrip("#")
    title=(data["project"] or "［项目名称］")+"（"+(data["revision"] or "［板次］")+"）工程验证报告"
    style=Path(style_path).read_text(encoding="utf-8")
    html=('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
          f'<meta name="hwflow-power-template" content="{esc(version)}"><link rel="icon" href="data:,"><title>{esc(title)}</title>'
          f'<style>{style}</style></head>{layout}<header><p class="meta">硬件工程师智能平台　·　{esc(status)}</p><h1>{esc(title)}</h1>'
          f'<p>{esc(data["input"] or "［输入］")}　·　{esc(data["outputs"] or "［各输出］")}</p>'
          f'<p class="meta">{esc(data["date"] or "［报告日期］")}　·　报告模板 V{esc(version)}　·　设计流程 V{esc(guide["version"])}</p>'
          f'</header>{body}<footer>本版 PCB SHA-256　{esc(data["board_sha256"] or "待定")}</footer>{behavior}')
    audit["document_sha256"]=document_digest(html,audit)
    metadata=json.dumps(audit,ensure_ascii=False,allow_nan=False).replace("<","\\u003c")
    html+=AUDIT_TAG+metadata+'</script></main></body></html>'
    verify_html(html,guide)
    return html,audit


def render_file(guide, input_path, output=None, require_complete=False):
    from power_workflow import save_text
    source=Path(input_path).resolve()
    data=read(source)
    html,audit=render(guide,data,source.parent)
    if output is not None and (audit["complete"] or not require_complete):
        target=Path(output).resolve()
        if target.suffix.lower()!=".html" or target==source or target in evidence_paths(source.parent,data).values():
            raise ValueError("报告输出须为独立的 .html 文件。")
        save_text(target,html)
        audit["file"]=str(target)
    return audit
