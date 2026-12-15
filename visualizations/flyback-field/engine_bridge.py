"""Read the adopted projects and adapt the calculator's event-resolved periodic solution."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import sys
import threading
from functools import lru_cache
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
PLATFORM = HERE.parents[1]
WORKSPACE = PLATFORM.parent
CALCULATOR = Path(os.environ.get("POWER_DESIGN_ROOT", WORKSPACE.parent / "power supply converter control loop"))
if not (CALCULATOR / "qr_coupled.py").is_file():
    raise RuntimeError("找不到开关电源计算器源码，请设置 POWER_DESIGN_ROOT。")
sys.path.insert(0, str(CALCULATOR))
import numpy as np
import coupled_flyback
import qr_coupled
from analysis_workflows import pin_hardware
from design_engine.specification import load_spec
from coupled_flyback import CoupledConvergenceError
from loss_model import compute_design
from power_stage import compute_operating_point
from waveforms import make_waveforms

QR = PLATFORM / "平台数据/工程/92W-QR反激/改版/r09"
PWM = WORKSPACE / "30W-CCM反激-12V辅助供电/改版/r02"
SOLVE_LOCK = threading.RLock()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def project_files(key):
    if key == "qr":
        base = QR / "设计计算"
        return base / "03-电路设计计算快照.json", base / "qr-92w-r09.json"
    if key == "pwm":
        base = PWM / "04_软件联合验证"
        run = read_json(base / "最新运行.json")["folder"]
        return base / run / "03-电路设计计算快照.json", PWM / "01_设计/30W_CCM_12V_AUX_场解回填.json"
    raise ValueError("未识别的工程")


class _RefinedIntervals(coupled_flyback._Circuit):
    """Retry a missed short auxiliary-diode pulse with smaller original RL intervals.

    The native event scan can place both zero crossings in its first search bin.
    Bisection shortens only that search interval. States, roots, currents, charge,
    voltage limits and convergence criteria still belong to the original solver.
    """
    def _phase(self, initial, on, duration, voltage, offset, depth=0):
        try:
            return super()._phase(initial, on, duration, voltage, offset)
        except CoupledConvergenceError as exc:
            if "事件过密" not in str(exc) or depth >= 17:
                raise
        half = duration / 2
        middle, first = self._phase(initial, on, half, voltage, offset, depth + 1)
        end, last = self._phase(middle, on, duration - half, voltage, offset + half, depth + 1)
        return end, first + last


def check_project(spec):
    if spec.get("topology") not in ("QR-FLYBACK", "FLYBACK") or len(spec.get("outputs", [])) != 2:
        raise ValueError("此镜头适配一条主输出和一条辅助绕组的反激工程。")
    if int(spec.get("feedback_output", 1)) != 1 or not spec.get("coupling_config", {}).get("enabled"):
        raise ValueError("需要主路反馈及已启用的绕组耦合矩阵，才能显示每一绕组的独立电流。")


@lru_cache(maxsize=6)
def load_project(pathname, stamp):
    path = Path(pathname)
    raw = read_json(path)
    if "cases" in raw and "spec" in raw:
        check_project(raw["spec"])
        ref = next(c["result"] for c in raw["cases"] if c["id"] == "Vinmin" and not c["error"])
        spec = pin_hardware(raw["spec"], ref)
        sid = raw["snapshot_id"]
    else:
        spec = load_spec(raw)
        check_project(spec)
        initial = dict(copy.deepcopy(spec), V_in=spec.get("V_in_min", spec["V_in"]))
        with SOLVE_LOCK, patch.object(qr_coupled, "_Circuit", _RefinedIntervals), patch.object(coupled_flyback, "_Circuit", _RefinedIntervals):
            spec = pin_hardware(spec, compute_design(initial))
        sid = ""
    return spec, dict(file=path.name, sha256=fingerprint(path), snapshot=sid)


def file_stamp(path):
    st = path.stat()
    return (st.st_mtime_ns, st.st_size)


def operating_inputs(spec, controls):
    p = copy.deepcopy(spec)
    unknown = set(controls) - {"vin", "watts", "volts", "frequency"}
    if unknown:
        raise ValueError("不支持的工况字段 " + ", ".join(sorted(unknown)))
    main = p["outputs"][0]
    initial_power = float(main["P_out"])
    defaults = dict(vin=p["V_in"], watts=initial_power, volts=main["V_out"], frequency=p["f_sw"])
    for key in defaults:
        v = controls.get(key, defaults[key])
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0:
            raise ValueError("工况必须是有限的正数")
        defaults[key] = float(v)
    p["V_in"] = defaults["vin"]
    p["input_voltage_case"] = "max" if p["V_in"] == p.get("V_in_max") else "min"
    main["P_out"], main["V_out"] = defaults["watts"], defaults["volts"]
    main["P_out_min"] = min(main["P_out_min"], main["P_out"])
    p["P_out"] += main["P_out"] - initial_power
    p.update(V_out=main["V_out"], f_sw=defaults["frequency"], P_out_min=min(p["P_out"],p["P_out_min"]))
    return p, defaults


def sample_table(op, wf, hw):
    sol = op["coupled_solution"]
    t = np.asarray(sol["t"])
    period = float(op["Ts"])
    winding = np.asarray(sol["i_winding"])
    matrix = np.asarray(op["coupled_model"]["L"])
    # All winding reference currents enter their dotted ends in the matrix convention.
    energy = .5 * np.einsum("in,ij,jn->n", winding, matrix, winding) * 1e3
    aeff = float(hw["core_geometry"]["Ae"])
    flux = np.asarray(sol["lambda_p"]) / (float(hw["Np"]) * aeff) * 1e3
    values = dict(ip=winding[0], isw=sol["i_sw"], **{"is":winding[1]}, id= winding[1],
                  ia=winding[2], b=flux, vds=sol["v_sw"], iclamp=sol["i_clamp"], energy=energy)
    for name, row in zip(("vp","vs","va"), sol["v_winding"]):
        values[name] = np.asarray(row)
    values["ic"] = winding[1] - float(op["output_ops"][0]["I_out"])
    # Preserve event-sided native samples and extrema. Most of a segment is smooth.
    important = [t[::9], [0., period, op["D"] * period], t[-1:]]
    close = np.flatnonzero(np.diff(t) < period * 1e-7)
    important.extend([t[close], t[close+1]])
    spans = np.array_split(np.arange(len(t)), 28)
    for name in ("ip","is","ia","b","vds","energy","iclamp"):
        v = np.asarray(values[name])
        indices = [part[j] for part in spans for j in (np.argmin(v[part]),np.argmax(v[part]))]
        important.append(t[indices])
    wt = np.r_[wf["t"], period]
    ov = np.r_[wf["vout"], wf["vout"][0]]
    for part in np.array_split(np.arange(len(wt)), 44):
        important.append(wt[part[[np.argmin(ov[part]), np.argmax(ov[part])]]])
    out_t = np.unique(np.clip(np.concatenate(important),0,period))
    series = {key:np.interp(out_t,t,v) for key,v in values.items()}
    series["vo"] = np.interp(out_t,wt,ov)
    # Reduce wire size without moving a switching event to a different phase.
    packed = {k:np.round(v,8).tolist() for k,v in series.items()}
    peaks = {k:float(np.max(np.abs(v))) for k,v in values.items()}
    peaks["vo"] = float(np.max(ov))
    if op["topology"]=="QR-FLYBACK":
        end = (op["T_on"]+op["T_demag"])/period
    elif op["mode"]=="CCM":
        end = 1.
    else:
        active = np.flatnonzero((t>op["D"]*period) & (np.max(np.abs(winding),axis=0)>1e-8))
        end = t[min(int(active[-1])+1,len(t)-1)]/period if len(active) else op["D"]
    return (out_t/period).tolist(), packed, peaks, min(1.,float(end))


def solve(project, controls, project_key, source):
    p, settings = operating_inputs(project, controls)
    with SOLVE_LOCK, patch.object(qr_coupled, "_Circuit", _RefinedIntervals), patch.object(coupled_flyback, "_Circuit", _RefinedIntervals):
        op = compute_operating_point(p)
        if "coupled_solution" not in op:
            raise ValueError("当前工程只给出理想匝比，未解出独立绕组电流。")
        wf = make_waveforms(op, n_cycles=1, n_pts=2048)
    model=op["coupled_model"]
    hw=model["transformer_hardware"]
    t, channels, peaks, end = sample_table(op,wf,hw)
    rails=op["output_ops"]
    return dict(key=project_key, topology=op["topology"], controls=settings, source=source,
        t=t, series=channels, peaks=peaks, period=float(op["Ts"]), duty=float(op["D"]),
        transferEnd=end, mode=op["mode"], frequency=float(op["f_sw"]), valley=model.get("valley_index"),
        core=hw["core"], turns=[int(hw["Np"]),*[int(w["Ns"]) for w in hw["windings"]]],
        area=float(hw["core_geometry"]["Ae"])*1e6, selfUH=float(model["L"][0][0])*1e6,
        leakUH=float(model["L_leak"])*1e6, bus=float(model["input_bus_voltage"]),
        iout=float(rails[0]["I_out"]), aux=float(rails[1]["V_out"]), vout=float(rails[0]["V_out"]),
        auxPower=float(rails[1]["P_out"]), diodeReverse=float(rails[0]["V_d_max"]),
        ripple=float(wf["ripple_pp"])*1e3, dcr=model["R"], bounds=[float(p.get("V_in_min",p["V_in"])),float(p.get("V_in_max",p["V_in"]))],
        energyError=float(model["energy_balance_relative"]), chargeError=float(model["normalized_residual"]),
        qrAuxDynamic=bool(op.get("qr_bias")))


def startup_reference():
    records=[]
    for vin in (252,442):
        folder=QR/"LTspice"/f"cold{vin}"
        data=np.genfromtxt(folder/"startup.csv", delimiter=",",names=True)
        metrics=read_json(folder/"result-r09.json")["values"]
        rows=[]
        for part in np.array_split(np.arange(len(data)),70):
            if len(part):
                rows.extend([part[0],part[np.argmin(data["output_V"][part])],part[np.argmax(data["output_V"][part])],part[-1]])
        subset=data[np.unique(rows)]
        records.append(dict(vin=vin, time=subset["time_s"].tolist(),vo=subset["output_V"].tolist(),peak=metrics["output_V"][1],vds=metrics["VDS_peak_V"],file=f"LTspice/cold{vin}/startup.csv"))
    return records
