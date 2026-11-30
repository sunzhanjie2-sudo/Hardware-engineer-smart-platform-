"""Read an AutoTestHost startup result and recompute it from the linked samples."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from io import BytesIO
import json
import math
from pathlib import Path
from urllib.parse import unquote, urlsplit
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from voltage_check import Wave, number, read_wave


@dataclass(frozen=True)
class EvidenceFile:
    path: str
    sha256: str
    size: int
    modified_ns: int

    def unchanged(self):
        try:
            stat = Path(self.path).stat()
        except OSError:
            return False
        return (stat.st_size, stat.st_mtime_ns) == (self.size, self.modified_ns)


def file_stamp(path, stat, digest):
    evidence = EvidenceFile(str(path), digest, stat.st_size, stat.st_mtime_ns)
    if not evidence.unchanged():
        raise ValueError(f"读取期间文件已发生变化，请重新选择。\n{path.name}")
    return evidence


def evidence_file(path, cancelled):
    stat = path.stat()
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            if cancelled():
                raise InterruptedError("读取已取消。")
            digest.update(block)
    return file_stamp(path, stat, digest.hexdigest())


@dataclass(frozen=True)
class StartupCase:
    step: int
    stage: str
    output: str
    vin: float
    load: float
    temperature: float
    reported_min: float
    reported_peak: float
    reported_status: str
    csv: Path | None
    png: Path | None
    npz: Path | None

    @property
    def key(self):
        return self.stage, self.output, self.vin, self.load, self.temperature

    @property
    def conditions(self):
        return f"{self.output} · {self.stage} · Vin {self.vin:g} V · {self.load:g} A · {self.temperature:g} °C"


@dataclass(frozen=True)
class AutoTestReport:
    file: EvidenceFile
    cases: tuple[StartupCase, ...]


@dataclass(frozen=True)
class StartupEvidence:
    report: EvidenceFile
    case: StartupCase
    wave: Wave
    files: dict[str, EvidenceFile]
    original_limit: float | None
    captured_at: str
    scope_identity: str


REQUIRED_HEADERS = {"步骤", "测试项", "环温(℃)", "Vin(V)", "通道", "工况", "设定电流(A)",
                    "最小电压(V)", "最大电压(V)", "结果", "波形 CSV"}


def linked_file(cell, report_directory, suffix):
    target = cell.hyperlink.target if cell.hyperlink else cell.value
    if not isinstance(target, str) or not target.strip():
        return None
    path = Path(target.strip())
    if not path.is_absolute():
        url = urlsplit(target.replace("\\", "/"))
        if url.scheme == "file" and not url.netloc:
            path = Path(unquote(url.path).lstrip("/"))
            if not path.is_absolute():
                return None
        elif url.scheme or url.netloc or path.drive:
            return None
        else:
            path = report_directory / path
    if path.drive.startswith("\\\\") or path.suffix.lower() != suffix:
        return None
    return path.resolve()


def read_report(path, cancelled=lambda: False):
    path = Path(path).resolve()
    if path.suffix.lower() != ".xlsx":
        raise ValueError("请选择 AutoTestHost 导出的 XLSX 报告。")
    stat = path.stat()
    if stat.st_size > 20 * 1024 * 1024:
        raise ValueError("该报告超过 20 MB，请选择包含启动工况的原始黑盒报告。")
    raw = path.read_bytes()
    stamp = file_stamp(path, stat, hashlib.sha256(raw).hexdigest())
    try:
        with ZipFile(BytesIO(raw)) as archive:
            if sum(item.file_size for item in archive.infolist()) > 100 * 1024 * 1024:
                raise ValueError("报告解压后过大。")
        # The non-streaming reader exposes hyperlink targets used for the waveforms.
        wb = load_workbook(BytesIO(raw), data_only=True, keep_links=False)
    except (BadZipFile, InvalidFileException) as error:
        raise ValueError("文件不是有效的 XLSX 报告。") from error
    try:
        if "执行汇总" not in wb.sheetnames:
            raise ValueError("请选择实机黑盒测试报告，报告中应有「执行汇总」工作表。")
        sheet = wb["执行汇总"]
        for row in sheet.iter_rows(max_row=20):
            columns = {str(cell.value).strip(): cell.column for cell in row if cell.value is not None}
            if REQUIRED_HEADERS.issubset(columns):
                heading = row[0].row
                break
        else:
            raise ValueError("「执行汇总」缺少工况、实测电压或波形列。")
        cases = []
        for index in range(heading + 1, sheet.max_row + 1):
            if cancelled():
                raise InterruptedError("读取已取消。")

            def value(name):
                return sheet.cell(index, columns[name]).value

            title = str(value("测试项") or "").strip()
            stage = str(value("工况") or "").strip()
            status = str(value("结果") or "").strip().upper()
            if not (title.startswith("启机关机") and stage.endswith("上电") and status in ("PASS", "FAIL")):
                continue
            step = number(value("步骤"), "步骤")
            output = str(value("通道") or "").strip()
            lower = number(value("最小电压(V)"), "报告最小电压")
            upper = number(value("最大电压(V)"), "报告最大电压")
            if step < 1 or step != int(step) or not output or upper < lower:
                raise ValueError(f"「执行汇总」第 {index} 行的工况或电压无效。")
            paths = [linked_file(sheet.cell(index, columns[header]), path.parent, ext) if header in columns else None
                     for header, ext in (("波形 CSV", ".csv"), ("波形 PNG", ".png"), ("波形 NPZ", ".npz"))]
            cases.append(StartupCase(int(step), stage, output, number(value("Vin(V)"), "输入电压"),
                                     number(value("设定电流(A)"), "负载电流"), number(value("环温(℃)"), "环温"),
                                     lower, upper, status, *paths))
    finally:
        wb.close()
    if not cases:
        raise ValueError("报告中没有已执行且带测量结果的上电工况。")
    return AutoTestReport(stamp, tuple(cases))


def read_sidecar(path, case, wave):
    stat = path.stat()
    if stat.st_size > 1_000_000:
        raise ValueError("采集 JSON 超过 1 MB。")
    raw = path.read_bytes()
    data = json.loads(raw.decode("utf-8-sig"))
    stamp = file_stamp(path, stat, hashlib.sha256(raw).hexdigest())
    if not isinstance(data, dict):
        raise ValueError("同名采集 JSON 的格式与 AutoTestHost 波形不符。")
    legacy = "format" not in data and "task" in data and "result" in data
    if not legacy and data.get("format") != "AutoTestWaveform":
        raise ValueError("同名采集 JSON 的格式与 AutoTestHost 波形不符。")
    if not legacy and data.get("sample_count") != wave.count:
        raise ValueError("波形 CSV 的采样点数与采集记录不一致。")
    context = data.get("context") or {}
    if not isinstance(context, dict):
        raise ValueError("采集 JSON 的工况信息无效。")
    task = data.get("task") or context.get("task") or {}
    result = data.get("result") or {}
    if not isinstance(task, dict) or not isinstance(result, dict):
        raise ValueError("采集 JSON 的工况、结果或仪器信息无效。")
    scope = context.get("scope") or result.get("scope") or {}
    if not isinstance(scope, dict):
        raise ValueError("采集 JSON 的仪器信息无效。")
    if task:
        channel = task.get("channel")
        currents = task.get("currents")
        if (type(channel) is not int or not isinstance(currents, list) or not 0 <= channel < len(currents)
                or task.get("kind") != "startup" or task.get("label") != case.stage
                or task.get("vin") != case.vin or task.get("temp") != case.temperature or currents[channel] != case.load):
            raise ValueError("波形采集记录的工况与报告行不一致。")
    if result and (result.get("status") != case.reported_status
                   or abs(number(result.get("vmax"), "采集记录峰值") - wave.maximum) > 1e-4):
        raise ValueError("采集记录中的结果与报告行不一致。")
    limit = task.get("limit_hi")
    original_limit = number(limit, "原测试上限") if limit is not None else None
    return stamp, original_limit, str(scope.get("captured_at") or ""), str(data.get("identity") or "")


def read_startup(report, case, csv_path, cancelled=lambda: False):
    if case not in report.cases:
        raise ValueError("请从所选报告中选择测试工况。")
    current_report = evidence_file(Path(report.file.path), cancelled)
    if current_report.sha256 != report.file.sha256:
        raise ValueError("报告已变化，请重新加载。")
    if not csv_path:
        raise ValueError("未找到该工况的波形 CSV。请选择报告关联的原始文件。")
    csv_path = Path(csv_path).resolve()
    if csv_path.suffix.lower() != ".csv":
        raise ValueError("请选择 AutoTestHost 导出的波形 CSV。")
    if case.csv and csv_path.name.casefold() != case.csv.name.casefold():
        raise ValueError(f"报告关联的波形文件为 {case.csv.name}。请选择同一工况的原始文件。")
    stat = csv_path.stat()
    wave = read_wave(csv_path, "Voltage_V", cancelled, time_column="Time_s")
    if (wave.missing or not math.isclose(wave.minimum, case.reported_min, rel_tol=0, abs_tol=1e-4)
            or not math.isclose(wave.maximum, case.reported_peak, rel_tol=0, abs_tol=1e-4)):
        raise ValueError("波形存在无效样点，或波形极值与该报告行不一致。")
    files = {"CSV": file_stamp(csv_path, stat, wave.source.digest)}
    original_limit, captured_at, identity = None, "", ""
    json_path = csv_path.with_suffix(".json")
    if json_path.is_file():
        files["JSON"], original_limit, captured_at, identity = read_sidecar(json_path, case, wave)
    for kind, linked, suffix in (("NPZ", case.npz, ".npz"), ("PNG", case.png, ".png")):
        path = linked if linked and csv_path == case.csv else csv_path.with_suffix(suffix)
        if path and path.is_file():
            files[kind] = evidence_file(path, cancelled)
    return StartupEvidence(current_report, case, wave, files, original_limit, captured_at, identity)
