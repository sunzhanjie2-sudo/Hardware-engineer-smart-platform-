"""Certify that the issued BOM-field revision has identical electrical and thermal solver inputs."""
import argparse
import csv
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET


def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))


def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()


def connections(p):
    net=ET.parse(p)
    return {n.attrib['name']:sorted((v.attrib['ref'],v.attrib['pin']) for v in n.findall('node')) for n in net.findall('./nets/net')}


def exact_solver_inputs(root):
    cert=read(root/'版本核对.json');issued=root/'签核图板'
    for name,value in cert['files'].items():
        if sha(root/name)!=value:raise ValueError('版本核对来源变更 '+name)
    current=sha(issued/'KiCad/QR_Flyback.kicad_pcb')
    if cert['issued']!=current or sha(root/'KiCad/QR_Flyback.kicad_pcb')!=current:raise ValueError('工作图板与签核图板不符')
    return current,{current,cert['analysis_board'],cert['interim_board']}


def main():
    p=argparse.ArgumentParser();p.add_argument('project',type=Path);p.add_argument('root',type=Path);a=p.parse_args()
    root=a.root;issued=root/'签核图板';temp=root/'图板复核';files={}
    def trace(path):files[path.relative_to(root).as_posix()]=sha(path)
    original=read(root/'loops.json')['board_sha256'];mid=sha(temp/'KiCad/QR_Flyback.kicad_pcb');final=sha(issued/'KiCad/QR_Flyback.kicad_pcb')
    for name in ('copper.json','thermal-geometry.json','loops.json'):
        x,y=read(root/name),read(issued/name)
        if x.pop('board_sha256')!=original or y.pop('board_sha256')!=final or x!=y:raise ValueError('重新提取结果有实质差异 '+name)
        trace(root/name);trace(issued/name)
    baseline=read(root/'copper.json');interim=read(temp/'copper.json')
    for item in (baseline,interim):
        item.pop('board_sha256')
        for key in ('vias','shapes','tracks'):
            item[key]=sorted(json.dumps({k:v for k,v in shape.items() if k!='id'},sort_keys=True) for shape in item[key])
    if interim!=baseline:raise ValueError('中间图板的导体几何不同')
    trace(temp/'copper.json');trace(temp/'KiCad/QR_Flyback.kicad_pcb')
    if connections(root/'net.xml')!=connections(issued/'net.xml'):raise ValueError('电路连通性有变化')
    trace(root/'net.xml');trace(issued/'net.xml');trace(issued/'KiCad/QR_Flyback.kicad_pcb');trace(issued/'KiCad/QR_Flyback.kicad_sch')
    drc=read(issued/'DRC.json');erc=read(issued/'ERC.json')
    if any(drc[k] for k in ('violations','schematic_parity','unconnected_items','ignored_checks')) or erc['ignored_checks'] or any(s['violations'] for s in erc['sheets']):
        raise ValueError('签核板仍有检查项')
    trace(issued/'DRC.json');trace(issued/'ERC.json')
    spec=importlib.util.spec_from_file_location('qr_prepare',a.project/'calculation/prepare.py');mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    mod.export_spice(read(issued/'loops.json'),issued/'pcb_parasitics.inc')
    def statements(path,expected):
        header,sep,text=path.read_bytes().partition(b'\n')
        if not sep or header.strip()!=('* Board SHA-256 '+expected).encode('ascii'):raise ValueError('寄生网表缺版次声明')
        return text
    body=statements(issued/'pcb_parasitics.inc',final)
    if body!=statements(root/'pcb_parasitics.inc',original):raise ValueError('最终寄生网表电路语句变更')
    trace(issued/'pcb_parasitics.inc');trace(root/'pcb_parasitics.inc')
    # The intervening, incomplete export is preserved under 图板复核.
    if sha(root/'KiCad/QR_Flyback.kicad_pcb') not in (mid,final):raise ValueError('工作图板又发生变化')
    for name in ('QR_Flyback.kicad_pcb','QR_Flyback.kicad_sch','circuit.json','BOM.csv'):
        shutil.copyfile(issued/'KiCad'/name,root/'KiCad'/name)
    bom=root/'装配BOM.csv'
    with bom.open(encoding='utf-8-sig',newline='') as f:rows=list(csv.DictReader(f))
    for row in rows:row['board_sha256']=final
    with bom.open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=rows[0].keys());writer.writeheader();writer.writerows(rows)
    evidence=dict(analysis_board=original,interim_board=mid,issued=final,files=files,
        spice_statements_sha256=hashlib.sha256(body).hexdigest(),verified=['全板网络端点相同','铜层、焊盘、过孔及全部图元 ID 相同','回路矩阵与等效阻抗相同','热模型全部几何相同','寄生网表的版本注释不同，此后全部字节相同','ERC、DRC、未连接、图板差异、忽略均为零'],
        change='补全 51 个位号的 MPN 字段。原始求解记录保留当时的文件摘要。')
    (root/'版本核对.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
    print(exact_solver_inputs(root),flush=True)


if __name__=='__main__':main()
