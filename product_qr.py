"""Board-bound qualification of the L6565 92 W QR flyback, revision r06."""
from pathlib import Path
import math
import re

from kicad_review import sha256
from product_engine import copy, inside, read, stage_result


TEMPLATE = "qr92-r06"
BOARD_HASH = "c1a9522d094eeadf63b959c73bde29ff5b78567bb562bae5100ed35019a10226"
MANIFEST_HASH = "a76034a0127b2e1306faeba29e097919959011f8694f2e3dd05a8eae3407cf3b"
GRID = "thermal/r06-matched-elmer/xy-2.6mm"
CASES = {
    "cold252": "electrical/r06-vendor-252/Vin252",
    "cold442": "electrical/r06-vendor-442/Vin442",
    "load442": "electrical/r06-442-10-to90-warm/Vin442",
}
DECK_FILES = ("Flyback.cir", "analysis.inc", "run.inc", "parts.lib", "qr_core.lib",
              "STB20N95K5_V2.LIB", "STPSC10H12G2Y-TR.LIB", "pcb_parasitics.inc")
PHOTOS = ("layout/pcb-3d.png", "layout/pcb-copper-layout.png", "thermal/r06-matched-elmer/Vinmax_h5.png")
UNLOAD = [f"electrical/r06-step-scale-{scale}/Vin442/result.json" for scale in ("05", "10", "15")]
COLD_CASE = "252 V 与 442 V，20 ms 母线上升，额定电阻负载，零偏置启动"
STEP_CASE = "442 V，热态预偏置，10%→90% 电阻负载，命令后 60 ms"
QPOINT = "Q1 漏极对源极"


def settings():
    return {
        "rails": [{"id":"HV_BUS","voltage_V":252}, {"id":"V60_OUT","parent":"HV_BUS","voltage_V":60,
                   "local_W":92,"capacity_W":92,"basis":"连接器额定负载预算，母线端为理想功率下限"}],
        "interfaces":[{"connector":"J1","pins":{"1":"HV_IN","2":"PGND"},"role":"252–442 V DC 输入"},
                      {"connector":"J2","pins":{"1":"V60_OUT","2":"SGND1"},"role":"60 V / 92 W 输出，D5 后取样"}],
        "firmware":{"kind":"none","reason":"L6565、TL431 和光耦构成模拟闭环，本版无可编程固件。"},
        "qualification":[{"id":"dynamic","title":"定义并验证动态指标","basis":"确认启动最高电压、双向阶跃允许偏差与恢复时间。"},
                         {"id":"winding","title":"T1 绕组热点与绝缘","basis":"记录绕组热点、骨架引脚与绝缘结构，确认成机冷却条件。"},
                         {"id":"system","title":"整机鉴定","basis":"确定适用的 EMC、绝缘及可靠性要求，归档样机与仪器记录。"}]}


def requirements():
    items = []
    def add(code, title, point, condition, unit, maximum, method, source):
        items.append(dict(code=code,title=title,point=point,condition=condition,unit=unit,
                          maximum=maximum,minimum=None,method=method,source=source))
    for key, title in (("erc","原理图 ERC"),("drc","PCB DRC"),("unconnected","未连接"),("parity","图板差异")):
        add("QR-"+key.upper(),title,"r06 原生图板","KiCad 全严重级检查","项",0,key,"r06 图板审查基线")
    for code,title,point,case,limit in (
        ("VDS-COLD","双端冷启动 Q1 峰值",QPOINT,COLD_CASE,807.5),
        ("D3-COLD","双端冷启动 D3 反压","D3 阴极对阳极",COLD_CASE,1020),
        ("VDS-LOAD","高线加载 Q1 峰值",QPOINT,STEP_CASE,807.5)):
        add("QR-"+code,title,point,case,"V",limit,"measurement","r06 电压应力降额线，原生仿真并列展示，样机验收")
    add("QR-Q1-RISE","弱散热 Q1 结温升","Q1 结温对环境","442 V 满载，40 °C，等效换热 5 W/(m²·K)",
        "K",40,"measurement","r06 项目温升筛查线")
    add("QR-T1-RISE","低线 T1 绕组热点温升","T1 绕组热点对环境","252 V 满载，成机热稳态",
        "K",40,"measurement","r06 磁件计算验收表")
    return items


def sources(root, cad):
    base = Path(cad).resolve().parent.parent
    manifest = base/"manifest.json"
    if sha256(Path(cad).with_suffix(".kicad_pcb")) != BOARD_HASH or not manifest.is_file() or sha256(manifest) != MANIFEST_HASH:
        raise ValueError("QR 配方需要已冻结的 L6565 r06 图板和原始项目清单。")
    expected = read(manifest)["files"]
    # KiCad may resave the editable .pro. The ordinary CAD input snapshot freezes
    # its current bytes, and check_cad reports both hashes beside the live DRC.
    names = ["schematic/QR_Flyback.kicad_sch","schematic/QR_Flyback.kicad_dru",
             "layout/board-audit.json","parasitic/ports.json","parasitic/native_copper.py","parasitic/extract.py",
             "parasitic/r06-extracted.json","calculation/r06-hardware/pcb_parasitics.inc",
             "calculation/r06-hardware/qr-92w-smd.json","calculation/r06-fixed-review/acceptance.json",
             "thermal/r06-matched-elmer/results.json","thermal/r06-elmer/results.json",
             "thermal/r06-matched-input/profile.json","thermal/r06-matched-input/losses.json",
             GRID+"/Vinmax_h5/case.sif", "electrical/run_qr_spice.py", *UNLOAD, *PHOTOS]
    names += [GRID+"/mesh/mesh."+s for s in ("header","nodes","elements","boundary")]
    names += [folder+"/"+name for folder in CASES.values() for name in (*DECK_FILES,"result.json")]
    files = {manifest.relative_to(root).as_posix():manifest}
    for name in names:
        path = inside(base,name)
        if not path.is_file() or sha256(path) != expected[name]["sha256"]:
            raise ValueError(f"QR r06 项目输入与原始清单不符　{name}")
        files[path.relative_to(root).as_posix()] = path
    return files


def parasitics(r):
    base = r.cad.parent.parent
    directory = r.folder/"qr"/"copper"
    directory.mkdir(parents=True,exist_ok=True)
    native, extracted = directory/"geometry.json", directory/"loops.json"
    r.native("pcb_python",["-B",base/"parasitic/native_copper.py",r.cad.with_suffix(".kicad_pcb"),native],"qr-geometry.log")
    r.native("science",["-B",base/"parasitic/extract.py",native,base/"parasitic/ports.json",extracted],"qr-loops.log")
    data = read(extracted)
    include = (base/"calculation/r06-hardware/pcb_parasitics.inc").read_text(encoding="ascii")
    if data["board_sha256"] != BOARD_HASH or BOARD_HASH not in include:
        raise ValueError("铜几何与寄生网表的板版不一致。")
    values = dict(re.findall(r"(PCB_\w+)=([\d.eE+-]+)",include))
    for group, item in data["equivalents"].items():
        for k, name in (("inductance_H","L"),("resistance_80_ohm","R")):
            if not math.isclose(item[k], float(values[f"PCB_{group}_{name}"]),rel_tol=1e-6):
                raise ValueError(f"同版重提取结果与 SPICE 不一致　{group}.{name}")
    for group, item in data["foil_overlap"].items():
        if not math.isclose(item["capacitance_F"],float(values[f"PCB_{group}_C"]),rel_tol=1e-6):
            raise ValueError(f"跨层电容重提取值与 SPICE 不一致　{group}")
    return stage_result("已从当前铜层重提取 6 条路径，并核对网表回填值",list(map(r.rel,(native,extracted))),
                        loops=data["equivalents"],board_sha256=BOARD_HASH)


def simulate(r):
    from product_design import read_text_log
    base = r.cad.parent.parent
    files, cases = [], {}
    recipe = r.work/".workbench/reduce.py"
    reader = r.work/".workbench/run_cases.py"
    for key, name in CASES.items():
        source = base/name
        reference = read(source/"result.json")
        if (reference["native_pcb_sha256"] != BOARD_HASH or reference["netlist_sha256"] != sha256(source/"Flyback.cir")
                or reference["pcb_include_sha256"] != sha256(base/"calculation/r06-hardware/pcb_parasitics.inc")):
            raise ValueError("LTspice 源工况与本版不匹配。")
        case = r.folder/"qr"/key
        for file in DECK_FILES:
            copy(source/file,case/file)
        stop = reference["stop_s"]
        if key == "load442":
            stop = .085
            analysis = case/"analysis.inc"
            text, count = re.subn(r"(?m)^\.tran 0 [\d.]+ 0 0$",f".tran 0 {stop} 0 0",analysis.read_text(encoding="ascii"))
            if count != 1: raise ValueError("无法确认原始加载工况的瞬态窗口。")
            analysis.write_text(text,encoding="ascii")
        raw = case/"Flyback.raw"
        raw.unlink(missing_ok=True)  # A retry must read a new solver output.
        r.native("ltspice",["-b",case/"Flyback.cir"],f"qr-{key}.log",cwd=case,timeout=1500)
        native_log = case/"Flyback.log"
        if "Total elapsed time:" not in read_text_log(native_log) or not raw.is_file():
            raise ValueError(f"LTspice 未完成工况 {key}。")
        r.native("science",["-B",recipe,"wave",case,base/"electrical/run_qr_spice.py",reader,key,stop],
                 f"qr-{key}-reduce.log")
        cases[key] = read(case/"result.json")
        files += [r.rel(case/p) for p in (*DECK_FILES,"Flyback.log","result.json","startup.csv","steady.csv","peak_Q1.csv","peak_D3.csv")]
        if key == "load442":files.append(r.rel(case/"load.png"))
        raw.unlink()
    cold = [cases[k]["all_window_stress"] for k in ("cold252","cold442")]
    event = cases["load442"]["load_event"]
    values = {"QR-VDS-COLD":max(v["Q1_VDS_peak_V"] for v in cold),
              "QR-D3-COLD":max(v["D3_reverse_peak_V"] for v in cold),"QR-VDS-LOAD":event["post_vds_peak_V"]}
    metrics = {q["code"]:dict(value=values[q["code"]],point=q["point"],case=q["condition"],unit=q["unit"],
               method="simulation",source="qr/electrical.json") for q in requirements() if q["code"] in values}
    result = {"board_sha256":BOARD_HASH,"operating_points":cases,"metrics":metrics}
    history = [read(base/name) for name in UNLOAD]
    if any(h["native_pcb_sha256"] != BOARD_HASH for h in history):
        raise ValueError("卸载灵敏度记录引用了其他板版。")
    result["unload_archive"] = [{"scale":h["pcb_scale"],**h["load_event"]} for h in history]
    files.append(r.output("qr/electrical.json",result))
    gaps = ["启动过冲、双向负载阶跃允许偏差和恢复时间待产品规格确认。"]
    for k in ("cold252","cold442"):
        s = cases[k]["startup"]
        if s["auxiliary_takeover_s"] is None or s["uvlo_restart_count"] or s["ocp_latch_seen"]:
            gaps.append(k+" 辅助接管或保护状态待修正。")
    return stage_result("LTspice 已重跑双端冷启动及高线加载，阶跃后观察 60 ms",files,gaps,**result)


def thermal(r):
    base = r.cad.parent.parent
    archive = read(base/"thermal/r06-matched-elmer/results.json")
    curve = read(base/"thermal/r06-elmer/results.json")
    if any(d["board_sha256"] != BOARD_HASH for d in (archive,curve)) or archive["losses_sha256"] != sha256(base/"thermal/r06-matched-input/losses.json"):
        raise ValueError("热源或历史 Elmer 场与板版不匹配。")
    # Keep the archived SIF immutable. Its relative Mesh DB resolves to the copied mesh.
    folder = base/GRID/"Vinmax_h5"
    output = folder/"temperature_t0001.vtu"
    output.unlink(missing_ok=True)
    r.native("elmer",["case.sif"],"qr-elmer.log",cwd=folder,timeout=1200)
    if "ELMER SOLVER FINISHED" not in (r.folder/"logs/qr-elmer.log").read_text(encoding="utf-8",errors="replace") or not output.is_file():
        raise ValueError("Elmer 未产生完整的弱散热温度场。")
    geometry = r.folder/"qr"/"weak-cooling.json"
    r.native("science",["-B",r.work/".workbench/reduce.py","field",folder,
                          base/"thermal/r06-matched-input/profile.json",base/"thermal/r06-matched-input/losses.json",geometry],
             "qr-thermal-reduce.log")
    live = read(geometry)
    cases = archive["grids"]["xy-2.6mm"]["cases"]
    limit = 40
    calculated = {v["id"]:v for v in read(base/"calculation/r06-fixed-review/acceptance.json")["rows"]}
    transformer = {k:calculated["temp_rise"]["cases"][k]["calculation"] for k in ("Vinmin","Vinmax")}
    result = {"live":live,"archive":{k:{ref:v["ratings"][ref]["rise_K"] for ref in ("Q1","D1","D3","D5","T1","R21","R26")} for k,v in cases.items()},
              "curve_highline_rise_K":curve["grids"]["xy-2.6mm"]["cases"]["Vinmax_h8"]["ratings"]["Q1"]["rise_K"],
              "winding_budget_K":transformer,"B_T":{k:calculated["B_sat"]["cases"][k]["calculation"] for k in transformer},
              "limit_K":limit,"board_sha256":BOARD_HASH}
    q = next(item for item in requirements() if item["code"]=="QR-Q1-RISE")
    metric = {q["code"]:dict(value=live["rise_K"],point=q["point"],case=q["condition"],unit=q["unit"],method="simulation",source=r.rel(geometry))}
    gaps = ["T1 绕组热点按原热阻预测超限，需确认实物热阻与散热边界。"]
    if live["rise_K"]>limit:gaps.append(f"高线弱散热 Q1 温升 {live['rise_K']:.2f} K，超限 {live['rise_K']-limit:.2f} K。")
    if result["curve_highline_rise_K"]>limit:gaps.append("曲线损耗下基准散热的 Q1 温升预测超限。")
    return stage_result(f"Elmer 已重算 442 V 弱散热，Q1 结温升 {live['rise_K']:.2f} K",
                        [r.rel(output),r.rel(geometry),r.output("qr/thermal.json",result)],gaps,metrics=metric,**result)
