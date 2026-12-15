"""Portable input contract and evidence-based decisions for power report V1."""
from __future__ import annotations

import hashlib
import math

import fastjsonschema

from product_engine import inside


def obj(fields, required=()):
    return {"type": "object", "properties": fields, "additionalProperties": False, "required": list(required)}


def array(items):
    return {"type": "array", "items": items}


def options(values):
    return {"type": "string", "enum": list(values)}


def schema(guide):
    text = {"type": "string"}
    name = {"type": "string", "minLength": 1, "pattern": r"\S"}
    digest = {"type": "string", "pattern": "^[a-fA-F0-9]{64}$"}
    number = {"type": "number"}
    bound = {"type": ["number", "null"]}
    value = {"anyOf": [bound, text, {"type": "boolean"}, {**array(number), "minItems": 2, "maxItems": 2}]}
    contract = guide["report_format"]
    chapters = {p["id"]: p for p in guide["report_sections"]}
    record = obj({"path": name, "sha256": digest}, ["path", "sha256"])
    fig = obj({"evidence": name, "case": name, "caption": name, "source": name, "coordinates": text},
              ["evidence", "case", "caption", "source"])
    content = {}
    for key, part in chapters.items():
        row = {**array({"type": ["string", "number"]}), "minItems": len(part["columns"]), "maxItems": len(part["columns"])}
        content[key] = obj({"summary": text, "conditions": text, "rows": array(row), "missing": text,
                            "not_applicable": text, "evidence": array(name), "figures": obj({k: fig for k in part["figures"]})})
        if key=="heat":
            content[key]["properties"]["hotspot_section"]=obj({"image":name,"caption":name,"method":name,"component":options(("transformer","inductor"))},["image","caption","method"])
    waive = obj({"board_sha256": digest, "revision": name, "authority": name, "date": name, "reason": name,
                 "check_id": name, "case":name, "level":options(contract["statistics"]), "evidence_sha256": digest},
                ["board_sha256","revision","authority","date","reason","check_id","case","level","evidence_sha256"])
    check = obj({"id": name, "section": options(chapters), "item": name, "case": name, "level": options(contract["statistics"]),
                 "use": options(contract["purpose"]), "point": text, "window": text, "unit": text, "source": text,
                 "minimum": bound, "maximum": bound, "include_min": {"type":"boolean"}, "include_max": {"type":"boolean"},
                 "expected": {"type":["string","boolean"]}, "value": value, "plot_metric": text, "evidence": text, "next": text,
                 "not_applicable": name, "waiver": waive}, ["id","section","item","case","level","use"])
    joint = obj({"html": name, "input": name, "run": name, "revision": name, "board_sha256": digest,
                 "fra_evidence": text, "fra_anchor": text,"receipt":text}, ["html","input","run","revision","board_sha256"])
    versions = [contract["version"], *contract.get("compatible_inputs", [])]
    fields = {"schema": {"const":contract["schema"]}, "template_version":options(versions),
              "project":text, "revision":text, "date":text, "board_sha256": {"anyOf":[digest,{"const":""}]},
              "input":text, "outputs":text, "sections":obj(content), "checks":array(check),
              "evidence":{"type":"object","propertyNames":name,"additionalProperties":record},
              "joint":{"anyOf":[joint,{"type":"null"}]}}
    required = list(fields)
    if guide.get("qualification"):
        fields["workflow_version"]={"const":guide["version"]}
        fields["qualification"]={"anyOf":[obj({"plan":name,"package":name},("plan","package")),{"type":"null"}]}
    if contract.get("figure_profile"):
        fields["figure_inputs"] = {**obj(dict.fromkeys(("design","layout","heat"),name)),
            "description":"第 03、04、08 章的平台绘图输入，各值为已登记的同版 JSON 证据键。各字段与例子见固定图式说明。"}
    fields["pcb_stackup"] = {**name, "description":"第 04 章离线 PCB 层叠模型的 evidence 键，几何导出格式须为 hwflow.pcb-stackup.v1，板卡摘要须与本版一致。"}
    samples = {**array(number), "minItems":2}
    pair = {**samples,"maxItems":2}
    def cases(keys, fields, optional=()):
        case = obj({"evidence":name, "case":name, **fields}, ["evidence","case",*(k for k in fields if k not in optional)])
        return obj(dict.fromkeys(keys,case),keys)
    fields["plots"] = obj({
        "fra":cases(("low","high"),{"frequency_Hz":samples,"gain_dB":samples,"phase_deg":samples,
                                   "injection":name,"verification":name}),
        "electrical":cases(("low","high"),{"time_ms":samples,"bus_V":samples,"output_V":samples,"vcc_V":samples,
                                          "gate_V":samples,"zoom_ms":pair,"first_drive_ms":number,"takeover_ms":number,
                                          "pwm_duty":samples,"command_V":{"type":"number","exclusiveMinimum":0},"point":name},
                                          ("gate_V","takeover_ms","pwm_duty","command_V")),
        "step":cases(("low_up","low_down","high_up","high_down"),{"time_ms":samples,"load":samples,"voltage_V":samples,
                     "load_unit":name,"point":name,"edge_us":{"type":"number","exclusiveMinimum":0},"repetition":name,"band_V":pair},("band_V",))})
    # Choose exactly one event. A DC post-regulator starts with a live control rail.
    for startup in fields["plots"]["properties"]["electrical"]["properties"].values():
        startup["oneOf"] = [
            {"required":["takeover_ms","gate_V"],"not":{"anyOf":[{"required":["command_V"]},{"required":["pwm_duty"]}]}},
            {"required":["command_V","pwm_duty"],"not":{"anyOf":[{"required":["takeover_ms"]},{"required":["gate_V"]}]}}]
    return {"$schema":"http://json-schema.org/draft-07/schema#", "title":"开关电源工程报告数据 V"+contract["version"],
            "description":"evidence 使用相对本 JSON 的路径与文件 SHA-256。各章 rows 的列次序见工作流 report_sections。每个图位引用 evidence 编号。图 8-1a、b 的 coordinates 填同一组板边、原点、方向及刻度。核查 value 支持单值、[最小值,最大值] 或与 expected 比较的离散值。联合 HTML 内的实扫证据以 fra_anchor 指向对应原件章节。",
            **obj(fields,required)}


def blank(guide, context=None):
    context = context or {}
    return {"schema":guide["report_format"]["schema"], "template_version":guide["report_format"]["version"],
            "project":context.get("project_name",""), "revision":context.get("revision_code",""), "date":"",
            "board_sha256":context.get("board_sha256") or "", "input":"", "outputs":"",
            "sections":{p["id"]:{"summary":"","conditions":"","rows":[],"figures":{},"evidence":[],"missing":""}
                        for p in guide["report_sections"]}, "plots":{}, "checks":[], "evidence":{}, "joint":None,
            **({"figure_inputs":{}} if guide["report_format"].get("figure_profile") else {})}


def validate_shape(guide, data):
    import json
    json.dumps(data,allow_nan=False)
    try:
        fastjsonschema.compile(schema(guide), use_default=False)(data)
    except fastjsonschema.JsonSchemaValueException as exc:
        raise ValueError("报告数据格式错误　"+str(exc)) from exc


def evidence_paths(root, data):
    paths = {}
    for key, entry in data["evidence"].items():
        path = inside(root, entry["path"])
        if not path.is_file():
            raise ValueError(f"缺少证据文件　{key}　{entry['path']}")
        with path.open("rb") as file:
            actual = hashlib.file_digest(file, "sha256").hexdigest()
        if actual != entry["sha256"].lower():
            raise ValueError("证据摘要不符　"+key)
        paths[key] = path
    return paths


def number(value):
    return isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value)


def assess(row, data, paths):
    """Use full precision and preserve observed exceedances, including approved waivers."""
    if reason := row.get("not_applicable"):
        if row.get("waiver") or row.get("value") is not None:
            raise ValueError("不适用项同时填写测值或豁免　"+row["id"])
        return "不适用", None, reason
    lo, hi, v = row.get("minimum"), row.get("maximum"), row.get("value")
    expected = row.get("expected")
    if any(x is not None and not number(x) for x in (lo,hi)) or (lo is not None and hi is not None and lo > hi):
        raise ValueError("上下限无效　"+row["id"])
    if expected is not None and (lo is not None or hi is not None):
        raise ValueError("请选择数值范围或离散期望值　"+row["id"])
    ref = row.get("evidence")
    if ref and ref not in paths:
        raise ValueError("核查引用未知证据　"+str(ref))
    detail = row.get("next","")
    meta = all(row.get(k,"").strip() for k in ("point","window","unit","source"))
    margin = None
    if row["use"] != "仅记录" and lo is None and hi is None and expected is None:
        state = "待定限值"
    elif v is None or not ref or not meta:
        state = "待验证"
    elif row["use"] == "仅记录":
        state = "仅记录"
    else:
        if expected is not None:
            passed = type(expected) is type(v) and v == expected
        else:
            low, high = v if isinstance(v,list) else (v,v)
            if not all(number(x) for x in (low,high)) or low > high:
                raise ValueError("核查值或区间无效　"+row["id"])
            margins = []
            if lo is not None:
                margins.append((low-lo,row.get("include_min",True)))
            if hi is not None:
                margins.append((hi-high,row.get("include_max",True)))
            passed = all(delta>0 or (delta==0 and inclusive) for delta,inclusive in margins)
            margin = min(delta for delta,_ in margins)
        state = ("带内" if passed else "带外") if row["use"]=="设计对照" else ("通过" if passed else "超限")
    if waiver := row.get("waiver"):
        if (state!="超限" or waiver["revision"]!=data["revision"] or waiver["board_sha256"]!=data["board_sha256"]
                or (waiver["check_id"],waiver["case"],waiver["level"])!=(row["id"],row["case"],row["level"])
                or waiver["evidence_sha256"]!=data["evidence"][ref]["sha256"]):
            raise ValueError("豁免未绑定同版超限、核查项与证据　"+row["id"])
        detail = "项目豁免　"+" · ".join(waiver[k] for k in ("authority","date","reason"))
    return state, margin, detail


def limits(row):
    if "expected" in row:
        return str(row["expected"])
    parts = []
    for key, inc, yes, no in (("minimum","include_min","≥",">"),("maximum","include_max","≤","<")):
        if row.get(key) is not None:
            parts.append((yes if row.get(inc,True) else no)+str(row[key]))
    return "，".join(parts) or "—"
