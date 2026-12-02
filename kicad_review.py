"""Run KiCad on a project-local snapshot and retain its native evidence."""
from __future__ import annotations

import csv
from datetime import datetime
import hashlib
from html import escape
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from uuid import uuid4

from hub import native_environment

METRICS = {"erc": "ERC 违规", "drc": "DRC 违规", "unconnected": "未连接", "parity": "图板差异"}
STATES = {"unfinished": "执行中或未完成", "ok": "检查通过", "review": "规则待复核",
          "findings": "发现问题", "failed": "执行失败", "cancelled": "已取消", "stale": "证据需更新"}
SHEET = re.compile(r'\(property\s+"Sheet\s*file"\s+"((?:\\.|[^"\\])*)"', re.I)
LIBRARY_URI = re.compile(r'\(uri\s+"((?:\\.|[^"\\])*)"')


def timestamp():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def sha256(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def save_json(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    temp.replace(path)


def inputs(root, cad):
    """Follow sheets and the project library tables, without scanning unrelated board revisions."""
    root, cad = Path(root).resolve(), Path(cad).resolve()
    if cad.suffix.lower() != ".kicad_pro" or not cad.is_relative_to(root):
        raise ValueError("请选择当前项目内的 .kicad_pro 文件。")
    files = {}

    def add(path):
        path = path.resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError(f"工程内缺少输入或引用位于工程之外：{path}")
        files[path.relative_to(root).as_posix()] = path

    def reference(value, parent):
        value = value.replace(r'\"', '"').replace("\\\\", "\\")
        project_var = "${KIPRJMOD}"
        if value.startswith(project_var + "/") or value.startswith(project_var + "\\"):
            value = value[len(project_var) + 1:]
            parent = cad.parent
        if Path(value).is_absolute() or "${" in value:
            raise ValueError(f"该引用需要工程内相对路径或 KiCad 标准库：{value}")
        path = (parent / value).resolve()
        if not path.is_relative_to(root):
            raise ValueError(f"引用超出当前工程：{path}")
        return path

    add(cad)
    add(cad.with_suffix(".kicad_pcb"))
    pending = [cad.with_suffix(".kicad_sch")]
    seen = set()
    while pending:
        sheet = pending.pop()
        if sheet in seen:
            continue
        seen.add(sheet)
        add(sheet)
        for name in SHEET.findall(sheet.read_text(encoding="utf-8-sig")):
            pending.append(reference(name, sheet.parent))
    rules = cad.with_suffix(".kicad_dru")
    if rules.is_file():
        add(rules)
    for name in ("sym-lib-table", "fp-lib-table"):
        table = cad.parent / name
        if not table.is_file():
            continue
        add(table)
        for uri in LIBRARY_URI.findall(table.read_text(encoding="utf-8-sig")):
            if re.match(r"^\$\{KICAD\d+_(SYMBOL|FOOTPRINT)_DIR\}[/\\]", uri):
                continue  # resolved by the installed KiCad whose version is recorded
            lib = reference(uri, cad.parent)
            if lib.is_dir() and lib.suffix.lower() == ".pretty":
                parts = sorted(lib.glob("*.kicad_mod"))
                if not parts:
                    raise ValueError(f"本地封装库没有封装：{lib}")
                for part in parts:
                    add(part)
            else:
                add(lib)
    return files


def findings(report, kind):
    if set(report["included_severities"]) != {"error", "warning", "exclusion"}:
        raise ValueError(f"{kind.upper()} 报告没有包含全部严重级别。")
    if kind == "erc":
        sheets = report["sheets"]
        if not sheets:
            raise ValueError("ERC 报告缺少原理图页。")
        groups = {"erc": [v for sheet in sheets for v in sheet["violations"]]}
    else:
        groups = {"drc": report["violations"], "unconnected": report["unconnected_items"],
                  "parity": report["schematic_parity"]}
    counts, exclusions = {}, 0
    for name, items in groups.items():
        if not isinstance(items, list):
            raise ValueError(f"KiCad 报告字段格式无效：{name}")
        excluded = sum(bool(item.get("excluded")) or item.get("severity") in ("exclusion", "excluded")
                       for item in items)
        counts[name] = len(items) - excluded
        exclusions += excluded
    ignored = [item["key"] for item in report["ignored_checks"]]
    return counts, {"ignored": ignored, "exclusions": exclusions}


def invoke(cli, args, log, cancelled):
    with native_environment(), log.open("wb") as stream:
        child = subprocess.Popen([str(cli), *map(str, args)], cwd=log.parent, stdout=stream,
                                 stderr=subprocess.STDOUT, shell=False,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    deadline = time.monotonic() + 240
    try:
        while child.poll() is None:
            if cancelled():
                raise InterruptedError("用户已取消本次任务。")
            if time.monotonic() > deadline:
                raise TimeoutError("KiCad 单步执行超过 240 秒。")
            time.sleep(.09)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
    return child.returncode


def read_bom(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        if rows.fieldnames != ["Reference", "Value", "Footprint", "Qty", "DNP"]:
            raise ValueError("BOM 缺少约定的位号、数值、封装、数量或 DNP 列。")
        lines = list(rows)
    if any(not row["Reference"] or int(row["Qty"]) < 1 for row in lines):
        raise ValueError("BOM 中的器件位号或数量无效。")
    return {"rows": len(lines), "quantity": sum(int(row["Qty"]) for row in lines),
            "dnp_refs": [row["Reference"] for row in lines if row["DNP"].strip()]}


def review_state(metrics, coverage):
    if any(metrics.values()):
        return "findings"
    if any(v["ignored"] or v["exclusions"] for v in coverage.values()):
        return "review"
    return "ok"


def write_report(folder, data):
    def h(value):
        return escape(str(value))
    rows = "".join(f"<tr><th>{title}</th><td>{data['metrics'].get(key, '—')}</td></tr>"
                   for key, title in METRICS.items())
    limits = "".join(f"<p>{kind.upper()} 忽略 {len(item['ignored'])} 条规则，"
                     f"豁免 {item['exclusions']} 项。{h('、'.join(item['ignored']))}</p>"
                     for kind, item in data["coverage"].items())
    files = {"erc.json": "原生 ERC", "drc.json": "原生 DRC 与图板一致性", "bom.csv": "设计 BOM"}
    links = "　".join(f'<a href="{file}">{title}</a>' for file, title in files.items()
                     if file in data["artifacts"])
    error = f"<p>{h(data['error'])}</p>" if data.get("error") else ""
    bom = data.get("bom", {})
    dnp = "、".join(bom.get("dnp_refs", []))
    bom_note = f"　标记不装的位号为 {h(dnp)}。" if dnp else ""
    body = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>图板审查记录</title>
<style>body{{font:16px/1.6 "Microsoft YaHei",sans-serif;color:#193741;max-width:880px;margin:3em auto;padding:0 1em}}
table{{border-collapse:collapse;width:100%}}td,th{{border-bottom:1px solid #cbdadb;padding:8px;text-align:left}}
th{{background:#edf3f5}}a{{color:#076c66}}h1{{line-height:1.3}}</style>
<h1>{h(data['project_name'])} · {h(data['revision'])}</h1><h2>{h(STATES[data['state']])}</h2>
<p>{h(data['started'])}　KiCad {h(data.get('tool_version', '—'))}　{h(data['cad'])}</p>{error}
<table>{rows}</table><p>设计 BOM 共 {bom.get('rows', '—')} 行。{bom_note}</p>
{limits}<p>{links}</p><p>结果属于本次冻结的图板和启用的规则。样机指标在同版实测记录中判定。</p>
<p><a href="run.json">机器可读记录及输入指纹</a></p></html>"""
    (folder / "report.html").write_text(body, encoding="utf-8")


def run_review(root, cad, cli, history, context, progress=lambda step: None, cancelled=lambda: False):
    root, cad, cli = Path(root).resolve(), Path(cad).resolve(), Path(cli).resolve()
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S-%f-") + uuid4().hex[:8]
    folder = history / run_id
    folder.mkdir(parents=True)
    record = folder / "run.json"
    data = {**context, "schema": "hwflow.kicad-review.v1", "id": run_id, "started": timestamp(),
            "cad": str(cad), "cli": str(cli), "state": "unfinished", "steps": [], "inputs": {},
            "metrics": {}, "coverage": {}, "artifacts": {}}
    save_json(record, data)

    def step(name, args, log, allowed=(0,)):
        if cancelled():
            raise InterruptedError("用户已取消本次任务。")
        data["stage"] = name
        entry = {"stage": name, "arguments": list(map(str, args)), "log": log}
        data["steps"].append(entry)
        save_json(record, data)
        progress(name)
        code = invoke(cli, args, folder / log, cancelled)
        entry["exit_code"] = code
        if code not in allowed:
            raise ValueError(f"{name} 退出码 {code}，见 {log}。")
        return code

    try:
        data["stage"] = "冻结工程输入"
        progress(data["stage"])
        sources = inputs(root, cad)
        for relative, source in sources.items():
            if cancelled():
                raise InterruptedError()
            target = folder / "inputs" / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            data["inputs"][relative] = sha256(target)
        if any(sha256(path) != data["inputs"][name] for name, path in sources.items()):
            raise ValueError("冻结期间工程输入发生变化，请重新运行。")
        frozen = folder / "inputs" / cad.relative_to(root)
        step("检测 KiCad", ["version"], "version.log")
        version_log = (folder / "version.log").read_text(encoding="utf-8-sig", errors="replace")
        version = re.search(r"(?m)^(\d+\.\d+\.\d+[^\r\n]*)\s*$", version_log)
        if not version:
            raise ValueError("无法读取 KiCad CLI 版本，见 version.log。")
        data["tool_version"] = version.group(1).strip()
        for kind, title, command, source in (
            ("erc", "原理图 ERC", ["sch", "erc"], frozen.with_suffix(".kicad_sch")),
            ("drc", "PCB DRC 与图板一致性", ["pcb", "drc", "--schematic-parity", "--refill-zones"],
             frozen.with_suffix(".kicad_pcb")),
        ):
            output = folder / (kind + ".json")
            args = [*command, "--format", "json", "--severity-all", "--exit-code-violations", "-o", output, source]
            code = step(title, args, kind + ".log", (0, 5))
            report = json.loads(output.read_text(encoding="utf-8-sig"))
            if report["source"] != source.name or report["kicad_version"] != data["tool_version"]:
                raise ValueError(f"{kind.upper()} 报告的输入或版本不一致。")
            metrics, coverage = findings(report, kind)
            if code == 5 and not any(metrics.values()) and not coverage["exclusions"]:
                raise ValueError(f"{kind.upper()} 退出码与报告内容不一致，见 {kind}.log。")
            data["metrics"].update(metrics)
            data["coverage"][kind] = coverage
            data["artifacts"][output.name] = sha256(output)
        bom = folder / "bom.csv"
        step("导出设计 BOM", ["sch", "export", "bom", "--fields", "Reference,Value,Footprint,QUANTITY,DNP",
             "--labels", "Reference,Value,Footprint,Qty,DNP", "-o", bom, frozen.with_suffix(".kicad_sch")], "bom.log")
        data["bom"] = read_bom(bom)
        data["artifacts"][bom.name] = sha256(bom)
        data["state"] = review_state(data["metrics"], data["coverage"])
    except (InterruptedError, KeyboardInterrupt):
        data.update(state="cancelled", error="本次任务已取消。")
    except (OSError, ValueError, TypeError, KeyError, csv.Error) as error:
        data.update(state="failed", error=str(error))
    finally:
        data["ended"] = timestamp()
        save_json(record, data)
        write_report(folder, data)
    return record


def current_result(record, root, bound_cad):
    data = json.loads(record.read_text(encoding="utf-8"))
    data["record"] = str(record)
    if data["state"] not in ("ok", "review", "findings"):
        return data
    reason = ""
    try:
        if not bound_cad or Path(data["cad"]).resolve() != Path(bound_cad).resolve():
            reason = "本版绑定的 KiCad 工程已变更。"
        else:
            files = inputs(root, bound_cad)
            if files.keys() != data["inputs"].keys():
                reason = "工程引用的文件集合已变更。"
            else:
                for name, original in files.items():
                    if sha256(original) != data["inputs"][name] or sha256(record.parent / "inputs" / name) != data["inputs"][name]:
                        reason = f"工程输入或快照已变更：{name}"
                        break
        if not reason and set(data["artifacts"]) != {"erc.json", "drc.json", "bom.csv"}:
            reason = "已完成的运行缺少原始结果指纹。"
        if not reason:
            for name, digest in data["artifacts"].items():
                if sha256(record.parent / name) != digest:
                    reason = f"原始结果已变更：{name}"
                    break
        if not reason:
            metrics, coverage = {}, {}
            for kind in ("erc", "drc"):
                native = json.loads((record.parent / (kind + ".json")).read_text(encoding="utf-8-sig"))
                counts, coverage[kind] = findings(native, kind)
                metrics.update(counts)
            bom = read_bom(record.parent / "bom.csv")
            if (metrics != data["metrics"] or coverage != data["coverage"]
                    or review_state(metrics, coverage) != data["state"]
                    or any(bom.get(k) != v for k, v in data["bom"].items())):
                reason = "运行摘要与原生结果不一致。"
    except (ValueError, OSError, KeyError, TypeError, csv.Error) as error:
        reason = str(error)
    if reason:
        data.update(recorded_state=data["state"], state="stale", error=reason)
    return data
