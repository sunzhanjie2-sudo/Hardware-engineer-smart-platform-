"""Local, resumable engineering runs. All native tools operate in a new workspace."""
from __future__ import annotations

import contextlib
import csv
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from uuid import uuid4

from hub import native_environment
from kicad_review import inputs as cad_inputs, sha256, timestamp


RECIPE = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "recipes" / "buck48-r04"
BOARD = "Buck48_24V20W"
BASE_BOARD_SHA = "c610c7fd17f1ea4f04275a7c095d44774944cb872e454e78e3afc8b9bb4e597a"
CAD_DIR = "01_KiCad"
CALC = "00_设计计算"
PAR = "02_PCB_寄生"
SPICE = "03_LTspice"
THERM = "04_热仿真"


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + uuid4().hex[:8] + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    temporary.replace(path)


def csv_file(path, columns, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.writer(stream)
        writer.writerow(columns)
        writer.writerows(rows)


def inside(root, name):
    name = Path(name)
    root = Path(root).resolve()
    target = (root / name).resolve()
    if name.is_absolute() or target == root or not target.is_relative_to(root):
        raise ValueError(f"需要工程内相对路径　{name}")
    return target


def copy(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)


def numeric(val, name, *, positive=False):
    if isinstance(val, bool):
        raise ValueError(f"{name} 需要数值。")
    val = float(val)
    if not math.isfinite(val) or positive and val <= 0:
        raise ValueError(f"{name} 数值无效。")
    return val


def judge(value, low=None, high=None):
    margins = []
    if low is not None:
        margins.append(value - low)
    if high is not None:
        margins.append(high - value)
    margin = min(margins) if margins else None
    return {"value": value, "minimum": low, "maximum": high, "margin": margin,
            "state": "无判据" if margin is None else "达标" if margin >= 0 else "超限"}


def digest_json(obj):
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, allow_nan=False, sort_keys=True,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def tool_paths(library, cli):
    paths = {Path(t["path"]).name.lower(): Path(t["path"]) for t in library.tools()}
    kicad = Path(cli) if cli else None
    calculator=paths.get("switchingpowersupplydesign_v0.exe")
    roots=[library.code_root/"power supply converter control loop",*(calculator.parents if calculator else ())]
    interpreters=(p/".venv-web/Scripts/python.exe" for p in roots)
    sci=(os.environ.get("HWFLOW_SCIENCE_PYTHON") or next((str(p) for p in interpreters if p.is_file()),"")
         or shutil.which("python.exe") or shutil.which("python3") or "")
    elmer = paths.get("elmergui.exe")
    return {"kicad": str(kicad) if kicad else "", "pcb_python": str(kicad.with_name("python.exe")) if kicad else "",
            "footprints": str(kicad.parent.parent / "share/kicad/footprints") if kicad else "",
            "science": str(sci), "ltspice": str(paths.get("ltspice.exe") or shutil.which("LTspice.exe") or ""),
            "elmer": str(elmer.with_name("ElmerSolver.exe")) if elmer else (shutil.which("ElmerSolver.exe") or ""),
            "blender": str(paths.get("blender.exe") or shutil.which("blender") or ""),
            "compiler": os.environ.get("HWFLOW_C_COMPILER") or shutil.which("clang") or shutil.which("gcc") or
                        (str(elmer.with_name("gcc.exe")) if elmer and elmer.with_name("gcc.exe").is_file() else "")}


def recipe_files():
    return sorted(p for p in RECIPE.rglob("*") if p.is_file() and p.suffix in (".py", ".json", ".txt"))


def source_files(info, profile, cad):
    root = Path(info["root"])
    files = {}
    if profile["design"] == "bound":
        if not cad:
            raise ValueError("请先给当前版本绑定 KiCad 工程。")
        files.update(cad_inputs(root, cad))
        board=Path(cad).with_suffix(".kicad_pcb")
        for value in re.findall(r'\(model\s+"([^"]+)"',board.read_text(encoding="utf-8-sig")):
            value=value.replace("$"+"{KIPRJMOD}/","")
            if "$" in value or Path(value).is_absolute():continue
            model=(board.parent/value).resolve()
            if model.is_relative_to(root.resolve()) and model.is_file():
                files[model.relative_to(root.resolve()).as_posix()]=model
    for key in ("spice", "elmer", "firmware", "parts", "mechanical"):
        block = profile.get(key) or {}
        for name in block.get("files", []):
            path = inside(root, name)
            if not path.is_file():
                raise ValueError(f"缺少 {key} 输入　{name}")
            local=path.relative_to(root.resolve()).as_posix()
            if profile["template"]=="buck48-r04" and (RECIPE/local).is_file() and path.suffix.lower()==".py":
                raise ValueError("产品数据不可覆盖工作台的生成与求解程序。")
            files[local] = path
    if profile["template"] == "buck48-r04" and profile["design"] == "bound":
        board = Path(cad).with_suffix(".kicad_pcb")
        if sha256(board) != BASE_BOARD_SHA:
            raise ValueError("本版 PCB 与 BUCK r04 基线不同。可用通用 KiCad 配方绑定本版模型。")
        for name in (CALC+"/specification.json", CAD_DIR+"/circuit.json", PAR+"/ports.json",
                     PAR+"/secondary-ports-clamp.json", THERM+"/thermal-input.json", SPICE+"/screening_template.txt"):
            path = inside(root, name)
            if not path.is_file():
                raise ValueError(f"缺少对应版本的输入　{name}")
            files[name] = path
    if profile["template"] == "qr92-r06":
        from product_qr import sources
        files.update(sources(root.resolve(), cad))
    if name:=profile.get("report_input"):
        from power_report_data import evidence_paths, validate_shape
        from power_workflow import GUIDE
        source=inside(root,name)
        data=read(source)
        validate_shape(read(GUIDE),data)
        for path in (source,*evidence_paths(source.parent,data).values()):
            rel=path.relative_to(root.resolve()).as_posix()
            if profile["template"]=="buck48-r04" and (RECIPE/rel).is_file() and path.suffix.lower()==".py":
                raise ValueError("报告证据不能覆盖工程配方。")
            files[rel]=path
    return files


def history(flow, revision):
    info = flow.revision(revision)
    return flow.library.root / "产品流程" / str(info["project"]) / str(revision)


@contextlib.contextmanager
def exclusive(path, *, wait=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as f:
        if f.tell() == 0:
            f.write(b"1")
            f.flush()
        f.seek(0)
        if os.name == "nt":
            import msvcrt
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_LOCK if wait else msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise ValueError("该次运行仍在执行。") from exc
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def stage_result(summary, files=(), gaps=(), **data):
    return {"summary": summary, "files": list(files), "gaps": list(gaps), **data}


class Run:
    def __init__(self, folder, data, progress, cancelled):
        self.folder, self.data = folder, data
        self.work = folder / "work"
        self.profile = data["profile"]
        self.buck = self.profile["template"] == "buck48-r04"
        self.progress, self.cancelled = progress, cancelled
        self.stage = ""
        self.cad = self.work / data["cad_relative"]

    def check(self):
        if self.cancelled():
            raise InterruptedError("已取消产品流程。")

    def native(self, tool, args, log, *, cwd=None, allowed=(0,), timeout=420):
        self.check()
        application = self.data["tools"].get(tool, "")
        if not application or not Path(application).is_file():
            raise ValueError(f"本机缺少工具 {tool}，请检查工具路径。")
        logfile = inside(self.folder, "logs/" + log)
        logfile.parent.mkdir(exist_ok=True)
        if logfile.is_file():
            previous=logfile.with_name(logfile.stem+"-"+uuid4().hex[:8]+logfile.suffix)
            logfile.replace(previous)
            for cmd in self.data["commands"]:
                if cmd["log"]==self.rel(logfile):cmd["log"]=self.rel(previous)
        cmd = [str(application), *map(str, args)]
        self.progress(self.stage + " · " + log)
        entry = {"stage": self.stage, "argv": cmd, "log": "logs/" + log, "started": timestamp()}
        self.data["commands"].append(entry)
        self.save()
        with logfile.open("wb") as output, native_environment():
            env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1",
                       MPLBACKEND="Agg", MPLCONFIGDIR=str(self.folder / ".mpl"), OPENBLAS_NUM_THREADS="1")
            if tool in ("compiler","elmer"):
                env["PATH"]=str(Path(application).parent)+os.pathsep+env.get("PATH","")
            if tool=="elmer":
                env.update(ELMER_HOME=str(Path(application).parent.parent),OMP_NUM_THREADS="1")
            env.pop("PYTHONPATH", None)
            proc = subprocess.Popen(cmd, cwd=cwd or self.work, stdout=output, stderr=subprocess.STDOUT,
                                    env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        end = time.monotonic() + timeout
        try:
            while proc.poll() is None:
                self.check()
                if time.monotonic() >= end:
                    raise TimeoutError(f"工具超时，见 {log}。")
                time.sleep(.12)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            entry.update(exit_code=proc.returncode, ended=timestamp())
            self.save()
        if proc.returncode not in allowed:
            tail = logfile.read_bytes()[-1700:].decode("utf-8", "replace").strip()
            raise RuntimeError(f"{log} 退出码 {proc.returncode}\n{tail}")
        return proc.returncode

    def python(self, tool, relative, args=(), **kwargs):
        log = kwargs.pop("log", Path(relative).stem + ".log")
        return self.native(tool, ["-B", "-X", "utf8", self.work / relative, *args], log, **kwargs)

    def rel(self, path):
        return Path(path).relative_to(self.folder).as_posix()

    def output(self, name, obj):
        path = inside(self.folder, name)
        write(path, obj)
        return name

    def previous(self, name):
        return self.data["stages"][name]["result"]

    def save(self):
        write(self.folder / "product.json", self.data)


def run_id():
    return datetime.now().strftime("%Y%m%d-%H%M%S-%f-") + uuid4().hex[:8]
