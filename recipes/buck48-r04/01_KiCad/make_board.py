"""Route Buck R01 and save filled native KiCad copper using KiCad 10 Python."""
from collections import defaultdict
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

import pcbnew as k

from make_schematic import NAME, REVISION, ROOT, PARTS, uid


MM = k.FromMM
FRONT = k.F_Cu
BACK = k.B_Cu
LAYERS = [FRONT, k.In1_Cu, k.In2_Cu, BACK]
BOUNDS = (12.5, 20., 92.5, 80.)
PLACE = {
    'J1': (23.5,47.5,0), 'J2': (81.5,59,0), 'U1': (51,49,0), 'L1': (64,47.095,0),
    'C1': (31.4,36.7,0), 'C2': (37.4,48.16,90), 'C3': (41.0,48.16,90), 'C4': (45.15,49.635,180),
    'C5': (55.65,48.05,270), 'C6': (74.5,47.095,0), 'C7': (74.5,57.0,0), 'C8': (74.0,41.25,0),
    'R1': (48.1,54.5,270), 'R2': (58.1,54.85,180), 'R3': (55.0,54.85,180), 'R4': (56.4,57.8,0),
    'R5': (55.65,44.50,90), 'C9': (55.65,41.40,90), 'D1': (51.1,44.75,180),
    'TP1': (53.25,42.0,0), 'TP2': (51.0,42.0,0), 'TP3': (54.25,60.0,0), 'TP4': (58.65,59.6,0),
}


def pt(x, y):
    return k.VECTOR2I(MM(x),MM(y))


def millimetres(v):
    return (round(k.ToMM(v.x),5),round(k.ToMM(v.y),5))


def write_json(filename, obj):
    (ROOT/filename).write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf8')


def local_footprint(name, dimensions, pads, silklines=None):
    folder = ROOT/'Buck.pretty'
    folder.mkdir(exist_ok=True)
    bx, by = dimensions[0]/2, dimensions[1]/2
    cx = max(bx, max(abs(x)+w/2 for _,x,_,w,_,_ in pads))+.25
    cy = max(by, max(abs(y)+h/2 for _,_,y,_,h,_ in pads))+.25
    pad_specs = '\n'.join(f'(pad "{n}" smd roundrect (at {x} {y}) (size {w} {h}) '
                          f'(layers {layers}) (roundrect_rratio 0.15))' for n,x,y,w,h,layers in pads)
    silk = '\n'.join(f'(fp_line (start {a} {b}) (end {c} {d}) (stroke (width 0.14) (type solid)) (layer "F.SilkS"))'
                     for a,b,c,d in silklines or [])
    (folder/f'{name}.kicad_mod').write_text(f'''(footprint "{name}" (version 20241229) (generator pcbnew)
 (layer "F.Cu") (descr "Reviewed Buck R01 local footprint") (attr smd)
 (property "Reference" "REF**" (at 0 {-cy-.85:.3f}) (layer "F.SilkS") (effects (font (size .85 .85) (thickness .14))))
 (property "Value" "{name}" (at 0 {cy+1.05:.3f}) (layer "F.Fab") (effects (font (size .8 .8) (thickness .12))))
 (fp_rect (start {-bx} {-by}) (end {bx} {by}) (stroke (width .10) (type solid)) (fill none) (layer "F.Fab"))
 (fp_rect (start {-cx:.3f} {-cy:.3f}) (end {cx:.3f} {cy:.3f}) (stroke (width .05) (type solid)) (fill none) (layer "F.CrtYd"))
 {silk}
 {pad_specs}
 )''',encoding='utf8')


def make_local_footprints():
    assembly_layers = '"F.Cu" "F.Paste" "F.Mask"'
    hand_layers = '"F.Cu" "F.Mask"'
    local_footprint('WE_PD_1210_7447709101',(12.5,12.5),[(1,-4.95,0,2.9,5.4,assembly_layers),(2,4.95,0,2.9,5.4,assembly_layers)],
                    [(-5,-6.5,5,-6.5),(-5,6.5,5,6.5)])
    local_footprint('TDK_CKG57N_2220',(6.5,5.5),[(1,-2.05,0,1.75,4.75,assembly_layers),(2,2.05,0,1.75,4.75,assembly_layers)],
                    [(-2.6,-2.85,2.6,-2.85),(-2.6,2.85,2.6,2.85)])
    local_footprint('Solder_Wire_Pair_5mm',(3.5,8.7),[(1,0,2.5,3.5,3.4,hand_layers),(2,0,-2.5,3.5,3.4,hand_layers)])


def track(board, net, width, *points, layer=FRONT):
    for a,b in zip(points,points[1:]):
        if a==b:
            continue
        obj = k.PCB_TRACK(board)
        obj.SetStart(pt(*a))
        obj.SetEnd(pt(*b))
        obj.SetWidth(MM(width))
        obj.SetLayer(layer)
        obj.SetNet(net)
        board.Add(obj)


def via(board, net, point, diameter=.65, drill=.30):
    obj = k.PCB_VIA(board)
    obj.SetPosition(pt(*point))
    obj.SetWidth(MM(diameter))
    obj.SetDrill(MM(drill))
    obj.SetViaType(k.VIATYPE_THROUGH)
    obj.SetLayerPair(FRONT,BACK)
    obj.SetNet(net)
    board.Add(obj)


def zone_outline(zone, polygon):
    zone.Outline().NewOutline()
    for p in polygon:
        zone.Outline().Append(*pt(*p))


def copper_zone(board, net, polygon, layer):
    zone = k.ZONE(board)
    zone.SetLayer(layer)
    zone.SetNet(net)
    zone.SetLocalClearance(MM(.28))
    zone.SetMinThickness(MM(.23))
    zone.SetPadConnection(k.ZONE_CONNECTION_FULL)
    zone.SetIslandRemovalMode(k.ISLAND_REMOVAL_MODE_ALWAYS)
    zone_outline(zone,polygon)
    board.Add(zone)


def rule_keepout(board, polygon):
    zone = k.ZONE(board)
    zone.SetZoneName('L1 center strip - no traces, vias or plane copper')
    zone.SetIsRuleArea(True)
    layers=k.LSET()
    for layer in LAYERS:
        layers.AddLayer(layer)
    zone.SetLayerSet(layers)
    zone.SetDoNotAllowTracks(True)
    zone.SetDoNotAllowVias(True)
    zone.SetDoNotAllowZoneFills(True)
    zone.SetDoNotAllowPads(False)
    zone.SetDoNotAllowFootprints(False)
    zone_outline(zone,polygon)
    board.Add(zone)


def perimeter(board):
    x1,y1,x2,y2=BOUNDS
    corners=[(x1,y1),(x2,y1),(x2,y2),(x1,y2),(x1,y1)]
    for a,b in zip(corners,corners[1:]):
        edge=k.PCB_SHAPE()
        edge.SetShape(k.SHAPE_T_SEGMENT)
        edge.SetStart(pt(*a))
        edge.SetEnd(pt(*b))
        edge.SetWidth(MM(.05))
        edge.SetLayer(k.Edge_Cuts)
        board.Add(edge)


def pcb_text(board, value, x, y, size=.85):
    mark=k.PCB_TEXT(board)
    mark.SetText(value)
    mark.SetPosition(pt(x,y))
    mark.SetTextSize(pt(size,size))
    mark.SetTextThickness(MM(.15 if size < 1.2 else .19))
    mark.SetLayer(k.F_SilkS)
    board.Add(mark)


def load_board(library):
    netlist = ET.parse(ROOT/f'{NAME}.net.xml')
    components = {c.get('ref'):c for c in netlist.findall('./components/comp')}
    net_by_pin = {(n.get('ref'),n.get('pin')):net.get('name')
                  for net in netlist.findall('./nets/net') for n in net.findall('node')}
    board=k.BOARD()
    board.SetFileName(str(ROOT/f'{NAME}.kicad_pcb'))
    board.SetCopperLayerCount(4)
    board.GetDesignSettings().SetBoardThickness(MM(1.6))
    perimeter(board)
    nets={}
    for net in sorted(set(net_by_pin.values())):
        nets[net.lstrip('/')] = k.NETINFO_ITEM(board,net)
        board.Add(nets[net.lstrip('/')])
    pads={}
    for part in PARTS:
        ref=part['ref']
        component=components[ref]
        lib,name=part['footprint'].split(':')
        footprint=k.FootprintLoad(str(ROOT/'Buck.pretty' if lib=='Buck' else library/(lib+'.pretty')),name)
        if not footprint:
            raise ValueError(f'Cannot load footprint {part["footprint"]}')
        footprint.SetFPID(k.LIB_ID(lib,name))
        footprint.SetReference(ref)
        footprint.SetValue(part['value'])
        footprint.SetPosition(pt(*PLACE[ref][:2]))
        footprint.SetOrientationDegrees(PLACE[ref][2])
        footprint.Value().SetVisible(False)
        footprint.Reference().SetTextAngle(k.EDA_ANGLE(0,k.DEGREES_T))
        footprint.Reference().SetTextSize(pt(.86,.86))
        footprint.Reference().SetTextThickness(MM(.13))
        footprint.SetField('Manufacturer Part Number',part['mpn'])
        footprint.GetField('Manufacturer Part Number').SetVisible(False)
        footprint.SetAttributes(footprint.GetAttributes() & ~k.FP_EXCLUDE_FROM_BOM)
        if part['dnp']:
            footprint.SetAttributes(footprint.GetAttributes() | k.FP_DNP)
        path=k.KIID_PATH()
        path.push_back(k.KIID(uid(NAME)))
        path.push_back(k.KIID((component.findtext('tstamps') or '').split()[0]))
        footprint.SetPath(path)
        for pad in footprint.Pads():
            pin=pad.GetNumber()
            if not pin:
                continue
            actual=net_by_pin.get((ref,pin),'').lstrip('/')
            expected=part['pins'].get(pin)
            if expected and actual!=expected:
                raise ValueError(f'{ref}.{pin} schematic net {actual!r} differs from reviewed {expected!r}')
            if not expected and actual and not actual.startswith('unconnected-'):
                raise ValueError(f'{ref}.{pin} must be NC, native result was {actual}')
            if actual:
                pad.SetNet(nets[actual])
            pads[ref,pin]=millimetres(pad.GetPosition())
        if set(part['pins']) != {pin for r,pin in pads if r==ref}:
            raise ValueError(f'Pad numbers differ from symbol for {ref}')
        board.Add(footprint)
    return board,nets,pads


def route(board,nets,pads):
    def p(ref,n):
        return pads[(ref,str(n))]
    def t(net,width,*points,layer=FRONT):
        track(board,nets[net],width,*points,layer=layer)
    def v(net,point,size=.65,hole=.30):
        via(board,nets[net],point,size,hole)

    t('VIN',1.35,p('J1',1),(33.7,50),(35.5,51.8),(44.4,51.8),(46.1,50.1),p('C4',1))
    t('VIN',1.,(27.2,50),p('C1',1))
    t('VIN',.85,p('C2',1),(37.4,51.8))
    t('VIN',.85,p('C3',1),(41.0,51.8))
    t('VIN',.53,p('C4',1),p('U1',3))
    t('VIN',.26,p('U1',3),(47.9,49.635),(47.5,49.235),(47.5,48.78),p('U1',2))
    t('GND',.53,p('U1',1),(47.3,47.095),(46.75,46.545),(46.75,45.3))
    t('GND',.68,p('C4',2),(44.2,46.9),(45.8,45.3),(49.45,45.3),(50.32,46.17),(50.32,47.1))
    t('GND',.68,p('U1',9),(51.68,51.12),(51.68,52.1),(51.68,53.7))
    for point in [(50.32,47.1),(51.68,47.1),(50.32,50.9),(51.68,50.9)]:
        v('GND',point,.62,.30)
    for point in [(46.75,45.3),(48.85,45.3),(51.68,52.1),(51.68,53.7),(50.2,53.7),(52.95,53.7),
                  (22.9,44.8),(24.1,44.8),(35.0,36.7),(36.2,36.7),
                  (37.4,46.68),(41.0,46.68),(42.1,45.6),p('TP2',1),
                  (76.55,46.35),(76.55,47.85),(76.55,56.25),(76.55,57.75),
                  (81,56.5),(82.2,56.5),(75.85,41.25), (54.8,39.6)]:
        v('GND',point)
    t('SW',.55,p('U1',8),(54.6,47.095))
    t('SW',1.25,(54.6,47.095),p('L1',1))
    t('SW',.27,p('C5',1),(55.65,47.095))
    t('BOOT',.24,p('U1',7),(55.16,48.365),p('C5',2))
    t('SW',.25,p('R5',1),(55.65,47.095))
    t('SNUB',.24,p('R5',2),p('C9',1))
    t('GND',.27,p('C9',2),(55.65,40.05),(54.8,39.6))
    t('SW',.23,p('U1',8),(54.2,46.45),(54.2,42.95),p('TP1',1))
    t('SW',.55,p('U1',8),(53.5625,45.8125),p('D1',1))
    t('GND',.55,p('D1',2),(49.15,45.3))
    t('GND',.55,p('D1',2),(49.7,43.75))
    v('GND',(49.7,43.75))
    t('RT',.25,p('U1',4),(47.9,50.905),(47.45,51.355),(47.45,53.075),p('R1',1))
    t('GND',.32,p('R1',2),(48.1,56.25))
    v('GND',(48.1,56.25))
    t('VOUT',1.25,p('L1',2),p('C6',1))
    t('VOUT',1.15,p('C6',1),(71.9,47.645),(71.9,56.45),p('C7',1))
    t('VOUT',1.15,p('C7',1),(71.9,57.55),(71.9,60.3),(73.1,61.5),p('J2',1))
    t('VOUT',.55,p('C8',1),(72.8,41.63),(72.8,46.18),p('C6',1))
    t('GND',.36,p('C8',2),(75.85,41.25))
    t('FB',.23,p('U1',5),(54.98,50.905),(55.8,51.725),p('R3',1),p('R2',2))
    t('GND',.25,p('R3',2),(53.3,55.65))
    v('GND',(53.3,55.65))
    t('INJ',.24,p('R2',1),(59.25,55.1),(59.25,56.9),(58.35,57.8),p('R4',2))
    t('INJ',.24,(58.35,57.8),(58.65,58.1),p('TP4',1))
    t('VOUT',.22,p('C6',1),(70.85,48.2),(70.85,50.8))
    v('VOUT',(70.85,50.8),.62,.30)
    v('VOUT',(54.2,57.8),.62,.30)
    t('VOUT',.23,p('R4',1),(54.2,57.8),(54.2,59.95),p('TP3',1))
    t('VOUT',.23,(70.85,50.8),(70.85,54.4),(68.7,56.55),(55.45,56.55),(54.2,57.8),layer=BACK)

    for layer in LAYERS:
        xl,yt,xr,yb=BOUNDS
        e=.45
        copper_zone(board,nets['GND'],[(xl+e,yt+e),(xr-e,yt+e),(xr-e,yb-e),(xl+e,yb-e)],layer)
    rule_keepout(board,[(60.55,40.45),(67.45,40.45),(67.45,53.75),(60.55,53.75)])

    label_pos = {'U1':(51,38),'L1':(64,38),'J1':(23.5,56.2),'J2':(81.5,66.2),
                 'C1':(31.4,29.7),'C2':(37.35,44.9),'C3':(41,43.95),'C4':(44.25,53.2),
                 'C5':(55.8,51.1),'C6':(74.5,43.6),'C7':(74.5,53.3),'C8':(74,39.5),'C9':(57.3,39.75),
                 'R1':(46.2,55.7),'R2':(60.15,55.85),'R3':(54.8,53.35),'R4':(56.5,56.55),
                 'R5':(57.2,43.5),'TP1':(53.0,40.05),'TP2':(50.3,40.05),'TP3':(54.4,61.3),'TP4':(58.65,61.15),
                 'D1':(48.05,43.6)}
    for footprint in board.GetFootprints():
        footprint.Reference().SetPosition(pt(*label_pos[footprint.GetReference()]))
    for value,x,y,size in [('48 V / 24 V BUCK',52.5,28.5,1.5),(f'20 W   200 kHz   REV {REVISION.upper()}',52.5,31.25,.96),
                           ('48V+',23.7,53.6,.86),('GND',23.5,42.2,.86),('24V+',81.5,64.1,.86),('GND',81.5,53.7,.86),
                           ('VIN 48 VDC',31.,68.5,1.06),('VOUT 24 VDC',74.,68.5,1.06),
                           ('FRA: TP3 / TP4',57.,63.4,.85),('EDGE 80 x 60 mm',52.5,74.8,.84)]:
        pcb_text(board,value,x,y,size)


STACKUP = '''(stackup
 (layer "F.SilkS" (type "Top Silk Screen"))
 (layer "F.Mask" (type "Top Solder Mask"))
 (layer "F.Cu" (type "copper") (thickness 0.07))
 (layer "dielectric 1" (type "core") (thickness 0.18) (material "FR4") (epsilon_r 4.2) (loss_tangent 0.02))
 (layer "In1.Cu" (type "copper") (thickness 0.035))
 (layer "dielectric 2" (type "core") (thickness 1.03) (material "FR4") (epsilon_r 4.2) (loss_tangent 0.02))
 (layer "In2.Cu" (type "copper") (thickness 0.035))
 (layer "dielectric 3" (type "core") (thickness 0.18) (material "FR4") (epsilon_r 4.2) (loss_tangent 0.02))
 (layer "B.Cu" (type "copper") (thickness 0.07))
 (layer "B.Mask" (type "Bottom Solder Mask"))
 (layer "B.SilkS" (type "Bottom Silk Screen")))'''


def describe(board,pads):
    physical=defaultdict(list)
    via_rows=[]
    for item in board.GetTracks():
        name=item.GetNetname().lstrip('/')
        if isinstance(item,k.PCB_VIA):
            via_rows.append({'net':name,'xy_mm':millimetres(item.GetPosition()),'diameter_mm':k.ToMM(item.GetWidth(FRONT)),'hole_mm':k.ToMM(item.GetDrillValue())})
        else:
            physical[name].append({'a_mm':millimetres(item.GetStart()),'b_mm':millimetres(item.GetEnd()),'layer':board.GetLayerName(item.GetLayer()),
                                    'length_mm':round(k.ToMM(item.GetLength()),5),'width_mm':k.ToMM(item.GetWidth())})
    write_json('native_geometry.json', {'rev':REVISION,'outline_mm':BOUNDS,'copper_mm':[.07,.035,.035,.07],
               'dielectric_mm':[.18,1.03,.18],'dielectric_r':4.2,'nominal_via_plating_mm':.025,'placement':PLACE,
               'pads_mm':{f'{ref}.{n}':value for (ref,n),value in pads.items()},'routes':physical,'vias':via_rows,
               'ground_pour':['F.Cu','In1.Cu','In2.Cu','B.Cu'],
               'inductor_keepout_mm': [60.55,40.45,67.45,53.75]})


if __name__=='__main__':
    make_local_footprints()
    board,nets,pads=load_board(Path(sys.argv[1]))
    describe(board,pads)
    route(board,nets,pads)
    describe(board,pads)
    board.BuildConnectivity()
    k.ZONE_FILLER(board).Fill(board.Zones())
    target=ROOT/f'{NAME}.kicad_pcb'
    k.SaveBoard(str(target),board)
    text=target.read_text(encoding='utf8')
    text=text.replace('(setup\n','(setup\n'+STACKUP+'\n',1)
    target.write_text(text,encoding='utf8')
    write_json(f'{NAME}.kicad_pro',{'meta':{'filename':f'{NAME}.kicad_pro','version':1},'board':{'design_settings':{
        'meta':{'version':2},'drc_exclusions':[], 'rules':{'min_clearance':.20,'min_track_width':.20,
        'min_copper_edge_clearance':.40,'min_hole_clearance':.25,'min_hole_to_hole':.25,
        'min_via_diameter':.60,'min_through_hole_diameter':.30,'min_via_annular_width':.10,
        'min_text_height':.80,'min_text_thickness':.08}}}})
