"""Export the signed board through the workbench's normal assembly and fabrication stages."""
import argparse
from pathlib import Path
import shutil
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from kicad_review import sha256
from product_delivery import fabrication,mechanical,parts
from product_engine import Run,read,write


def main():
    parser=argparse.ArgumentParser()
    for k in ('candidate','baseline_run'):parser.add_argument(k,type=lambda v:Path(v).resolve())
    args=parser.parse_args();root=args.candidate;src=root/'签核图板';dest=root/'制造与装配复核'
    baseline=read(args.baseline_run/'product.json')
    copied=dest/'work/KiCad';shutil.copytree(src/'KiCad',copied,dirs_exist_ok=True)
    final_board=root/'KiCad/QR_Flyback.kicad_pcb';cad=copied/final_board.name
    if sha256(cad)!=sha256(final_board):raise ValueError('制造导出图板与签发版不一致')
    for name in ('QR_Flyback.kicad_sch','QR_Flyback.kicad_pro'):
        if sha256(copied/name)!=sha256(root/'KiCad'/name):raise ValueError('制造原理图或工程文件版本不一致')
    (dest/'cad-review').mkdir(exist_ok=True);shutil.copyfile(src/'net.xml',dest/'cad-review/net.xml')
    profile={k:baseline['profile'][k] for k in ('mechanical','fabrication','parts')}
    profile['template']='generic-kicad'
    data=dict(cad_relative='KiCad/QR_Flyback.kicad_pro',profile=profile,tools=baseline['tools'],commands=[],stages={})
    run=Run(dest,data,lambda msg:print(msg,flush=True),lambda:False)
    for fn in (parts,mechanical,fabrication):
        run.stage=fn.__name__;result=fn(run);data['stages'][run.stage]=dict(state='done',result=result);run.save()
    if sha256(cad)!=sha256(final_board):raise ValueError('KiCad 导出更改了签核板卡')
    checks=read(dest/'fabrication/manifest.json')
    if any(sha256(dest/'fabrication'/k)!=v for k,v in checks['sha256'].items()):raise ValueError('制造输出摘要不一致')
    output=dict(board_sha256=sha256(final_board),schematic_sha256=sha256(copied/'QR_Flyback.kicad_sch'),
                netlist_sha256=sha256(src/'net.xml'),version_record_sha256=sha256(root/'版本核对.json'),
                fabrication=data['stages']['fabrication']['result'],mechanical=data['stages']['mechanical']['result'],
                parts=data['stages']['parts']['result'],production_ready=False)
    write(dest/'签核记录.json',output)
    print(output['fabrication']['summary'],output['mechanical']['gaps'],flush=True)


if __name__=='__main__':main()
