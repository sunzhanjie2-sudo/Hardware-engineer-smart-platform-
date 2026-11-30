"""Archive and independently read back the r07 engineering evidence and source."""
import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED,ZipFile


def sha(path):
    with path.open('rb') as source:return hashlib.file_digest(source,'sha256').hexdigest()


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def main():
    p=argparse.ArgumentParser()
    for k in ('candidate','baseline','report'):p.add_argument(k,type=lambda x:Path(x).resolve())
    a=p.parse_args();root=a.candidate;out=a.report;files={};sources={}
    def add(path,name):
        if not path.is_file():raise FileNotFoundError(path)
        if name in files:raise ValueError(name)
        files[name]=path
    for bucket in ['KiCad','散热组件','计算']:
        for f in (root/bucket).rglob('*'):
            if f.is_file() and f.suffix.lower()!='.kicad_prl':add(f,f.relative_to(root).as_posix())
    for n in ['装配BOM.csv','board.json','copper.json','loops.json','thermal-geometry.json','pcb_parasitics.inc','net.xml','T1热阻预算.json','板级热源.json','磁芯线性场复核.json','版本核对.json']:
        add(root/n,n)
    for n,v in read(root/'版本核对.json')['files'].items():
        if sha(root/n)!=v:raise ValueError('签核图板证据变更 '+n)
        if n not in files:add(root/n,n)
    assembly=root/'制造与装配复核';exported=read(assembly/'签核记录.json')
    if exported['board_sha256']!=sha(root/'KiCad/QR_Flyback.kicad_pcb'):
        raise ValueError('制造输出与签核版不一致')
    for name,checksum in exported['fabrication']['sha256'].items():
        if sha(assembly/'fabrication'/name)!=checksum:raise ValueError('制造文件已变动 '+name)
    for sub in ('fabrication','mechanical','parts','logs'):
        for path in (assembly/sub).rglob('*'):
            if path.is_file():add(path,'制造与装配/'+path.relative_to(assembly).as_posix())
    add(assembly/'签核记录.json','制造与装配/签核记录.json')
    for k in ('cold252','cold442','442up','442down','252up','252down'):
        folder=root/'板级验证'/k;result=read(folder/'result.json')
        for name in {*result['deck_sha256'],'result.json','Flyback.log',*[p.name for p in folder.glob('*.csv')],*[p.name for p in folder.glob('*-convergence.log')]}:
            add(folder/name,'板级验证/'+k+'/'+name)
        sources[k]=dict(path=str(folder/'Flyback.raw'),sha256=result['raw_sha256'],samples=result['sample_count'])
    for record in (root/'寄生敏感性').glob('倍数-*/*/result.json'):
        folder=record.parent;result=read(record);prefix=folder.relative_to(root).as_posix()
        for name in {*result['deck_sha256'],'result.json','Flyback.log'}:add(folder/name,prefix+'/'+name)
        sources[prefix]=dict(path=str(folder/'Flyback.raw'),sha256=result['raw_sha256'],samples=result['sample_count'])
    add(root/'峰值步长复核/results.json','峰值步长复核/results.json')
    for record in (root/'峰值步长复核').glob('*ns/result.json'):
        folder=record.parent;result=read(record);prefix=folder.relative_to(root).as_posix()
        for name in {*result['deck_sha256'],'result.json','Flyback.log'}:add(folder/name,prefix+'/'+name)
        sources[prefix]=dict(path=str(folder/'Flyback.raw'),sha256=result['raw_sha256'],samples=result['samples'])
    budget=read(root/'T1热阻预算.json')
    for g in ('3.6','2.6'):
        standard=root/'散热验证'/('xy-'+g+'mm');direct=root/'散热直解'/('xy-'+g+'mm')
        folder=direct if (direct/'results.json').exists() and len(read(direct/'results.json')['cases'])==4 else standard
        if len(read(folder/'results.json')['cases'])!=4:raise ValueError('热算例记录未完成')
        prefix='散热验证/xy-'+g+'mm/'
        for name in ('geometry.json','results.json'):add(folder/name,prefix+name)
        for corner,case in read(folder/'results.json')['cases'].items():
            winding=next(c for c in budget['cases'] if c['case']==corner and c['grid_mm']==float(g))
            if abs(winding['cap_C']-case['T1_cap_C'])>.001:raise ValueError('归档场解与热点预算不一致')
            for name in ('case.sif','Elmer.log'):add(folder/corner/name,prefix+corner+'/'+name)
            field=folder/corner/case['field'];sources[g+'/'+corner]=dict(path=str(field),sha256=sha(field))
            if g=='2.6' and corner=='Vinmax_h5':add(field,prefix+corner+'/'+field.name)
    native=next(f.parent for f in sorted((root/'软件联合验证').glob('联合仿真-*/board-origin.json'),reverse=True)
                if read(f)['config_sha256']==sha(root/'计算/qr-92w-r07.json') and read(f)['status'] in ('complete','partial'))
    for name in ('board-origin.json','engineering-findings.json','joint-record.json','03-电路设计计算快照.json','电路仿真证据.json','01-冻结输入.json','02-已采用裕量矩阵.json'):
        add(native/name,'开关电源设计软件/'+name)
    for ext in ('docx','xlsx'):
        name='电磁仿真，电路仿真，设计计算联合报告.'+ext
        add(native/name,'开关电源设计软件/'+name)
    html_name='电磁仿真，电路仿真，设计计算联合报告.html'
    html_attachment=out/'联合报告'/html_name
    if html_attachment.is_file():
        if sha(html_attachment)!=sha(native/html_name):raise ValueError('HTML 联合报告与本次软件运行不匹配')
        add(html_attachment,'联合报告/'+html_name)
    field_review=read(root/'磁芯线性场复核.json')
    field=Path(field_review['field_root']).resolve()
    if not field.is_relative_to(native.resolve()) or sha(field/'inputs/core.brep')!=field_review['core_sha256']:
        raise ValueError('磁场模型或磁芯几何与本版联合求解不匹配')
    native_field=read(field/'results.json')
    if native_field['effective_input_hash']!=field_review['field_input_sha256']:
        raise ValueError('磁场复核与求解输入摘要不一致')
    for name in ('field-summary.json','results.json','mesh-quality.json','cad-validation.json','geometry-validation.json',
                 'solver-provenance.json','combined_check.log','ideal_secondary_shorts_check.log','L_ports_H.csv',
                 'L_sections_H.csv','k_ports.csv','inputs/core.brep','inputs/project.json','inputs/source.zip','inputs/resolved-geometry.json'):
        add(field/name,'开关电源设计软件/电磁场/'+name)
    primary=native_field['port_order'].index(native_field['primary_port'])
    for name,row in zip(native_field['field_files'],native_field['connection_matrix'],strict=True):
        path=field/name;relative='开关电源设计软件/电磁场/'+name
        sources[relative]=dict(path=str(path),sha256=sha(path))
        if row[primary]:add(path,relative)
    hot=root/'磁芯热态复核';record=read(hot/'核查.json');inputs=read(hot/'inputs.json')
    for name,value in {**{'mesh/'+n:v for n,v in inputs['mesh_sha256'].items()},**record['files']}.items():
        if sha(hot/name)!=value:raise ValueError('热态场证据与签核记录不符 '+name)
        add(hot/name,'磁芯热态复核/'+name)
    for path in (hot/'标准网格/mesh').glob('mesh.*'):add(path,'磁芯热态复核/'+path.relative_to(hot).as_posix())
    add(hot/'核查.json','磁芯热态复核/核查.json')
    for f in (out/'图表').glob('*.png'):add(f,'图表/'+f.name)
    report,=out.glob('*.html');add(report,report.name);add(out/'核查记录.json','核查记录.json')
    review=read(out/'核查记录.json')
    for name,value in review.get('workflow_files',{}).items():
        if sha(out/name)!=value:raise ValueError('电源流程模板摘要不符 '+name)
        add(out/name,name)
    if review.get('dispositions'):add(root/'项目处置.json','项目处置.json')
    scripts=Path(__file__).parent
    for f in scripts.glob('*.py'):add(f,'计算脚本/'+f.name)
    for n in ('calculation/prepare.py','calculation/r06-hardware/qr-92w-smd.json','calculation/r06-hardware/provenance.json',
              'electrical/run_qr_spice.py','parasitic/ports.json','parasitic/native_copper.py','parasitic/extract.py',
              'thermal/prepare_smd.py','thermal/solve_thermal.py','thermal/run_smd.py','thermal/r06-matched-input/profile.json'):
        add(a.baseline/n,'前版依赖/'+n)
    audit=dict(schema='hardware-workbench.board-evidence.v1',board_sha256=sha(root/'KiCad/QR_Flyback.kicad_pcb'),
               full_native_outputs=sources,report=report.name,release='工程评审',files={k:sha(v) for k,v in sorted(files.items())})
    target=out/'92 W QR 反激电源（r07）工程验证包.zip';draft=target.with_suffix('.building')
    with ZipFile(draft,'w',ZIP_DEFLATED,compresslevel=4) as z:
        for k,v in sorted(files.items()):z.write(v,k)
        z.writestr('证据清单.json',json.dumps(audit,ensure_ascii=False,indent=2))
    with ZipFile(draft) as z:
        if len(z.namelist())!=len(files)+1 or set(z.namelist())!={*audit['files'],'证据清单.json'}:raise ValueError('ZIP 索引不符')
        for k,value in audit['files'].items():
            with z.open(k) as entry:
                if hashlib.file_digest(entry,'sha256').hexdigest()!=value:raise ValueError(k)
    draft.replace(target);print('verified',len(files),target,sha(target),flush=True)


if __name__=='__main__':main()
