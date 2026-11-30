"""File-level handoff for the DC output, front-end input and scope channel."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime
import hashlib
from html import escape
import json
import math
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from uuid import uuid4


@dataclass(frozen=True)
class Source:
    path: Path
    digest: str


@dataclass(frozen=True)
class Range:
    label: str
    low: float
    high: float


DC_POINTS = {
    "bus_voltage": "VBUS · 全母线 DC+ 对 DC−",
    "upper_bus_voltage": "VBUS_P · 上半母线 DC+ 对 M",
    "lower_bus_voltage": "VBUS_N · 下半母线 M 对 DC−",
    "battery_voltage": "VBAT · 电池 BAT+ 对 BAT−",
    "pv_voltage_1": "VPV1 · 第一路 PV+ 对 PV−",
    "pv_voltage_2": "VPV2 · 第二路 PV+ 对 PV−",
}
PREFIXES = {"": 1, "p": 1e-12, "n": 1e-9, "u": 1e-6, "m": 1e-3,
            "c": 1e-2, "k": 1e3, "M": 1e6, "G": 1e9}


def number(value, label):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"{label}需要有限数值。")
    return float(value)


def quantity(value, label):
    if isinstance(value, dict):
        unit = value.get("u", "")
        if not isinstance(unit, str) or unit not in PREFIXES:
            raise ValueError(f"{label}的单位前缀无法识别。")
        value = number(value.get("v"), label) * PREFIXES[unit]
    return number(value, label)


def read_json(path):
    path = Path(path)
    raw = path.read_bytes()
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, UnicodeError) as error:
        raise ValueError(f"{path.name} 不是有效的 UTF-8 工程 JSON。") from error
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} 的根节点应为工程对象。")
    return Source(path, hashlib.sha256(raw).hexdigest()), data


def power_target(path):
    source, data = read_json(path)
    if "topology" not in data:
        raise ValueError("请选择开关电源设计软件导出的功率级参数 JSON。")
    entry, label = data, "输出 V_out"
    rails = data.get("outputs", [])
    if not isinstance(rails, list):
        raise ValueError("电源工程的输出路配置无效。")
    if rails:
        selected = quantity(data.get("feedback_output", 1), "主反馈路编号")
        if not selected.is_integer() or not 1 <= selected <= len(rails):
            raise ValueError("电源工程的主反馈路编号超出输出数量。")
        entry = rails[int(selected) - 1]
        if not isinstance(entry, dict):
            raise ValueError("主反馈路缺少输出配置。")
        label = f"OUT{int(selected)} 主反馈路"
        if entry.get("name"):
            label += " · " + str(entry["name"])
    # The native design tool inherits V_out for a rail which omits that key.
    target = quantity(entry.get("V_out", data.get("V_out")), "设计目标电压")
    return source, label, target


def sampling_ranges(path):
    source, data = read_json(path)
    if (data.get("format") != "power-sampling-project" or type(data.get("version")) is not int
            or data["version"] not in (1, 2, 3, 4)):
        raise ValueError("请选择采样调理软件保存的 v1–v4 采样工程 JSON。")
    topology = data.get("topology")
    channels = data.get("channels")
    if not isinstance(channels, dict) or not isinstance(topology, str):
        raise ValueError("采样工程缺少拓扑或通道。")
    if topology in ("dc_single", "dc_three", "ac_single", "ac_three"):
        labels = {key: value for key, value in DC_POINTS.items()
                  if not (topology.startswith("ac") and key.startswith("pv_"))
                  and not (topology.endswith("single") and key in ("upper_bus_voltage", "lower_bus_voltage"))}
        if data["version"] == 1 and "voltage" in channels:
            labels = {"voltage": DC_POINTS["bus_voltage"]}
    elif topology in ("pcs", "single", "heric", "pv", "battery"):
        labels = {"voltage": "电池端电压" if topology == "battery" else "直流母线电压"}
    else:
        raise ValueError("当前校核未适配此采样拓扑。")
    spans = {}
    for key, label in labels.items():
        record = channels.get(key)
        if not isinstance(record, dict) or record.get("method") not in ("divider", "differential", "isolated"):
            continue
        values = record.get("values")
        if not isinstance(values, dict):
            continue
        low = number(values.get("input_min"), f"{label}量程下限")
        high = number(values.get("input_max"), f"{label}量程上限")
        if high <= low:
            raise ValueError(f"{label}量程上限应大于下限。")
        spans[key] = Range(label, low, high)
    if not spans:
        raise ValueError("采样工程中没有已保存量程的直流电压测点。")
    return source, spans


def channels_in(header):
    if not header or header[0] != "Time_s" or len(set(header)) != len(header):
        raise ValueError("请选择 ScopeHost 的多通道电压 CSV，首列为 Time_s，通道列如 CH1_V。")
    channels = [name for name in header if re.fullmatch(r"CH[1-9][0-9]*_V", name)]
    if not channels:
        raise ValueError("CSV 中没有 CH1_V 这类以伏特为单位的通道。")
    return channels


def scope_channels(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        return channels_in(next(csv.reader(stream), []))


@dataclass(frozen=True)
class Wave:
    source: Source
    first: float
    last: float
    count: int
    missing: int
    minimum: float
    maximum: float
    mean: float
    peak_time: float


def read_wave(path, channel, cancelled, *, time_column=None):
    path = Path(path)
    digest = hashlib.sha256()
    count = missing = 0
    minimum, maximum, mean = math.inf, -math.inf, 0.0
    first = last = peak_time = None
    with path.open("rb") as raw:
        def lines():
            for index, line in enumerate(raw):
                if index % 2048 == 0 and cancelled():
                    raise InterruptedError("已取消校核。")
                digest.update(line)
                yield line.decode("utf-8-sig" if index == 0 else "utf-8")

        reader = csv.reader(lines())
        header = next(reader, [])
        if time_column is None:
            if channel not in channels_in(header):
                raise ValueError("CSV 中找不到所选通道。请重新选择。")
            time_index = 0
        else:
            if len(set(header)) != len(header) or time_column not in header or channel not in header:
                raise ValueError(f"波形 CSV 需要唯一的 {time_column} 和 {channel} 列。")
            time_index = header.index(time_column)
        column = header.index(channel)
        for row in reader:
            if len(row) != len(header):
                raise ValueError(f"CSV 第 {reader.line_num} 行列数与表头不符。")
            try:
                time, value = float(row[time_index]), float(row[column])
            except ValueError as error:
                raise ValueError(f"CSV 第 {reader.line_num} 行缺少有效时间或电压。") from error
            if not math.isfinite(time) or (last is not None and time <= last):
                raise ValueError(f"CSV 第 {reader.line_num} 行时间无效或未严格递增。")
            if first is None:
                first = time
            last = time
            if math.isnan(value):  # ScopeHost uses NaN outside a channel's aligned sample range.
                missing += 1
                continue
            if not math.isfinite(value):
                raise ValueError(f"CSV 第 {reader.line_num} 行电压溢出。")
            count += 1
            minimum = min(minimum, value)
            if value > maximum:
                maximum, peak_time = value, time
            mean += (value - mean) / count
    if count < 2:
        raise ValueError("所选通道至少需要两个有限的电压样本。")
    return Wave(Source(path, digest.hexdigest()), first, last, count, missing, minimum, maximum, mean, peak_time)


@dataclass(frozen=True)
class Review:
    power: Source
    sampling: Source
    rail: str
    target: float
    span: Range
    wave: Wave
    channel: str
    condition: str

    @property
    def observation(self):
        if self.wave.minimum < self.span.low or self.wave.maximum > self.span.high:
            return "实测样本超出采样声明量程"
        if self.wave.missing:
            return "有效样本在量程内，缺失区间待复核"
        return "实测样本在采样声明量程内"


def evaluate(power, sampling, capture, route, channel, condition, expected=None, cancelled=lambda: False):
    if not condition.strip():
        raise ValueError("请记录工况、实际测点及参考端。")
    psrc, rail, target = power_target(power)
    ssrc, spans = sampling_ranges(sampling)
    if expected and expected != (psrc.digest, ssrc.digest):
        raise ValueError("设计文件自选择后已更新。请重新选择文件以核对最新目标与量程。")
    if route not in spans:
        raise ValueError("请选择采样工程中对应的直流电压测点。")
    wave = read_wave(capture, channel, cancelled)
    return Review(psrc, ssrc, rail, target, spans[route], wave, channel, condition.strip())


def report_html(result, project_name, stamp):
    r, w = result, result.wave
    within = r.span.low <= r.target <= r.span.high
    rows = (
        ("电源目标", f"{r.target:.8g} V · {r.rail}"),
        ("采样输入声明量程", f"{r.span.low:.8g} 至 {r.span.high:.8g} V · {r.span.label}"),
        ("实测样本均值", f"{w.mean:.8g} V"),
        ("均值减目标", f"{w.mean-r.target:+.8g} V"),
        ("实测最小值 / 最大值", f"{w.minimum:.8g} V / {w.maximum:.8g} V"),
        ("实测峰峰值", f"{w.maximum-w.minimum:.8g} V"),
        ("采集区间", f"{w.first:.9g} 至 {w.last:.9g} s · {r.channel}"),
        ("样本", f"{w.count} 个有效，{w.missing} 个缺失"),
    )
    table = "".join(f"<tr><th>{escape(key)}</th><td>{escape(val)}</td></tr>" for key, val in rows)
    evidence = "".join(f"<li>{escape(label)}<br>{escape(str(s.path))}<br><code>SHA-256 {s.digest}</code></li>"
                       for label, s in (("电源工程", r.power), ("采样工程", r.sampling), ("示波器 CSV", w.source)))
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>直流输出电压校核</title>
<style>body{{font:16px/1.65 "Microsoft YaHei",sans-serif;color:#17343e;max-width:840px;margin:44px auto;padding:0 24px}}
h1,h2{{line-height:1.3}} h2{{margin-top:28px;font-size:20px}} .conclusion{{border-left:4px solid #087f74;background:#edf5f4;padding:12px 16px}}
table{{border-collapse:collapse;width:100%}} th,td{{text-align:left;padding:8px 12px;border-bottom:1px solid #d5e1e3}}
th{{background:#f1f5f7;width:34%}} li{{margin-bottom:10px;overflow-wrap:anywhere}} code{{color:#536774;font-size:12px}}</style>
<h1>直流输出电压校核</h1><p>{escape(project_name)} · {escape(stamp)}</p>
<div class="conclusion"><strong>{escape(r.observation)}</strong><br>设计目标{'位于' if within else '超出'}采样声明量程。
本次均值与目标相差 {w.mean-r.target:+.8g} V。</div>
<h2>工况与测点</h2><p>{escape(r.condition)}</p>
<p>比较对象为采样前端输入侧的直流电压，单位为 V。均值按有效样本等权计算。输出精度和纹波合格性需结合产品限值另行判定。</p>
<h2>计算结果</h2><table>{table}</table><h2>输入文件</h2><ul>{evidence}</ul></html>"""


def save_record(library, project, result):
    folder = Path(project["path"])
    if not folder.is_dir():
        raise ValueError("项目目录已移动。请恢复目录后再保存校核记录。")
    records = folder / "平台校核记录"
    records.mkdir(exist_ok=True)
    now = datetime.now().astimezone()
    target = records / f"直流输出_{now:%Y%m%d_%H%M%S}_{uuid4().hex[:8]}.html"
    content = report_html(result, project["name"], now.isoformat(timespec="seconds"))
    with NamedTemporaryFile("w", encoding="utf-8", dir=records, delete=False) as temp:
        draft = Path(temp.name)
        try:
            temp.write(content)
        except BaseException:
            temp.close()
            draft.unlink(missing_ok=True)
            raise
    try:
        os.replace(draft, target)
        try:
            library.associate(project["id"], (("电源设计", result.power.path), ("采样调理", result.sampling.path),
                                              ("波形测量", result.wave.source.path), ("校核记录", target)))
        except Exception:
            target.unlink(missing_ok=True)
            raise
    finally:
        draft.unlink(missing_ok=True)
    return target
