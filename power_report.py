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
from power_report_plots import draw
from product_engine import RECIPE, read
from qr_report_annex import compare_boards, html_report_section


RESOURCES = RECIPE.parent / "power-supply"
STYLE = RESOURCES / "report.css"
AUDIT_TAG = '<script type="application/json" id="power-report-audit">'


def document_digest(prefix, audit):
    canonical=prefix.replace("\r\n","\n").replace("\r","\n")+"\n"+json.dumps(audit,sort_keys=True,ensure_ascii=False,allow_nan=False)
    return sha256(canonical.encode("utf-8")).hexdigest()


def esc(value):
    return escape(str(value), quote=True)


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

    def handle_starttag(self, tag, attrs):
        a=dict(attrs)
        if "id" in a:self.ids.add(a["id"])
        if tag=="meta":self.meta[a.get("name")]=a.get("content")
        if tag=="section":
            self.section=a.get("id")
            self.sections.append(self.section)
        if tag=="style":self.styling=True;self.styles.append("")
        if tag=="figure" and "data-power-figure" in a:self.figures.append((self.section,a["data-power-figure"]))
        if tag=="p" and a.get("data-not-applicable")=="true":self.inapplicable.add(self.section)
        if tag=="h2":self.heading=True; self.headings.append("")
        if tag=="nav" and a.get("aria-label")=="报告目录":self.nav=True
        if tag=="a" and self.nav:self.links.append(a.get("href"))
        if tag=="iframe":self.frames.append(self.section)
        if tag=="script" and a.get("id")=="power-report-audit":self.recording=True
        if tag=="script" and a.get("type")=="application/octet-stream":
            self.payload=True;self.payloads.append("")
        src=a.get("src") if tag in ("script","img","iframe","source","video","audio","embed") else None
        if tag=="link" and a.get("rel")=="stylesheet":src=a.get("href")
        if src and not src.startswith(("data:","about:","#")):self.references.append(src)

    def handle_endtag(self, tag):
        if tag=="script":self.recording=False;self.payload=False
        if tag=="nav":self.nav=False
        if tag=="h2":self.heading=False
        if tag=="style":self.styling=False

    def handle_data(self, data):
        if self.recording:self.audit.append(data)
        if self.heading:self.headings[-1]+=data
        if self.payload:self.payloads[-1]+=data
        if self.styling:self.styles[-1]+=data


def verify_html(html, guide, board=None, revision=None):
    page=Markup();page.feed(html)
    slots=guide["report_sections"]
    ids=[s["id"] for s in slots]
    if (page.meta.get("hwflow-power-template")!=guide["report_format"]["version"] or page.sections!=ids or
            page.links!=["#"+s for s in ids] or page.headings!=[s["number"]+"　"+s["title"] for s in slots]):
        raise ValueError("工程报告的正式模板版本、章节标题、顺序或导航不符。")
    if page.references:raise ValueError("主报告含未内嵌资源　"+page.references[0])
    style_sha=guide["report_format"]["stylesheet_sha256"]
    if len(page.styles)!=1 or sha256(page.styles[0].replace("\r\n","\n").replace("\r","\n").encode()).hexdigest()!=style_sha:
        raise ValueError("报告样式与冻结模板不符。")
    expected_figures=[(p["id"],f) for p in slots if p["id"] not in page.inapplicable for f in p["figures"]]
    if page.figures!=expected_figures:raise ValueError("规定图位数量、章节或顺序不符。")
    audit=json.loads("".join(page.audit) or "{}")
    if (not isinstance(audit,dict) or audit.get("template_version")!=guide["report_format"]["version"] or
            audit.get("workflow_version")!=guide["version"] or not isinstance(audit.get("gaps"),list) or
            not isinstance(audit.get("counts"),dict) or set(audit["counts"])!=set(guide["report_format"]["statistics"]) or
            type(audit.get("complete")) is not bool or audit["complete"]!=(not audit["gaps"] and audit.get("status")=="工程验证报告") or
            page.frames!=(["joint"] if audit.get("joint_sha256") else []) or
            (board is not None and audit.get("board_sha256")!=board) or (revision is not None and audit.get("revision")!=revision)):
        raise ValueError("工程报告的审核记录、板次或联合原件数量不符。")
    if len(page.payloads)!=len(page.frames) or (page.payloads and sha256(base64.b64decode(page.payloads[0],validate=True)).hexdigest()!=audit["joint_sha256"]):
        raise ValueError("内嵌联合 HTML 与采用的文件摘要不符。")
    if audit["complete"] and (not page.frames or not audit["board_sha256"]):raise ValueError("完整工程报告缺少联合原件或板卡摘要。")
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


def render(guide, data, root, *, template=False, native=None, css=None):
    validate_shape(guide,data)
    paths=evidence_paths(root,data)
    parts=guide["report_sections"]; version=guide["report_format"]["version"]
    gaps=[]; charts={}; derived={}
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
    chapter_body={}; ref_rows=[]
    for key,entry in data["evidence"].items():ref_rows.append((key,entry["path"],entry["sha256"]))
    for part in parts:
        key=part["id"]; sec=data["sections"].get(key,{})
        entry_rows=sec.get("rows",[])
        numbers={}; figures={}
        appendix=key in ("decision","sources","joint")
        if why:=sec.get("not_applicable"):
            if appendix or key=="requirements" or sec.get("figures") or key in charts or entry_rows or any(r["section"]==key and st!="不适用" for r,st,*_ in facts):
                raise ValueError("不适用与必备章节或现有结果冲突　"+part["title"])
            chapter_body[key]='<p data-not-applicable="true">不适用　'+esc(why)+"</p>"
            continue
        content=""
        if sec.get("summary"):content+="<p><strong>"+esc(sec["summary"])+"</strong></p>"
        if sec.get("conditions"):content+="<p>"+esc(sec["conditions"])+"</p>"
        if template:content+="<p>"+esc(" ".join(part["details"]))+"</p>"
        if not appendix and not sec.get("summary"):gaps.append(f'{part["number"]} {part["title"]} 待补结论。')
        if not appendix and not sec.get("conditions"):gaps.append(part["title"]+"待补工况、测点或核查范围。")
        if sec.get("missing"):gaps.append(part["title"]+"　"+sec["missing"])
        for slot,title in part["figures"].items():
            spec=sec.get("figures",{}).get(slot)
            label="图 "+slot+"　"+title
            if key in charts:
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
            content+=compare_boards(figures["8-1a"],figures["8-1b"]) if len(numbers)==2 or template else "".join(figures.values())
        else:content+="".join(figures.values())
        rows=(charts[key][2] if key in charts else [])+entry_rows
        if key in ("fra","step","electrical") and key not in charts and numbers and len(rows)<(4 if key=="step" else 2):
            gaps.append(part["title"]+"待补各输入端点与适用方向的量化结果。")
        if template and not rows and not appendix:rows=[["［填写］"]*len(part["columns"])]
        if rows:content+=table("表 "+part["number"].lstrip("0")+"-1　"+part["title"],part["columns"],rows)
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
        if native and key in native:content+=native[key]
        chapter_body[key]=content
    for row,state,margin,detail,anchor in facts:
        if state in ("待验证","待定限值"):gaps.append(f'{row["id"]} · {row["case"]} · {row["level"]}　{state}　{detail}')
        if state=="超限" and not row.get("waiver"):gaps.insert(0,f'{row["id"]} · {row["case"]}　超限，见第 09 章。')
    if facts:
        rows=[]
        for row,state,margin,detail,anchor in facts:
            cells=(row["id"]+" · "+row["item"],row["case"]+" · "+row["level"],row.get("point","")+" · "+row.get("window",""),
                   _format_value(row.get("value")),row.get("unit",""),limits(row),row.get("source",""),"—" if margin is None else f"{margin:.6g}",
                   row["use"]+" · "+state,row.get("evidence",""),detail)
            rows.append((anchor,cells))
        cols=["指标","工况与层级","测点与窗口","结果","单位","判据","来源","裕量","用途与状态","证据","处置或下一步"]
        heads="".join("<th scope=\"col\">"+esc(c)+"</th>" for c in cols)
        cells="".join(f'<tr id="{anchor}">'+"".join("<td>"+esc(v)+"</td>" for v in line)+"</tr>" for anchor,line in rows)
        chapter_body["sources"]+=f'<div class="scroll"><table class="wide"><caption>表 B-1　逐项核查</caption><thead><tr>{heads}</tr></thead><tbody>{cells}</tbody></table></div>'
    if ref_rows:chapter_body["sources"]+=table("表 B-2　证据索引",parts[-1]["columns"],ref_rows)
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
    nav='<nav aria-label="报告目录">'+"".join(f'<a href="#{p["id"]}">{p["number"]}　{esc(p["title"])}</a>' for p in parts)+"</nav>"
    chapter_body["decision"]+=nav
    body="".join(f'<section id="{p["id"]}"><h2>{p["number"]}　{esc(p["title"])}</h2>{chapter_body[p["id"]]}</section>' for p in parts)
    audit={"template_version":version,"workflow_version":guide["version"],"project":data["project"],"revision":data["revision"],
           "board_sha256":data["board_sha256"],"complete":not gaps and not template,"status":status,"counts":counts,"gaps":gaps,
           "joint_sha256":data["evidence"][data["joint"]["html"]]["sha256"] if joint else None}
    title=(data["project"] or "［项目名称］")+"（"+(data["revision"] or "［板次］")+"）工程验证报告"
    style=(css or STYLE).read_text(encoding="utf-8")
    html=('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
          f'<meta name="hwflow-power-template" content="{esc(version)}"><link rel="icon" href="data:,"><title>{esc(title)}</title>'
          f'<style>{style}</style></head><body><main><header><p class="meta">硬件工程师智能平台　·　{esc(status)}</p><h1>{esc(title)}</h1>'
          f'<p>{esc(data["input"] or "［输入］")}　·　{esc(data["outputs"] or "［各输出］")}</p>'
          f'<p class="meta">{esc(data["date"] or "［报告日期］")}　·　报告模板 V{esc(version)}　·　设计流程 V{esc(guide["version"])}</p>'
          f'</header>{body}<footer>本版 PCB SHA-256　{esc(data["board_sha256"] or "待定")}</footer>')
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
