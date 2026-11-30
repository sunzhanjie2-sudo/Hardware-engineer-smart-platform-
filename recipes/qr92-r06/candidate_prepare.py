"""Run native ERC, DRC, BOM/netlist export and copper extraction for the selected board."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess


def main():
    p=argparse.ArgumentParser()
    for k in ('source','candidate','kicad','science'):p.add_argument(k,type=lambda x:Path(x).resolve())
    a=p.parse_args();out=a.candidate;cad=out/'KiCad/QR_Flyback';cli=a.kicad/'kicad-cli.exe';pcb=a.kicad/'python.exe'
    def call(task):
        label,command=task
        with (out/(label+'.log')).open('wb') as log:
            subprocess.run(list(map(str,command)),check=True,stdout=log,stderr=subprocess.STDOUT,timeout=240,
                           creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
    cmds=[('ERC',[cli,'sch','erc','--format','json','--severity-all','--exit-code-violations','-o',out/'ERC.json',cad.with_suffix('.kicad_sch')]),
          ('DRC',[cli,'pcb','drc','--schematic-parity','--refill-zones','--format','json','--severity-all','--exit-code-violations','-o',out/'DRC.json',cad.with_suffix('.kicad_pcb')]),
          ('netlist',[cli,'sch','export','netlist','--format','kicadxml','-o',out/'net.xml',cad.with_suffix('.kicad_sch')]),
          ('copper',[pcb,'-B',a.source/'parasitic/native_copper.py',cad.with_suffix('.kicad_pcb'),out/'copper.json']),
          ('thermal-geometry',[pcb,'-B',a.source/'thermal/extract_kicad_geometry.py',cad.with_suffix('.kicad_pcb'),out/'thermal-geometry.json'])]
    with ThreadPoolExecutor(max_workers=4) as pool:list(pool.map(call,cmds))
    erc=json.loads((out/'ERC.json').read_text(encoding='utf-8-sig'));drc=json.loads((out/'DRC.json').read_text(encoding='utf-8-sig'))
    if any(s['violations'] for s in erc['sheets']) or any(drc[k] for k in ('violations','unconnected_items','schematic_parity')):raise ValueError('KiCad reported violations')
    call(('loops',[a.science,'-B',a.source/'parasitic/extract.py',out/'copper.json',a.source/'parasitic/ports.json',out/'loops.json']))
    print('ERC / DRC / 未连接 / 图板差异 = 0，原生回路提取完成。')


if __name__=='__main__':main()
