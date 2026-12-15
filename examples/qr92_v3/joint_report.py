"""Generate the calculator's standalone HTML and embed both r10 PCB loop scans."""
from pathlib import Path
from unittest.mock import patch
import sys
import shutil
import re
from zipfile import ZipFile
import os
from drive import OUTPUT as REV, INPUT, PLATFORM, read, write, sha as digest, LOCK, check
CAD=REV/'KiCad'
sys.path.insert(0,str(PLATFORM))
from power_joint_fra import panel,PanelShape
sys.path.insert(0,os.environ['POWER_CALCULATOR'])
import joint_simulation_html as html
from report_html_charts import _trace
from html import escape
def main():
    dst=REV/'设计计算';dst.mkdir(parents=True,exist_ok=True)
    info=read(INPUT/'设计计算/运行定位.json')
    folder=Path(os.environ.get('QR92_JOINT',info['directory']))
    check(digest(folder/'joint-record.json')==read(INPUT/'设计计算/联合采用.json')['source_record_sha256'],'joint source record')
    shutil.copyfile(INPUT/'设计计算/qr-92w-r10.json',dst/'qr-92w-r10.json')
    lock=read(LOCK)
    record=read(folder/"joint-record.json");frozen=folder/"01-冻结输入.json"
    src=dst/"qr-92w-r10.json";board=digest(CAD/"QR_Flyback.kicad_pcb")
    if info["board_sha256"]!=board or read(frozen)!=read(src) or record["status"]=="running":raise ValueError("Joint input or status")
    accuracy=record["circuit"]["evidence"]["accuracy"]
    with ZipFile(record["circuit"]["summary"]["path"]) as z:
        devices={}
        for n in z.namelist():
            if "标称负载" in n and n.endswith("design_params.inc"):
                devices[n.split("/")[0]]={k:float(x) for k,x in re.findall(r"(?m)^\.param (C_IN1_C|C_IN2_C|R_SN1|C_SN1)=([\d.eE+\-]+)",z.read(n).decode("utf-8-sig"))}
    assert len(devices)==2
    parts=next(iter(devices.values()))
    assert all(x==parts for x in devices.values()) and parts['C_IN1_C']==parts['C_IN2_C']
    native_note=f"软件通用网表采用两颗 {parts['C_IN1_C']*1e6:g} µF 母线电容与 {parts['R_SN1']/1000:.2f} kΩ / {parts['C_SN1']*1e9:.2f} nF 钳位。"
    write(dst/"通用电路核对.json",dict(board_sha256=board,native_parameters=devices,accuracy=accuracy,
          benchmarks="通用电路实际网表采用两个母线电容和按 Kc 选择的 RCD。实装板独立建立 C22 和 78 kΩ/15 nF。"))
    amp={};boardcurves={}
    for voltage in (252,442):
        for qual in ("full","half"):
            name=f"fra{voltage}-{qual}"+("-refined" if voltage==442 else "");p=REV/"电路仿真"/name
            raw=read(p/"result.json");check(raw["board_sha256"]==board and raw["model_id"]==lock["model_id"],"model")
            boardcurves[voltage,qual]=raw["values"]
    original=html.build_charts;overview=html._overview
    def charts(*args,**kwargs):
        views,links=original(*args,**kwargs)
        for (v,q),cur in boardcurves.items():
            label="主扫" if q=="full" else "半幅"
            for field,name,unit,guide in [("db","增益","dB",(0,"0 dB")),("phase","相位","°",(-135,"45° 裕度对照"))]:
                _trace(views,"r10-"+q+"-"+field,"r10 板级 "+label+" · "+name,"同版板级仿真 · TL431",
                    "Vinmin" if v==252 else "Vinmax",cur["f"],cur[field],axes=("频率 / Hz",name+" / "+unit),
                    log=True,guide=guide,condition=f"{v} V，J2 额定 92 W。V60_PRE 至 R13 串联注入")
        return views,links
    def cover(*args):
        cases={}
        for key,v in (("low",252),("high",442)):
            result=read(REV/"电路仿真"/f"FRA工作点-{v}"/"result.json")
            if result["board_sha256"]!=board:raise ValueError("环路工作点与图板不同。")
            op=result["values"]
            valid=(op["cycles"]==op["confirmed_power_cycles"] and op["fault_peak"]<.5 and op["period_span_pct"]<=5
                   and 2.5<=min(op["COMP_range_V"])<=max(op["COMP_range_V"])<=5.8
                   and boardcurves[v,"full"]["f"][-1]<=op["minimum_switching_frequency_Hz"]/10)
            cases[key]=dict(case=f"{v} V",working_point_valid=valid,full=boardcurves[v,"full"],half=boardcurves[v,"half"])
        data=dict(anchor="r10-board-fra",revision="r10",point="V60_PRE",target_Hz=1000,band_Hz=[900,1100],minimum_pm_deg=45,
                  half_max_dB=1,half_max_deg=8,cases=cases,
                  conditions="252 Vdc 与 442 Vdc，J2 接 39.13 Ω 额定等效负载。闭环下在 V60_PRE 至 R13 上端串联小信号电压，读取 LTspice 时域 FRA。",
                  review="高线采用 25 ms 偏置建立时间的扫频设置。半幅对照按本版实际频点复核。",
                  model="板级采用三端口场解矩阵与 1.20 倍漏感裕量，包含 L6565 功能模型、TL431、光耦、独立 C22、两颗 39 kΩ、15 nF 钳位及实际铜路。扩频结果单列于验证明细，仅作诊断。",
                  provenance=native_note+"板级应力与证据见主报告第 05、06 章。PCB SHA-256　"+board)
        write(dst/"板级环路图式输入.json",data)
        return overview(*args)+panel(data)
    target=dst/"软件联合报告.html"
    with patch.object(html,"_overview",cover),patch.object(html,"build_charts",charts),patch.object(html,"REPORT_TITLE",html.REPORT_TITLE+"（r10）"):
        receipt=html.write_joint_html(target,record,archive_directory=folder)
    shape=PanelShape("r10-board-fra");shape.feed(target.read_text("utf-8-sig"));shape.verify()
    issue="" if record["status"]=="complete" and receipt["circuit_evidence_available"] else "本版联合运行的通用电路阶段未全部完成。板级环路及独立开关电路已单列。"
    write(dst/"联合采用.json",dict(revision="r10",run=info["run"],board_sha256=board,input_sha256=digest(src),html_sha256=digest(target),
           board_model_id=lock["model_id"],native_status=record["status"],native_html_receipt=receipt,outstanding=issue,source_record_sha256=digest(folder/"joint-record.json"),
           board_FRA={f"{v}-{q}":digest(REV/"电路仿真"/(f"fra{v}-{q}"+("-refined" if v==442 else ""))/"result.json") for v,q in boardcurves}))
    for name in ("joint-record.json","r10磁件复核.json"):
        if (folder/name).is_file():shutil.copyfile(folder/name,dst/name)
    print(record["status"],receipt["circuit_evidence_available"],target,flush=True)
if __name__=="__main__":main()
