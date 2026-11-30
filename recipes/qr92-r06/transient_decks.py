"""Repeat the r06 load event, changing one parameter at a time."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys


INPUTS = ("Flyback.cir","analysis.inc","run.inc","parts.lib","qr_core.lib","STB20N95K5_V2.LIB",
          "STPSC10H12G2Y-TR.LIB","pcb_parasitics.inc")
CASES = {"base":(1,0),"slow":(100,0),"fine":(1,.5)}


def digest(path):
    with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()


def solve(base, target, exe, key):
    import os
    edge_us, max_step_us=CASES[key]
    target.mkdir(parents=True,exist_ok=True)
    source_hashes={name:digest(base/name) for name in INPUTS}
    for name in INPUTS:shutil.copyfile(base/name,target/name)
    deck=target/"Flyback.cir"
    condition=deck.read_text(encoding="ascii")
    expr="limit((time-TSTEP)/1u,0,1)"
    if condition.count(expr)!=1:raise ValueError("加载支路与冻结的 r06 条件不一致。")
    if edge_us!=1:deck.write_text(condition.replace(expr,f"limit((time-TSTEP)/{edge_us}u,0,1)"),encoding="ascii")
    analysis=target/"analysis.inc"
    if max_step_us:
        text,count=re.subn(r"(?m)^\.tran 0 0\.085 0 0$",f".tran 0 0.085 0 {max_step_us:g}u",analysis.read_text(encoding="ascii"))
        if count!=1:raise ValueError("加载仿真结束时刻不匹配。")
        analysis.write_text(text,encoding="ascii")
    (target/"Flyback.raw").unlink(missing_ok=True)
    with (target/"solver-console.log").open("wb") as f:
        subprocess.run([str(exe),"-b",str(deck)],cwd=target,stdout=f,stderr=subprocess.STDOUT,timeout=1800,
                       check=True,creationflags=subprocess.CREATE_NO_WINDOW if os.name=="nt" else 0)
    log=target/"Flyback.log"
    raw=target/"Flyback.raw"
    if "Total elapsed time:" not in log.read_text(encoding="utf-8-sig",errors="replace") or not raw.is_file():
        raise ValueError(f"LTspice {key} 工况缺少完整结果。")
    proof=dict(source_sha256=source_hashes,case_sha256={name:digest(target/name) for name in INPUTS},
               edge_us=edge_us,max_step_us=max_step_us,log_sha256=digest(log),raw_sha256=digest(raw))
    (target/"native.json").write_text(json.dumps(proof,indent=2),encoding="utf-8")
    print(key,"完成",flush=True)


if __name__=="__main__":
    source, destination, executable=map(lambda arg:Path(arg).resolve(),sys.argv[1:])
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda name:solve(source,destination/name,executable,name),CASES))
