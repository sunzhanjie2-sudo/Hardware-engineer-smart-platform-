"""Restore stamped BOM fields and the identities of existing copper segments in a new snapshot."""
import argparse
import csv
import json
from pathlib import Path
import re
import shutil
import uuid

import pcbnew as pcb


def main():
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);a=p.parse_args()
    root=a.root;out=root/'签核图板/KiCad';src=root/'图板复核/KiCad'
    if (out.parent/'DRC.json').exists():raise ValueError('签核目录已有审查记录')
    shutil.copytree(src,out,dirs_exist_ok=True)
    with (root/'装配BOM.csv').open(encoding='utf-8-sig') as f:rows=list(csv.DictReader(f))
    mpn={r['ref']:r['MPN'] for r in rows if r['MPN']}
    drawing=out/'QR_Flyback.kicad_sch';lines=drawing.read_text(encoding='utf-8-sig').splitlines()
    for i,line in enumerate(lines):
        placed=re.match(r'\(symbol \(lib_id "QR:P_([^"]+)"\) \(at ([.\d]+) ([.\d]+)',line)
        if placed and placed[1] in mpn and '(property "MPN"' not in line:
            prop=f'(property "MPN" "{mpn[placed[1]]}" (at {placed[2]} {placed[3]} 0) (hide yes) (effects (font (size 1 1))))'
            lines[i]=line.replace('(property "Reference"',prop+'(property "Reference"',1)
    drawing.write_text('\n'.join(lines)+'\n',encoding='utf-8')
    design=json.loads((out/'circuit.json').read_text(encoding='utf-8-sig'))
    for row in design['bom']:
        if row['ref'] in mpn:row['MPN']=mpn[row['ref']]
    (out/'circuit.json').write_text(json.dumps(design,ensure_ascii=False,indent=2),encoding='utf-8')
    with (out/'BOM.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=['ref','source_ref','value','footprint','group','MPN'],extrasaction='ignore')
        writer.writeheader();writer.writerows(rows)
    old=json.loads((root/'copper.json').read_text(encoding='utf-8'));new=json.loads((root/'图板复核/copper.json').read_text(encoding='utf-8'))
    def properties(v):return json.dumps({k:val for k,val in v.items() if k!='id'},sort_keys=True)
    replacement={}
    for key in ('tracks','vias'):
        def grouped(items):
            groups={}
            for item in items:groups.setdefault(properties(item),set()).add(item['id'])
            return groups
        expected,current=grouped(old[key]),grouped(new[key])
        if expected.keys()!=current.keys():raise ValueError('铜层几何不一致')
        for shape,ids in current.items():
            target=expected[shape]
            if len(target)!=len(ids):raise ValueError('重合布线数量不符')
            replacement.update(zip(sorted(ids-target),sorted(target-ids)))
    boardfile=out/'QR_Flyback.kicad_pcb';board=pcb.LoadBoard(str(boardfile))
    for t in board.GetTracks():
        oldid=t.m_Uuid.AsString()
        if oldid in replacement:t.SetUuid(pcb.KIID(replacement[oldid]))
    for ref,part in mpn.items():
        fp=board.FindFootprintByReference(ref)
        existing=[f for f in fp.GetFields() if f.GetName()=='MPN']
        if existing:
            if len(existing)!=1 or existing[0].GetText()!=part:raise ValueError(ref+' MPN 冲突')
            continue
        field=pcb.PCB_FIELD(fp,pcb.FIELD_T_USER,'MPN');field.SetPosition(fp.GetPosition());field.SetText(part)
        field.SetUuid(pcb.KIID(str(uuid.uuid5(uuid.NAMESPACE_URL,'local:qr92:r07:mpn:'+ref))));field.SetVisible(False);fp.Add(field)
    pcb.SaveBoard(str(boardfile),board)
    print(len(mpn),'MPN,',len(replacement),'copper object identifiers restored')


if __name__=='__main__':main()
