"""Rerun LTspice transient decks and preserve compact audit waveforms.

Usage: python run_cases.py "C:/path/to/LTspice.exe" [case ...]
Dependencies: NumPy, SciPy and Matplotlib. Full RAW is removed after verified reduction
unless --keep-raw is given. Each deck and simulator log are retained.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy.signal import butter, sosfilt

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "waveforms"
BASE = ROOT / "buck_48_24_200k.cir"
TRAPZ = np.trapezoid if hasattr(np, "trapezoid") else np.trapz


def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def raw_contents(path):
    """Open uncompressed non-FastAccess LTspice transient data with strided views."""
    with path.open("rb") as file:
        sample = file.read(32768)
    encoding = "utf-16-le" if sample[1] == 0 else "utf-8"
    text = sample.decode(encoding, errors="replace")
    match = re.search(r"^Binary:\r?\n", text, flags=re.M)
    if not match:
        raise ValueError(f"Binary LTspice RAW header not found in {path.name}.")
    header = text[:match.start()]
    size = len(text[:match.end()].encode(encoding))
    variables = re.findall(r"^\s*\d+\s+(\S+)\s+\S+", header, flags=re.M)
    cols = [v.lower() for v in variables]
    records = int(re.search(r"No. Points:\s*(\d+)", header).group(1))
    if "double" in header.split("Flags: ", 1)[1].splitlines()[0]:
        dtype = np.dtype([("time", "<f8"), ("data", "<f8", len(cols) - 1)])
    else:
        dtype = np.dtype([("time", "<f8"), ("data", "<f4", len(cols) - 1)])
    data = np.memmap(path, dtype=dtype, mode="r", offset=size, shape=(records,))
    return data, cols


def avg_rms(y, t):
    if len(t) < 2:
        raise RuntimeError("No waveform samples in requested interval.")
    dt = t[-1] - t[0]
    return float(TRAPZ(y, t) / dt), float(np.sqrt(TRAPZ(y * y, t) / dt))


def envelope_indices(time, signals, count=1400):
    """Retain source-time bin edges and the sample minima/maxima of each trace."""
    boundaries = np.searchsorted(time, np.linspace(time[0], time[-1], count + 1))
    kept = {len(time) - 1}
    for a, b in zip(boundaries[:-1], boundaries[1:]):
        if b <= a:
            continue
        kept.update((a, b - 1))
        for trace in signals:
            selected = trace[a:b]
            kept.update((a + np.argmin(selected), a + np.argmax(selected)))
    return np.asarray(sorted(kept))


def save_window(stem, time, marker, signals, count=1400):
    selected_time = time[marker]
    selected = {key: trace[marker] for key, trace in signals.items()}
    indices = envelope_indices(selected_time, selected.values(), count)
    with stem.with_suffix(".csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["time_s", *selected])
        writer.writerows(zip(selected_time[indices], *(v[indices] for v in selected.values())))
    return selected_time[indices], {k: v[indices] for k, v in selected.items()}


def plot(stem, t, signals, scales, xlabel="Time / ms", xscale=1000, xoffset=0):
    fig, axes = plt.subplots(len(scales), 1, figsize=(9.4, 2.05 * len(scales)), sharex=True)
    axes = np.atleast_1d(axes)
    for pane, (units, scale, keys) in zip(axes, scales):
        for key in keys:
            pane.plot((t - xoffset) * xscale, signals[key] * scale, label=key, lw=1.18)
        pane.set_ylabel(units)
        pane.grid(alpha=.2)
        pane.legend(ncol=len(keys), fontsize=8, loc="best")
        pane.margins(x=0)
    axes[-1].set_xlabel(xlabel)
    fig.tight_layout()
    fig.savefig(stem.with_suffix(".png"), dpi=150)
    plt.close(fig)


def excursion(t, y, threshold):
    """Describe below-threshold runs with linearly interpolated entrance/exit."""
    inside = y < threshold
    transitions = np.diff(inside.astype(np.int8), prepend=False, append=False)
    starts = np.flatnonzero(transitions == 1)
    stops = np.flatnonzero(transitions == -1)
    if len(starts) == 0:
        return {"count": 0, "longest_s": 0.0, "start_of_longest_s": None}

    def crossing(i):
        if i == 0:
            return t[0]
        if i == len(t):
            return t[-1]
        return t[i - 1] + (t[i] - t[i - 1]) * (threshold - y[i - 1]) / (y[i] - y[i - 1])
    ranges = [(crossing(a), crossing(b)) for a, b in zip(starts, stops)]
    a, b = max(ranges, key=lambda x: x[1] - x[0])
    return {"count": len(ranges), "longest_s": float(b-a), "start_of_longest_s": float(a)}


def metric(y, t):
    avg, rms = avg_rms(y, t)
    imin = int(np.argmin(y))
    imax = int(np.argmax(y))
    return dict(min=float(y[imin]), min_t_s=float(t[imin]), max=float(y[imax]),
                max_t_s=float(t[imax]), mean=avg, rms=rms, pp=float(y[imax] - y[imin]))


def reduce(deck, name, result_dir, full_res_evidence=True):
    raw = deck.with_suffix(".raw")
    log = deck.with_suffix(".log")
    data, columns = raw_contents(raw)
    t = np.asarray(data["time"])

    def read(var):
        return data["data"][:, columns.index(var.lower()) - 1].astype(np.float64)

    def interval(start, end):
        return slice(np.searchsorted(t, start), np.searchsorted(t, end, side="right"))

    overall = {
        "VOUT": read("V(vout_diff)"), "VIN_U1": read("V(vin_diff)"), "SW": read("V(sw_diff)"),
        "BOOT-SW": read("V(boot_diff)"), "L1": read("I(L1)"), "I_OUT": read("I(Vloadmon)"),
        "I_IN": -read("I(Vsrc)"), "I_HS": read("I(Vhs)"), "I_LS": read("I(Vls)"),
        "P_U1": read("V(p_ic)"), "P_IN": read("V(p_in)"), "P_OUT": read("V(p_out)"),
        "P_HS": read("V(p_hs)"), "P_LS": read("V(p_ls)"), "P_R5": read("V(p_rc)"),
        "P_D1": read("V(p_d1)"), "I_D1": read("I(Vd1)"), "VR_D1": read("V(d1_vrev)"),
    }
    st = interval(5.6e-3, 5.95e-3)
    whole = interval(0, t[-1])
    enable = float(re.search(r"\bTEN=([0-9.]+)u\b", deck.read_text(encoding="ascii"))[1]) * 1e-6
    startup = interval(enable, 5.55e-3)
    steady = {key: metric(trace[st], t[st]) for key, trace in overall.items()}
    clock = read("V(q)")[st]
    rise_times = t[st][1:][(clock[1:] > .5) & (clock[:-1] <= .5)]
    full = {key: metric(overall[key][whole], t[whole]) for key in
            ("VIN_U1", "SW", "I_HS", "I_LS", "L1", "I_IN", "I_D1", "VR_D1")}

    for ref in (1, 2, 3, 4, 6, 7, 8):
        steady[f"C{ref}"] = metric(read(f"I(V{ref}Sense)")[st], t[st])
    exceeds = np.flatnonzero(overall["VOUT"][startup] >= 21.6)
    summary = {
        "deck_sha256": checksum(deck),
        "log_sha256": checksum(log),
        "point_count": len(t),
        "last_time_s": float(t[-1]),
        "switching_frequency_Hz": float(1 / np.median(np.diff(rise_times))),
        "steady_interval_s": [5.6e-3, 5.95e-3],
        "startup_interval_s": [enable, 5.55e-3],
        "steady": steady,
        "startup": {key: metric(overall[key][startup], t[startup]) for key in ("VOUT", "SW", "L1", "I_HS", "I_LS")},
        "full_record": full,
        "startup_90pct_time_from_enable_s": float(t[startup][exceeds[0]] - enable) if len(exceeds) else None,
        "sw_negative_0p3V": excursion(t, overall["SW"], -.3),
        "sw_negative_5V": excursion(t, overall["SW"], -5),
        "total_loss_W": steady["P_IN"]["mean"] - steady["P_OUT"]["mean"],
        "efficiency_pct": 100 * steady["P_OUT"]["mean"] / steady["P_IN"]["mean"],
    }
    # Apply an explicit 20 MHz measurement low-pass to a uniform 1-GHz trace,
    # with warm-up excluded. Full-band switching stress always uses the original trace.
    uniform_t = np.arange(5.57e-3, 5.95e-3, 1e-9)
    uniform_v = np.interp(uniform_t, t, overall["VOUT"])
    sos = butter(2, 20e6, fs=1e9, output="sos")
    limited_v = uniform_v[0] + sosfilt(sos, uniform_v - uniform_v[0])
    filtered_range = uniform_t >= 5.6e-3
    summary["VOUT_ripple_20MHz_approx"] = metric(limited_v[filtered_range], uniform_t[filtered_range])
    if name == "02_load_step":
        settings = [("load_increase", .006, .0077, .0059, .006), ("load_decrease", .008, .0097, .0079, .008)]
        for key, start, end, prelo, prehi in settings:
            window = interval(start, end)
            pre = interval(prelo, prehi)
            summary[key] = {
                "vout": metric(overall["VOUT"][window], t[window]),
                "i_load": metric(overall["I_OUT"][window], t[window]),
                "prestep_output_V": avg_rms(overall["VOUT"][pre], t[pre])[0],
            }
    if full_res_evidence:
        if name == "01_full_load":
            stem = result_dir / "startup"
            sig = {key: overall[key] for key in ("VOUT", "I_OUT", "L1", "I_IN", "VIN_U1")}
            saved = save_window(stem, t, interval(0, .006), sig)
            plot(stem, *saved, [("Voltage / V", 1, ("VOUT", "VIN_U1")), ("Current / A", 1, ("I_OUT", "L1", "I_IN"))])
        if name == "02_load_step":
            stem = result_dir / "load_step"
            sig = {key: overall[key] for key in ("VOUT", "I_OUT", "L1")}
            saved = save_window(stem, t, interval(.0055, .0098), sig)
            plot(stem, *saved, [("Voltage / V", 1, ("VOUT",)), ("Current / A", 1, ("I_OUT", "L1"))])
        if name in ("01_full_load", "03_hot_corner", "04_edge_fine"):
            stem = result_dir / f"{name}_cycles"
            sig = {key: overall[key] for key in ("SW", "VIN_U1", "L1", "I_HS", "I_LS")}
            sig["VOUT ripple"] = overall["VOUT"] - steady["VOUT"]["mean"]
            saved = save_window(stem, t, interval(.00576, .00577), sig, count=1100)
            plot(stem, *saved, [("Voltage / V", 1, ("SW", "VIN_U1")), ("Ripple / mV", 1000, ("VOUT ripple",)),
                                ("Current / A", 1, ("L1", "I_HS", "I_LS"))],
                 xlabel="Time in observation window / us", xscale=1e6, xoffset=.00576)
            edge_center = summary["full_record"]["SW"]["min_t_s"]
            stem = result_dir / f"{name}_SW_negative"
            saved = save_window(stem, t, interval(edge_center - 45e-9, edge_center + 85e-9),
                                {key: overall[key] for key in ("SW", "VIN_U1", "I_HS", "I_LS", "I_D1")}, count=2000)
            plot(stem, *saved, [("SW / V", 1, ("SW",)), ("Current / A", 1, ("I_HS", "I_LS", "I_D1"))],
                 xlabel="Time relative to SW minimum / ns", xscale=1e9, xoffset=edge_center)
    return summary


def case_map():
    path = ROOT / "cases.json"
    return json.loads(path.read_text(encoding="utf-8"))


def make_deck(name, assignments):
    base = BASE.read_text(encoding="ascii")
    applied = []
    for key, value in assignments.items():
        base, found = re.subn(rf"(\b{re.escape(key)}=)(?:\{{[^}}]+\}}|[^ \n]+)",
                              lambda m: m.group(1) + str(value), base, count=1)
        if found != 1:
            raise ValueError(f"No default parameter {key}")
        applied.append(f"{key}={value}")
    deck = RESULTS / f"{name}.cir"
    deck.write_text("* CASE: " + "; ".join(applied) + "\n" + base, encoding="ascii")
    return deck


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("ltspice", type=Path)
    cli.add_argument("case", nargs="*")
    cli.add_argument("--keep-raw", action="store_true")
    cli.add_argument("--workers", type=int, default=2)
    args = cli.parse_args()
    if not args.ltspice.is_file():
        raise FileNotFoundError(args.ltspice)
    cases = case_map()
    RESULTS.mkdir(exist_ok=True)
    measures = RESULTS / "metrics.json"
    output = json.loads(measures.read_text()) if measures.exists() and args.case else {}
    selection = args.case or list(cases)
    binding = json.loads((ROOT / "model-provenance.json").read_text(encoding="utf-8"))
    source_pcb = ROOT.parent / "01_KiCad" / "Buck48_24V20W.kicad_pcb"
    if checksum(source_pcb) != binding["board_sha256"] or checksum(BASE) != binding["base_deck_sha256"]:
        raise ValueError("PCB / switching deck does not match the binding. Run build_model.py.")

    def run(deck):
        return subprocess.run([str(args.ltspice.resolve()), "-b", str(deck)], cwd=RESULTS, timeout=300,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=True)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        jobs = []
        for name in selection:
            deck = make_deck(name, cases[name])
            jobs.append((name, deck, pool.submit(run, deck)))
        for name, deck, job in jobs:
            exit_status = job.result()
            finalize(name, deck, exit_status, measures, output, cases, args.keep_raw, binding)


def finalize(name, deck, exit_status, measures, output, cases, keep_raw, binding):
    raw = deck.with_suffix(".raw")
    log = deck.with_suffix(".log")
    log_text = log.read_text(errors="replace") if log.is_file() else ""
    if not raw.is_file() or "Total elapsed time:" not in log_text or "ERROR:" in log_text:
        raise RuntimeError(f"LTspice failed to complete {name}, status {exit_status.returncode}. See {log}")
    summary = reduce(deck, name, RESULTS)
    if summary["last_time_s"] < (9.75e-3 if name == "02_load_step" else 5.95e-3):
        raise RuntimeError(f"LTspice record is too short for {name}.")
    summary["assigned_parameters"] = cases[name]
    summary["board_sha256"] = binding["board_sha256"]
    output[name] = summary
    measures.write_text(json.dumps(output, indent=2, allow_nan=False), encoding="utf-8")
    if not keep_raw:
        raw.unlink()
        deck.with_suffix(".op.raw").unlink(missing_ok=True)
        deck.with_suffix(".db").unlink(missing_ok=True)
    print(f"{name}: VOUT={summary['steady']['VOUT']['mean']:.4f} V, "
          f"SWmax={summary['full_record']['SW']['max']:.3f} V, U1 loss={summary['steady']['P_U1']['mean']:.3f} W",
          flush=True)


if __name__ == "__main__":
    main()

