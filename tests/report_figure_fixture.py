"""A small routed board, measured field and three paths for report-format regressions."""
from copy import deepcopy
from pathlib import Path
from kicad_review import sha256
from product_engine import write
from power_report_fixed import FixedFigures
from power_report_data import evidence_paths

_PREPARED={}


def prepare(root,guide,data):
    board=data["board_sha256"]
    key=(board,data["revision"])
    if key not in _PREPARED:
        new={}
        def attach(name):
            f=root/name
            new[name]={"path":name,"sha256":sha256(f)}
            return name
        def model(name,**fields):
            write(root/name,dict(board_sha256=board,**fields))
            return attach(name)
        src=dict(case="测试",sources=["proof"])
        nodes=[(1.,1.),(6.,1.),(6.,4.)]
        poly={"shell":[[.6,.6],[1.4,.6],[1.4,1.4],[.6,1.4]]}
        copper=model("copper.json",shapes=[],ports=[dict(ref="Q1.2",at=nodes[0],layers={"F.Cu":[poly]})])
        parts=model("parts.json",bounds_mm=[0,0,8,5],footprints={"Q1":{"at_mm":nodes[0],"bounds_mm":[.5,.5,1.5,1.5]}})
        legs=[dict(ports=["P"+str(i),"P"+str((i+1)%3)],edges=[dict(a=[*a,0],b=[*b,0])]) for i,(a,b) in enumerate(zip(nodes,nodes[1:]+nodes[:1]))]
        loops=model("loops.json",groups={"test":legs})
        field=root/"field.csv";field.write_text("x_mm,y_mm,T_C\n0,0,40\n8,0,41\n8,5,45\n0,5,42\n","ascii");attach(field.name)
        inputs={
            "design":model("design.json",**src,lanes=[["输入","变换","整流","输出"],["绕组","整流","滤波","VCC"],["取样","补偿","隔离","控制"]]),
            "layout":model("layout.json",**src,copper=copper,parts=parts,loops=loops,primary=[["test",0],["test",1]],clamp=[["test",2]],
                           overview_labels={"Q1":[0,8]},detail_labels={"Q1":[0,8]}),
            "heat":model("thermal.json",**src,copper=copper,parts=parts,field=field.name,pad="Q1.2",labels={"Q1":[0,8]},coordinates="顶视 0–8 / 0–5 mm")}
        data["figure_inputs"]=inputs
        data["evidence"].update(new)
        for sec in data["sections"].values():sec["figures"]={}
        FixedFigures(guide["report_format"],data,evidence_paths(root,data)).freeze(root)
        new.update({k:v for k,v in data["evidence"].items() if k.startswith("固定图 ")})
        figures={k:s["figures"] for k,s in data["sections"].items()}
        _PREPARED[key]=deepcopy((new,inputs,figures,{v["path"]:(root/v["path"]).read_bytes() for v in new.values()}))
    evidence,inputs,figures,files=deepcopy(_PREPARED[key])
    for name,raw in files.items():
        f=root/name;f.parent.mkdir(exist_ok=True,parents=True);f.write_bytes(raw)
    data["evidence"].update(evidence);data["figure_inputs"]=inputs
    for k,f in figures.items():data["sections"][k]["figures"]=f


def legacy_input(data):
    data=deepcopy(data)
    data.pop("figure_inputs",None);data["template_version"]="1.0"
    for s in data["sections"].values():s["figures"]={}
    return data
