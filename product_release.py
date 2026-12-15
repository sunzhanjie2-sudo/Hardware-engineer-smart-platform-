"""Trace requirements to evidence and issue verifiable, local review and release packages."""
from __future__ import annotations

import hashlib
from html import escape
import json
from pathlib import Path
import re
from urllib.parse import quote
from uuid import uuid4
import zipfile

from kicad_review import METRICS, sha256, timestamp
from product_engine import CALC,SPICE,THERM,copy, csv_file, digest_json, history, inside, judge, read, stage_result, write


def assess_matrix(requirements, cad, simulation, observations, board):
    rows=[]
    for q in requirements:
        code=q["code"]
        sim=simulation.get(code)
        if sim and (sim["unit"],sim["point"],sim["case"])==(q["unit"],q["point"],q["condition"]):
            sim={**sim,**judge(sim["value"],q["minimum"],q["maximum"])}
        else:
            sim=None
        samples={}
        for item in observations:
            if item["requirement"]==code and item["board_sha256"]==board and item["requirement_sha256"]==digest_json(q):
                sample=item["sample"]
                samples.setdefault(sample,[]).append(item)
        replaced={(sample,item["replaces_sha256"]) for sample,records in samples.items() for item in records
                  if item["intact"] and item.get("replaces_sha256")}
        physical=[{"sample":sample,"value":item["value"],"state":item["assessment"]["state"] if item["intact"] else "证据待核",
                   "source":item["sha256"],"recorded_at":item["recorded_at"]}
                  for sample,records in samples.items() for item in records if (sample,item["sha256"]) not in replaced]
        method=q["method"]
        official={"state":"待验证","value":None}
        if method in METRICS and method in cad.get("metrics",{}):
            official=judge(cad["metrics"][method],q["minimum"],q["maximum"])
            coverage=cad["coverage"]["erc" if method=="erc" else "drc"]
            if official["state"]=="达标" and (coverage["ignored"] or coverage["exclusions"]):
                official["state"]="规则待复核"
        elif method=="simulation" and sim:
            official=sim
        elif method=="measurement" and physical:
            def rank(item):
                delta=judge(item["value"],q["minimum"],q["maximum"])["margin"]
                return (item["state"]!="证据待核",delta)
            worst=min(physical,key=rank)
            official={**judge(worst["value"],q["minimum"],q["maximum"]),"state":worst["state"],"sample":worst["sample"]}
        rows.append({"requirement":q,"simulation":sim,"physical":physical,"assessment":official})
    return rows


def compact_diff(before, after):
    old=read(before/"product.json")
    new=read(after/"product.json")
    if new["revision"]["project"]!=old["revision"]["project"]:
        raise ValueError("仅可比较同一项目的版本。")
    def modified(a,b):
        return sorted(k for k in a.keys()|b.keys() if a.get(k)!=b.get(k))
    def catalog(folder):
        file=folder/"parts/catalog.json"
        return read(file)["parts"] if file.is_file() else {}
    parts=modified(catalog(before),catalog(after))
    requirements=modified({q["code"]:q for q in old["requirements"]},{q["code"]:q for q in new["requirements"]})
    inputs=modified(old["source_hashes"],new["source_hashes"])
    old_board=old["stages"].get("design",{}).get("result",{}).get("board_sha256")
    new_board=new["stages"].get("design",{}).get("result",{}).get("board_sha256")
    profile=modified(old["profile"],new["profile"])
    affected=set()
    if old_board!=new_board or parts: affected.update(("cad","parts","parasitics","simulation","thermal","mechanical","fabrication","validation"))
    if requirements or profile: affected.update(("architecture","validation"))
    if any(x in profile for x in ("spice","elmer","parts","rails","budgets")): affected.update(("simulation","thermal"))
    if "mechanical" in profile: affected.add("mechanical")
    if "fabrication" in profile: affected.add("fabrication")
    if "firmware" in profile or any(p.lower().endswith((".hex",".bin",".elf")) for p in inputs): affected.update(("firmware","validation"))
    if inputs: affected.update(("cad","simulation","thermal","validation"))
    if affected: affected.add("release")
    return {"from":old["id"],"to":new["id"],"old_pcb":old_board,"new_pcb":new_board,"parts":parts,"requirements":requirements,
            "changed_inputs":inputs,"configuration":profile,"rerun":sorted(affected)}


def validation(r):
    stages=r.data["stages"]
    def result(name):
        return stages.get(name,{}).get("result",{})
    evidence=r.data["evidence"]
    board=result("design").get("board_sha256")
    predictions={**result("simulation").get("metrics",{}),**result("thermal").get("metrics",{})}
    matrix=assess_matrix(r.data["requirements"],result("cad"),predictions,evidence["bench"],board)
    gates=[]
    reviews={v["gate"]:v for v in evidence["review"] if v["board_sha256"]==board}
    def gate(key,description,reviewable=False):
        basis=stages.get(key.split("/")[0],{}).get("result",{})
        fingerprint=digest_json([board,r.profile,r.data["requirements"],r.data["source_hashes"],key,description,basis])
        item=reviews.get(key,{})
        accepted=bool(reviewable and item.get("intact") and item.get("decision")=="accepted" and item.get("gate_sha256")==fingerprint)
        gates.append({"id":key,"description":description,"reviewable":reviewable,"sha256":fingerprint,
                      "state":"已复核" if accepted else "待关闭","approval":item.get("sha256") if accepted else None})
        return accepted
    for key,stage in stages.items():
        if key in ("validation","release"):continue
        if stage["state"]!="done":
            gate("execution/"+key,stage.get("error") or "步骤未完成。")
        for ix,gap in enumerate(stage.get("result",{}).get("gaps",[])):
            reviewable=key in ("mechanical","fabrication","parasitics","firmware","simulation","thermal","cad") and not any(
                        x in gap for x in ("超限","待修正","缺贴装","超出"))
            gate(f"{key}/{ix+1}",gap,reviewable)
    assembly_log=r.folder/"logs/assembly-step.log"
    if assembly_log.is_file():
        failed=set(re.findall(r"(?im)could not add 3D model for ([\w.-]+?)\.\s*$",assembly_log.read_text(encoding="utf-8",errors="replace")))
        uncovered=sorted(failed-set(result("mechanical").get("missing_model_refs",[])))
        if uncovered:gate("mechanical/native","STEP 导出时未能装入器件实体　"+"、".join(uncovered),True)
    if not matrix:gate("requirements","本版尚未登记验收指标。")
    for row in matrix:
        q,a=row["requirement"],row["assessment"]
        if row["simulation"] and row["simulation"]["state"]=="超限" and q["method"]!="simulation":
            gate("prediction/"+q["code"],q["title"]+" 仿真预测超限，请复核同工况的样机差异。",True)
        if a["state"]=="规则待复核" and any(g["id"].startswith("cad/") and g["state"]=="已复核" for g in gates):
            a["state"]="达标（规则已复核）"
        if a["state"] in ("待验证","超限","证据待核") or a["state"]=="规则待复核":
            external=q["method"] in ("inspection","calculation")
            key="requirement/"+q["code"]
            report=reviews.get(key,{})
            measured=report.get("value")
            quantified=external and isinstance(measured,(int,float)) and not isinstance(measured,bool) and (
                report.get("point"),report.get("condition"),report.get("unit"))==(q["point"],q["condition"],q["unit"])
            accepted=gate(key,q["title"]+"　"+a["state"],external)
            if accepted and quantified:
                a.update(judge(measured,q["minimum"],q["maximum"]))
                if a["state"]=="超限":gate(key+"/limit",q["title"]+" 外部量化报告超限。")
            elif accepted and external:
                gates[-1]["state"]="待关闭"
                gates[-1]["description"]+="，请在评审中填写同工况、同测点、同单位的量值。"
    for i,row in enumerate(evidence["startup"]):
        if row["state"]!="通过":gate(f"startup/{i+1}",f"{row['point']} 启动验收　{row['state']}")
    qualification=r.profile.get("qualification",[])
    if not qualification:
        gate("qualification/scope","待确认本产品适用的热、EMC、绝缘及可靠性试验范围。",True)
    for q in qualification:
        gate("qualification/"+q["id"],q["title"]+"　"+q["basis"],True)
    feedback={v["ticket"]:v for v in evidence["feedback"] if v["board_sha256"]==board}
    for ticket,item in feedback.items():
        if item["state"]=="open" or not item["intact"]:gate("feedback/"+ticket,item["description"])
    if not any(v["event"]=="first_article" and v["state"]=="closed" and v["intact"] for v in feedback.values()):
        gate("first_article","待登记首件样机、批次、检验报告及关闭结论。")
    extras={}
    if r.buck and result("simulation").get("cases"):
        wave=read(r.work/SPICE/"waveforms/metrics.json")
        hot=wave["03_hot_corner"]
        spec=read(r.work/CALC/"specification.json")
        limit=spec["assessment"]["SW_max_recommended_V"]
        preferred=spec["assessment"]["SW_preferred_margin_V"]
        def case(row):
            return {"SW_max_V":row["full_record"]["SW"]["max"],"SW_min_V":row["full_record"]["SW"]["min"],
                    "U1_W":row["steady"]["P_U1"]["mean"],"R5_W":row["steady"]["P_R5"]["mean"]}
        base=case(hot)
        if base["SW_max_V"]>limit:gate("switch/maximum","基线开关节点正峰值超出本项目限值。")
        if base["SW_max_V"]>preferred:gate("switch/preferred","热态基线的 SW 正峰值高于项目优选目标，待台架复核吸收方案。",True)
        candidate=wave.get("05_rc_100p_hot_candidate")
        if candidate:
            alt=case(candidate)
            extras["snubber"]={"baseline":base,"candidate":alt,"R_ohm":7.5,"C_pF":100,
                 "delta":{k:alt[k]-base[k] for k in base},"absolute_screen_V":limit,"preferred_target_V":preferred,
                 "recommendation":"纳入样机 A/B 对照" if alt["SW_max_V"]<base["SW_max_V"] and alt["SW_max_V"]<=preferred else "保持原装配优先",
                 "assembly_change":"候选在 R5/C9 处装配，递交后续版次比对；本次制造数据沿用设计 BOM。"}
        if result("thermal").get("rises_K"):
            l1=spec["component_models"]["L1"]
            thermal=result("thermal")
            temperature=thermal["ambient_C"]+thermal["rises_K"]["L1"]["value"]
            dcr=l1["DCR_max_20C_ohm"]*(1+l1["copper_tempco_per_K"]*(temperature-20))
            current=hot["steady"]["L1"]["rms"]
            total=current**2*dcr+.12
            bound=read(r.work/THERM/"thermal-bound.json")["loss_scenarios_W"]["upper"]["L1"]
            extras["thermal_feedback"]={"ref":"L1","winding_C":temperature,"DCR_ohm":dcr,"Irms_A":current,
                "copper_loss_W":current**2*dcr,"AC_loss_assumption_W":.12,"input_upper_W":bound,**judge(total,high=bound)}
            if total>bound:gate("thermal/feedback","按绕组预测温度回算的损耗超出热模型输入，需要重新求解。")
    blocked=[g["description"] for g in gates if g["state"]=="待关闭"]
    out={"board_sha256":board,"matrix":matrix,"gates":gates,"startup":evidence["startup"],
         "feedback":list(feedback.values()),"production_ready":bool(matrix) and not blocked,**extras}
    csvpath=r.folder/"validation"/"test-matrix.csv"
    csv_file(csvpath,["规格","测点","工况","单位","下限","上限","验证方法","仿真","实测记录数","验收状态"],
             ([q["code"],q["point"],q["condition"],q["unit"],q["minimum"],q["maximum"],q["method"],
               row["simulation"]["value"] if row["simulation"] else "",len(row["physical"]),row["assessment"]["state"]]
              for row in matrix for q in [row["requirement"]]))
    out_files=[r.rel(csvpath),r.output("validation/evidence.json",out)]
    previous=r.data.get("previous_run")
    if previous and (Path(previous)/"product.json").is_file():
        out_files.append(r.output("validation/changes.json",compact_diff(Path(previous),r.folder)))
    return stage_result(f"{len(matrix)} 条规格，{len(blocked)} 项放行条件待关闭",out_files,blocked,**out)


def markup(r,v):
    def e(x):return escape(str(x))
    def table(head,rows):
        return "<table><thead><tr>"+"".join("<th>"+e(h)+"</th>" for h in head)+"</tr></thead><tbody>"+"".join(
            "<tr>"+"".join("<td>"+e(c)+"</td>" for c in row)+"</tr>" for row in rows)+"</tbody></table>"
    def value(x):
        return "—" if x is None else f"{x:.6g}"
    info=r.data["revision"]
    body=f'<h1>{e(info["project_name"])}</h1><p>板卡 {e(info["code"])}　·　{e(r.data["started"])}　·　工程评审包</p>'
    body+="<h2>结论与待复核项</h2><p>"+("放行条件已齐备，可由发布人登记决定。" if v["production_ready"] else
                                        f"尚有 {len(v['gaps'])} 项放行条件待关闭。")+"</p>"
    body+=table(["指标","工况","下限","上限","仿真预测","实测","单位","验收"],(
        [q["title"],q["condition"],value(q["minimum"]),value(q["maximum"]),value(row["simulation"]["value"]) if row["simulation"] else "—",
         "、".join(value(x["value"])+" ("+x["sample"]+")" for x in row["physical"]) or "待测",q["unit"],row["assessment"]["state"]]
        for row in v["matrix"] for q in [row["requirement"]]))
    stage=r.data["stages"]
    sim=stage.get("simulation",{}).get("result",{}).get("cases",{})
    if sim:
        body+="<h2>开关应力与损耗</h2>"+table(["仿真工况","SW 最大值 / V","U1 损耗 / W","D1 损耗 / W","L1 有效值 / A"],
             ([name,*[value(case[k]) for k in ("SW_max_V","U1_loss_W","D1_loss_W","L1_rms_A")]] for name,case in sim.items()))
    thermal=stage.get("thermal",{}).get("result",{})
    if thermal.get("rises_K"):
        body+=f"<h2>弱散热上界工况</h2><p>环境 {e(thermal['ambient_C'])} °C，网格 {e(thermal['mesh_mm'])} mm。</p>"
        body+=table(["位号","预测温升 / K","上限 / K","裕量 / K"],([k,value(a["value"]),value(a["maximum"]),value(a["margin"])] for k,a in thermal["rises_K"].items()))
    if v.get("snubber"):
        sn=v["snubber"]
        body+='<h2>R5 与 C9 候选</h2><p>'+e(sn["recommendation"])+"。"+e(sn["assembly_change"])+"</p>"
        body+=table(["热态装配","SW 最低 / V","SW 最高 / V","U1 / W","R5 / W"],
              ([label,value(c["SW_min_V"]),value(c["SW_max_V"]),value(c["U1_W"]),value(c["R5_W"])]
               for label,c in (("原版不装",sn["baseline"]),("7.5 Ω 与 100 pF",sn["candidate"]))))
    if v.get("thermal_feedback"):
        t=v["thermal_feedback"]
        body+=f'<p>按 L1 绕组 {t["winding_C"]:.2f} °C 回算，DCR 为 {t["DCR_ohm"]:.5f} Ω，铜损及交流损耗合计 {t["value"]:.4f} W，热输入上界 {t["input_upper_W"]:.4f} W。</p>'
    body+="<h2>放行条件</h2>"+table(["编号","依据或缺项","状态"],([g["id"],g["description"],g["state"]] for g in v["gates"]))
    body+="<h2>工程文件</h2><ul>"
    for s in stage.values():
        files=s.get("result",{}).get("files",[])
        if files:
            body+=f"<li>{e(s['title'])}　"+ "　".join(f'<a href="{quote(p)}">{e(Path(p).name)}</a>' for p in files)+"</li>"
    return '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>产品工程评审</title><style>body{font:16px/1.65 system-ui,"Microsoft YaHei",sans-serif;color:#173d41;margin:2em auto;padding:0 1em;max-width:1100px}h1,h2{line-height:1.3}h2{margin-top:1.7em}table{border-collapse:collapse;width:100%;font-size:.92em}td,th{padding:.55em;text-align:left;border-bottom:1px solid #cadbdc}th{background:#e5eef0}a{color:#096957;overflow-wrap:anywhere}li{margin:.6em 0}</style>'+body+"</ul></html>"


def verify_zip(path):
    with zipfile.ZipFile(path) as z:
        listed=z.namelist()
        index="manifest.json" if "manifest.json" in listed else "证据清单.json"
        if index not in listed:raise ValueError("包内缺少工程清单。")
        manifest=json.loads(z.read(index))
        if index=="证据清单.json" and (manifest.get("schema")!="hardware-workbench.board-evidence.v1"
                                     or manifest.get("report") not in manifest.get("files",{})):
            raise ValueError("板级验证包清单无效。")
        if len(listed)!=len(set(listed)) or set(listed)!=(set(manifest["files"])|{index}):
            raise ValueError("包内文件与清单不同。")
        for name,digest in manifest["files"].items():
            if Path(name).is_absolute() or ".." in Path(name).parts or "\\" in name:
                raise ValueError("包内条目必须为相对路径。")
            with z.open(name) as f:
                if hashlib.file_digest(f,"sha256").hexdigest()!=digest:raise ValueError("归档校验失败　"+name)
    return manifest


def release(r):
    import project_report
    v=r.previous("validation")
    report=r.folder/"工程评审.html"
    files=set()
    for name,digest in r.data.get("workflow_files",{}).items():
        if sha256(inside(r.folder,name))!=digest:raise ValueError("冻结的电源设计流程或报告模板摘要不符。")
        files.add(name)
    from power_workflow import SNAPSHOT
    workflow_files=r.data.get("workflow_files",{})
    guide=read(r.folder/SNAPSHOT) if SNAPSHOT in workflow_files else {}
    specification=guide.get("report_format",{}).get("specification")
    approved=bool(specification and "workflow/"+specification in workflow_files)
    if not approved or not v.get("board_sha256"):
        report.write_text(markup(r,v),encoding="utf-8")
        files.add(r.rel(report))
    portable=r.folder/(project_report.report_name(r.data["revision"]) if approved else project_report.NAME)
    audit=None
    if v.get("board_sha256"):
        from pcb_stackup import extract, VIEW
        if approved and "workflow/"+VIEW in r.data.get("workflow_files",{}) and r.data.get("tools",{}).get("pcb_python"):
            path=r.cad.with_suffix(".kicad_pcb")
            if path.is_file() and Path(r.data["tools"]["pcb_python"]).is_file():
                model=extract(path,r.data["tools"]["pcb_python"])
                files.add(r.output("validation/pcb-stackup.json",model))
        if r.data['profile']['template']=='qr92-r06' and not r.data["profile"].get("report_input"):
            from qr_report_annex import stage
            files.update(stage(r.folder,r.data))
        html=project_report.render(r.folder,r.data)
        if approved:
            from power_report import verify_html
            audit=verify_html(html,guide,v["board_sha256"],r.data["revision"]["code"])
            files.add(r.output("validation/报告格式核查.json",audit))
        portable.write_text(html,encoding="utf-8")
        files.add(r.rel(portable))
    for key,s in r.data["stages"].items():
        if key!="release":files.update(s.get("result",{}).get("files",[]))
    for name in (*r.data["source_hashes"],*r.data["recipe_hashes"]):
        path=inside(r.work,name)
        if path.is_file():files.add(r.rel(path))
    for name in r.data["source_hashes"]:files.add("inputs/"+name)
    for p in r.cad.parent.rglob("*"):
        if p.is_file() and (p.suffix in (".kicad_mod",".kicad_sym",".kicad_dru") or p.name in ("fp-lib-table","sym-lib-table","circuit.json")):
            files.add(r.rel(p))
    for cmd in r.data["commands"]:
        if inside(r.folder,cmd["log"]).is_file():files.add(cmd["log"])
    context={k:r.data[k] for k in ("id","started","revision","profile","requirements","tools","source_hashes","recipe_hashes","commands")}
    context["digital_parent"]=r.data.get("digital_parent")
    files.add(r.output("run-inputs.json",context))
    for kind in ("bench","review","feedback"):
        for item in r.data["evidence"][kind]:
            if item["intact"]:
                target=inside(r.folder,"evidence/"+Path(item["archive"]).name)
                copy(Path(item["archive"]),target)
                if sha256(target)!=item["sha256"]:raise ValueError("打包期间证据发生变化。")
                files.add(r.rel(target))
    for case in r.data["evidence"]["startup"]:
        for capture in case.get("captures",[]):
            for f in capture["files"].values():
                if f["intact"]:
                    source=Path(f["path"])
                    target=inside(r.folder,"evidence/"+f["sha256"]+source.suffix.lower())
                    copy(source,target)
                    if sha256(target)!=f["sha256"]:raise ValueError("启动验收原件在归档期间发生变化。")
                    files.add(r.rel(target))
    files.add(r.output("validation/registered-records.json",r.data["evidence"]))
    ready=v["production_ready"] and (not approved or bool(audit and audit["complete"]))
    if guide.get("qualification"):
        from power_workflow import QUAL
        ready=bool(ready and QUAL in workflow_files and audit and audit.get("qualification",{}).get("complete"))
    manifest={"schema":"hwflow.package.v1","type":"engineering-review","run":r.data["id"],"revision":r.data["revision"],
              "board_sha256":v["board_sha256"],"production_ready":ready,"digital_parent":r.data.get("digital_parent"),
              "files":{name:sha256(inside(r.folder,name)) for name in sorted(files)}}
    if audit:
        manifest.update(report=portable.name,report_template=audit["template_version"],report_complete=audit["complete"])
    r.output("manifest.json",manifest)
    archive=r.folder/"工程评审包.zip"
    tmp=archive.with_name(uuid4().hex+".zip")
    try:
        with zipfile.ZipFile(tmp,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=4) as z:
            for name in [*manifest["files"],"manifest.json"]:
                z.write(inside(r.folder,name),name)
        verify_zip(tmp)
        tmp.replace(archive)
    finally:
        tmp.unlink(missing_ok=True)
    reports=[r.rel(p) for p in (report,portable) if r.rel(p) in files]
    return stage_result("工程评审包已逐文件校验", [*reports,"manifest.json",r.rel(archive)],archive=r.rel(archive),
                        production_ready=ready,entries=len(manifest["files"]),archive_sha256=sha256(archive))


def production(flow,revision,run_id,approver):
    from product_flow import arguments,changes
    if not isinstance(approver,str) or not approver.strip():raise ValueError("需填写发布人。")
    if Path(run_id).name!=run_id:raise ValueError("需要本版运行编号。")
    folder=inside(history(flow,revision),run_id)
    data=read(folder/"product.json")
    issues=changes(data,arguments(flow,revision),folder)
    gate=data["stages"].get("validation",{}).get("result",{})
    if data["state"]!="finished" or issues or not gate.get("production_ready"):
        raise ValueError("尚未满足生产放行条件。\n"+"\n".join([*issues,*gate.get("gaps",[])][:15]))
    review=folder/"工程评审包.zip"
    manifest=verify_zip(review)
    if not manifest["production_ready"]:raise ValueError("当前归档的工程报告或生产放行证据仍有待补项。")
    info=flow.revision(revision)
    from power_research import latest,guard_delivery
    study=latest(Path(info['root']),info['project'])
    if study and revision>=study['revision_id']:
        from power_report import verify_html
        from power_workflow import GUIDE
        with zipfile.ZipFile(review) as z:
            if not manifest.get('report'):raise ValueError('归档缺少同版工程报告。')
            audit=verify_html(z.read(manifest['report']).decode('utf-8-sig'),read(GUIDE),gate['board_sha256'],info['code'])
            guard_delivery(Path(info['root']),info['project'],revision,audit)
    decision={"type":"production-release","run":run_id,"approved_by":approver,"issued":timestamp(),
              "board_sha256":gate["board_sha256"],"review_sha256":sha256(review),"review_files":len(manifest["files"])}
    root=folder/"生产发布"
    root.mkdir(exist_ok=True)
    dest=root/(uuid4().hex[:12]+".zip")
    temp=dest.with_suffix(".partial")
    try:
        with zipfile.ZipFile(temp,"w") as z:
            z.write(review,review.name)
            z.writestr("release.json",json.dumps(decision,indent=2,ensure_ascii=False))
        with zipfile.ZipFile(temp) as z, z.open(review.name) as item:
            if hashlib.file_digest(item,"sha256").hexdigest()!=decision["review_sha256"]:raise ValueError("生产包校验失败。")
        temp.replace(dest)
    finally:
        temp.unlink(missing_ok=True)
    return {**decision,"path":str(dest),"sha256":sha256(dest)}
