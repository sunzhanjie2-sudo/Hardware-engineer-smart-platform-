"""Product workflow graph and revision-bound checkpoint management."""
from __future__ import annotations

import os
from pathlib import Path
import shutil

from kicad_review import sha256, timestamp
from product_engine import (BASE_BOARD_SHA, BOARD, CAD_DIR, RECIPE, Run, copy, digest_json, exclusive,
                            history, inside, read, recipe_files, run_id, source_files, tool_paths, write)
import product_design
import product_qr
import power_workflow


STAGES = {
    "architecture": ("架构与预算", ()),
    "design": ("电路生成与工程冻结", ("architecture",)),
    "cad": ("图板与网表审查", ("design",)),
    "parts": ("器件与选型", ("cad",)),
    "parasitics": ("几何与寄生回填", ("cad",)),
    "simulation": ("电气仿真与候选比较", ("parasitics",)),
    "thermal": ("电热复算", ("simulation",)),
    "mechanical": ("结构与装配", ("cad",)),
    "firmware": ("固件接口与联调", ("architecture","cad")),
    "fabrication": ("打样与采购", ("cad","parts")),
    "validation": ("指标、试验与变更", ()),
    "release": ("发布归档", ("validation",)),
}
CASE_NAMES = ["01_full_load","02_load_step","03_hot_corner","04_edge_fine","05_rc_100p_hot_candidate"]


def preset(template, mode="bound"):
    if template not in ("buck48-r04",product_qr.TEMPLATE,"kicad"):
        raise ValueError("可用模板为 buck48-r04、qr92-r06 和 kicad。")
    config = {"schema":"hwflow.product.v1","template":template,"design":mode,"rails":[],"budgets":[],
              "interfaces":[],"parts":{},"mechanical":{},"firmware":{},"spice":{},"elmer":{},"fabrication":{}}
    if template == "buck48-r04":
        config.update(rails=[{"id":"VIN","voltage_V":48,"local_W":0},
                             {"id":"VOUT","parent":"VIN","voltage_V":24,"local_W":20,"capacity_W":20,
                              "efficiency":.95,"basis":"架构预算效率假设 95%，实绩另由仿真或台架给出"}],
                      interfaces=[{"connector":"J1","pins":{"1":"VIN","2":"GND"},"role":"48 V 输入"},
                                  {"connector":"J2","pins":{"1":"VOUT","2":"GND"},"role":"24 V 输出"}],
                      firmware={"kind":"none","reason":"LMR38020 固定功能电源，本版无 MCU。"},
                      spice={"cases":list(CASE_NAMES),"keep_raw":False})
    if template==product_qr.TEMPLATE:
        if mode!="bound":raise ValueError("QR r06 需要绑定同版原生 KiCad 图板。")
        config.update(product_qr.settings())
    return config


def profile_path(flow, revision):
    return flow.library.root / "产品配置" / str(flow.revision(revision)["project"]) / (str(revision)+".json")


def set_generator(flow,revision):
    if flow.plan(revision)["cad"]:raise ValueError("已有绑定图板的版本请通过产品配置明确选择设计来源。")
    result=configure(flow,revision,preset("buck48-r04","generate"))
    existing={q["code"] for q in flow.requirements(revision)}
    items=read(RECIPE.parent.parent/"examples/buck-r04-requirements.json")
    name=flow.revision(revision)["code"]
    for q in items:
        q["point"]=q["point"].replace("r04",name)
        q["condition"]=q["condition"].replace("r04",name)
    items=[q for q in items if q["code"] not in existing]
    if items:flow.put_requirements(revision,items)
    return result


def profile(flow, revision):
    path = profile_path(flow,revision)
    if path.is_file():
        return read(path)
    plan=flow.plan(revision)
    cad=plan["cad"]
    if cad and Path(cad).stem=="QR_Flyback" and Path(cad).with_suffix(".kicad_pcb").is_file() and sha256(Path(cad).with_suffix(".kicad_pcb"))==product_qr.BOARD_HASH:
        return preset(product_qr.TEMPLATE)
    matched=cad and Path(cad).stem==BOARD and Path(cad).with_suffix(".kicad_pcb").is_file()
    if matched and sha256(Path(cad).with_suffix(".kicad_pcb"))==BASE_BOARD_SHA:
        return preset("buck48-r04")
    config=preset("kicad")
    parents={row["id"]:row["previous"] for row in flow.acceptance.revisions(plan["revision"]["project"])}
    parent=parents.get(revision)
    seen={revision}
    while parent is not None and parent not in seen:
        prior=path.with_name(str(parent)+".json")
        if prior.is_file():
            if power_workflow.enabled(read(prior)):config["workflow"]="power-supply"
            break
        seen.add(parent)
        parent=parents.get(parent)
    return config


def configure(flow, revision, data):
    if not isinstance(data,dict) or data.get("schema")!="hwflow.product.v1":
        raise ValueError("需要 hwflow.product.v1 产品配置。")
    base=preset(data.get("template"),data.get("design","bound"))
    unknown=set(data)-set(base)-{"qualification","workflow","report_input"}
    if unknown:
        raise ValueError(f"无法识别的产品字段　{sorted(unknown)}")
    config={**base,**data}
    if "report_input" in config:
        name=config["report_input"]
        if not isinstance(name,str) or not name.strip() or Path(name).suffix.lower()!=".json":
            raise ValueError("report_input 须为项目内的相对 JSON 文件名。")
        inside(Path(flow.revision(revision)["root"]),name)
        config["workflow"]="power-supply"
    if "workflow" in config and config["workflow"]!="power-supply":
        raise ValueError("当前可登记的设计流程为 power-supply。")
    if config["template"]==product_qr.TEMPLATE:
        if any(config[k]!=base[k] for k in ("rails","interfaces","spice","elmer","firmware")):
            raise ValueError("QR r06 配方使用冻结的 60 V / 92 W 电路、模拟控制器及对应求解工况。")
    if config["design"] not in ("bound","generate") or config["design"]=="generate" and config["template"]!="buck48-r04":
        raise ValueError("当前自动出图模板为 buck48-r04；通用流程使用绑定的 KiCad 工程。")
    if config["template"]=="buck48-r04":
        nodes={item["id"]:item for item in config["rails"]}
        vin,vout=nodes.get("VIN",{}),nodes.get("VOUT",{})
        if (vin.get("voltage_V"),vout.get("voltage_V"),vout.get("local_W"),vout.get("parent"))!=(48,24,20,"VIN"):
            raise ValueError("该 BUCK 模板的输入为 48 V、输出为 24 V、负载为 20 W。其他工况可绑定自己的 KiCad 工程。")
        cases=config["spice"].get("cases",[])
        if not isinstance(cases,list) or not {"01_full_load","03_hot_corner"}.issubset(cases) or not set(cases)<=set(CASE_NAMES) or len(cases)!=len(set(cases)):
            raise ValueError("BUCK 需包含额定负载及热态角点，工况名称须来自模板。")
    for key in ("rails","budgets","interfaces"):
        if not isinstance(config[key],list):
            raise ValueError(f"{key} 应为数组。")
    for key in ("parts","mechanical","firmware","spice","elmer","fabrication"):
        if not isinstance(config[key],dict):
            raise ValueError(f"{key} 应为对象。")
    qual=config.get("qualification",[])
    if not isinstance(qual,list) or any(not all(isinstance(q.get(k),str) and q[k].strip() for k in ("id","title","basis")) for q in qual):
        raise ValueError("鉴定计划中的每项须有 id、title 和 basis。")
    if len({q["id"] for q in qual})!=len(qual):raise ValueError("鉴定项目编号重复。")
    write(profile_path(flow,revision),config)
    if config["template"]==product_qr.TEMPLATE:
        existing={q["code"] for q in flow.requirements(revision)}
        missing=[q for q in product_qr.requirements() if q["code"] not in existing]
        if missing:flow.put_requirements(revision,missing)
    return config


def use_power_workflow(flow, revision):
    return configure(flow,revision,{**profile(flow,revision),"workflow":"power-supply"})


def arguments(flow, revision):
    from product_records import records_snapshot
    info=flow.revision(revision)
    plan=flow.plan(revision)
    config=profile(flow,revision)
    cad=plan["cad"]
    previous=flow.db.execute("SELECT previous FROM board_revisions WHERE id=?",(revision,)).fetchone()[0]
    prior=[]
    if previous:
        prior=sorted(history(flow,previous).glob("*/product.json"),reverse=True)
    return {"info":info,"profile":config,"cad":cad,"history":str(history(flow,revision)),"data_root":str(flow.library.root),
            "previous_run":str(prior[0].parent) if prior else None,"tools":tool_paths(flow.library,plan["cli"]),"requirements":flow.requirements(revision),
            "evidence":records_snapshot(flow,revision)}


def recipe_sources(template):
    if template=="buck48-r04":
        return {p.relative_to(RECIPE).as_posix():p for p in recipe_files()}
    if template==product_qr.TEMPLATE:
        return {".workbench/reduce.py":RECIPE.parent/template/"reduce.py",
                ".workbench/run_cases.py":RECIPE/"03_LTspice"/"run_cases.py"}
    return {}


def _freeze(args):
    profile=args["profile"]
    info=args["info"]
    sources=source_files(info,profile,args["cad"])
    folder=Path(args["history"])/run_id()
    work=folder/"work"
    work.mkdir(parents=True)
    templates={}
    for name,path in recipe_sources(profile["template"]).items():
        if profile["template"]==product_qr.TEMPLATE and name in sources:raise ValueError("项目输入与 QR 求解程序重名。")
        copy(path,work/name)
        templates[name]=sha256(work/name)
    hashes={}
    for name,src in sources.items():
        copy(src,folder/"inputs"/name)
        copy(folder/"inputs"/name,work/name)
        hashes[name]=sha256(work/name)
    if any(sha256(src)!=hashes[name] for name,src in sources.items()):
        raise ValueError("输入在冻结期间发生变化，请重试。")
    cadname=(CAD_DIR+"/"+BOARD+".kicad_pro" if profile["design"]=="generate"
             else Path(args["cad"]).resolve().relative_to(Path(info["root"]).resolve()).as_posix())
    data={"schema":"hwflow.product-run.v1","id":folder.name,"started":timestamp(),
          "state":"unfinished","revision":info,"profile":profile,"requirements":args["requirements"],
          "evidence":args["evidence"],"tools":args["tools"],"source_hashes":hashes,"recipe_hashes":templates,
          "cad_relative":cadname,"stages":{},"commands":[],"previous_run":args.get("previous_run")}
    if power_workflow.enabled(profile):
        data["workflow_files"]=power_workflow.freeze(folder)
    write(folder/"product.json",data)
    return folder


def changes(data, args, folder, deep=True):
    problems=[]
    for key in ("profile","requirements","evidence"):
        if digest_json(data[key])!=digest_json(args[key]):
            problems.append(f"当前版本的 {key} 已更新。")
    try:
        files=source_files(args["info"],args["profile"],args["cad"])
        if set(files)!=set(data["source_hashes"]):
            problems.append("工程输入集合已变化。")
        else:
            for name,src in files.items():
                digest=data["source_hashes"][name]
                if sha256(src)!=digest or deep and sha256(inside(folder/"inputs",name))!=digest:
                    problems.append(f"输入变化　{name}")
        if deep:
            for name,digest in data.get("workflow_files",{}).items():
                if sha256(inside(folder,name))!=digest:
                    problems.append(f"已冻结的电源设计流程或报告模板变化　{name}")
            if data["profile"]["template"]==product_qr.TEMPLATE:
                for name,digest in data["recipe_hashes"].items():
                    if sha256(inside(folder/"work",name))!=digest:
                        problems.append(f"QR 求解程序变化　{name}")
            for key,stage in data["stages"].items():
                for name,digest in stage.get("hashes",{}).items():
                    if sha256(inside(folder,name))!=digest:
                        problems.append(f"{key} 产物变化　{name}")
    except (ValueError,OSError) as e:
        problems.append(str(e))
    return problems


def execute(args, resume=None, until="release", progress=lambda title: None, cancelled=lambda:False):
    if until not in STAGES:
        raise ValueError("未知终止阶段。")
    if resume:
        if Path(resume).name!=resume:
            raise ValueError("续跑参数应为本版的运行编号。")
        folder=inside(Path(args["history"]),resume)
    else:
        folder=_freeze(args)
    with exclusive(folder/".running"):
        data=read(folder/"product.json")
        if resume:
            if data["revision"]["id"]!=args["info"]["id"] or data["revision"]["project"]!=args["info"]["project"]:
                raise ValueError("运行编号与项目版本不匹配。")
            issues=changes(data,args,folder)
            if issues:
                raise ValueError("请从新记录运行，已有输入或产物变更。\n"+"\n".join(issues[:8]))
            installed=recipe_sources(data["profile"]["template"])
            if any(n not in installed or sha256(installed[n])!=v for n,v in data["recipe_hashes"].items()):
                raise ValueError("开发配方已升级，请创建新的运行。")
            data["tools"]=args["tools"]
            if any(s["state"]!="done" for k,s in data["stages"].items() if k not in ("validation","release")):
                for k in ("validation","release"): data["stages"].pop(k,None)
            if data["stages"].get("validation",{}).get("state")!="done": data["stages"].pop("release",None)
        r=Run(folder,data,progress,cancelled)
        data["state"]="running"
        r.save()
        for key,(title,dependencies) in STAGES.items():
            if data["stages"].get(key,{}).get("state")=="done":
                if key==until:
                    break
                continue
            r.stage=key
            stage={"title":title,"started":timestamp(),"state":"running"}
            data["stages"][key]=stage
            r.save()
            progress(title)
            missing=[i for i in dependencies if data["stages"].get(i,{}).get("state")!="done"]
            if missing:
                stage.update(state="blocked",error="前置步骤未完成　"+"、".join(missing))
            else:
                try:
                    r.check()
                    if key=="release":
                        inconsistent=changes(data,args,folder,deep=True)
                        if inconsistent:
                            raise ValueError("打包前发现输入或阶段产物不一致。\n"+"\n".join(inconsistent[:8]))
                    fn={"architecture":product_design.architecture,"design":product_design.design,
                        "cad":product_design.check_cad,"parasitics":product_design.parasitics,
                        "simulation":product_design.simulate,"thermal":product_design.thermal}.get(key)
                    if fn is None:
                        import product_delivery
                        fn=getattr(product_delivery,key)
                    result=fn(r)
                    hashes={p:sha256(inside(folder,p)) for p in result["files"]}
                    stage.update(state="done",result=result,hashes=hashes)
                except (KeyboardInterrupt,InterruptedError):
                    stage.update(state="cancelled",error="已取消")
                    data["state"]="cancelled"
                    r.save()
                    return folder/"product.json"
                except Exception as error:
                    stage.update(state="failed",error=str(error) or type(error).__name__)
            stage["ended"]=timestamp()
            r.save()
            if key==until:
                break
        data["state"]="failed" if any(s["state"] in ("failed","blocked") for s in data["stages"].values()) else (
            "finished" if "release" in data["stages"] else "checkpoint")
        data["ended"]=timestamp()
        r.save()
        if data["state"] == "finished" and args.get("data_root") and not data.get("current_delivery"):
            from current_delivery import publish_finished_run
            entry = publish_finished_run(args["data_root"], folder, data)
            if entry:
                data["current_delivery"] = entry
                r.save()
    return folder/"product.json"


def refresh_evidence(args, run, progress=lambda title:None, cancelled=lambda:False, *, force=False):
    if Path(run).name!=run:raise ValueError("需要本版运行编号。")
    old=inside(Path(args["history"]),run)
    with exclusive(old/".running"):
        data=read(old/"product.json")
        if data["state"]!="finished":raise ValueError("先完成数字工程流程，再重评实测。")
        faults=changes(data,{**args,"evidence":data["evidence"]},old)
        if faults:raise ValueError("设计输入或交付物已变化，需重新运行工程流程。\n"+"\n".join(faults[:5]))
        if not force and data["evidence"]==args["evidence"]:return old/"product.json"
        target=old.parent/run_id()
        # Review and release products are derived again. Frozen CAD, native results and logs stay immutable.
        skip={".running",".mpl","validation","生产发布","manifest.json","run-inputs.json","工程评审包.zip","工程评审.html","项目报告.html","evidence","product.json","qr-report"}
        if (old/"manifest.json").is_file():
            skip.add(read(old/"manifest.json").get("report","项目报告.html"))
        shutil.copytree(old,target,ignore=lambda path,names: (skip if Path(path)==old else {"__pycache__"}).intersection(names))
        for k in ("validation","release"):data["stages"].pop(k,None)
        data.pop("current_delivery", None)
        data.update(id=target.name,started=timestamp(),state="checkpoint",evidence=args["evidence"],digital_parent=run)
        write(target/"product.json",data)
    return execute(args,resume=target.name,progress=progress,cancelled=cancelled)


def status(flow,revision,deep=False):
    files=sorted(history(flow,revision).glob("*/product.json"),reverse=True)
    if not files:
        return {"state":"empty","stages":{},"records":[]}
    path=files[0]
    data=read(path)
    issues=changes(data,arguments(flow,revision),path.parent,deep=deep)
    return {"id":data["id"],"state":"stale" if issues else data["state"],"changes":issues,"record":str(path),
            "stages":data["stages"],"records":[str(p) for p in files]}


def export_design(flow,revision,run):
    """Give the project an editable working copy without making a frozen result editable."""
    from kicad_review import inputs
    if Path(run).name!=run:raise ValueError("需要本版运行编号。")
    folder=inside(history(flow,revision),run)
    with exclusive(folder/".running"):
        d=read(folder/"product.json")
        if d["stages"].get("cad",{}).get("state")!="done":raise ValueError("需先完成本版图板检查。")
        work=folder/"work"
        cad=inside(work,d["cad_relative"])
        source=inputs(work,cad)
        hashes=d["stages"]["design"]["hashes"]
        for name,h in hashes.items():
            if sha256(inside(folder,name))!=h:raise ValueError("设计冻结后已发生变化。")
        dest=inside(Path(flow.revision(revision)["root"]),"工作图板/"+run)
        dest.parent.mkdir(exist_ok=True)
        if not dest.exists():
            staging=dest.with_name(dest.name+"-"+run_id()+".tmp")
            staging.mkdir()
            try:
                for name,p in source.items():copy(p,inside(staging,name))
                staging.rename(dest)
            finally:
                if staging.exists():
                    for path in sorted(staging.rglob("*"),key=lambda p:len(p.parts),reverse=True):
                        if path.is_file():path.unlink()
                        elif path.is_dir():path.rmdir()
                    staging.rmdir()
        result=inside(dest,d["cad_relative"])
        entries=[("其他资料",result.with_suffix(ext)) for ext in (".kicad_pro",".kicad_sch",".kicad_pcb")]
        scene=None
        expected=d["stages"].get("mechanical",{}).get("hashes",{}).get("mechanical/assembly.blend")
        if expected:
            original=inside(folder,"mechanical/assembly.blend")
            if sha256(original)!=expected:raise ValueError("装配场景冻结后已变化。")
            scene=inside(dest,"装配/assembly.blend")
            if not scene.exists():copy(original,scene)
            entries.append(("其他资料",scene))
        flow.library.associate(d["revision"]["project"],entries)
        return {"cad":str(result),"run":run,"directory":str(dest),"scene":str(scene) if scene else None}
