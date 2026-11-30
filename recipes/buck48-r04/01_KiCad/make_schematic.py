"""Generate the reviewed 48 V buck schematic and its project-local libraries."""
import csv
import json
from pathlib import Path
from uuid import UUID, uuid5


ROOT = Path(__file__).resolve().parent
NAME = "Buck48_24V20W"
version_file = ROOT / "generation.json"
REVISION = json.loads(version_file.read_text(encoding="utf-8"))["revision"] if version_file.is_file() else "r04"
SPACE = UUID("b12fcd6c-4c92-431e-9b0d-757fc0d34d74")
G = 1.27


def uid(key):
    return str(uuid5(SPACE, str(key)))


def q(value):
    return json.dumps(value, ensure_ascii=False)


def xy(x, y):
    return f"{x * G:.4f} {y * G:.4f}"


def fx(size=1.05, align='', hide=False):
    return f'(effects (font (size {size} {size})){" (justify " + align + ")" if align else ""}{" (hide yes)" if hide else ""})'


def prop(name, value, x, y, hide=False, align='', size=1.05):
    return f'(property {q(name)} {q(value)} (at {xy(x, y)} 0){fx(size, align, hide)})'


def poly(coords, width=.22):
    return f'(polyline (pts {" ".join(f"(xy {xy(*p)})" for p in coords)}) (stroke (width {width}) (type default)) (fill (type none)))'


def rectangle(x1, y1, x2, y2, fill='none'):
    return f'(rectangle (start {xy(x1,y1)}) (end {xy(x2,y2)}) (stroke (width 0.23) (type default)) (fill (type {fill})))'


def pin(number, name, x, y, angle, length=2, electrical='passive'):
    return (number, name, x, y, angle, length, electrical)


def inductance_marks():
    return ''.join(f'(arc (start {xy(x,0)}) (mid {xy(x+.75,.85)}) (end {xy(x+1.5,0)}) '
                   '(stroke (width 0.24) (type default)) (fill (type none)))'
                   for x in (-3, -1.5, 0, 1.5))


SYMBOLS = {
    'IC': ('U', rectangle(-6, 9, 6, -9, 'background'),
           [pin(n, label, -8, y, 0, electrical=typ) for n, label, y, typ in (
               (1, 'GND', 6, 'power_in'), (2, 'EN', 2, 'input'),
               (3, 'VIN', -2, 'power_in'), (4, 'RT/SYNC', -6, 'input'))]
           + [pin(n, label, 8, y, 180, electrical=typ) for n, label, y, typ in (
               (8, 'SW', 6, 'output'), (7, 'BOOT', 2, 'passive'),
               (6, 'PG', -2, 'open_collector'), (5, 'FB', -6, 'input'))]
           + [pin(9, 'EP', 0, -11, 90, electrical='power_in')]),
    'R': ('R', rectangle(-.8, 2, .8, -2), [pin(1,'~',0,4,270),pin(2,'~',0,-4,90)]),
    'RH': ('R', rectangle(-2, .8, 2, -.8), [pin(1,'~',-4,0,0),pin(2,'~',4,0,180)]),
    'C': ('C', poly([(-1.65,.5),(1.65,.5)])+poly([(-1.65,-.5),(1.65,-.5)]),
          [pin(1, '~', 0, 3, 270, 2.5), pin(2, '~', 0, -3, 90, 2.5)]),
    'CP': ('C', poly([(-1.65,.5),(1.65,.5)])+poly([(-1.65,-.5),(1.65,-.5)])
           +poly([(-2.5,1.4),(-1.4,1.4)])+poly([(-1.95,.85),(-1.95,1.95)]),
           [pin(1, '+', 0, 3, 270, 2.5), pin(2, '-', 0, -3, 90, 2.5)]),
    'L': ('L', inductance_marks(), [pin(1,'~',-5,0,0),pin(2,'~',5,0,180)]),
    'D': ('D', poly([(-1.55,-1.35),(0,1.35),(1.55,-1.35),(-1.55,-1.35)])
          +poly([(-1.42,.95),(-1.42,1.35),(1.42,1.35),(1.42,1.75)]),
          [pin(1,'K',0,4,270,2.65),pin(2,'A',0,-4,90,2.65)]),
    'Jin': ('J', rectangle(-1.75, 2, 2, -4), [pin(1,'+',4,0,180),pin(2,'-',4,-2,180)]),
    'Jout': ('J', rectangle(-2, 2, 1.75, -4), [pin(1,'+',-4,0,0),pin(2,'-',-4,-2,0)]),
    'TP': ('TP', '(circle (center 0 1.6) (radius 0.42) (stroke (width .2) (type default)) (fill (type none)))',
           [pin(1,'~',0,-1,90,2)]),
    'Flag': ('#FLG', poly([(0,0),(0,1),(-.8,1.5),(0,2),(.8,1.5),(0,1)]),
             [pin(1,'~',0,0,90,0,'power_out')]),
}


def part(ref, style, value, footprint, mpn, nodes, pos, dnp=False):
    return dict(ref=ref, style=style, value=value, footprint=footprint, mpn=mpn,
                pins=dict(zip([str(p[0]) for p in SYMBOLS[style][2]], nodes)), pos=pos, dnp=dnp)


def cap(ref, value, metric, mpn, nodes, pos, dnp=False):
    return part(ref, 'C', value, f'Capacitor_SMD:C_{metric}', mpn, nodes, pos, dnp)


def resistor(ref, value, mpn, nodes, pos, horizontal=False, dnp=False):
    return part(ref,'RH' if horizontal else 'R',value,'Resistor_SMD:R_0603_1608Metric',mpn,nodes,pos,dnp)


DDA = 'Package_SO:SOIC-8-1EP_3.9x4.9mm_P1.27mm_EP2.95x4.9mm_Mask2.71x3.4mm'
PARTS = [
    part('J1','Jin','48V INPUT','Buck:Solder_Wire_Pair_5mm','Direct-solder wire pads',('VIN','GND'),(21,42)),
    part('J2','Jout','24V OUTPUT','Buck:Solder_Wire_Pair_5mm','Direct-solder wire pads',('VOUT','GND'),(184,38)),
    part('U1','IC','LMR38020FDDAR',DDA,'LMR38020FDDAR',('GND','VIN','VIN','RT','SW','BOOT',None,'FB','GND'),(91,44)),
    part('L1','L','100uH','Buck:WE_PD_1210_7447709101','7447709101',('SW','VOUT'),(131,38)),
    part('C1','CP','47uF / 100V','Capacitor_SMD:CP_Elec_10x10.5','EEE-FK2A470SL',('VIN','GND'),(33,58)),
    cap('C2','10uF / 100V','1210_3225Metric','C3225X7R2A106K250AC',('VIN','GND'),(45,58)),
    cap('C3','10uF / 100V','1210_3225Metric','C3225X7R2A106K250AC',('VIN','GND'),(57,58)),
    cap('C4','100nF / 100V','0805_2012Metric','C2012X7R2A104K125AA',('VIN','GND'),(69,58)),
    cap('C5','100nF / 25V','0603_1608Metric','CGA3E2X7R1E104K080AA',('SW','BOOT'),(113,46)),
    part('C6','C','22uF / 50V','Buck:TDK_CKG57N_2220','CKG57NX7S1H226M500JJ',('VOUT','GND'),(143,58)),
    part('C7','C','22uF / 50V','Buck:TDK_CKG57N_2220','CKG57NX7S1H226M500JJ',('VOUT','GND'),(157,58)),
    cap('C8','100nF / 50V','0603_1608Metric','C1608X7R1H104K080AA',('VOUT','GND'),(168,58)),
    resistor('R1','133k / 1%','RC0603FR-07133KL',('RT','GND'),(66,94)),
    resistor('R2','104k / 0.1%','RT0603BRD07104KL',('INJ','FB'),(142,92)),
    resistor('R3','4.53k / 0.1%','RT0603BRD074K53L',('FB','GND'),(142,106)),
    resistor('R4','0R / FRA bridge','RC0603JR-070RL',('VOUT','INJ'),(128,78),horizontal=True),
    resistor('R5','10R / DNP','RC0603FR-0710RL',('SW','SNUB'),(92,91),dnp=True),
    cap('C9','470pF / 100V / DNP','0603_1608Metric','C1608C0G2A471J080AA',('SNUB','GND'),(92,105),dnp=True),
    part('D1','D','PMEG10010ELR','Diode_SMD:Nexperia_CFP3_SOD-123W','PMEG10010ELR',('SW','GND'),(112,96)),
    part('TP1','TP','SW','TestPoint:TestPoint_Pad_D1.0mm','Scope probe pad',('SW',),(126,58)),
    part('TP2','TP','GND','TestPoint:TestPoint_Pad_D1.0mm','Scope probe pad',('GND',),(126,66)),
    part('TP3','TP','VOUT','TestPoint:TestPoint_Pad_D1.0mm','Probe pad',('VOUT',),(169,90)),
    part('TP4','TP','INJ','TestPoint:TestPoint_Pad_D1.0mm','Probe pad',('INJ',),(179,90)),
]


def library_symbol(part_type, style, cached):
    prefix, marks, pins = SYMBOLS[style]
    pin_defs = ''.join(f'(pin {typ} line (at {xy(x,y)} {angle}) (length {length * G}) '
                       f'(name {q(name)} {fx(.95)}) (number "{n}" {fx(.8)}))'
                       for n, name, x, y, angle, length, typ in pins)
    return (f'(symbol {q(("Buck:" if cached else "") + part_type)} '
            f'(pin_names (offset .65){" (hide yes)" if style != "IC" else ""}) '
            f'{"(power) " if style == "Flag" else ""}{prop("Reference",prefix,0,4)}{prop("Value",part_type,0,-4)} '
            f'(symbol "{part_type}_0_1" {marks})(symbol "{part_type}_1_1" {pin_defs}))')


def instance(p):
    ref, style = p['ref'], p['style']
    x, y = p['pos']
    ref_xy, val_xy, align = {
        'IC': ((x,y-12),(x,y-10),''), 'L': ((x,y-4),(x,y-2),''),
        'Jin': ((x,y-5),(x,y-3),''), 'Jout': ((x,y-5),(x,y-3),''),
        'TP': ((x+1.7,y-1),(x+1.7,y+1),'left'),
        'RH': ((x,y-4),(x,y-2),''),
        'Flag': ((x,y-3),(x,y-3),''),
    }.get(style, ((x+2.1,y-1.4),(x+2.1,y+.5),'left'))
    value_size = .86 if style in {'C','CP'} else 1.0
    pins = ''.join(f'(pin "{n}" (uuid "{uid(ref+str(n))}"))' for n in p['pins'])
    flag = style == 'Flag'
    return (f'(symbol (lib_id {q("Buck:"+style)}) (at {xy(x,y)} 0) (unit 1) '
            f'(in_bom {"no" if flag else "yes"}) (on_board {"no" if flag else "yes"}) '
            f'(dnp {"yes" if p["dnp"] else "no"}) (uuid "{uid(ref)}") '
            f'{prop("Reference",ref,*ref_xy,hide=flag,align=align)}'
            f'{prop("Value",p["value"],*val_xy,hide=flag,align=align,size=value_size)}'
            f'{prop("Footprint",p["footprint"],x,y,hide=True)}'
            f'{prop("Manufacturer Part Number",p["mpn"],x,y,hide=True)}{pins}'
            f'(instances (project "{NAME}" (path "/{uid(NAME)}" (reference "{ref}") (unit 1)))))')


def wire(name, *points):
    return ''.join(f'(wire (pts (xy {xy(*a)}) (xy {xy(*b)})) (stroke (width 0) (type default)) '
                   f'(uuid "{uid(name+str(i))}"))' for i,(a,b) in enumerate(zip(points,points[1:])))


def label(name, net, x, y, side=0):
    return f'(label {q(net)} (at {xy(x,y)} {side}) {fx(1.02,"right bottom" if side==180 else "left bottom")} (uuid "{uid(name)}"))'


def junction(x,y):
    return f'(junction (at {xy(x,y)}) (diameter 0) (color 0 0 0 0) (uuid "{uid((x,y))}"))'


def note(name, value, x, y, size=1.3):
    return f'(text {q(value)} (at {xy(x,y)} 0) {fx(size,"left")} (uuid "{uid(name)}"))'


def schematic():
    flagged = [part('#FLG01','Flag','PWR_FLAG','', '', ('VIN',),(29,42)),
               part('#FLG02','Flag','PWR_FLAG','', '', ('GND',),(29,71))]
    objects = [instance(p) for p in PARTS + flagged]
    objects += [
        note('main','01   POWER STAGE',19,24,1.85),
        note('control','02   TIMING, FEEDBACK AND MEASUREMENT',53,76,1.85),
        note('ratings','48 V DC nominal   |   24 V / 0.833 A   |   20 W   |   200 kHz nominal',19,13,1.65),
        note('measure','R4 is bridged in service. Remove for injection at VOUT / INJ.',113,116,1.03),
        note('ground','TP1 with adjacent TP2 is the SW / GND probe pair.',113,120,1.03),
        note('option','R5/C9 DNP. D1 clamps negative excursions at SW.',53,116,1.03),
        note('other','U1 PG is intentionally open. EN is tied to VIN.',53,120,1.03),
        wire('vin',(25,42),(29,42),(33,42),(45,42),(57,42),(69,42),(77,42),(83,42)),
        label('vin-net','VIN',33,42),
        wire('input-return',(25,44),(27,44),(27,71),(29,71),(33,71),(45,71),(57,71),(69,71),(80,71),(91,71),(101,71),(143,71),(157,71),(168,71),(178,71),(178,40),(180,40)),
        label('ground-net','GND',33,71),
        wire('gnd-pin',(83,38),(79,38),(79,32),(72,32)),label('u1-ground','GND',72,32),
        wire('vin-pin',(83,46),(77,46),(77,42)), junction(77,42),
        wire('rt-pin',(83,50),(77,50)), label('rt-label','RT',77,50),
        wire('ep',(91,55),(91,71)), junction(91,71),
        wire('buck-sw',(99,38),(113,38),(124,38),(126,38)), label('sw-main','SW',113,38),
        wire('cboot-hi',(113,43),(113,38)),junction(113,38),
        wire('cboot-lo',(113,49),(108,49),(108,42),(99,42)),
        label('boot','BOOT',99,42),
        f'(no_connect (at {xy(99,46)}) (uuid "{uid("pg-nc")}"))',
        wire('fb-pin',(99,50),(106,50)),label('fb-label','FB',106,50,180),
        wire('out',(136,38),(143,38),(157,38),(168,38),(180,38)),label('out-main','VOUT',143,38),
        wire('swprobe',(126,59),(126,61),(124,61),(124,38)),junction(124,38),
        wire('gprobe',(126,67),(126,70),(134,70)),label('swprobe-gnd','GND',134,70,180),
        wire('rtime-hi',(66,90),(66,86),(60,86)),label('time-net','RT',60,86),
        wire('rtime-lo',(66,98),(66,108),(60,108)),label('time-gnd','GND',60,108),
        wire('snub-hi',(92,87),(92,84),(86,84)),label('snub-sw','SW',86,84),
        wire('snub-mid',(92,95),(92,102)),label('snub-node','SNUB',92,99),
        wire('snub-lo',(92,108),(92,111),(86,111)),label('snub-gnd','GND',86,111),
        wire('clamp-k',(112,92),(112,85),(108,85)),label('clamp-sw','SW',108,85),
        wire('clamp-a',(112,100),(112,110),(108,110)),label('clamp-gnd','GND',108,110),
        wire('inj-vout',(124,78),(119,78)),label('fra-out','VOUT',119,78),
        wire('inj-hi',(132,78),(142,78),(142,88)),label('inj-net','INJ',142,78,180),
        wire('res-mid',(142,96),(142,102)),label('fb-net','FB',142,99),
        wire('res-lo',(142,110),(142,112),(135,112)),label('fb-gnd','GND',135,112),
        wire('tp-out',(169,91),(169,96),(164,96)),label('tp-out-net','VOUT',164,96),
        wire('tp-inj',(179,91),(179,104),(175,104)),label('tp-inj-net','INJ',175,104),
    ]
    objects += [junction(29,42),junction(29,71)]
    for x in (33,45,57,69,143,157,168):
        y = 42 if x <= 69 else 38
        objects += [wire(f'bank-{x}-hi',(x,y),(x,55)),junction(x,y),
                    wire(f'bank-{x}-lo',(x,61),(x,71)),junction(x,71)]
    cached = '\n'.join(library_symbol(style,style,True) for style in SYMBOLS)
    (ROOT/f'{NAME}.kicad_sch').write_text(
        f'(kicad_sch (version 20250114) (generator "eeschema") (uuid "{uid(NAME)}") (paper "A4") '
        f'(title_block (title "48 V / 24 V · 20 W Synchronous Buck") (rev {q(REVISION.upper())})) '
        f'(lib_symbols {cached})\n'+'\n'.join(objects)+'\n)',encoding='utf8')
    library = '\n'.join(library_symbol(style,style,False) for style in SYMBOLS)
    (ROOT/'Buck.kicad_sym').write_text(f'(kicad_symbol_lib (version 20241209) (generator kicad_symbol_editor)\n{library}\n)',encoding='utf8')
    for tag, extension in [('sym','kicad_sym'),('fp','pretty')]:
        (ROOT/f'{tag}-lib-table').write_text(f'({tag}_lib_table (version 7) (lib (name "Buck") (type "KiCad") (uri "${{KIPRJMOD}}/Buck.{extension}") (options "") (descr "Buck R01 verified local definitions")))\n',encoding='utf8')
    (ROOT/'circuit.json').write_text(json.dumps({'title': NAME, 'revision':REVISION,'bom':PARTS},indent=2),encoding='utf8')
    with (ROOT/'BOM.csv').open('w',encoding='utf-8-sig',newline='') as out:
        fields = ['ref','value','mpn','footprint','dnp']
        writer = csv.DictWriter(out,fieldnames=fields,extrasaction='ignore')
        writer.writeheader()
        writer.writerows(PARTS)


if __name__ == '__main__':
    schematic()
