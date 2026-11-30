"""Component selection, assembly, firmware, fabrication and product evidence."""
from __future__ import annotations

import csv
import math
import os
from pathlib import Path
import re
import xml.etree.ElementTree as ET

from kicad_review import sha256
from product_engine import CALC, RECIPE, csv_file, inside, judge, numeric, read, stage_result


def components(r):
    root=ET.parse(r.folder/"cad-review/net.xml")
    items={}
    for el in root.findall("./components/comp"):
        fields={f.get("name","").casefold():f.text or "" for f in el.findall("fields/field")}
        ref=el.attrib["ref"]
        items[ref]={"ref":ref,"value":el.findtext("value",""),"footprint":el.findtext("footprint",""),
                    "mpn":fields.get("manufacturer part number") or fields.get("mpn",""),
                    "datasheet":fields.get("datasheet",""),"dnp":el.find("property[@name='dnp']") is not None,
                    "pins":{}}
    for net in root.findall("./nets/net"):
        for node in net.findall("node"):
            if node.get("ref") in items:
                items[node.get("ref")]["pins"][node.attrib["pin"]]=net.get("name","").lstrip("/")
    return items


def switch_screen(c):
    """Use manufacturer energies at the stated test point, without implicit extrapolation."""
    if not str(c.get("source","")).strip() or not str(c.get("part","")).strip():
        raise ValueError("候选器件须提供料号和数据来源。")
    def n(key,positive=True):
        return numeric(c[key],key,positive=positive)
    family=c["family"].upper()
    if family not in ("MOSFET","IGBT"):
        raise ValueError("开关筛选支持 MOSFET 和 IGBT。")
    stress={"voltage_V":judge(n("worst_V"),high=n("rated_V")),
            "current_A":judge(n("peak_A"),high=n("rated_A_at_case"))}
    if c.get("energy_conditions")!=c.get("case_conditions") or not c.get("case_conditions") or any(
            k not in c["case_conditions"] for k in ("V","A","Tj_C","Rg_ohm","Vg_on","Vg_off")):
        return {"part":c["part"],"stress":stress,"state":"工况或栅极条件与开关能量数据不匹配","source":c["source"]}
    conduction=n("rds_hot_ohm")*n("device_rms_A")**2 if family=="MOSFET" else n("vce_hot_V")*n("device_avg_A")
    switching=(n("eon_J",False)+n("eoff_J",False))*n("fs_Hz")
    if min(n("eon_J",False),n("eoff_J",False))<0:
        raise ValueError("开关能量不可为负。")
    gate=n("Qg_C")*abs(float(c["case_conditions"]["Vg_on"])-float(c["case_conditions"]["Vg_off"]))*n("fs_Hz")
    junction=n("case_C",False)+(conduction+switching)*n("Rth_jc_K_W")
    stress["junction_C"]=judge(junction,high=n("Tj_max_C"))
    return {"part":c["part"],"family":family,"stress":stress,"conduction_W":conduction,"switching_W":switching,
            "gate_drive_W":gate,"source":c["source"],"case":c["case_conditions"],
            "state":"超限" if any(x["state"]=="超限" for x in stress.values()) else "工况筛选达标"}


def parts(r):
    catalog=components(r)
    config=r.profile["parts"]
    if r.buck:
        spec=read(r.work/CALC/"specification.json")
        for model,item in spec["component_models"].items():
            for ref in model.split("_"):
                if ref in catalog:
                    catalog[ref].update(model=item,datasheet=spec["source_urls"].get(model,catalog[ref]["datasheet"]))
    for ref,fields in config.get("models",{}).items():
        if ref not in catalog:
            raise ValueError(f"器件库中存在本版无对应位号的器件 {ref}")
        catalog[ref].update(model=fields)
    for item in catalog.values():
        description=item["mpn"].lower()
        pcb_feature=item["ref"] in config.get("pcb_features",[]) or any(p in description for p in ("wire pad","test pad","probe pad"))
        pcb_feature=pcb_feature or item["footprint"].lower().startswith("testpoint:testpoint_pad_")
        item["procurement"]="不装" if item["dnp"] else "PCB 焊盘" if pcb_feature else "采购"
    candidates=[switch_screen(c) for c in config.get("switch_candidates",[])]
    missing=[i["ref"] for i in catalog.values() if i["procurement"]=="采购" and not i["mpn"]]
    file=r.output("parts/catalog.json",{"parts":catalog,"switch_candidates":candidates,"missing_mpn":missing})
    return stage_result(f"{len(catalog)} 个位号，{len(candidates)} 个开关候选", [file],
                        ["缺采购料号　"+"、".join(missing)] if missing else [], count=len(catalog),missing_mpn=missing)


def geometry(r):
    target=r.folder/"mechanical"/"board.json"
    target.parent.mkdir(exist_ok=True)
    r.native("pcb_python",["-B","-X","utf8",RECIPE.parent/"board_inspect.py",r.cad.with_suffix(".kicad_pcb"),target],
             "board-dimensions-"+r.stage+".log")
    return target,read(target)


def mechanical(r):
    file,board=geometry(r)
    step=file.with_name("assembly.step")
    r.native("kicad",["pcb","export","step","--force","--no-dnp","--subst-models","-o",step,
                      r.cad.with_suffix(".kicad_pcb")],"assembly-step.log",timeout=900)
    with step.open("rb") as stream:
        if b"ISO-10303-21" not in stream.read(100):
            raise ValueError("STEP 文件头无效。")
    scene_files=[]
    exchange=step.with_suffix(".glb")
    r.native("kicad",["pcb","export","glb","--force","--no-dnp","--subst-models","-o",exchange,
                      r.cad.with_suffix(".kicad_pcb")],"assembly-glb.log",timeout=900)
    with exchange.open("rb") as stream:
        if stream.read(4)!=b"glTF":raise ValueError("装配 GLB 文件头无效。")
    scene_files.append(r.rel(exchange))
    if r.data["tools"].get("blender"):
        scene=step.with_suffix(".blend")
        scene_info=step.with_name("blender-scene.json")
        r.native("blender",["--background","--factory-startup","--disable-autoexec","--python-exit-code","1",
                            "--python",RECIPE.parent/"assembly_blender.py","--",exchange,scene,scene_info],
                 "blender-assembly.log",timeout=420)
        if not scene.stat().st_size or read(scene_info)["mesh_objects"]<1:raise ValueError("装配场景没有可查看的网格。")
        scene_files.extend(map(r.rel,(scene,scene_info)))
    cfg=r.profile["mechanical"]
    parts=components(r)
    gaps=[]
    space=cfg.get("enclosure_mm")
    clear=numeric(cfg.get("clearance_mm",0),"要求间隙")
    if clear<0:
        raise ValueError("间隙不可为负。")
    checks={}
    heights=cfg.get("heights_mm",{})
    catalog=read(r.folder/"parts/catalog.json")["parts"] if (r.folder/"parts/catalog.json").is_file() else parts
    active={ref:fp for ref,fp in board["footprints"].items() if not fp["dnp"] and ref in parts and
            catalog[ref].get("procurement")!="PCB 焊盘"}
    if not space:
        gaps.append("待提供外壳可用空间、器件高度及装配公差。")
    else:
        width,height=board["size_mm"]
        checks["board_width"]=judge(numeric(space["width"],"外壳宽度",positive=True)-width,low=2*clear)
        checks["board_depth"]=judge(numeric(space["depth"],"外壳深度",positive=True)-height,low=2*clear)
        for ref,fp in active.items():
            if ref not in heights:
                gaps.append(ref+" 缺封装最大高度。")
                continue
            h=numeric(heights[ref],ref)
            if h<0:
                raise ValueError("封装高度不可为负。")
            checks[ref]=judge(numeric(space[fp["side"]],fp["side"])-h,low=clear)
            x1,y1,x2,y2=fp["bounds_mm"]
            for k in cfg.get("keepouts",[]):
                if fp["side"]!=k["side"]:
                    continue
                x,y,X,Y=[numeric(v,"禁布区坐标") for v in k["bounds_mm"]]
                if x>=X or y>=Y:
                    raise ValueError("禁布区坐标须按左上、右下给出。")
                if x1<X+clear and x2>x-clear and y1<Y+clear and y2>y-clear:
                    checks[ref+"/"+k["id"]]=judge(numeric(k["free_height_mm"],"禁布区可用高度")-h,low=clear)
    missing_models=[k for k,v in active.items() if not v["models"]]
    log=(r.folder/"logs/assembly-step.log").read_text(encoding="utf-8",errors="replace")
    missing_models=sorted(set(missing_models)|set(re.findall(r"(?im)could not add 3D model for ([\w.-]+?)\.\s*$",log)))
    if re.search(r"(?im)(could not find|unable to find|cannot find|failed to load|file not found|model not found)",log):
        gaps.append("STEP 原生日志中有模型缺失，请核对装配视图。")
    if missing_models:
        gaps.append("STEP 缺器件模型　"+"、".join(missing_models))
    for k,v in checks.items():
        if v["state"]=="超限": gaps.append(k+" 装配间隙超限。")
    result={"board_size_mm":board["size_mm"],"origin":board["frame"],"holes":board["holes"],"checks":checks,
            "missing_model_refs":missing_models,"basis":"板框与器件二维包围盒、上下板面高度；装配 STEP 供实体复核。"}
    out=r.output("mechanical/clearance.json",result)
    return stage_result(f"已导出 STEP，板框 {board['size_mm'][0]:g} × {board['size_mm'][1]:g} mm",
                        [r.rel(file),r.rel(step),*scene_files,out],gaps,**result)


def firmware(r):
    cfg=r.profile["firmware"]
    if cfg.get("kind")=="none" and str(cfg.get("reason","")).strip():
        return stage_result(cfg["reason"],[r.output("firmware/interface.json",cfg)],applicable=False)
    if not cfg.get("pins"):
        return stage_result("待登记 MCU 与固件接口",gaps=["请提供 MCU 接口或固定功能控制器的依据。"])
    pins=cfg["pins"]
    nets=components(r)
    assigned=set()
    macros={}
    gaps=[]
    for item in pins:
        signal,port=item["signal"],item["port"]
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*",signal) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*",port):
            raise ValueError("信号和端口需要有效标识符。")
        if port in assigned or signal in macros:
            raise ValueError("固件引脚或信号重复分配。")
        if nets.get(item["ref"],{}).get("pins",{}).get(str(item["pin"]))!=item["net"]:
            raise ValueError(f"{signal} 的位号、引脚、网络与本版网表不一致。")
        assigned.add(port)
        macros[signal]=port
    clock=numeric(cfg["timer_Hz"],"计时器频率",positive=True)
    pwm=numeric(cfg["pwm_Hz"],"PWM 频率",positive=True)
    period=round(clock/pwm)
    if period<=0 or abs(period*pwm-clock)>clock*1e-9:
        raise ValueError("计时器时钟须能整数分频得到 PWM 周期。")
    scale=clock/1e6
    trigger=math.ceil(numeric(cfg["adc_trigger_us"],"ADC 触发")*scale)
    settle=math.ceil(numeric(cfg["settle_us"],"模拟建立时间")*scale)
    conversion=math.ceil(numeric(cfg["conversion_us"],"转换时间",positive=True)*scale)
    if not 0<=settle<=trigger or trigger+conversion>period:
        gaps.append("ADC 采样或转换超出 PWM 有效窗口。")
    bits=int(cfg["adc_bits"])
    if not 1<=bits<=24: raise ValueError("ADC 位数应在 1 到 24 之间。")
    ref_v=numeric(cfg["adc_ref_V"],"ADC 参考",positive=True)
    threshold=numeric(cfg["protection_input_V"],"折算至 ADC 引脚的保护电压")
    if not 0<=threshold<=ref_v: raise ValueError("保护阈值超出 ADC 量程。")
    constants={"PWM_TICKS":period,"ADC_TRIGGER_TICKS":trigger,"ADC_SETTLE_TICKS":settle,
               "ADC_CONVERSION_TICKS":conversion,"PROTECT_COUNTS":round(threshold/ref_v*((1<<bits)-1))}
    header=r.folder/"firmware"/"board_contract.h"
    header.parent.mkdir(exist_ok=True)
    header.write_text("#pragma once\n"+"".join(f"#define HW_{k} {v}u\n" for k,v in constants.items())+
                      "".join(f'#define HW_PIN_{k} "{v}"\n' for k,v in macros.items()),encoding="ascii")
    paths=[r.rel(header)]
    result={"pins":pins,"constants":constants,"communication":cfg.get("communication",[]),"compiled":False}
    if cfg.get("compile_contract",True):
        source=header.with_name("check_contract.c")
        source.write_text('#include "board_contract.h"\n_Static_assert(HW_ADC_TRIGGER_TICKS >= HW_ADC_SETTLE_TICKS, "settling");\n'
                          '_Static_assert(HW_ADC_TRIGGER_TICKS + HW_ADC_CONVERSION_TICKS <= HW_PWM_TICKS, "period");\n'
                          'const unsigned hw_threshold = HW_PROTECT_COUNTS;\n',encoding="ascii")
        obj=header.with_name("check_contract.o")
        r.native("compiler",["-std=c11","-c",source.name,"-o",obj.name],"firmware-compile.log",cwd=header.parent)
        if not obj.stat().st_size: raise ValueError("编译器未产生目标文件。")
        paths.extend(map(r.rel,(source,obj)))
        result["compiled"]=True
    image=cfg.get("image")
    build=cfg.get("build")
    if build:
        if image:raise ValueError("请选择从源码构建或导入固件镜像。")
        sources=build["sources"]
        if not sources or any(s not in cfg.get("files",[]) or Path(s).suffix.lower()!=".c" for s in sources):
            raise ValueError("构建的 C 源文件须全部列入固件输入。")
        r.native("compiler",["-dumpmachine"],"firmware-target.log")
        triplet=(r.folder/"logs/firmware-target.log").read_text(encoding="utf-8").strip()
        if triplet!=build.get("target"):raise ValueError("编译器目标与配置不匹配　"+triplet)
        target_flags=[]
        cpu=build.get("cpu")
        if cpu:
            if not re.fullmatch(r"[A-Za-z0-9.+_-]+",cpu):raise ValueError("CPU 型号无效。")
            target_flags.append("-mcpu="+cpu)
        if build.get("thumb"):target_flags.append("-mthumb")
        objects=[]
        for i,s in enumerate(sources):
            obj=header.with_name(f"firmware-{i}.o")
            r.native("compiler",[*target_flags,"-std=c11","-ffreestanding","-Os","-include",header.name,"-c",
                                 os.path.relpath(inside(r.work,s),header.parent),"-o",obj.name],f"firmware-object-{i}.log",cwd=header.parent)
            objects.append(obj)
        entry=build["entry"]
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*",entry):raise ValueError("固件入口符号格式无效。")
        script=build.get("linker_script")
        if script and script not in cfg.get("files",[]):raise ValueError("链接脚本需列入固件输入。")
        imagefile=header.with_name("firmware.exe" if "mingw" in triplet else "firmware.elf")
        r.native("compiler",[*target_flags,"-nostdlib","-Wl,-e,"+entry,*(["-T",os.path.relpath(inside(r.work,script),header.parent)] if script else []),
                             *[p.name for p in objects],"-o",imagefile.name],"firmware-link.log",cwd=header.parent)
        if not imagefile.stat().st_size:raise ValueError("链接未产生固件镜像。")
        result.update(target=triplet,firmware_sha256=sha256(imagefile),image=r.rel(imagefile))
        paths.extend([r.rel(imagefile),*map(r.rel,objects)])
        gaps.append("待取得目标板上的实际固件标识与时序记录。")
    elif image:
        if image not in cfg.get("files",[]): raise ValueError("固件镜像需列入输入清单。")
        imagefile=inside(r.work,image)
        if not imagefile.stat().st_size: raise ValueError("固件镜像为空。")
        result["firmware_sha256"]=sha256(imagefile)
        paths.append(r.rel(imagefile))
        gaps.append("待核对目标板实际固件标识与时序记录。")
    else:
        gaps.append("待绑定目标板固件镜像和板上时序记录。")
    paths.append(r.output("firmware/interface.json",result))
    return stage_result(f"已核对 {len(pins)} 个引脚及 PWM/ADC 时序",paths,gaps,**result)


def fabrication(r):
    pcb=r.cad.with_suffix(".kicad_pcb")
    folder=r.folder/"fabrication"
    gerber=folder/"gerber"
    drill=folder/"drill"
    for path in (gerber,drill): path.mkdir(parents=True,exist_ok=True)
    board=read(r.folder/"mechanical/board.json") if r.data["stages"].get("mechanical",{}).get("state")=="done" else geometry(r)[1]
    copper=board["copper_layers"]
    if not copper: raise ValueError("PCB 缺少铜层。")
    layers=copper+["F.Mask","B.Mask","F.Paste","B.Paste","F.Silkscreen","B.Silkscreen","Edge.Cuts"]
    r.native("kicad",["pcb","export","gerbers","--layers",",".join(layers),"--no-protel-ext","--check-zones",
                      "-o",gerber,pcb],"gerbers.log")
    rendered=list(gerber.glob("*.gbr"))
    if len(rendered)<len(layers) or any(b"M02*" not in p.read_bytes()[-150:] for p in rendered):
        raise ValueError("Gerber 层数或结束标记不完整。")
    r.native("kicad",["pcb","export","drill","--format","excellon","--excellon-separate-th","--generate-report",
                      "--report-path",drill/"drill-report.txt","-o",drill,pcb],"drill.log")
    holes=list(drill.glob("*.drl"))
    if not holes or any(b"M48" not in p.read_bytes()[:1024] for p in holes): raise ValueError("钻孔输出不完整。")
    pos=folder/"positions.csv"
    r.native("kicad",["pcb","export","pos","--format","csv","--units","mm","--side","both","--exclude-dnp",
                      "-o",pos,pcb],"positions.log")
    for side,layer in (("top","F.Fab"),("bottom","B.Fab")):
        r.native("kicad",["pcb","export","svg","--mode-single","--layers",layer+",Edge.Cuts",
                          "--page-size-mode","2","--sketch-pads-on-fab-layers","--crossout-DNP-footprints-on-fab-layers",
                          "-o",folder/(side+".svg"),pcb],side+"-assembly.log")
    r.native("kicad",["sch","export","pdf","-o",folder/"schematic.pdf",r.cad.with_suffix(".kicad_sch")],"schematic-pdf.log")
    catalog=read(r.folder/"parts/catalog.json")["parts"]
    with pos.open(encoding="utf-8-sig",newline="") as stream:
        native_positions={row["Ref"]:row for row in csv.DictReader(stream)}
    dnp=[ref for ref,c in catalog.items() if c["dnp"]]
    if set(dnp)&native_positions.keys(): raise ValueError("贴装坐标含 DNP 位号。")
    needed={ref for ref,c in catalog.items() if c["procurement"]=="采购"}
    fixed=set(r.profile["fabrication"].get("manual_placement",[]))
    gaps=[]
    absent=needed-native_positions.keys()-fixed
    if absent:gaps.append("缺贴装或人工装配指示　"+"、".join(sorted(absent)))
    cols=["Ref","MPN","Value","Footprint","Qty","Action"]
    csv_file(folder/"procurement.csv",cols,([c["ref"],c["mpn"],c["value"],c["footprint"],1,c["procurement"]]
             for c in catalog.values() if c["procurement"]=="采购"))
    csv_file(folder/"assembly-exclusions.csv",cols,([c["ref"],c["mpn"],c["value"],c["footprint"],0,c["procurement"]]
             for c in catalog.values() if c["procurement"]!="采购"))
    caps=r.profile["fabrication"].get("capabilities",{})
    checks={}
    for k in ("min_track_mm","min_drill_mm","min_via_annular_mm","max_copper_layers","min_clearance_mm"):
        if k not in caps: continue
        limit=numeric(caps[k],k,positive=True)
        if k=="max_copper_layers":
            checks[k]=judge(len(copper),high=limit)
        elif k=="min_clearance_mm":
            rules=read(r.cad).get("board",{}).get("design_settings",{}).get("rules",{})
            if "min_clearance" in rules:
                checks[k]={**judge(float(rules["min_clearance"]),low=limit),"basis":"KiCad 全局 DRC 最小间距规则"}
            else:gaps.append("未读取到全局 DRC 间距约束。")
        elif board[k] is not None: checks[k]=judge(board[k],low=limit)
    if not caps or not r.profile["fabrication"].get("supplier"):
        gaps.append("待绑定板厂及其工艺能力。")
    gaps += ["工艺超限　"+k for k,v in checks.items() if v["state"]=="超限"]
    result={"copper_layers":copper,"gerbers":len(rendered),"drill_files":len(holes),"purchase_refs":sorted(needed),
            "position_refs":sorted(native_positions),"dnp":dnp,"dfm":checks,"supplier":r.profile["fabrication"].get("supplier")}
    files=sorted(p for p in folder.rglob("*") if p.is_file() and p.name!="manifest.json")
    result["sha256"]={p.relative_to(folder).as_posix():sha256(p) for p in files}
    manifest=r.output("fabrication/manifest.json",result)
    return stage_result(f"{len(rendered)} 个 Gerber、{len(holes)} 个钻孔文件、{len(needed)} 个采购位号",
                        [*map(r.rel,files),manifest],gaps,**result)


def validation(r):
    from product_release import validation as build_validation
    return build_validation(r)


def release(r):
    from product_release import release as build_release
    return build_release(r)
