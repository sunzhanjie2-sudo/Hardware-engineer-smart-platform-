"""Resume the native joint report with a bracket for descending diode current zeroes."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ORIGINAL='''                        if previous_i[local] <= 0:
                            when=previous_t
                        else:
                            when=brentq(fun,previous_t,sample_t,xtol=minimum_dt)'''
FIXED='''                        start=previous_t
                        # A diode can start at zero, conduct forward briefly, and
                        # turn off inside the first sampling interval. Bracket
                        # the descending crossing, including a roundoff-sized
                        # negative first sample from the RL eigensolution.
                        if previous_i[local] <= self.current_tol:
                            initial_full=np.zeros(self.count)
                            initial_full[a]=previous_i
                            if self._slope(active,initial_full,resistance,applied)[j]>0:
                                probe=(previous_t+sample_t)/2
                                while probe-previous_t>minimum_dt:
                                    if fun(probe)>max(0.,previous_i[local]):
                                        start=probe
                                        break
                                    probe=(previous_t+probe)/2
                        if fun(start)<=0:
                            when=start
                        else:
                            when=brentq(fun,start,sample_t,xtol=minimum_dt)'''


def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))


def main():
    ap=argparse.ArgumentParser()
    for k in ('calculator','origin','field','out','executable'):ap.add_argument(k,type=lambda s:Path(s).resolve())
    a=ap.parse_args();native=a.calculator/'coupled_flyback.py';code=native.read_text(encoding='utf-8-sig')
    if code.count(ORIGINAL)!=1:raise ValueError('本机原生积分器与已验证的换流定位版本不匹配。')
    overlay=a.out/'换流根定位';overlay.mkdir(exist_ok=True);patched=overlay/native.name;patched.write_text(code.replace(ORIGINAL,FIXED),encoding='utf-8')
    sys.path.insert(0,str(a.calculator));sys.path.insert(0,str(overlay))
    from joint_simulation import run_joint_simulation
    record=read(a.origin/'joint-record.json'); package=a.field/'inputs/source.zip'
    report=run_joint_simulation(record['prepared_config'],output_directory=a.out,executable=str(a.executable),
            project_file=str(a.field/'inputs/project.json'),auto_circuit_plan=False,
            resume_field=dict(package=str(package),result_directory=str(a.field)),progress=lambda e:print(e['stage'],e['message'],flush=True))
    directory=Path(report['directory']);link=dict(original_record=str(a.origin/'joint-record.json'),original_input_id=record['input_id'],
        field_result=str(a.field),numerics='coarse magnetic mesh, direct Jfix projection, descending zero-current event bracket',
        original_integrator_sha256=hashlib.sha256(native.read_bytes()).hexdigest(),patched_integrator_sha256=hashlib.sha256(patched.read_bytes()).hexdigest())
    (directory/'resume-origin.json').write_text(json.dumps(link,ensure_ascii=False,indent=2),encoding='utf-8');print(report['status'],directory,flush=True)


if __name__=='__main__':main()
