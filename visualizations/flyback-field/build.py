"""Bundle native SVG, CSS, JS and native calculator cycles into one offline HTML."""
import argparse
import json
from pathlib import Path

from art import scene
from engine_bridge import HERE, file_stamp, fingerprint, load_project, project_files, read_json, solve, startup_reference

DEFAULT_OUTPUT = HERE / "反激能量场.html"


def dataset():
    projects = {}
    for key, label, revision in (("qr","92 W 准谐振反激","r09"),("pwm","30 W 定频反激","r02")):
        snapshot, editable = project_files(key)
        spec, source = load_project(str(snapshot), file_stamp(snapshot))
        reference = read_json(snapshot)
        low, high = spec["V_in_min"], spec["V_in_max"]
        rated = spec["outputs"][0]["P_out"]
        cases = []
        for vin in [low, (low+high)/2, high]:
            for pct in ([1,.75,.5] if key=="qr" else [1,.5,.2]):
                record = solve(spec,dict(vin=vin,watts=rated*pct),key,source)
                if pct==1 and vin in (low,high):
                    ref = next(c["result"] for c in reference["cases"] if c["V_in"]==vin)
                    op = ref["op"]
                    for now, frozen in [(record["frequency"],op["f_sw"]),(record["duty"],op["D"]),
                                        (record["peaks"]["isw"],op["I_sw_pk"]),(record["peaks"]["is"],op["I_d_pk"]),
                                        (record["peaks"]["b"]*.001,ref["mag"]["transformer"]["B_pk"])]:
                        if abs(now-frozen)>max(1e-8,abs(frozen)*2e-6):
                            raise ValueError(f"{key} / {vin} V 与联合快照不符 {now} / {frozen}")
                cases.append(record)
                print(key,vin,record["controls"]["watts"],record["mode"],round(record["frequency"],2),flush=True)
        projects[key] = dict(label=label,revision=revision,cases=cases,editable=editable.name,
                             baselineHash=fingerprint(editable),archive=source)
    return dict(schema="flux-lab.cycle-set.v1",projects=projects,startup=startup_reference())


def bundle(data, output):
    read=lambda name:(HERE/name).read_text(encoding="utf8")
    scripts="\n".join(read(name) for name in ("circuit.js","cycle.js","scope.js","export.js","app.js"))
    doc=read("index.in.html").replace("/*__CSS__*/",read("style.css")).replace("<!--SCENE-->",scene(read("scene.svg")))
    doc=doc.replace("__DATA__",json.dumps(data,ensure_ascii=False,separators=(",",":"),allow_nan=False).replace("<","\\u003c"))
    output.write_text(doc.replace("/*__SCRIPT__*/",scripts),encoding="utf8")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",type=Path,default=DEFAULT_OUTPUT)
    parser.add_argument("--save-data",type=Path)
    parser.add_argument("--from-data",type=Path)
    parser.add_argument("--data-only",action="store_true")
    args=parser.parse_args()
    data=read_json(args.from_data) if args.from_data else dataset()
    if args.save_data:
        args.save_data.write_text(json.dumps(data,ensure_ascii=False,separators=(",",":"),allow_nan=False),encoding="utf8")
    if not args.data_only:
        bundle(data,args.output)
