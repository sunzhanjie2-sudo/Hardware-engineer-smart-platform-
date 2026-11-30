"""Resolve the limiting early prebias peak using unchanged circuit parameters and smaller steps."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import shutil
import subprocess

import numpy as np
from report_figures import digest,raw_contents
from transient_decks import INPUTS


def main():
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('spice',type=Path);a=p.parse_args()
    root=a.root.resolve();baseline=root/'寄生敏感性/倍数-1.5/442up';dest=root/'峰值步长复核';dest.mkdir(exist_ok=True)
    def one(step):
        folder=dest/(str(step)+'ns');folder.mkdir(exist_ok=True)
        for n in INPUTS:shutil.copyfile(baseline/n,folder/n)
        analysis=folder/'analysis.inc';text=analysis.read_text(encoding='ascii')
        text,n=re.subn(r'(?m)^\.tran .+$',f'.tran 0 0.002 0 {step}n',text);assert n==1
        analysis.write_text(text,encoding='ascii')
        with (folder/'console.log').open('wb') as log:
            subprocess.run([str(a.spice.resolve()),'-b',str(folder/'Flyback.cir')],cwd=folder,check=True,timeout=360,stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
        raw,names=raw_contents(folder/'Flyback.raw');t=abs(raw['time']);v=raw['data'][:,names.index('v(drain_in)')-1]-raw['data'][:,names.index('v(source)')-1]
        if t[-1]<.002-1e-10:raise ValueError('峰值网表未完成')
        pos=int(np.argmax(v));result=dict(step_ns=step,samples=len(t),time_ms=float(t[pos]*1000),vds_V=float(v[pos]),margin_V=float(807.5-v[pos]),
            board_sha256=digest(root/'签核图板/KiCad/QR_Flyback.kicad_pcb'),deck_sha256={n:digest(folder/n) for n in INPUTS},raw_sha256=digest(folder/'Flyback.raw'))
        (folder/'result.json').write_text(json.dumps(result,indent=2),encoding='utf-8');print(result['step_ns'],result['time_ms'],result['vds_V'],flush=True)
        return result
    with ThreadPoolExecutor(max_workers=2) as pool:all_results=list(pool.map(one,(200,50,10)))
    (dest/'results.json').write_text(json.dumps(all_results,indent=2),encoding='utf-8')


if __name__=='__main__':main()
