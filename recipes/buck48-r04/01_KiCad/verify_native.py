"""Cross-check the reviewed circuit against native XML, PCB pads and KiCad reports."""
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import pcbnew as k

from make_schematic import NAME, ROOT


def load(filename):
    return json.loads((ROOT/filename).read_text(encoding='utf-8-sig'))


def sha(filename):
    return hashlib.sha256((ROOT/filename).read_bytes()).hexdigest()


def check():
    contract=load('circuit.json')
    parts={part['ref']:part for part in contract['bom']}
    native=ET.parse(ROOT/f'{NAME}.net.xml')
    components={c.get('ref'):c for c in native.findall('./components/comp')}
    assert set(parts)==set(components)
    pin_nets={(n.get('ref'),n.get('pin')):net.get('name').lstrip('/')
              for net in native.findall('./nets/net') for n in net.findall('node') if n.get('ref') in parts}
    expected_pin_keys={(ref,pin) for ref,part in parts.items() for pin in part['pins']}
    assert set(pin_nets)==expected_pin_keys
    board=k.LoadBoard(str(ROOT/f'{NAME}.kicad_pcb'))
    footprints={fp.GetReference():fp for fp in board.GetFootprints()}
    assert set(footprints)==set(components)
    for ref, part in parts.items():
        c=components[ref]
        fp=footprints[ref]
        assert c.findtext('value')==fp.GetValue()==part['value'], ref
        fp_id=fp.GetFPID()
        library_footprint=f'{fp_id.GetLibNickname()}:{fp_id.GetLibItemName()}'
        assert c.findtext('footprint')==library_footprint==part['footprint'], ref
        assert (len(c.findall("./property[@name='dnp']"))==1)==part['dnp'], ref
        assert (bool(fp.GetAttributes() & k.FP_DNP))==part['dnp'], ref
        pads={pad.GetNumber():pad for pad in fp.Pads() if pad.GetNumber()}
        assert set(pads)==set(part['pins']), ref
        for pin, wanted in part['pins'].items():
            node=pin_nets[ref,pin]
            if wanted is None:
                assert node.startswith('unconnected-'), (ref,pin,node)
            else:
                assert node==wanted, (ref,pin,node,wanted)
            assert pads[pin].GetNetname().lstrip('/')==node, (ref,pin,node)
    erc_report=load('ERC.json')
    drc_report=load('DRC.json')
    results={
        'ERC':sum(len(sheet['violations']) for sheet in erc_report['sheets']),
        'DRC':len(drc_report['violations']),
        'unconnected':len(drc_report['unconnected_items']),
        'schematic_parity':len(drc_report['schematic_parity']),
    }
    assert not any(results.values()), results
    counts={'smd_footprints':len(footprints),'electrical_pad_numbers':len(expected_pin_keys),'board_copper_layers':board.GetCopperLayerCount(),
            'through_vias':sum(isinstance(item,k.PCB_VIA) for item in board.GetTracks()),'pcb_tracks':sum(not isinstance(item,k.PCB_VIA) for item in board.GetTracks())}
    fills={board.GetLayerName(z.GetLayer()):round(z.GetFilledPolysList(z.GetLayer()).Area()/1e12,3)
           for z in board.Zones() if not z.GetIsRuleArea() and z.GetNetname()=='/GND'}
    assert len(fills)==4 and all(a>4000 for a in fills.values()), fills
    result={'rev':contract['revision'],'native_kicad':k.Version(),'violations':results,'counts':counts,'filled_GND_mm2':fills,
            'sha256':{f:sha(f) for f in ('circuit.json',f'{NAME}.kicad_sch',f'{NAME}.kicad_pcb',f'{NAME}.net.xml','ERC.json','DRC.json')},
            'pin_nets':{f'{r}.{p}':n for (r,p),n in sorted(pin_nets.items())}}
    (ROOT/'verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(results,counts,fills)


if __name__=='__main__':
    check()
