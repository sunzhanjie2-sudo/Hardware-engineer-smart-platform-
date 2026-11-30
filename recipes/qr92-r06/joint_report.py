"""Invoke the power design software's native joint-report workflow on a frozen unit."""
import argparse
import json
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("calculator", type=Path)
    parser.add_argument("unit", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("elmer", type=Path)
    parser.add_argument("ltspice", type=Path)
    args = parser.parse_args()
    sys.path.insert(0, str(args.calculator.resolve()))
    from joint_simulation import run_joint_simulation
    from simulation_environment import load_environment

    unit = json.loads(args.unit.read_text(encoding="utf-8-sig"))
    environment = load_environment(unit)
    environment.update(elmer_home=str(args.elmer.resolve()), ltspice=str(args.ltspice.resolve()))
    result = run_joint_simulation(unit, output_directory=args.destination, environment=environment,
                                  executable=str(args.ltspice.resolve()), leakage_factor=1.20,
                                  auto_circuit_plan=False,
                                  progress=lambda event: print(event["stage"], event["message"], flush=True))
    manifest = Path(result["directory"])/"joint-record.json"
    record = json.loads(manifest.read_text(encoding="utf-8-sig"))
    print(manifest, record["status"], record.get("error",""), flush=True)
    if not all(Path(result.get(key) or "").is_file() for key in ("report_path","xlsx_path")):
        raise RuntimeError("联合仿真没有生成对应的 Word 和 Excel 原件。")
    if record["status"] not in ("partial","complete"):
        raise RuntimeError(record.get("error","联合仿真未完成"))


if __name__=="__main__":
    main()
