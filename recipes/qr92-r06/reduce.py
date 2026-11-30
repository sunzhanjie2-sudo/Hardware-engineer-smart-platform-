"""Reduce actual LTspice samples and the native Elmer field in the science runtime."""
import importlib.util
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace

import numpy as np


def module(name, path):
    spec = importlib.util.spec_from_file_location(name,path)
    source = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(source)
    return source


def write(path, data):
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")


def load_dynamics(t, out, edge, folder, envelope):
    import matplotlib.pyplot as plt
    split = np.searchsorted(t,edge)
    ts, ys = t[split:], out[split:]
    bounds = (57.,63.)
    outside = np.flatnonzero((ys<bounds[0])|(ys>bounds[1]))
    recovery = 0. if not len(outside) else None
    if len(outside) and outside[-1]+1<len(ts):
        i = outside[-1]
        threshold = bounds[0] if ys[i]<bounds[0] else bounds[1]
        fraction = (threshold-ys[i])/(ys[i+1]-ys[i])
        recovery = float((ts[i]+fraction*(ts[i+1]-ts[i])-edge)*1e3)
    end_window = ts >= t[-1]-.005
    visible = t >= edge-.005
    x, y = (t[visible]-edge)*1000,out[visible]
    keep = envelope(x,[y],1500)
    fig, ax = plt.subplots(figsize=(9.6,3.3),layout="constrained")
    ax.axhspan(*bounds,color="#e1efe9",label="60 V +/-5% diagnostic band")
    ax.plot(x[keep],y[keep],color="#12685b",lw=1.1,label="Output at J2")
    ax.axvline(0,color="#53667c",ls="--",lw=.8)
    ax.set(xlabel="Time from 10% to 90% load command (ms)",ylabel="Output voltage (V)",xlim=(x[0],x[-1]))
    ax.grid(axis="y",alpha=.2)
    ax.legend(loc="lower right",frameon=False,fontsize=8)
    fig.savefig(folder/"load.png",dpi=145)
    plt.close(fig)
    return {"band_V":bounds,"last_reentry_ms":recovery,"post_ms":float((t[-1]-edge)*1000),
            "last_5ms_range_V":[float(ys[end_window].min()),float(ys[end_window].max())],
            "end_V":float(out[-1]),"minimum_at_ms":float((ts[np.argmin(ys)]-edge)*1000)}


def wave(folder, script, reader, case, stop):
    original = module("qr_project_metrics",script)
    io = module("native_ltspice_reader",reader)
    data, columns = io.raw_contents(folder/"Flyback.raw")
    cols = {name:i-1 for i,name in enumerate(columns) if i}
    raw = SimpleNamespace(time=np.abs(data["time"]),names=cols,
                          trace=lambda key:data["data"][:,cols[key.lower()]])
    if np.any(np.diff(raw.time)<0):raise ValueError("LTspice 时间轴未按升序排列。")
    step = case=="load442"
    args = SimpleNamespace(seconds=float(stop),rcs=.47,rcd_each=13700.,rcd_ratio=1.,rcd_parallel=True,
                           pcb_scale=1.,uvoff=9.5,d3_vendor=True,d3_1200=False,compress=0,
                           step_at=.025 if step else None,step_load=.9 if step else None)
    result = original.metrics(raw,args,252 if case=="cold252" else 442,folder)
    if not result["steady"]:
        raise ValueError("原始波形末段缺少用于统计的开关周期。")
    if step:
        out = raw.trace("v(out60)")-raw.trace("v(sgnd)")
        result["diagnostic"] = load_dynamics(raw.time,out,args.step_at,folder,io.envelope_indices)
    write(folder/"result.json",result)


def field(folder, profile_path, loss_path, output):
    import meshio
    from scipy.spatial import cKDTree
    cfg = json.loads(profile_path.read_text(encoding="utf-8"))
    loss = json.loads(loss_path.read_text(encoding="utf-8"))["cases"]["Vinmax"]["losses_W"]["Q1"]
    sif = (folder/"case.sif").read_text(encoding="ascii")
    body, = re.findall(r'(?m)^Body (\d+)\s*\n\s*Name = "Q1"\s*$',sif)
    mesh = folder.parent/"mesh"
    ids = set()
    with (mesh/"mesh.elements").open() as elements:
        for line in elements:
            row = line.split()
            if row[1]==body:ids.update(map(int,row[3:]))
    points = []
    with (mesh/"mesh.nodes").open() as nodes:
        for line in nodes:
            idx, _, *xyz = line.split()
            if int(idx) in ids:points.append(list(map(float,xyz)))
    if not ids or len(points)!=len(ids):raise ValueError("Elmer 网格缺少 Q1 散热焊盘节点。")
    vtu = meshio.read(folder/"temperature_t0001.vtu")
    distances, ix = cKDTree(vtu.points).query(points)
    if distances.max()>2e-8 or len(set(ix))!=len(points):raise ValueError("温度场与 Q1 网格坐标不匹配。")
    temperature = vtu.point_data["temperature"].ravel()
    ambient = cfg["ambient_C"]
    if not np.isfinite(temperature).all() or temperature.min()<ambient-.05:raise ValueError("温度场含无效量值。")
    pad = float(temperature[ix].max())
    rjc = cfg["parts"]["Q1"]["correction"]["rth_jc_K_W"]
    junction = pad+loss*rjc
    write(output,{"nodes":len(temperature),"pad_nodes":len(ix),"loss_W":loss,"rth_jc_K_W":rjc,
                  "pad_C":pad,"junction_C":junction,"ambient_C":ambient,"rise_K":junction-ambient})


if __name__=="__main__":
    if sys.argv[1]=="wave":
        wave(*map(Path,sys.argv[2:5]),*sys.argv[5:])
    elif sys.argv[1]=="field":
        field(*map(Path,sys.argv[2:]))
