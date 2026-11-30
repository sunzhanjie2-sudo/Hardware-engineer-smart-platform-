"""Versioned physical captures, external qualification reports and field feedback."""
from __future__ import annotations

import bisect
import csv
import json
import math
from pathlib import Path
import re

from kicad_review import sha256
from product_engine import copy, digest_json, history, inside, judge, numeric, read


def records_snapshot(flow, revision):
    db = flow.db
    db.execute("""CREATE TABLE IF NOT EXISTS product_evidence(
        id INTEGER PRIMARY KEY, revision INTEGER NOT NULL REFERENCES board_revisions(id),
        kind TEXT NOT NULL, identity TEXT NOT NULL, payload TEXT NOT NULL,
        UNIQUE(revision,kind,identity))""")
    items = {"bench": [], "review": [], "feedback": [], "startup": []}
    for kind, payload in db.execute("SELECT kind,payload FROM product_evidence WHERE revision=? ORDER BY id", (revision,)):
        obj = json.loads(payload)
        path = Path(obj["archive"])
        obj["intact"] = path.is_file() and sha256(path) == obj["sha256"]
        items[kind].append(obj)
    for row in flow.acceptance.criteria(revision):
        records=flow.acceptance.results(row["id"])
        result = flow.acceptance.summary(row,records)
        source_records=[]
        for item in records:
            raw=json.loads(item["sources"])
            for f in raw.values():
                p=Path(f["path"])
                f["intact"]=p.is_file() and sha256(p)==f["sha256"]
            source_records.append({"sample":item["sample"],"captured_at":item["captured_at"],"peak_V":item["peak"],
                                   "scope":item["scope_identity"],"files":raw})
        valid=all(f["intact"] for item in source_records for f in item["files"].values())
        items["startup"].append({"point":row["point"], "condition":row["stage"], "upper_V":row["upper_limit"],
                                 "sample_count":result.samples, "peak_V":result.peak, "state":result.status if valid else "证据待核",
                                 "captures":source_records})
    return items


def require_text(obj, *fields):
    for field in fields:
        if not isinstance(obj.get(field), str) or not obj[field].strip():
            raise ValueError(f"请填写 {field}。")


def board_id(flow, revision, supplied):
    if not isinstance(supplied,str) or not re.fullmatch(r"[0-9a-f]{64}",supplied):
        raise ValueError("需要本版 PCB 的 SHA-256。")
    cad = flow.plan(revision)["cad"]
    if cad and sha256(Path(cad).with_suffix(".kicad_pcb")) == supplied:
        return
    for run in history(flow,revision).glob("*/product.json"):
        data = read(run)
        design = data["stages"].get("design",{}).get("result",{})
        if data["profile"]["design"] == "generate" and design.get("board_sha256") == supplied:
            return
    raise ValueError("证据声明的 PCB 与本版图板不匹配。")


def waveform(path, c):
    require_text(c, "time_column", "channel", "raw_unit", "statistic")
    ts, ys = [], []
    with path.open(encoding="utf-8-sig",newline="") as stream:
        rows = csv.DictReader(stream)
        if not rows.fieldnames or len(rows.fieldnames)!=len(set(rows.fieldnames)):
            raise ValueError("波形需要唯一的列表头。")
        if c["time_column"]==c["channel"] or any(k not in rows.fieldnames for k in (c["time_column"],c["channel"])):
            raise ValueError("请选择不同的时间列和测量列。")
        suffix=re.fullmatch(r"CH\d+_(mV|V|A|mA)",c["channel"],re.I)
        if suffix and suffix[1].lower()!=c["raw_unit"].lower():raise ValueError("通道表头与采样值单位不符。")
        for row in rows:
            t = numeric(row[c["time_column"]],"时间（秒）")
            channel = (row[c["channel"]] or "").strip()
            y = None if channel.casefold() in ("","nan") else numeric(channel,"通道值")
            if ts and t<=ts[-1]:
                raise ValueError("波形时间须严格递增。")
            ts.append(t)
            ys.append(y)
    if len(ts)<2:
        raise ValueError("波形至少需要两个采样点。")
    a,b = [numeric(x,"时间窗（秒）") for x in c["window_s"]]
    if not ts[0]<=a<b<=ts[-1]:
        raise ValueError("时间窗超出采样范围。")
    def interpolate(t):
        exact=bisect.bisect_left(ts,t)
        if exact<len(ts) and ts[exact]==t:
            return ys[exact]
        i = min(len(ts)-2,max(0,bisect.bisect_right(ts,t)-1))
        if ys[i] is None or ys[i+1] is None:
            return None
        return ys[i]+(ys[i+1]-ys[i])*(t-ts[i])/(ts[i+1]-ts[i])
    left,right = bisect.bisect_right(ts,a),bisect.bisect_left(ts,b)
    times = [a,*ts[left:right],b]
    vals = [interpolate(a),*ys[left:right],interpolate(b)]
    if any(y is None for y in vals):
        raise ValueError("所选测量时间窗包含缺失采样，请选择连续有效的采集段。")
    method = c["statistic"]
    unit = c["raw_unit"]
    if method == "mean":
        value = math.fsum((y+z)/2*(t-s) for s,t,y,z in zip(times,times[1:],vals,vals[1:]))/(b-a)
    elif method == "pp":
        value,unit = max(vals)-min(vals),unit+"pp"
    elif method in ("min","max"):
        value = (min if method=="min" else max)(vals)
    elif method == "response_s":
        threshold = numeric(c["threshold"],"响应阈值")
        trigger = numeric(c["trigger_s"],"已记录的触发时间")
        if not a<=trigger<b or c.get("edge") not in ("rising","falling"):
            raise ValueError("请给出窗内触发时间和边沿方向。")
        direction = 1 if c["edge"]=="rising" else -1
        value = None
        for t,end,y,z in zip(times,times[1:],vals,vals[1:]):
            if direction*(y-threshold)<0<=direction*(z-threshold):
                crossing = t+(end-t)*(threshold-y)/(z-y)
                if crossing>=trigger:
                    value = crossing-trigger
                    break
        if value is None:
            raise ValueError("在指定触发后的时间窗内未找到响应边沿。")
        unit="s"
    else:
        raise ValueError("统计方法支持 mean、pp、min、max、response_s。")
    return numeric(value,"测量值"), unit, len(ts)


def register(flow, revision, kind, descriptor):
    descriptor = Path(descriptor)
    obj = read(descriptor)
    return register_data(flow,revision,kind,obj,inside(descriptor.parent,obj["source_file"]))


def register_data(flow,revision,kind,obj,source):
    if kind not in ("bench","review","feedback") or obj.get("kind") != kind:
        raise ValueError("记录类型与导入命令不一致。")
    flow.revision(revision)
    board_id(flow,revision,obj.get("board_sha256"))
    require_text(obj,"source_file","recorded_at","operator")
    if not source.is_file() or not source.stat().st_size:
        raise ValueError("缺少波形或报告原件。")
    digest = sha256(source)
    archive = flow.library.root/"产品证据"/digest[:2]/(digest+source.suffix.lower())
    records_snapshot(flow,revision)
    result = {**obj,"sha256":digest,"archive":str(archive),"descriptor_sha256":digest_json(obj)}
    if kind == "bench":
        require_text(obj,"requirement","sample","instrument","probe","point","condition","firmware")
        req = next((r for r in flow.requirements(revision) if r["code"]==obj["requirement"]),None)
        if not req or req["method"]!="measurement" or any(obj[k]!=req[k] for k in ("point","condition")):
            raise ValueError("实测记录的规格、测点或工况与本版实测判据不匹配。")
        bandwidth = re.search(r"(\d+(?:\.\d+)?)\s*(MHz|kHz|Hz)\s*带宽",req["condition"],re.I)
        if bandwidth:
            expected = float(bandwidth[1])*{"mhz":1e6,"khz":1e3,"hz":1}[bandwidth[2].lower()]
            if numeric(obj.get("bandwidth_Hz",0),"测量带宽") != expected:
                raise ValueError("仪器带宽与规格条件不匹配。")
        val,unit,count = waveform(source,obj)
        if unit!=req["unit"]:
            raise ValueError(f"计算结果单位 {unit} 与规格 {req['unit']} 不一致。")
        result.update(value=val,unit=unit,points=count,requirement_sha256=digest_json(req),
                      assessment=judge(val,req["minimum"],req["maximum"]))
    elif kind == "review":
        require_text(obj,"gate","decision","basis")
        if obj["decision"] not in ("accepted","rejected"):
            raise ValueError("工程评审决定使用 accepted 或 rejected。")
    else:
        require_text(obj,"ticket","sample","lot","event","state","description")
        if obj["event"] not in ("first_article","lot","repair","field") or obj["state"] not in ("open","closed"):
            raise ValueError("反馈需要有效的事件类型和开闭状态。")
    if not archive.exists() or sha256(archive)!=digest:
        from uuid import uuid4
        temp = archive.with_name(digest+"-"+uuid4().hex+".tmp")
        copy(source,temp)
        if sha256(temp)!=digest:
            temp.unlink()
            raise ValueError("归档期间原件发生变化。")
        temp.replace(archive)
    with flow.db:
        flow.db.execute("BEGIN IMMEDIATE")
        if kind=="bench":
            replaces=obj.get("replaces_sha256")
            found=False
            if replaces:require_text(obj,"replacement_reason")
            for row in flow.db.execute("SELECT revision,payload FROM product_evidence WHERE kind='bench'"):
                old=json.loads(row["payload"])
                same=row["revision"]==revision and old["sample"]==obj["sample"]
                if old["sha256"]==digest and not same:
                    raise ValueError("同一份采集文件已绑定其他样机或板卡版次。")
                if same and old["requirement"]==obj["requirement"] and old["sha256"]==replaces:
                    found=True
            if replaces and (not found or replaces==digest):raise ValueError("替代记录需引用同版同样机此规格的其他采集。")
        flow.db.execute("INSERT OR IGNORE INTO product_evidence(revision,kind,identity,payload) VALUES(?,?,?,?)",
                        (revision,kind,digest_json(result),json.dumps(result,ensure_ascii=False)))
    return result
