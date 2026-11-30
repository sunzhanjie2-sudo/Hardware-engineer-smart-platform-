"""Run one audited reduction at a time, leaving native LTspice under the workbench's control."""
from pathlib import Path
import sys
from types import SimpleNamespace
import json

from run_cases import BASE, ROOT, RESULTS, case_map, checksum, finalize, make_deck


def main():
    action, name = sys.argv[1:3]
    binding = json.loads((ROOT / "model-provenance.json").read_text(encoding="utf-8"))
    board = ROOT.parent / "01_KiCad/Buck48_24V20W.kicad_pcb"
    if checksum(board) != binding["board_sha256"] or checksum(BASE) != binding["base_deck_sha256"]:
        raise ValueError("PCB and netlist must match the extraction.")
    cases = case_map()
    RESULTS.mkdir(exist_ok=True)
    if action == "prepare":
        make_deck(name, cases[name])
        return
    if action != "reduce" or name not in cases:
        raise ValueError("Unknown case or action")
    metrics = RESULTS / "metrics.json"
    previous = json.loads(metrics.read_text(encoding="utf-8")) if metrics.is_file() else {}
    finalize(name, RESULTS / (name + ".cir"), SimpleNamespace(returncode=0), metrics, previous, cases,
             len(sys.argv) > 3 and sys.argv[3] == "keep", binding)


if __name__ == "__main__":
    main()
