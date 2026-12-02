"""Revision-scoped requirements, task inputs and evidence shared by the GUI and CLI."""
from __future__ import annotations

import json
import math
from pathlib import Path
import re
import shutil

from hub import full_path
from kicad_review import METRICS, current_result, inputs

METHODS = {"measurement": "实物测量", "simulation": "仿真", "calculation": "设计计算",
           "inspection": "工程审查", **{k: f"KiCad · {v}" for k, v in METRICS.items()}}
FIELDS = ("code", "title", "point", "condition", "unit", "minimum", "maximum", "source", "method")
STEPS = ["冻结工程输入", "检测 KiCad", "原理图 ERC", "PCB DRC 与图板一致性", "导出设计 BOM"]


def checked_requirement(item):
    if not isinstance(item, dict):
        raise ValueError("每项规格应是一个 JSON 对象。")
    unknown = set(item) - set(FIELDS)
    if unknown:
        raise ValueError(f"未识别的规格字段：{', '.join(sorted(unknown))}")
    values = {}
    for field in FIELDS:
        value = item.get(field)
        if field in ("minimum", "maximum"):
            if value is None or value == "":
                value = None
            else:
                if isinstance(value, bool):
                    raise ValueError("限值应为有限数值。")
                try:
                    value = float(value)
                except (ValueError, TypeError, OverflowError) as error:
                    raise ValueError("限值应为有限数值。") from error
                if not math.isfinite(value):
                    raise ValueError("限值应为有限数值。")
        elif not isinstance(value, str) or not value.strip():
            raise ValueError(f"规格缺少字段 {field}。")
        else:
            value = value.strip()
        values[field] = value
    low, high = values["minimum"], values["maximum"]
    if low is None and high is None or low is not None and high is not None and low > high:
        raise ValueError("至少需要一个有效限值，且下限应小于或等于上限。")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", values["code"]):
        raise ValueError("需求编号使用字母、数字、点、下划线或连字符，最多 64 位。")
    if values["method"] not in METHODS:
        raise ValueError("请选择已登记的验证方法。")
    if values["method"] in METRICS and values["unit"] != "项":
        raise ValueError("图板计数的单位应为「项」。")
    return values


def range_text(item):
    low, high = item["minimum"], item["maximum"]
    unit = item["unit"]
    if low is None:
        return f"≤ {high:g} {unit}"
    if high is None:
        return f"≥ {low:g} {unit}"
    return f"{low:g} 至 {high:g} {unit}"


def assess(item, latest):
    method = item["method"]
    result = {"state": "待验证", "value": None}
    if method not in METRICS or not latest:
        return result
    if latest["state"] == "stale":
        return {"state": "证据需更新", "value": None}
    if latest["state"] not in ("ok", "review", "findings"):
        return result
    value = latest["metrics"][method]
    covered = latest["coverage"]["erc" if method == "erc" else "drc"]
    out = (item["minimum"] is not None and value < item["minimum"] or
           item["maximum"] is not None and value > item["maximum"])
    state = "超限" if out else "规则待复核" if covered["ignored"] or covered["exclusions"] else "达标"
    return {"state": state, "value": value, "record": latest["record"]}


class Engineering:
    def __init__(self, library, acceptance):
        self.library, self.acceptance = library, acceptance
        self.db = library.db
        self.db.execute("""CREATE TABLE IF NOT EXISTS engineering_cad(
            revision INTEGER PRIMARY KEY REFERENCES board_revisions(id), path TEXT NOT NULL)""")

    def revision(self, revision):
        row = self.db.execute("""
            SELECT b.id, b.code, b.project, p.name AS project_name, p.path AS root
            FROM board_revisions b JOIN projects p ON p.id=b.project WHERE b.id=?
        """, (revision,)).fetchone()
        if not row:
            raise ValueError("请选择已登记的板卡版本。")
        return dict(row)

    def requirements(self, revision):
        return [{key: row[key] for key in FIELDS} for row in self.db.execute(
            "SELECT * FROM board_requirements WHERE revision=? ORDER BY code COLLATE NOCASE", (revision,))]

    def put_requirements(self, revision, items):
        from project_versions import event, now, refresh
        from uuid import uuid4
        info = self.revision(revision)
        values = [checked_requirement(item) for item in items]
        if not values or len({v["code"].casefold() for v in values}) != len(values):
            raise ValueError("请提供至少一项规格，同一批次的编号须唯一。")
        with self.db:
            # Take the SQLite writer lock before reading the previous values.
            if not self.db.in_transaction:
                self.db.execute("BEGIN IMMEDIATE")
            before = {r["code"].casefold(): r for r in self.requirements(revision)}
            for item in values:
                prior = before.get(item["code"].casefold())
                if prior:
                    item["code"] = prior["code"]
            changes = [{"before": before.get(r["code"].casefold()), "after":r} for r in values
                       if before.get(r["code"].casefold()) != r]
            self.db.executemany("""
                INSERT INTO board_requirements(revision,code,title,point,condition,unit,minimum,maximum,source,method)
                VALUES(:revision,:code,:title,:point,:condition,:unit,:minimum,:maximum,:source,:method)
                ON CONFLICT(revision,code) DO UPDATE SET title=excluded.title,point=excluded.point,
                condition=excluded.condition,unit=excluded.unit,minimum=excluded.minimum,maximum=excluded.maximum,
                source=excluded.source,method=excluded.method
            """, [dict(item, revision=revision) for item in values])
            if changes:
                codes = "、".join(c["after"]["code"] for c in changes)
                event(self.db,info["project"],"requirements-"+uuid4().hex,"更新规格",info["code"],
                      "更新规格 " + codes, when=now(), requirements=changes)
        if changes:
            refresh(self.db,info["project"])
        return len(values)

    def bind(self, revision, path):
        info = self.revision(revision)
        path = full_path(path)
        inputs(info["root"], path)
        from project_versions import event, now, refresh
        from kicad_review import sha256
        from uuid import uuid4
        fingerprint = sha256(path.with_suffix(".kicad_pcb"))
        relative = path.relative_to(Path(info["root"]).resolve()).as_posix()
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO engineering_cad VALUES(?,?)", (revision, str(path)))
            last = self.db.execute("SELECT body FROM project_changes WHERE project=? AND identity LIKE ? ORDER BY id DESC LIMIT 1",
                                   (info["project"], f"cad-{revision}-%")).fetchone()
            prior = json.loads(last[0]) if last else {}
            if (relative, fingerprint) != (prior.get("cad"), prior.get("board_sha256")):
                event(self.db, info["project"], f"cad-{revision}-"+uuid4().hex, "绑定图板", info["code"],
                      relative, when=now(), cad=relative, board_sha256=fingerprint)
        refresh(self.db, info["project"])
        if path.stem=="QR_Flyback":
            import product_flow
            from product_qr import TEMPLATE
            if not product_flow.profile_path(self,revision).is_file() and product_flow.profile(self,revision)["template"]==TEMPLATE:
                product_flow.configure(self,revision,product_flow.preset(TEMPLATE))

    def plan(self, revision):
        info = self.revision(revision)
        row = self.db.execute("SELECT path FROM engineering_cad WHERE revision=?", (revision,)).fetchone()
        cad = row[0] if row else None
        registered = [Path(t["path"]) for t in self.library.tools()
                      if Path(t["path"]).name.lower() in ("kicad.exe", "kicad-cli.exe")]
        cli = next((path.with_name("kicad-cli.exe") for path in registered
                    if path.with_name("kicad-cli.exe").is_file()), None)
        if cli is None:
            cli = shutil.which("kicad-cli")
        missing = []
        if not cad:
            missing.append("为本版选择同一工程的 .kicad_pro、原理图和 PCB。")
        else:
            try:
                inputs(info["root"], cad)
            except (ValueError, OSError) as error:
                missing.append(str(error))
        if not cli:
            missing.append("在软件库登记本机 KiCad，或将 kicad-cli 加入 PATH。")
        return {"task": "kicad-review", "revision": info, "cad": cad, "cli": str(cli) if cli else None,
                "steps": STEPS, "missing": missing, "ready": not missing}

    def history(self, info):
        return self.library.root / "流程记录" / str(info["project"]) / str(info["id"])

    def run_arguments(self, revision):
        plan = self.plan(revision)
        if plan["missing"]:
            raise ValueError("\n".join(plan["missing"]))
        info = plan["revision"]
        context = {"project_id": info["project"], "project_name": info["project_name"],
                   "revision_id": info["id"], "revision": info["code"], "requirements": self.requirements(revision)}
        return (info["root"], plan["cad"], plan["cli"], self.history(info), context)

    def status(self, revision):
        plan = self.plan(revision)
        info = plan["revision"]
        records = sorted(self.history(info).glob("*/run.json"), reverse=True)
        latest = None
        if records:
            try:
                latest = current_result(records[0], info["root"], plan["cad"])
            except (OSError, ValueError, TypeError, KeyError) as error:
                latest = {"state": "failed", "record": str(records[0]), "error": f"运行记录无法读取：{error}"}
        requirements = [{**r, "assessment": assess(r, latest)} for r in self.requirements(revision)]
        bench = []
        for item in self.acceptance.criteria(revision):
            summary = self.acceptance.summary(item, self.acceptance.results(item["id"]))
            bench.append({"point": item["point"], "condition": item["stage"], "output": item["output"],
                          "vin_V": item["vin"], "load_A": item["load"], "temperature_C": item["temperature"],
                          "upper_V": item["upper_limit"], "peak_V": summary.peak, "state": summary.status})
        from product_flow import status
        product=status(self,revision)
        v=product["stages"].get("validation",{}).get("result",{})
        if v and product["state"]!="stale":
            assessments={row["requirement"]["code"]:row["assessment"] for row in v["matrix"]}
            for q in requirements:
                a=assessments.get(q["code"])
                if a and q["method"] not in METRICS:q["assessment"]={"value":None,**a}
        release=product["stages"].get("release",{}).get("result",{})
        brief={"state":product["state"],"record":product.get("record"),"production_ready":release.get("production_ready",v.get("production_ready")),
               "summary":("工程评审包已生成，"+str(len(v.get("gaps",[])))+" 项放行条件待关闭" if release and product["state"]=="finished" else ""),
               "validation":v.get("matrix",[])}
        return {"plan": plan, "requirements": requirements, "startup_acceptance": bench,"product":brief,
                "latest": latest, "records": [str(r) for r in records]}
