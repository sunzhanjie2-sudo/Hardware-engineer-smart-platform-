"""Design, native CAD checks, parasitic extraction, electrical and thermal analysis."""
from __future__ import annotations

import csv
from pathlib import Path
import re

from kicad_review import findings, read_bom, review_state, sha256
from product_engine import BOARD, CAD_DIR, CALC, PAR, SPICE, THERM, inside, judge, numeric, read, stage_result, write


def architecture(r):
    rails = r.profile.get("rails", [])
    budgets = []
    loads = {}
    ids = [x["id"] for x in rails]
    if len(set(ids)) != len(ids):
        raise ValueError("电源树存在重复节点。")
    for site in rails:
        p = numeric(site.get("local_W", 0), "节点负载")
        if p < 0 or not 0 < numeric(site.get("efficiency", 1), "效率") <= 1:
            raise ValueError("功耗应非负，效率应在 (0,1] 内。")
        origin = site
        visited = set()
        while True:
            name = site["id"]
            if name in visited:
                raise ValueError("电源树存在循环。")
            visited.add(name)
            loads[name] = loads.get(name, 0) + p
            parent = site.get("parent")
            if not parent:
                break
            if parent not in ids:
                raise ValueError(f"{origin['id']} 引用的供电节点不存在。")
            p /= float(site.get("efficiency", 1))
            site = rails[ids.index(parent)]
    for site in rails:
        voltage = numeric(site["voltage_V"], "节点电压", positive=True)
        limit = site.get("capacity_W")
        limit = None if limit is None else numeric(limit, "容量", positive=True)
        budgets.append({"id": site["id"], "unit": "W", "budget_A": loads[site["id"]] / voltage,
                        **judge(loads[site["id"]], high=limit)})
    for b in r.profile.get("budgets", []):
        entries = {k: numeric(v, k) for k, v in b["allocations"].items()}
        if any(v < 0 for v in entries.values()):
            raise ValueError("预算分项需要非负值。")
        budgets.append({"id": b["id"], "unit": b["unit"], "allocations": entries,
                        **judge(sum(entries.values()), high=numeric(b["limit"], "总预算", positive=True))})
    spec = read(r.work / CALC / "specification.json") if r.buck else {}
    if r.buck:
        request = spec["request"]
        expected = {"Vin_dc_V": 48, "Vout_V": 24, "Pout_W": 20, "f_sw_nom_Hz": 200000}
        if any(request.get(key) != value for key, value in expected.items()):
            raise ValueError("该生成模板适用于 48 V / 24 V、20 W、200 kHz。请选用匹配的工程或模板。")
        r.python("science", CALC + "/calculate.py")
    result = {"rails": rails, "budgets": budgets, "interfaces": r.profile.get("interfaces", []),
              "requirements": r.data["requirements"], "design_request": spec.get("request", {})}
    path = r.output("systems/architecture.json", result)
    gaps = [f"预算超限　{b['id']}" for b in budgets if b["state"] == "超限"]
    files=[path]
    if r.buck:
        files += [r.rel(r.work/CALC/f) for f in ("calculation_initial.json","corner_screen.csv","calculator_power_stage_projection.json")]
    if not rails and not budgets:gaps.append("待提供本版架构和预算分配。")
    return stage_result(f"{len(rails)} 个电源节点，{len(budgets)} 项预算", files, gaps, budgets=budgets)


def design(r):
    cad = r.cad
    if r.profile["design"] == "generate":
        write(cad.parent/"generation.json",{"revision":r.data["revision"]["code"]})
        r.python("science", CAD_DIR + "/make_schematic.py")
        sch = cad.with_suffix(".kicad_sch")
        r.native("kicad", ["sch", "export", "netlist", "--format", "kicadxml", "-o",
                           cad.with_suffix(".net.xml"), sch], "synthesis-netlist.log")
        r.python("pcb_python", CAD_DIR + "/make_board.py", [r.data["tools"]["footprints"]])
    for ext in (".kicad_pro", ".kicad_sch", ".kicad_pcb"):
        if not cad.with_suffix(ext).is_file():
            raise ValueError(f"缺少可编辑文件 {cad.with_suffix(ext).name}")
    files = [r.rel(cad.with_suffix(ext)) for ext in (".kicad_pro", ".kicad_sch", ".kicad_pcb")]
    return stage_result("已生成可编辑原理图与 PCB" if r.profile["design"] == "generate" else "已冻结本版原理图和 PCB",
                        files, board_sha256=sha256(cad.with_suffix(".kicad_pcb")))


def check_cad(r):
    cad = r.cad
    directory = r.folder / "cad-review"
    directory.mkdir(exist_ok=True)
    version = "kicad-version.log"
    r.native("kicad", ["version"], version)
    metrics, coverage, allfiles = {}, {}, []
    for key, command, source in (("erc", ["sch","erc"], cad.with_suffix(".kicad_sch")),
                                 ("drc", ["pcb","drc","--schematic-parity","--refill-zones"], cad.with_suffix(".kicad_pcb"))):
        output = directory / (key + ".json")
        code = r.native("kicad", [*command, "--severity-all", "--format", "json", "--exit-code-violations",
                                 "-o", output, source], key+".log", allowed=(0,5))
        native = read(output)
        if native["source"] != source.name:
            raise ValueError("检查报告与本次输入不一致。")
        counts, checked = findings(native, key)
        if code == 5 and not any(counts.values()) and not checked["exclusions"]:
            raise ValueError("原生检查退出码与报告不一致。")
        metrics.update(counts)
        coverage[key] = checked
        allfiles.append(r.rel(output))
    sch = cad.with_suffix(".kicad_sch")
    bom = directory / "bom.csv"
    r.native("kicad", ["sch","export","bom","--fields","Reference,Value,Footprint,QUANTITY,DNP",
                       "--labels","Reference,Value,Footprint,Qty,DNP","-o",bom,sch], "bom.log")
    net = directory / "net.xml"
    r.native("kicad", ["sch","export","netlist","--format","kicadxml","-o",net,sch], "net.log")
    allfiles += [r.rel(bom), r.rel(net)]
    if r.buck and not any(metrics.values()):
        from product_engine import copy
        for src, dst in ((directory/"erc.json","ERC.json"),(directory/"drc.json","DRC.json"),(net,BOARD+".net.xml")):
            copy(src, cad.parent/dst)
        r.python("pcb_python", CAD_DIR+"/verify_native.py")
        allfiles.append(r.rel(cad.parent/"verification.json"))
    gaps = []
    if any(metrics.values()):
        gaps.append("图板检查有待修正项。")
    if any(c["ignored"] or c["exclusions"] for c in coverage.values()):
        gaps.append("请复核 KiCad 忽略规则及豁免。")
    result = stage_result(f"ERC {metrics['erc']}，DRC {metrics['drc']}，未连接 {metrics['unconnected']}，图板差异 {metrics['parity']}",
                          allfiles, gaps, metrics=metrics, coverage=coverage, bom=read_bom(bom),
                          decision=review_state(metrics,coverage), kicad_version=native["kicad_version"])
    if r.profile["template"]=="qr92-r06":
        archived=read(cad.parent.parent/"manifest.json")["files"]["schematic/QR_Flyback.kicad_pro"]["sha256"]
        result["project_settings"]={"current":sha256(cad),"archive":archived}
    return result


def parasitics(r):
    if r.profile["template"]=="qr92-r06":
        from product_qr import parasitics as qr_copper
        return qr_copper(r)
    if not r.buck:
        return stage_result("工程未配置寄生提取端口", gaps=["模型需要寄生参数时请提供提取端口和几何。"])
    board = r.cad.with_suffix(".kicad_pcb")
    path = r.work / PAR
    geometry, extraction = path/"native-copper.json", path/"parasitics-r04.json"
    r.python("pcb_python", PAR+"/kicad_geometry.py", [board, geometry])
    r.python("science", PAR+"/extract_parasitics.py", [geometry,path/"ports.json",extraction,
             "--extra-ports",path/"secondary-ports-clamp.json"], timeout=1800)
    data=read(extraction)
    if data["board_sha256"] != sha256(board) or data["geometry_sha256"] != sha256(geometry):
        raise ValueError("几何或提取结果来自不同图板。")
    duty = read(r.work/CALC/"calculation_initial.json")["initial"]["duty"]
    fine = data["step_sweep"][-1]
    inductance = duty*fine["high_side_output_loop_L_H"] + (1-duty)*fine["low_side_output_loop_L_H"]
    r.python("science", CALC+"/calculate.py", ["--pcb",board,"--output-series-ohm",
             data["direct_output_copper_20C_ohm"],"--output-series-henry",inductance],log="post-layout-calculation.log")
    r.python("science", SPICE+"/build_model.py")
    paths=[geometry,extraction,r.work/CALC/"calculation_post_layout.json",r.work/CALC/"corner_post_layout.csv",r.work/SPICE/"model-provenance.json",
           r.work/SPICE/"buck_48_24_200k.cir",r.work/SPICE/"cases.json"]
    return stage_result("已从当前 PCB 提取铜阻与回路电感并回填网表",list(map(r.rel,paths)),
                        loop_range_nH=[x*1e9 for x in data["hot_loop_screening_range_H"]])


def read_text_log(path):
    raw = path.read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    return raw.decode("utf-16-le" if b"\0" in raw[:32] else "utf-8", errors="replace")


def general_spice(r, config):
    deck = inside(r.work,config["deck"])
    if config["deck"] not in config.get("files", []) or deck.suffix.lower() not in (".cir",".net"):
        raise ValueError("网表须列入仿真输入文件。")
    board_hash=sha256(r.cad.with_suffix(".kicad_pcb"))
    if config.get("board_sha256") and board_hash!=config["board_sha256"]:
        raise ValueError("仿真网表声明的 PCB 与本版不匹配。")
    frozen={inside(r.work,name) for name in config.get("files",[])}
    gaps=[] if config.get("board_sha256") else ["待确认自备网表与本版 PCB 的节点、寄生和模型映射。"]
    for path in frozen:
        if path.suffix.lower() not in (".cir",".lib",".net",".sub",".inc",".mod"):continue
        for line in path.read_text(encoding="utf-8-sig",errors="replace").splitlines():
            inc=re.match(r'''^\s*\.(include|inc|lib)\s+(?:"([^"]+)"|'([^']+)'|(\S+))''',line,re.I)
            if inc:
                name=next(x for x in inc.groups()[1:] if x is not None)
                if inc[1].lower()=="lib" and not Path(name).suffix:continue
                if (path.parent/name).resolve() not in frozen:gaps.append(f"仿真库依赖未冻结　{name}")
    r.native("ltspice", ["-b",deck], "ltspice.log", cwd=deck.parent, timeout=1800)
    log = deck.with_suffix(".log")
    text = read_text_log(log)
    if "Total elapsed time:" not in text or re.search(r"(?im)^\s*(fatal error|error:)",text):
        raise ValueError("LTspice 未完成，请查看原生日志。")
    metrics = {}
    for key, spec in config.get("measures", {}).items():
        name = re.escape(spec["meas"])
        m = re.search(rf"(?im)^{name}:\s*[^=\r\n]+=\s*([-+.\deE]+)(?:\s|$)",text)
        if not m:
            raise ValueError(f"原生日志缺少 .meas 结果 {key}")
        metrics[key] = {"value":numeric(m[1],key),"unit":spec["unit"],"case":spec["case"],
                        "point":spec["point"],"method":"simulation","source":r.rel(log)}
    return stage_result(f"已取得 {len(metrics)} 个原生测量值", [r.rel(deck),r.rel(log)], list(dict.fromkeys(gaps)), metrics=metrics)


def simulate(r):
    if r.profile["template"]=="qr92-r06":
        from product_qr import simulate as qr_simulate
        return qr_simulate(r)
    if not r.buck:
        config = r.profile.get("spice", {})
        if not config.get("deck"):
            return stage_result("此版未绑定仿真网表", gaps=["电气仿真输入待补。"])
        return general_spice(r,config)
    paths = r.work/SPICE/"waveforms"
    paths.mkdir(exist_ok=True)
    cases = r.profile["spice"]["cases"]
    metrics_path = paths/"metrics.json"
    files=[]
    for name in cases:
        deck=paths/(name+".cir")
        r.python("science",SPICE+"/platform_case.py",["prepare",name],log=name+"-prepare.log")
        r.native("ltspice",["-b",deck],name+".log",cwd=paths,timeout=1200)
        r.python("science",SPICE+"/platform_case.py",["reduce",name,*(["keep"] if r.profile["spice"].get("keep_raw") else [])],log=name+"-reduce.log")
        files.extend([r.rel(deck),r.rel(deck.with_suffix(".log"))])
    cases_data = read(metrics_path)
    board_digest=sha256(r.cad.with_suffix(".kicad_pcb"))
    if any(cases_data[name]["board_sha256"] != board_digest for name in cases):
        raise ValueError("波形与本版 PCB 不一致。")
    nominal=cases_data["01_full_load"]
    result_file=r.rel(metrics_path)
    dc_case="48 V DC 输入，额定输出 20 W，稳态"
    def observation(value, unit, condition):
        return {"value":value,"unit":unit,"point":"J2 的 +24 V 对 GND","case":condition,
                "method":"simulation","source":result_file,"window_s":nominal["steady_interval_s"]}
    metrics={"OUT-DC":observation(nominal["steady"]["VOUT"]["mean"],"V",dc_case),
             "OUT-RIPPLE":observation(nominal["VOUT_ripple_20MHz_approx"]["pp"],"Vpp",dc_case+"，20 MHz 带宽")}
    files.extend([result_file,*[r.rel(p) for p in sorted(paths.glob("*.csv"))]])
    comparison={name:{"SW_max_V":case["full_record"]["SW"]["max"],"U1_loss_W":case["steady"]["P_U1"]["mean"],
                      "D1_loss_W":case["steady"]["P_D1"]["mean"],"L1_rms_A":case["steady"]["L1"]["rms"]}
                for name,case in cases_data.items() if name in cases}
    return stage_result(f"已完成 {len(cases)} 组 LTspice 瞬态仿真",files, metrics=metrics,cases=comparison)


def thermal(r):
    if r.profile["template"]=="qr92-r06":
        from product_qr import thermal as qr_thermal
        return qr_thermal(r)
    if not r.buck:
        config=r.profile.get("elmer",{})
        if not config.get("sif"):
            return stage_result("此版未绑定热模型",gaps=["需补热模型、材料和散热边界。"])
        sif=inside(r.work,config["sif"])
        if config["sif"] not in config.get("files",[]) or sif.suffix.lower() != ".sif":
            raise ValueError("Elmer SIF 必须列为工程输入。")
        outputs=[inside(sif.parent,name) for name in config["outputs"]]
        if not outputs or any(p.exists() for p in outputs):
            raise ValueError("Elmer 结果须使用独立于输入的新文件名。")
        r.native("elmer",[sif.name],"elmer.log",cwd=sif.parent,timeout=1800)
        if not outputs or any(not p.is_file() or not p.stat().st_size for p in outputs):
            raise ValueError("Elmer 未产生声明的结果文件。")
        return stage_result("Elmer 求解完成",[r.rel(p) for p in outputs])
    directory=r.work/THERM
    spec=read(directory/"thermal-input.json")
    measured=r.previous("simulation")["cases"]["03_hot_corner"]
    component=read(r.work/CALC/"specification.json")["component_models"]["L1"]
    hot_R=component["DCR_max_20C_ohm"]*(1+component["copper_tempco_per_K"]*(80-20))
    for name,extra in (("warm",.05),("upper",.12)):
        power=spec["loss_scenarios_W"][name]
        for ref,value in (("U1",measured["U1_loss_W"]),("D1",measured["D1_loss_W"]),
                          ("L1",measured["L1_rms_A"]**2*hot_R+extra)):
            power[ref]=max(power[ref],value)
    bound=directory/"thermal-bound.json"
    write(bound,spec)
    geometry=r.work/PAR/"native-copper.json"
    r.python("science",THERM+"/solve_thermal.py",[geometry,bound,"--output",directory],timeout=2700)
    out=directory/"thermal-results.json"
    result=read(out)
    if result["geometry_sha256"]!=sha256(geometry) or result["thermal_input_sha256"]!=sha256(bound):
        raise ValueError("热结果的几何或边界不一致。")
    limit=read(r.work/CALC/"specification.json")["assessment"]["junction_rise_K_max"]
    case=min((row for row in result["temperatures"] if row["scenario"]=="upper_h5"),key=lambda x:x["mesh_mm"])
    rises={ref:judge(case["components"][ref]["rise_K"],high=limit) for ref in ("U1","D1","L1")}
    gaps=[f"{ref} 温升超限" for ref,item in rises.items() if item["state"]=="超限"]
    return stage_result("同版铜形、热态损耗与散热边界已复算",
                        [r.rel(p) for p in (bound,out,directory/"thermal-summary.csv",directory/"upper_h5.png")],
                        gaps,rises_K=rises,ambient_C=result["ambient_C"],scenario=case["scenario"],
                        mesh_mm=case["mesh_mm"],energy_residual_W=case["heat_balance_W"]-case["total_W"])
