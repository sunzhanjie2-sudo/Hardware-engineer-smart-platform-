"""Run the design application's full joint workflow on the final r07 input."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

from resume_joint_calculation import ORIGINAL,FIXED


def direct_projection(calculator):
    sys.path.insert(0,str(calculator))
    from transformer_field_runtime import solving
    native=solving.sif
    def prepare(*args):
        line='  Fix Input Current Density = True'
        return native(*args).replace(line,line+'\n  Jfix: Linear System Solver = Direct\n  Jfix: Linear System Direct Method = MUMPS')
    solving.sif=prepare


def main():
    if sys.argv[1]=='field':
        calculator=Path(sys.argv[2]).resolve()
        direct_projection(calculator)
        from field_worker import main as worker
        raise SystemExit(worker(sys.argv[3:]))
    p=argparse.ArgumentParser()
    for name in ('calculator','candidate','elmer','spice'):p.add_argument(name,type=lambda s:Path(s).resolve())
    a=p.parse_args();dest=a.candidate/'软件联合验证';dest.mkdir(exist_ok=True)
    src=a.calculator/'coupled_flyback.py';code=src.read_text(encoding='utf-8-sig')
    if code.count(ORIGINAL)!=1:raise ValueError('原生换流积分器已变更')
    overlay=dest/'数值配置';overlay.mkdir(exist_ok=True);patched=overlay/src.name
    patched.write_text(code.replace(ORIGINAL,FIXED),encoding='utf-8')
    sys.path.insert(0,str(a.calculator));sys.path.insert(0,str(overlay))
    import transformer_sim_runner
    original=transformer_sim_runner._solver_command
    def command(tool,runtime):
        if str(tool).lower()=='builtin':
            return [sys.executable,'-E','-s','-B','-X','utf8',str(Path(__file__).resolve()),'field',str(a.calculator)]
        return original(tool,runtime)
    transformer_sim_runner._solver_command=command
    from simulation_environment import load_environment
    from joint_simulation import run_joint_simulation
    configfile=a.candidate/'计算/qr-92w-r07.json';cfg=json.loads(configfile.read_text(encoding='utf-8'))
    env=load_environment(cfg);env.update(elmer_home=str(a.elmer),ltspice=str(a.spice),mesh_profile='coarse')
    rec=run_joint_simulation(cfg,output_directory=dest,environment=env,executable=str(a.spice),leakage_factor=1.2,
                             auto_circuit_plan=False,progress=lambda e:print(e['stage'],e['message'],flush=True))
    path=Path(rec['directory'])
    sha=lambda f:hashlib.sha256(f.read_bytes()).hexdigest()
    origin=dict(board_sha256=sha(a.candidate/'KiCad/QR_Flyback.kicad_pcb'),config_sha256=sha(configfile),
                integrator_source_sha256=sha(src),integrator_used_sha256=sha(patched),
                field_worker_sha256=sha(Path(__file__)),field_method='coarse, direct MUMPS Jfix',status=rec['status'])
    (path/'board-origin.json').write_text(json.dumps(origin,indent=2,ensure_ascii=False),encoding='utf-8')
    print(rec['status'],path,flush=True)
    if rec['status'] not in ('complete','partial'):raise RuntimeError(rec.get('error','联合流程失败'))


if __name__=='__main__':main()
