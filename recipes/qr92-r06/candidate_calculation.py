"""Run the native endpoint calculator using the routed r07 capacitor and feedback network."""
import argparse
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import sys


def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))


def save(p,obj):p.write_text(json.dumps(obj,ensure_ascii=False,allow_nan=False,indent=2),encoding='utf-8')


def main():
    p=argparse.ArgumentParser();p.add_argument('calculator',type=Path);p.add_argument('project',type=Path);p.add_argument('out',type=Path);p.add_argument('--thermal-budget',type=Path);p.add_argument('--scan',action='store_true');a=p.parse_args()
    sys.path.insert(0,str(a.calculator.resolve()))
    from design_engine.service import _parameters, calculate_parameters
    from engineering_acceptance import report_snapshot
    raw=read(a.project/'calculation/r06-hardware/qr-92w-smd.json');prov=read(a.project/'calculation/r06-hardware/provenance.json')
    loops=read(a.out/'loops.json');dest=a.out/('计算' if a.thermal_budget else '电容与环路复算');dest.mkdir(exist_ok=True)
    pcb_hash=hashlib.sha256((a.out/'KiCad/QR_Flyback.kicad_pcb').read_bytes()).hexdigest()
    if loops['board_sha256']!=pcb_hash:raise ValueError('r07 PCB 与回填不匹配')
    cap=raw['component_management']['items']['C_O2A'];cap.update(model='EEHZA1E101XP',package='SMD 6.3 × 7.7 mm',ripple_A=2.0,capacitor_type='electrolytic',conditions='100 kHz 105 °C，100 µF 25 V，ESR ≤30 mΩ，漏电 ≤25 µA')
    rail=raw['outputs'][1];rail['Rc']=.03;rail['output_capacitors'][0]['ESR']=.03
    trace=raw['parasitic_config'];values=loops['equivalents'];trace.update(lp_pcb=values['P']['inductance_H'],rp_pcb=values['P']['resistance_80_ohm'])
    for ref,key in [('OUT1','MAIN'),('OUT2','AUX')]:trace['rails'][ref].update(l_pcb=values[key]['inductance_H'],r_pcb=values[key]['resistance_80_ohm'])
    # Small-signal approximation of the board's TL431 + optocoupler. The native
    # discrete transient retains the nonlinear controller, LED delay and clamp.
    def feedback(unit,r,c,z):
        unit.update(controller_type='type2',KP=1.1*330/(1300*58200*(c+z)),
                    fz1=1/(2*math.pi*r*c),fp1=(c+z)/(2*math.pi*r*c*z))
    def endpoints(unit):
        params=_parameters(unit);params['_qr_rcd_hardware']=dict(prov['physical_rcd'],source='r07 fixed board BOM',reference_voltage_V=252.)
        run=calculate_parameters(params,analysis='endpoints');bundle=run.runtime_bundle()
        if any(c['error'] or c['result'] is None for c in bundle['cases']):raise ValueError('Native endpoint calculation failed')
        return run,report_snapshot(bundle['base_spec'],range_result=bundle)
    bom={b['ref']:b['value'] for b in read(a.out/'KiCad/circuit.json')['bom']}
    def units(s):return float(s[:-1])*{'k':1e3,'n':1e-9,'p':1e-12}[s[-1]]
    if a.scan:
        scans=[]
        for resistor,cz,cp in [(r,c,z) for r in [22,33,47,68,100] for c in [10,15,22,33,47] for z in [.33,.68]]:
            unit=deepcopy(raw);feedback(unit,resistor*1e3,cz*1e-9,cp*1e-9);run,report=endpoints(unit)
            line=next(row for row in report['rows'] if row['id']=='phase_margin');pm=[v['calculation'] for v in line['cases'].values()];scans.append([resistor,cz,cp,*pm]);print(scans[-1],flush=True)
        save(dest/'compensation-scan.json',scans);return
    feedback(raw,*[units(bom[k]) for k in ('R15','C15','C16')])
    raw.pop('__comp',None)  # The legacy GUI's generic op-amp drawing does not describe this TL431 board.
    if a.thermal_budget:
        budget=read(a.thermal_budget)
        if budget['board_sha256']!=pcb_hash:raise ValueError('热阻预算与板卡不匹配')
        raw['Rth_transformer']=budget['upper_K_W']
    save(dest/'qr-92w-r07.json',raw)
    summaries={}
    for tag in ['nominal','cap_min']:
        unit=deepcopy(raw)
        if tag=='cap_min':
            rail=unit['outputs'][1];rail['C_out']=80e-6;rail['output_capacitors'][0]['C']=80e-6
        run,report=endpoints(unit);save(dest/(tag+'-acceptance.json'),report)
        if tag=='nominal':run.save(dest/'snapshot.json',include_waveforms=False)
        summaries[tag]={r['id']:{k:[c['calculation'],c['limit'],c['states']['calculation']] for k,c in r['cases'].items()} for r in report['rows']}
        print(tag,{k:v for k,v in summaries[tag].items() if k in ('temp_rise','out2_ripple','phase_margin','eta')},flush=True)
    save(dest/'endpoint-checks.json',summaries)


if __name__=='__main__':main()
