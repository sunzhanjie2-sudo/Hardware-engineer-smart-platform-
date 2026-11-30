"""Collect accepted and rejected numerical magnetic checks with their original files."""
import argparse
import math
from pathlib import Path
import re
from hot_core import read,sha,write


def main():
    p=argparse.ArgumentParser();p.add_argument('root',type=lambda v:Path(v).resolve());args=p.parse_args()
    root=args.root;hot=root/'磁芯热态复核';ref=read(root/'磁芯线性场复核.json');inputs=read(hot/'inputs.json')
    if inputs['field_input_sha256']!=ref['field_input_sha256']:raise ValueError('原始源场版本不一致')
    if inputs['case_sha256']!=sha(root/'板级验证'/inputs['source_case']/'result.json'):raise ValueError('额定电流来源已变化')
    files={}
    def bind(path,expected=None):
        val=sha(path)
        if expected and val!=expected:raise ValueError('磁芯复核证据不符 '+path.name)
        files[path.relative_to(hot).as_posix()]=val
        return val
    src=Path(ref['field_root']);refined=hot/'标准网格'
    equiv=read(refined/'geometry-equivalence.json');linear=read(refined/'linear.json')
    bind(refined/'geometry-equivalence.json',linear['geometry_record_sha256'])
    bind(refined/'core.brep',equiv['healed_sha256']);bind(refined/linear['field_file'],linear['field_sha256'])
    if sha(src/'inputs/core.brep')!=equiv['original_sha256']:raise ValueError('原始磁芯几何不一致')
    def potential(folder,source_record,applied=None):
        r=read(folder/'results.json')
        if (r['nonlinear_inputs_sha256']!=sha(hot/'inputs.json') or r['source_record_sha256']!=sha(source_record)
                or not 0<=r['relative_residual']<1e-6 or r['current_A']!=inputs['current_A']
                or not 0<=r['p999_T']<=r['peak_T'] or not math.isfinite(r['peak_T'])
                or not 0<=r['above_0p4T_cells']<=r['core_cells'] or not 0<=r['over_0p4T_percent']<=100
                or r.get('applied_source_sha256')!=applied or r['temperature_C']!=100):
            raise ValueError('标势求解残差或输入不一致')
        bind(folder/'场解.npz',r['field_sha256']);bind(folder/'results.json')
        row=dict(nodes=r['nodes'],cells=r['core_cells'],peak_T=r['peak_T'],p999_T=r['p999_T'],centroid_mm=r['centroid_mm'],
                 above_cells=r['above_0p4T_cells'],above_percent=r['over_0p4T_percent'],relative_residual=r['relative_residual'])
        if applied:
            if not 0<r['linear_L_H']<math.inf:raise ValueError('绕组源场自感无效')
            linear_record=read(folder/'线性校核.json')
            if (linear_record['linear_L_H']!=r['linear_L_H'] or linear_record['applied_source_sha256']!=applied
                    or linear_record['source_record_sha256']!=sha(source_record)):raise ValueError('源场线性记录不符')
            bind(folder/'线性校核.json')
            row['linear_L_H']=r['linear_L_H']
        return row
    models=[(hot,src/'results.json'),(refined,refined/'linear.json')]
    rows=[potential(folder/'标势复核',source) for folder,source in models]
    winding_folder=hot/'绕组源场-100um';winding=read(winding_folder/'源场.json')
    if (winding['geometry_sha256']!=sha(src/'inputs/resolved-geometry.json') or winding['current_A']!=inputs['current_A']
            or winding['grid_um']!=100 or winding['profile_axes']!='radial=v, axial=u' or abs(winding['ampere_turns']-60*inputs['current_A'])>1e-7
            or not math.isclose(winding['relative_error'],abs(winding['contour_A']/winding['ampere_turns']-1),abs_tol=1e-12)
            or not 0<=winding['relative_error']<=.005):raise ValueError('绕组源场安匝或几何不匹配')
    source_sha=bind(winding_folder/'源场.json');bind(winding_folder/'源场.npz',winding['field_sha256'])
    wr=[potential(folder/'绕组标势-100um',source,source_sha) for folder,source in models]
    if any(a['nodes']!=b['nodes'] or a['cells']!=b['cells'] for a,b in zip(rows,wr)):raise ValueError('复算网格不符')
    trial_folder=hot/'圆角试算';blends=read(trial_folder/'results.json')
    if (blends['input_sha256']!=equiv['healed_sha256'] or blends['mesh_peaks_mm']!=[r['centroid_mm'] for r in rows]
            or [v['radius_mm'] for v in blends['trials']]!=[.2,.5,.8]):raise ValueError('磁芯局部圆角试算与峰值几何不一致')
    bind(trial_folder/'results.json')
    for attempt in blends['trials']:
        if attempt['status']=='geometry_only':bind(trial_folder/attempt['file'],attempt['sha256'])
        elif attempt['status']!='cad_rejected':raise ValueError('圆角试算状态未知')
    bind(hot/'inputs.json');bind(hot/'HB.dat',inputs['HB_sha256']);bind(hot/'rated100C.sif',inputs['model_sha256'])
    for path in [refined/'linear.json',refined/'primary.log',refined/'primary.sif',refined/'mesh-quality.json',
                 refined/'geometry-validation.json',refined/'mesh-initial-quality.json',refined/'elmergrid.log']:
        bind(path)
    log=(hot/'Elmer.log').read_text(encoding='utf8',errors='replace')
    if 'ALL DONE' not in log and 'FATAL' not in log and 'ERROR::' not in log:raise ValueError('矢势求解尚未结束')
    bind(hot/'Elmer.log');iterations= re.findall(r'ComputeChange:\s*NS \(ITER=(\d+)\)\s*\(NRM,RELC\):\s*\(\s*\S+\s+([0-9.eEdD+-]+)\s*\)\s*:: mgdynamics\s*$',log,re.M|re.I)
    if not iterations:raise ValueError('缺少矢势非线性收敛记录')
    n,relative=iterations[-1];relative=float(relative.replace('D','E'));vector=dict(iterations=int(n),relative_change=relative,accepted=False)
    if (hot/'results.json').is_file():
        v=read(hot/'results.json')
        if relative>1e-5 or v['inputs_sha256']!=sha(hot/'inputs.json'):raise ValueError('矢势场不满足迭代判据')
        bind(hot/'results.json');bind(hot/'rated100C/field_t0001.vtu',v['field_sha256'])
        vector.update(accepted=True,peak_T=v['peak_T'],p999_T=v['weighted_p999_T'],above_percent=v['volume_above_0p4T_percent'])
    elif relative<=1e-5 and 'ALL DONE' in log and not re.search(r'ERROR::|FATAL|NOT CONVERGED',log,re.I):
        raise ValueError('已收敛矢势场尚需后处理')
    record=dict(current_A=inputs['current_A'],case=inputs['source_case'],temperature_C=100,coarse=rows[0],refined=rows[1],
                geometry=equiv,refined_L_H=linear['primary_L_H'],relative_L_change=linear['relative_inductance_change'],
                coarse_quality=read(src/'mesh-quality.json'),refined_quality=linear['quality'],vector=vector,
                winding_source=dict(excitation=winding,coarse=wr[0],refined=wr[1]),root_blends=blends,files=files,
                measured=False)
    write(hot/'核查.json',record)
    print('两网格局部峰值',rows[0]['peak_T'],rows[1]['peak_T'],'T，独立绕组源场',wr[0]['peak_T'],wr[1]['peak_T'],'T，直接矢势',vector,flush=True)


if __name__=='__main__':main()
