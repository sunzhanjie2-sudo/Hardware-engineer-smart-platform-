"""Make an independent routed r07 KiCad project, preserving the original board."""
import argparse
import csv
import json
import math
from pathlib import Path
import re
import shutil

import pcbnew as pcb


def main():
    parser=argparse.ArgumentParser();parser.add_argument('source',type=Path);parser.add_argument('out',type=Path);parser.add_argument('footprints',type=Path)
    parser.add_argument('--r15',default='10k');parser.add_argument('--c15',default='10n');parser.add_argument('--c16',default='1n');parser.add_argument('--cooling-vias',action='store_true');a=parser.parse_args()
    src=a.source.resolve();out=a.out.resolve();out.mkdir(parents=True,exist_ok=True)
    for name in ('QR_Flyback.kicad_pro','QR_Flyback.kicad_dru','fp-lib-table','sym-lib-table'):
        shutil.copyfile(src/name,out/name)
    shutil.copytree(src/'QR.pretty',out/'QR.pretty',dirs_exist_ok=True)
    spec=json.loads((src/'circuit.json').read_text(encoding='utf-8-sig'));bom={r['ref']:r for r in spec['bom']}
    footprint='Capacitor_SMD:CP_Elec_6.3x7.7'
    changes={'C10':('100u/25V EEHZA1E101XP',footprint),'R15':(a.r15,None),'C15':(a.c15,None),'C16':(a.c16,None)}
    mpn={}
    if a.cooling_vias:
        for ref,part in bom.items():
            value=part['value']
            if ref.startswith('TP'):continue
            for token in value.split():
                if re.fullmatch(r'(?:B32\w+|EEUF\w+|PWR12\w+|LTO030\w+|CRCW\w+|GRM\w+|ST\w+(?:-TR)?|STPSC10H12G2Y-TR|L6565D|TL431BIDBZR|VO617A-3X018T|US1D-13-F)',token):mpn[ref]=token
        mpn.update(C10='EEHZA1E101XP',J1='1868076',J2='1715721',R6='RC0805FR-0710RL',R7='RC0805FR-07100KL',R8='RC0805FR-07470RL',R14='RC0805FR-072K49L',R16='RC0805FR-0733KL',R23='RC0805FR-0722RL')
        if a.r15=='68k':mpn['R15']='RC0805FR-0768KL'
        project=out/'QR_Flyback.kicad_pro';settings=json.loads(project.read_text(encoding='utf-8-sig'));rules=settings.setdefault('erc',{}).setdefault('rule_severities',{})
        rules.update({k:'warning' for k in ['single_global_label','four_way_junction','simulation_model_issue','footprint_filter']});project.write_text(json.dumps(settings,ensure_ascii=False,indent=2),encoding='utf-8')
    for filename in ('QR_Flyback.kicad_sch','QR.kicad_sym'):
        text=(src/filename).read_text(encoding='utf-8-sig');fixed=[]
        for line in text.splitlines():
            for ref,(value,fp) in changes.items():
                if re.search(r'"(?:QR:)?P_'+ref+r'"',line):
                    line,count=re.subn(r'(\(property "Value" )"[^"]*"',lambda m:m[1]+json.dumps(value),line,count=1)
                    if not count:raise ValueError('Symbol does not specify a value '+ref)
                    if fp:line=re.sub(r'(\(property "Footprint" )"[^"]*"',lambda m:m[1]+json.dumps(fp),line,count=1)
            if filename.endswith('_sch'):
                placed=re.match(r'\(symbol \(lib_id "QR:P_([^\"]+)"\) \(at ([.\d]+) ([.\d]+)',line)
                if placed and placed[1] in mpn:
                    prop=f'(property "MPN" "{mpn[placed[1]]}" (at {placed[2]} {placed[3]} 0) (hide yes) (effects (font (size 1 1))))'
                    line=line.replace('(property "Reference"',prop+'(property "Reference"',1)
            line=re.sub(r'\(rev "[^"]*"\)', '(rev "r07")',line) if 'title_block' in line else line
            fixed.append(line)
        (out/filename).write_text('\n'.join(fixed)+'\n',encoding='utf-8')
    for ref,(value,fp) in changes.items():
        bom[ref]['value']=value
        if fp:bom[ref]['footprint']=fp
    for ref,code in mpn.items():bom[ref]['MPN']=code
    (out/'circuit.json').write_text(json.dumps(spec,ensure_ascii=False,indent=2),encoding='utf-8')
    with (out/'BOM.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=['ref','source_ref','value','footprint','group','MPN'],extrasaction='ignore');w.writeheader();w.writerows(bom.values())
    board=pcb.LoadBoard(str(src/'QR_Flyback.kicad_pcb'));old=board.FindFootprintByReference('C10')
    new=pcb.FootprintLoad(str(a.footprints/'Capacitor_SMD.pretty'),'CP_Elec_6.3x7.7');new.SetFPID(pcb.LIB_ID('Capacitor_SMD','CP_Elec_6.3x7.7'))
    oldpads={pad.GetNumber():pad for pad in old.Pads()};pos1,pos2=[oldpads[k].GetPosition() for k in ('1','2')]
    def xy(x,y): return pcb.VECTOR2I(pcb.FromMM(x),pcb.FromMM(y))
    new.SetPosition(xy(60.5,77));new.SetOrientationDegrees(180);new.SetReference('C10');new.SetValue(changes['C10'][0]);new.SetPath(old.GetPath());new.SetUuid(old.m_Uuid)
    for field,legacy in [(new.Reference(),old.Reference()),(new.Value(),old.Value())]:
        field.SetPosition(legacy.GetPosition());field.SetVisible(legacy.IsVisible());field.SetLayer(legacy.GetLayer());field.SetTextSize(legacy.GetTextSize());field.SetTextThickness(legacy.GetTextThickness())
    board.Add(new)
    for pad in new.Pads():
        number=pad.GetNumber();original=oldpads[number];pad.SetNet(original.GetNet())
        if number=='1':points=[pad.GetPosition(),xy(66,77),pos1]
        else:
            points=[pad.GetPosition(),xy(55.6,77)]
            via=pcb.PCB_VIA(board);via.SetPosition(pos2);via.SetViaType(pcb.VIATYPE_THROUGH);via.SetWidth(pcb.FromMM(.65));via.SetDrill(pcb.FromMM(.30));via.SetNet(original.GetNet());board.Add(via)
        for start,end in zip(points,points[1:]):
            trace=pcb.PCB_TRACK(board);trace.SetStart(start);trace.SetEnd(end);trace.SetLayer(pcb.F_Cu);trace.SetWidth(pcb.FromMM(.33));trace.SetNet(original.GetNet());board.Add(trace)
    board.Remove(old)
    for ref,(value,_) in changes.items():board.FindFootprintByReference(ref).SetValue(value)
    for ref,code in mpn.items():
        fp=board.FindFootprintByReference(ref);field=pcb.PCB_FIELD(fp,pcb.FIELD_T_USER,'MPN');field.SetText(code);field.SetVisible(False);field.SetPosition(fp.GetPosition());fp.Add(field)
    if a.cooling_vias:
        drain=board.FindFootprintByReference('Q1').FindPadByNumber('2').GetNet();added=[]
        tracks=list(board.GetTracks())
        def distance(x,y,track):
            t=track.GetStart();s=track.GetEnd();ux,uy,ex,ey=[pcb.ToMM(v) for v in (t.x,t.y,s.x,s.y)];vx,vy=ex-ux,ey-uy
            k=max(0,min(1,((x-ux)*vx+(y-uy)*vy)/(vx*vx+vy*vy))) if vx or vy else 0
            width=track.GetWidth(pcb.F_Cu) if isinstance(track,pcb.PCB_VIA) else track.GetWidth()
            return math.hypot(x-ux-k*vx,y-uy-k*vy)-pcb.ToMM(width)/2
        for x in (59,60.2,61.4,62.6,63.8,65):
            for y in (45.5,46.8,48.1,49.4,50.7,52,53.3):
                if any(distance(x,y,t)<1.25 for t in tracks if t.GetNetCode()!=drain.GetNetCode()):continue
                via=pcb.PCB_VIA(board);via.SetPosition(xy(x,y));via.SetViaType(pcb.VIATYPE_THROUGH);via.SetWidth(pcb.FromMM(.65));via.SetDrill(pcb.FromMM(.30));via.SetNet(drain);board.Add(via);added.append([x,y])
        if len(added)<18:raise ValueError('Insufficient clear drain-pad area for the thermal-via array')
        (out/'thermal-vias.json').write_text(json.dumps(dict(ref='Q1.2',net='/DRAIN',drill_mm=.30,diameter_mm=.65,positions_mm=added,assembly='树脂填孔，双面盖铜并平整化'),ensure_ascii=False,indent=2),encoding='utf-8')
    pcb.ZONE_FILLER(board).Fill(board.Zones());pcb.SaveBoard(str(out/'QR_Flyback.kicad_pcb'),board)


if __name__=='__main__':main()
