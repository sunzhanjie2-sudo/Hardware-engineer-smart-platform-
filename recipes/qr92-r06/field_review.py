"""Characterize the local core field of the archived linear 1 A excitation."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import numpy as np


def main():
    parser=argparse.ArgumentParser()
    for name in ('calculator','field','output'):parser.add_argument(name,type=Path)
    parser.add_argument('--candidate',type=Path)
    args=parser.parse_args();sys.path.insert(0,str(args.calculator.resolve()))
    from transformer_field_runtime.solving import load_field
    report=json.loads((args.field/'results.json').read_text(encoding='utf-8'))
    matrix=np.asarray(report['connection_matrix']);primary=report['port_order'].index(report['primary_port'])
    core=None
    for file,weight in zip(report['field_files'],matrix[:,primary]):
        if not weight:continue
        data=load_field(args.field/file);mask=data['regions']==2
        values=data['B'][mask]*weight
        if core is None:
            core=values;vol=data['volumes'][mask];xyz=data['points'][data['tetra'][mask]].mean(axis=1)*1000
        else:core+=values
    norm=np.linalg.norm(core,axis=1);order=np.argsort(norm);cdf=np.cumsum(vol[order])/vol.sum()
    quant=np.interp([.5,.9,.99,.999],cdf,norm[order])
    expected=json.loads((args.field/'field-summary.json').read_text(encoding='utf-8'))['max_core_B_T']
    if abs(expected-norm.max())>1e-7:raise ValueError('原边线性场与软件归档值不一致')
    info=dict(excitation_A=1.,geometry=report['classification'],field_root=str(args.field.resolve()),core_sha256=report['core_sha256'],
              field_input_sha256=report['effective_input_hash'],core_tetrahedra=len(vol),weighted_quantiles_T=dict(zip(('p50','p90','p99','p999'),quant)),
              peak_T=float(norm.max()),peak_centroid_mm=xyz[np.argmax(norm)].tolist(),volume_above_0p4T_at_1A_percent=float(100*vol[norm>.4].sum()/vol.sum()),
              nonlinear_material=False,physical_corner_geometry_validated=False)
    if args.candidate:
        config=json.loads((args.candidate/'计算/qr-92w-r07.json').read_text(encoding='utf-8'))
        geometry=json.loads((args.field/'inputs/project.json').read_text(encoding='utf-8'))['core']
        if (config['core_choice'],config['core_material'],config['Np'])!=('PQ32-30','DMR44',60):
            raise ValueError('供应商截面数据仅适用于本版 PQ32/30 DMR44')
        area_mm2=143.0
        coil_L=report['L_ports_H'][primary][primary]
        info.update(minimum_section_mm2=area_mm2,primary_self_H=coil_L,turns=config['Np'],
                    geometry_source=geometry['source'],gap_mm=geometry['total_gap_m']*1000,
                    gap_center_z_mm=geometry['gap_center_z_m']*1000,
                    material_curve='https://www.dmegc.de/uploads/20230401/DMR44%20Material%20Characteristics.pdf',
                    section_drawing='https://chinadmegc.com/uploads/20221201/353529227aa1a9b641282644134debc8.pdf',
                    rated_current_checks={})
        for case in ('cold252','cold442'):
            path=args.candidate/'板级验证'/case/'result.json'
            record=json.loads(path.read_text(encoding='utf-8'))
            current=record['steady']['primary_peak_A']
            # Apply the primary-only solution to the rated on-time peak, before secondary conduction.
            scaled=norm*current
            info['rated_current_checks'][case]=dict(primary_peak_A=current,
                B_section_T=coil_L*current/(config['Np']*area_mm2*1e-6),B_design_T=config['Bmax'],
                linear_p999_T=float(quant[-1]*current),volume_above_0p4T_percent=float(100*vol[scaled>.4].sum()/vol.sum()),
                result_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    args.output.write_text(json.dumps(info,ensure_ascii=False,indent=2),encoding='utf-8')
    print(info,flush=True)


if __name__=='__main__':main()
