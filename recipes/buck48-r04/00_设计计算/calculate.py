"""Fixed 48 V synchronous Buck calculation. Uses SI units and Python stdlib.

Pass the extracted output current-path resistance and inductance to make a
separate post-layout result. The switching-loop model stays in LTspice.
"""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def write_json(name, data):
    (ROOT / name).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def point(vin, vout, io, f, inductance, r_series, r_hs, r_ls, cout, esr):
    duty = (vout + io * (r_series + r_ls)) / (vin - io * (r_hs - r_ls))
    ripple_i = (vin - vout - io * (r_series + r_hs)) * duty / (f * inductance)
    i_square = io**2 + ripple_i**2 / 12
    return {
        "duty": duty, "t_on_us": duty / f * 1e6, "t_off_us": (1 - duty) / f * 1e6,
        "I_L_pp_A": ripple_i, "I_L_peak_A": io + ripple_i / 2, "I_L_valley_A": io - ripple_i / 2,
        "I_L_rms_A": math.sqrt(i_square),
        "I_HS_rms_A": math.sqrt(duty * i_square),
        "I_LS_rms_A": math.sqrt((1 - duty) * i_square),
        "I_Cin_bank_rms_A": math.sqrt(duty * i_square - (io * duty)**2),
        "I_Cout_bank_rms_A": ripple_i / math.sqrt(12),
        "Vout_ripple_cap_plus_esr_Vpp": ripple_i * (1 / (8 * f * cout) + esr),
        "P_U1_cond_W": i_square * (duty * r_hs + (1 - duty) * r_ls),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pcb", type=Path, help="PCB file used for extraction, for SHA-256 linkage")
    parser.add_argument("--output-series-ohm", type=float, default=0)
    parser.add_argument("--output-series-henry", type=float, default=0)
    args = parser.parse_args()
    if min(args.output_series_ohm, args.output_series_henry) < 0:
        parser.error("PCB series terms must be nonnegative")
    if not args.pcb and (args.output_series_ohm or args.output_series_henry):
        parser.error("Attach the frozen PCB when using extracted series terms")

    spec = json.loads((ROOT / "specification.json").read_text(encoding="utf-8"))
    req, parts = spec["request"], spec["component_models"]
    chip, choke = parts["U1"], parts["L1"]
    vin, f = req["Vin_dc_V"], req["f_sw_nom_Hz"]
    io = req["Pout_W"] / req["Vout_V"]
    top, bottom = parts["R2"], parts["R3"]
    vout = chip["Vref_nom_V"] * (1 + top["R_ohm"] / bottom["R_ohm"])
    vlo = (1 - chip["Vref_full_range_rel"]) * (1 + top["R_ohm"] * (1 - top["tol_rel"]) / (bottom["R_ohm"] * (1 + bottom["tol_rel"])))
    vhi = (1 + chip["Vref_full_range_rel"]) * (1 + top["R_ohm"] * (1 + top["tol_rel"]) / (bottom["R_ohm"] * (1 - bottom["tol_rel"])))
    caps = parts["C6_C7"]
    cout = 2 * caps["assumed_F_each"] + parts["C8"]["assumed_F"]
    cout_low = 2 * caps["low_screen_F_each"] + parts["C8"]["assumed_F"]
    esr = caps["ESR_ohm_each"] / 2
    hot_dcr = choke["DCR_max_20C_ohm"] * (1 + choke["copper_tempco_per_K"] * 60)
    hot_hs = chip["R_hs_typ_ohm"] * chip["hot_R_multiplier_screen"]
    hot_ls = chip["R_ls_typ_ohm"] * chip["hot_R_multiplier_screen"]
    nom = point(vin, vout, io, f, choke["L_H"] + args.output_series_henry,
                choke["DCR_max_20C_ohm"] + args.output_series_ohm,
                chip["R_hs_typ_ohm"], chip["R_ls_typ_ohm"], cout, esr)
    hot = point(vin, vout, io, f, choke["L_H"] + args.output_series_henry,
                hot_dcr + args.output_series_ohm, hot_hs, hot_ls, cout, esr)
    corners = []
    for f_drive in (160e3, 200e3, 240e3):
        for l_ratio in (0.8, 1.0, 1.2):
            for c_bank in (cout_low, cout):
                l_eff = choke["L_H"] * l_ratio + args.output_series_henry
                trial = point(vin, vout, io, f_drive, l_eff, hot_dcr + args.output_series_ohm,
                              hot_hs, hot_ls, c_bank, esr)
                corners.append({"freq_Hz": f_drive, "L_uH": l_eff * 1e6, "Cout_eff_uF": c_bank * 1e6,
                                "TI_Lmin_for_subharmonic_uH": 0.25 * vout / f_drive * 1e6, **trial})
    corner_file = "corner_post_layout.csv" if args.pcb else "corner_screen.csv"
    with (ROOT / corner_file).open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=corners[0])
        writer.writeheader()
        writer.writerows(corners)
    # Startup sanity check: nominal reference slew plus rated resistive load.
    # Real FPWM minimum-on and protection logic are checked in switching runs.
    i_charge = cout * vout / chip["softstart_typ_s"]
    high_energy_step_dip = (0.8 * io)**2 * choke["L_H"] / (2 * cout_low * (vin - vout))
    result = {
        "scope": "Synchronous CCM full-load approximation, fixed 48 V, average currents for charge balance. No switching edges.",
        "board_sha256": hashlib.sha256(args.pcb.read_bytes()).hexdigest() if args.pcb else None,
        "output_path_series_R_ohm": args.output_series_ohm, "output_path_series_L_H": args.output_series_henry,
        "source_V": vin, "nominal_load_A": io, "rated_load_ohm": req["Vout_V"] / io,
        "feedback": {"target_V": vout, "worst_static_low_V": vlo, "worst_static_high_V": vhi,
                     "coverage": "VREF and resistor initial tolerances only; excludes leakage, TCR mismatch, ripple and PCB drop"},
        "initial": nom, "hot_R_screen": hot,
        "peak_A_over_sensitivity": max(row["I_L_peak_A"] for row in corners),
        "ripple_pp_V_over_sensitivity": max(row["Vout_ripple_cap_plus_esr_Vpp"] for row in corners),
        "min_L_above_TI_subharmonic_uH": min(row["L_uH"] - row["TI_Lmin_for_subharmonic_uH"] for row in corners),
        "Cout_nom_assumed_eff_uF": cout * 1e6, "nominal_soft_start_charge_A": i_charge,
        "instant_max_duty_step_lower_bound_droop_V": high_energy_step_dip,
        "L1_copper_loss_20C_max_R_W": nom["I_L_rms_A"]**2 * choke["DCR_max_20C_ohm"],
        "L1_copper_loss_80C_max_R_W": hot["I_L_rms_A"]**2 * hot_dcr,
        "L1_ac_loss_screen_W": choke["ac_loss_screen_W"],
        "frequency_corners": "160/200/240 kHz are exploration points, not an oscillator spec at 133 kΩ",
        "chip_loss_note": "P_U1_cond_W excludes switching, package, gate drive, bias and reverse recovery. Use measured or switching-model heat source for thermal assessment.",
    }
    write_json("calculation_post_layout.json" if args.pcb else "calculation_initial.json", result)
    if args.pcb:
        return

    def cap(c, r, l):
        return {"C": c, "ESR": r, "ESL": l}

    c1, c23, c4, c8 = (parts[key] for key in ("C1", "C2_C3", "C4", "C8"))
    in_bank = [cap(c1["effective_F"], c1["ESR_ohm"], c1["ESL_H"]),
               *[cap(c23["assumed_F_each"], c23["ESR_ohm_each"], c23["ESL_H_each"])] * 2,
               cap(c4["assumed_F"], c4["ESR_ohm"], c4["ESL_H"])]
    out_bank = [*[cap(caps["assumed_F_each"], caps["ESR_ohm_each"], caps["ESL_H_each"])] * 2,
                cap(c8["assumed_F"], c8["ESR_ohm"], c8["ESL_H"])]
    # This project exposes no external current-sense resistor or COMP pin.
    # Rs is a numerical slope-scale placeholder for the calculator UI.
    # Generic loop, diode stress and losses are not physical for this board.
    proj = {
        "topology": "BUCK", "control_mode": "Peak Current Mode", "controller_type": "type2",
        "V_in": vin, "V_in_min": vin, "V_in_max": vin, "input_voltage_case": "min",
        "V_out": req["Vout_V"], "P_out": req["Pout_W"], "P_out_min": 2.0, "f_sw": f,
        "eta_guess": 1.0, "L": choke["L_H"], "Rs": 0.001, "A_sense": 1.0,
        "Vf": 0.0, "Vf_diode": 0.0, "Qrr": 0.0, "Rds_on": chip["R_hs_typ_ohm"],
        "input_capacitors": in_bank, "output_capacitors": out_bank,
        "inductor_design_enabled": False, "inductor_dcr": choke["DCR_max_20C_ohm"],
        "inductor_rated_current": choke["Irms_40K_A"], "inductor_saturation_current": choke["Isat_10pct_typ_A"],
        "inductor_extra_loss": choke["ac_loss_screen_W"],
        "ripple_target": spec["assessment"]["ripple_Vpp_screen"] / req["Vout_V"],
        "d_in_enable": False, "d_out_enable": False, "ring_margin": 0.0,
        "spice_config": {"niso_profile": 0}, "parasitic_config": {},
    }
    write_json("calculator_power_stage_projection.json", proj)


if __name__ == "__main__":
    main()
