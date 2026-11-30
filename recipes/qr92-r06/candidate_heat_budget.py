"""Allocate per-part dissipation from the frozen calculator and routed switching model."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import sys


def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))


def main():
    p=argparse.ArgumentParser();p.add_argument('project',type=Path);p.add_argument('out',type=Path);p.add_argument('--preliminary',action='store_true');a=p.parse_args()
    sys.path.insert(0,str((a.project/'thermal').resolve()));from prepare_smd import from_design
    board=hashlib.sha256((a.out/'KiCad/QR_Flyback.kicad_pcb').read_bytes()).hexdigest();snapshot=read(a.out/'电容与环路复算/snapshot.json');geom=read(a.out/'thermal-geometry.json')
    if geom['board_sha256']!=board:raise ValueError('Thermal and layout inputs differ')
    with (a.out/'KiCad/BOM.csv').open(encoding='utf-8-sig') as f:bom={r['ref']:r['value'] for r in csv.DictReader(f)}
    final=dict(board_sha256=board,preliminary=a.preliminary,cases={})
    for case in snapshot['cases']:
        key=case['id'];curve=from_design(case,bom);loads=dict(curve);sw={}
        if not a.preliminary:
            circuit=read(a.out/'板级验证'/('cold'+str(int(case['V_in'])))/'result.json')
            if circuit['board_sha256']!=board or not (circuit['steady'] or {}).get('main_output_settled'):raise ValueError('Missing settled same-board electrical loss '+key)
            sw={k:max(0,v) for k,v in circuit['device_losses_W'].items()};sw['T1']=sw['T1_copper']+case['result']['mag']['transformer']['P_core']
            sw.update(U1=sw['U1_rail_input_including_gate_drive'],U2=sw['U2_LED'],U3=sw['U3_approx'])
            # Signed lead power can contain displacement current. Only use positive heat.
            loads={k:max(v,sw.get(k,0.)) for k,v in loads.items()}
        archival=[read(a.project/f'thermal/{m}/losses.json')['cases'][key]['losses_W'] for m in ('r06-input','r06-matched-input')]
        loads={k:1.05*max([v]+[d.get(k,0.) for d in archival]) for k,v in loads.items()}
        final['cases'][key]=dict(vin_V=case['V_in'],losses_W=loads,curve_W=curve,switch_W=sw)
    (a.out/'板级热源.json').write_text(json.dumps(final,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')


if __name__=='__main__':main()
