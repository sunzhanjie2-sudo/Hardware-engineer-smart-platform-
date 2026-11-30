"""Bind the independent switching deck to the native PCB extraction."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
PCB = PROJECT / "01_KiCad" / "Buck48_24V20W.kicad_pcb"
EXTRACTION = PROJECT / "02_PCB_寄生" / "parasitics-r04.json"
TEMPLATE = HERE / "screening_template.txt"
BASE = HERE / "buck_48_24_200k.cir"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def literal(x):
    return f"{x:.12g}"


def main():
    data = json.loads(EXTRACTION.read_text(encoding="utf-8-sig"))
    board_sha = digest(PCB)
    if board_sha != data["board_sha256"]:
        raise ValueError("PCB and extraction SHA-256 differ.")
    nom = data["spice_case_nominal_si"]
    loops = data["other_pcb_loops"]
    copper_map = {
        "LVINpcb": "L_hot_vin", "LRETpcb": "L_hot_gnd",
        "LSWpcb": "L_sw", "LOUTpcb": "L_out", "LCREpcb": "L_ret",
        "RVINpcb": "R_hot_vin", "RRETpcb": "R_hot_gnd", "RSWpcb": "R_sw",
        "ROUTpcb": "R_out", "RCREpcb": "R_ret", "CSWpcb": "C_sw_gnd",
    }
    mapped = {dest: nom[source] for dest, source in copper_map.items()}
    secondary = {
        "C2_to_C4": ("LBANK2", "RBANK2"), "C3_to_C4": ("LBANK3", "RBANK3"),
        "DNP_snubber": ("LSNP", "RTRACE_SN"), "D1_clamp": ("LD1PCB", "RD1PCB"),
    }
    for name, (inductance, resistance) in secondary.items():
        path = loops[name]
        mapped[inductance] = path["L_loop_H"]
        mapped[resistance] = sum(path["R_branch_60C_ohm"])
    # Remaining routed J2 resistance not already represented by Lout and Lcog.
    copper_60C = data["direct_output_copper_20C_ohm"] * (1 + 0.00393 * (60 - 20))
    mapped["RJPOS"] = max(0, copper_60C - mapped["ROUTpcb"] - mapped["RCREpcb"])
    mapped["RJRET"] = 1e-6
    text = TEMPLATE.read_text(encoding="ascii")
    for key, value in mapped.items():
        text, replacements = re.subn(rf"(\b{key}=)[^\s]+", rf"\g<1>{literal(value)}", text, count=1)
        if replacements != 1:
            raise ValueError(f"Missing SPICE value {key}")
    BASE.write_text("* PCB SHA-256 " + board_sha + "\n" + text, encoding="ascii")

    upper_scale = data["hot_loop_screening_range_H"][1] / (mapped["LVINpcb"] + mapped["LRETpcb"])
    hot = {
        "LGAIN": 0.8, "CGAIN": 0.625, "RDGAIN": 1.45, "EDGK": 0.8, "COSS_K": 0.75, "TTD": "8n",
        "LVINpcb": literal(mapped["LVINpcb"] * upper_scale),
        "LRETpcb": literal(mapped["LRETpcb"] * upper_scale),
        "LD1PCB": literal(mapped["LD1PCB"] * 1.25),
    }
    cases = {
        "01_full_load": {},
        "02_load_step": {"CASE": 1, "TSTOP": "9.8m"},
        "03_hot_corner": hot,
        "04_edge_fine": {"TMAX": "5n"},
        "05_rc_100p_hot_candidate": {**hot, "RSN": 7.5, "CSN": "100p"},
    }
    (HERE / "cases.json").write_text(json.dumps(cases, indent=2) + "\n", encoding="utf-8")
    binding = {
        "board_sha256": board_sha,
        "extraction_sha256": digest(EXTRACTION),
        "base_deck_sha256": digest(BASE),
        "extraction_to_spice_si": mapped,
        "tested_hot_loop_L_H": data["hot_loop_screening_range_H"][1],
        "package_values_from_native_geometry": False,
        "rc_populated_in_current_bom": False,
    }
    (HERE / "model-provenance.json").write_text(json.dumps(binding, indent=2) + "\n", encoding="utf-8")
    print(board_sha)


if __name__ == "__main__":
    main()


