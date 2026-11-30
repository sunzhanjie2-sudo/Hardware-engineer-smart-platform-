"""Retry a failed native magnetic solve and resume the design software's report."""
import argparse
import json
from pathlib import Path
import sys


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def main():
    parser = argparse.ArgumentParser()
    for key in ("calculator", "failed_joint", "destination", "ltspice"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    sys.path.insert(0, str(args.calculator.resolve()))
    from transformer_field_runtime import pipeline, solving
    from joint_simulation import run_joint_simulation

    original = read(args.failed_joint / "joint-record.json")
    source, = args.failed_joint.glob("变压器仿真-*/field-*/*/inputs/project.json")
    config = read(source)
    package = source.parent / "source.zip"
    core, = source.parent.glob("core.*")
    config.update(package_path=str(package.resolve()), output_root=str((args.destination / "场解复核").resolve()))
    config["core"]["path"] = str(core.resolve())
    config["solver"].update(mesh_profile="coarse", timeout_s=3600)
    # Elmer's scalar source-current projection has its own linear solver.
    # Keep its original equation and accuracy while changing the factorization.
    native_sif = solving.sif
    def stable_projection(*values):
        return native_sif(*values).replace("  Fix Input Current Density = True", "  Fix Input Current Density = True\n  Jfix: Linear System Solver = Direct\n  Jfix: Linear System Direct Method = MUMPS")
    solving.sif = stable_projection
    target = pipeline.run(config)
    report = run_joint_simulation(original["prepared_config"], output_directory=args.destination,
                    executable=str(args.ltspice.resolve()), project_file=str(source), auto_circuit_plan=False,
                    resume_field=dict(package=str(package.resolve()), result_directory=str(target.resolve())),
                    progress=lambda e: print(e["stage"],e["message"],flush=True))
    link = {"original_record": str((args.failed_joint / "joint-record.json").resolve()),
            "original_input_id": original["input_id"], "field_result": str(target.resolve()),
            "numerics": "coarse mesh; direct MUMPS Jfix projection; original physics and energy checks"}
    (Path(report["directory"])/"resume-origin.json").write_text(json.dumps(link,ensure_ascii=False,indent=2),encoding="utf-8")
    print(report["status"], report["directory"], flush=True)


if __name__ == "__main__":
    main()
