"""Map a frozen workbench run to the same report contract used by other AIs."""
from engineering import range_text
from power_report import blank, render
from product_engine import inside, read
from kicad_review import sha256


def from_run(guide, folder, run, native):
    info=run["revision"]; stages=run["stages"]
    def result(key):return stages.get(key,{}).get("result",{})
    validation=result("validation")
    board=validation["board_sha256"]
    css=folder/"workflow/report.css"
    source=run["profile"].get("report_input")
    if source:
        datafile=inside(folder/"inputs",source)
        data=read(datafile)
        if (data.get("project"),data.get("revision"),data.get("board_sha256"))!=(info["project_name"],info["code"],board):
            raise ValueError("已冻结报告数据与项目、板次或 PCB 摘要不一致。")
        for e in data["evidence"].values():
            e["path"]=inside(datafile.parent,e["path"]).relative_to(folder.resolve()).as_posix()
    else:
        data=blank(guide,{"project_name":info["project_name"],"revision_code":info["code"],"board_sha256":board})
        data["date"]=run["started"][:10]
    # Only V3 native runs froze a qualification contract in their manifests.
    # Replayed archives with legacy inputs can retain their original document digest.
    from power_workflow import QUAL
    if guide.get("qualification") and (not source or QUAL in run.get("workflow_files",{})):
        data.setdefault("workflow_version",guide["version"])
        data.setdefault("qualification",None)
    from pcb_stackup import VIEW, ASSEMBLY_VIEW
    from power_report import NAVIGATION
    nav_hash=run.get("workflow_files",{}).get("workflow/"+NAVIGATION)
    if nav_hash:
        nav_file=folder/"workflow"/NAVIGATION
        if not nav_file.is_file() or sha256(nav_file)!=nav_hash:
            raise ValueError("冻结的章节导航脚本摘要不符。")
    script=folder/"workflow"/VIEW
    expected_script=run.get("workflow_files",{}).get("workflow/"+VIEW)
    if expected_script and (not script.is_file() or sha256(script)!=expected_script):
        raise ValueError("冻结的 PCB 层叠显示程序摘要不符。")
    if not expected_script:script=None
    key="workflow/"+ASSEMBLY_VIEW
    expected_parts=run.get("workflow_files",{}).get(key)
    if expected_parts and (not (folder/key).is_file() or sha256(folder/key)!=expected_parts):
        raise ValueError("冻结的 PCB 器件预览程序摘要不符。")
    model=folder/"validation"/"pcb-stackup.json"
    if script and model.is_file() and not data.get("pcb_stackup"):
        data["pcb_stackup"]="平台原生/PCB层叠"
        if data["pcb_stackup"] in data["evidence"]:
            raise ValueError("报告数据已占用原生 PCB 层叠证据键。")
        data["evidence"][data["pcb_stackup"]]={"path":"validation/pcb-stackup.json","sha256":sha256(model)}
    rails=run["profile"].get("rails",[])
    def rail_text(items):
        return "，".join(f'{x["id"]} {x["voltage_V"]} V' for x in items)
    if not source:
        data["input"]=rail_text([r for r in rails if not r.get("parent")])
        data["outputs"]=rail_text([r for r in rails if r.get("parent")])
    sec=data["sections"]
    for key in ("requirements","fabrication"):
        part=sec.setdefault(key,{})
        part.setdefault("rows",[])
        part.setdefault("evidence",[])
    hashes={p:h for k,s in stages.items() if k!="release" for p,h in s.get("hashes",{}).items()}
    def evidence(name,digest=None):
        if not name or not (h:=digest or hashes.get(name)):return ""
        ref="平台原生/"+name if source else name
        if ref in data["evidence"] and data["evidence"][ref]!={"path":name,"sha256":h}:
            raise ValueError("证据编号与本次平台运行冲突　"+ref)
        data["evidence"][ref]={"path":name,"sha256":h}
        return ref
    matrix_source=evidence("validation/evidence.json")
    if not source:
        sec["requirements"].update(summary=f'本版登记 {len(validation["matrix"])} 条规格。',conditions="各行使用登记的输入、测点及观察条件。")
    existing={(r["id"],r["case"],r["level"]):r for r in data["checks"]}
    for record in validation["matrix"]:
        q=record["requirement"]; sample=q["method"]=="measurement"
        specification=[q["title"],q["point"],q["condition"],range_text(q),q.get("source","")]
        if specification not in sec["requirements"]["rows"]:sec["requirements"]["rows"].append(specification)
        entries=[]
        if sim:=record["simulation"]:
            entries.append(("板级", q["code"], sim["value"],evidence(sim.get("source")) or matrix_source))
        if sample:
            entries.extend(("样机",q["code"]+"-"+s["sample"],s["value"] if s["state"]!="证据待核" else None,matrix_source)
                           for s in record["physical"])
            if not record["physical"]:entries.append(("样机",q["code"],None,""))
        elif not entries or q["method"]!="simulation":
            value=record["assessment"].get("value")
            if record["assessment"]["state"] in ("待验证","规则待复核","证据待核"):value=None
            entries.append(("板级",q["code"]+("-"+q["method"] if entries else ""),value,matrix_source))
        for level,identifier,value,ref in entries:
            if prior:=existing.get((identifier,q["condition"],level)):
                if (prior.get("minimum")!=q.get("minimum") or prior.get("maximum")!=q.get("maximum") or
                       prior.get("unit")!=q["unit"] or prior.get("use")!="正式判据" or
                       value is not None and prior.get("value") not in (None,value)):
                    raise ValueError("报告数据与同编号的平台核查实值或判据冲突　"+identifier)
                if value is not None:
                    prior["value"]=value
                    if not prior.get("evidence"):prior["evidence"]=ref
                continue
            data["checks"].append(dict(id=identifier,section="fabrication" if level=="样机" else "electrical",
                item=q["title"],case=q["condition"],level=level,use="正式判据",point=q["point"],window=q["condition"],
                unit=q["unit"],source=q.get("source",""),minimum=q.get("minimum"),maximum=q.get("maximum"),value=value,
                evidence=ref,next="按本条规格补齐同工况证据。" if value is None else ""))
    if matrix_source:sec["requirements"]["evidence"].append(matrix_source)
    for row in validation["gates"]:
        sec["fabrication"]["rows"].append([row["id"],info["code"],row["state"],row["description"]])
    awaiting=[g["description"] for g in validation["gates"] if g["state"]=="待关闭"]
    if awaiting:sec["fabrication"]["missing"]="。".join(filter(None,[sec["fabrication"].get("missing"),*awaiting]))
    if source:return render(guide,data,folder,css=css,stack_script=script)
    mapping={"design":("architecture","design","parts"),"layout":("cad","parasitics"),"electrical":("simulation",),
             "heat":("thermal",),"fabrication":("fabrication","mechanical","validation")}
    for key,source_stages in mapping.items():
        summaries=[result(k)["summary"] for k in source_stages if result(k).get("summary")]
        sec[key]["summary"]="。".join(summaries)
        sec[key]["conditions"]="以本版冻结工况及下列原生运行记录为依据。"
        for stage in source_stages:
            files=result(stage).get("files",[])
            ref=next((evidence(n) for n in files if n.endswith(".json") and n in hashes),None)
            if ref:sec[key]["evidence"].append(ref)
    for rail in rails:
        sec["design"]["rows"].append([rail["id"],str(rail["voltage_V"])+" V","见端点计算","见端点计算",rail.get("basis","本版供电配置")])
    for name,loop in result("parasitics").get("loops",{}).items():
        if isinstance(loop,dict) and "inductance_H" in loop:
            sec["layout"]["rows"].append([name,name,f'{loop["inductance_H"]:.5g} H',"板级网表","本版寄生重提取"])
    for key,m in result("simulation").get("metrics",{}).items():
        sec["electrical"]["rows"].append([m["point"],m["case"],f'{m["value"]:.6g} {m["unit"]}',key,"见附录 B"])
    if p:=result("thermal").get("live"):
        sec["heat"]["rows"].append(["Q1",p["loss_W"],f'结温 {p["junction_C"]:.2f}',p["rise_K"],result("thermal")["limit_K"]-p["rise_K"]])
    ann=folder/"qr-report"
    if (ann/"index.json").is_file():
        index=read(ann/"index.json")
        def annex(name):
            return evidence("qr-report/"+name,index["files"][name])
        if index.get("figures"):
            for slot,name in (("8-1a","pcb.png"),("8-1b","heat.png")):
                sec["heat"]["figures"][slot]={"evidence":annex(name),"caption":"同版配准板框及位号","case":"442 V 弱散热",
                                              "source":"KiCad" if slot=="8-1a" else "Elmer","coordinates":index["files"]["figures.json"]}
        if "joint.html" in index["files"]:
            meta=read(ann/"joint-record.json")
            data["joint"]={"html":annex("joint.html"),"input":annex("joint-record.json"),"run":str(index.get("joint_run") or meta.get("run_id") or meta.get("input_id") or "归档 "+index["files"]["joint-record.json"][:16]),
                           "revision":info["code"],"board_sha256":board}
    details={}
    for part in guide["report_sections"]:
        key=part["id"]
        chunks=[body for old,_,body in native if old in {key,*part["matches"]} and old not in ("decision","joint","heat","criteria","sources")]
        if chunks:details[key]="<details><summary>查看同版原生计算与工程记录</summary>"+"".join(chunks)+"</details>"
    return render(guide,data,folder,native=details,css=css,stack_script=script)
