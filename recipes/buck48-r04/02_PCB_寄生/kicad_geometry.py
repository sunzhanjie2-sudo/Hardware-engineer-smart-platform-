"""Export filled four-layer KiCad geometry. Run with KiCad 10's bundled Python."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

import pcbnew as pcb


def stackup(text, order):
    match = re.search(r"\(stackup\s", text)
    if match is None:
        raise ValueError("Board requires a native, explicit stackup")
    stack = text[match.end():]
    previous = None
    depth, copper, dielectric = 0.0, {}, []
    for entry in re.finditer(r'\(layer\s+"([^"]+)"\s+((?:\s*\([^()]*\))+)', stack):
        name, properties = entry.groups()
        thickness = re.search(r"\(thickness ([0-9.]+)\)", properties)
        if thickness is None:
            continue
        value = float(thickness.group(1))
        kind = re.search(r'\(type "?([a-z]+)"?\)', properties)
        kind = kind.group(1) if kind else ""
        if kind == "copper" and name in order:
            copper[name] = {"z_mm": depth + value / 2, "copper_mm": value}
            depth += value
            previous = name
        elif previous and kind in ("core", "prepreg"):
            er = re.search(r"\(epsilon_r ([0-9.]+)\)", properties)
            dielectric.append({"after": previous, "thickness_mm": value,
                               "er": float(er.group(1)) if er is not None else None})
            depth += value
        if "B.Cu" in copper:
            break
    if list(copper) != order or len(dielectric) != len(order) - 1:
        raise ValueError(f"Incomplete stackup: {copper}, {dielectric}")
    if any(row["er"] is None for row in dielectric):
        raise ValueError("Missing dielectric permittivity in stackup")
    return {"copper": copper, "dielectric": dielectric, "thickness_mm": depth}


def export(file):
    board = pcb.LoadBoard(str(file.resolve()))
    shape = pcb.SHAPE_POLY_SET()
    if not board.GetBoardPolygonOutlines(shape, False):
        raise ValueError("Edge.Cuts must be a closed perimeter")
    bounds = board.GetBoardEdgesBoundingBox()
    origin = bounds.GetOrigin()
    origin_x, origin_y = origin.x, origin.y
    indices = [pcb.F_Cu, pcb.In1_Cu, pcb.In2_Cu, pcb.B_Cu]
    if board.GetCopperLayerCount() != len(indices):
        raise ValueError("Only four-layer stackup is supported")
    names = {index: board.GetLayerName(index) for index in indices}

    def xy(pos):
        return [pcb.ToMM(pos.x - origin_x), pcb.ToMM(pos.y - origin_y)]

    def rings(polygons):
        def coord(ring):
            return [xy(ring.CPoint(i)) for i in range(ring.PointCount())]

        return [dict(shell=coord(polygons.COutline(i)), holes=[coord(polygons.CHole(i, j))
                    for j in range(polygons.HoleCount(i))]) for i in range(polygons.OutlineCount())]

    def box(item):
        return [*xy(item.GetOrigin()), *xy(item.GetEnd())]

    board_outline = rings(shape)
    tracks, vias, pads, via_pads, polygons, footprints, holes = [], [], [], [], [], {}, []
    for item in board.GetTracks():
        ident = item.m_Uuid.AsString()
        net = item.GetNetname()
        if isinstance(item, pcb.PCB_VIA):
            conductive = [index for index in indices if item.IsOnLayer(index)]
            layers = [names[index] for index in conductive]
            vias.append(dict(id=ident, net=net, at=xy(item.GetPosition()), layers=layers,
                             drill_mm=pcb.ToMM(item.GetDrillValue())))
            via_pads.extend(dict(layer=names[index], net=net, at=xy(item.GetPosition()),
                                 radius_mm=pcb.ToMM(item.GetWidth(index)) / 2) for index in conductive)
        elif isinstance(item, pcb.PCB_ARC):
            raise ValueError(f"Unexpected curved copper track requiring geometry adapter: {ident}")
        else:
            tracks.append(dict(id=ident, net=net, layer=names[item.GetLayer()], start=xy(item.GetStart()),
                               end=xy(item.GetEnd()), width_mm=pcb.ToMM(item.GetWidth())))

    for item in board.GetFootprints():
        ref = item.GetReference()
        footprints[ref] = dict(at=xy(item.GetPosition()), bounds=box(item.GetBoundingBox(False, False)),
                               front=item.GetLayer() == pcb.F_Cu, value=item.GetValue())
        for pad in item.Pads():
            net = pad.GetNetname()
            layers = [index for index in indices if pad.IsOnLayer(index)]
            drilled = pcb.ToMM(pad.GetDrillSizeX())
            if drilled > 0:
                holes.append(dict(at=xy(pad.GetPosition()), drill_mm=drilled, ref=ref + "." + pad.GetNumber()))
            if drilled > 0 and pad.GetAttribute() == pcb.PAD_ATTRIB_PTH:
                vias.append(dict(id=ref + "." + pad.GetNumber(), net=net, at=xy(pad.GetPosition()),
                                 layers=[names[index] for index in layers], drill_mm=drilled))
            for index in layers:
                pads.append(dict(pad=ref + "." + pad.GetNumber(), layer=names[index], net=net,
                                 at=xy(pad.GetPosition()), polygons=rings(pad.GetEffectivePolygon(index))))

    for zone in board.Zones():
        if zone.GetIsRuleArea():
            continue
        for index in indices:
            if zone.IsOnLayer(index) and zone.HasFilledPolysForLayer(index):
                polygons.append(dict(layer=names[index], net=zone.GetNetname(),
                                     polygons=rings(zone.GetFilledPolysList(index))))
    if not polygons:
        raise ValueError("Board requires filled native copper zones")
    return dict(schema="buck-layout-geometry.v1", board_name=file.name,
                board_sha256=sha256(file.read_bytes()).hexdigest(), origin_kicad_mm=[pcb.ToMM(origin_x), pcb.ToMM(origin_y)],
                outline=board_outline, stack=stackup(file.read_text(encoding="utf-8"), list(names.values())),
                tracks=tracks, vias=vias, pads=pads, via_pads=via_pads, filled_zones=polygons,
                holes=holes, footprints=footprints)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("board", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    result = export(args.board)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(result["board_sha256"], result["stack"], len(result["tracks"]), len(result["vias"]))


if __name__ == "__main__":
    main()
