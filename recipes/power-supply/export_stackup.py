"""Export the saved KiCad board in its own Python runtime. Coordinates and thickness are mm."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re


def stack_rows(text):
    # Enter setup/stackup on token boundaries. Quoted text elsewhere can contain parentheses.
    tokens = re.finditer(r'"(?:\\.|[^"\\])*"|;[^\n]*|[()]|[^\s()";]+', text)
    heads, collecting, lists = [], False, []
    for match in tokens:
        token = match.group()
        if token.startswith(";"):
            continue
        if token == "(":
            heads.append(None)
            if collecting:
                child = []
                lists[-1].append(child)
                lists.append(child)
        elif token == ")":
            if collecting:
                if len(lists) == 1:
                    return lists[0][1:]
                lists.pop()
            if heads:
                heads.pop()
        else:
            if heads and heads[-1] is None:
                heads[-1] = token
                if heads == ["kicad_pcb", "setup", "stackup"]:
                    collecting, lists = True, [[]]
            if collecting:
                value = re.sub(r'\\(["\\])', r'\1', token[1:-1]) if token.startswith('"') else token
                lists[-1].append(value)
    return []


def layers_from_file(text, names, aliases):
    result = []
    for item in stack_rows(text):
        if not isinstance(item, list) or item[0] != "layer":
            continue
        name = aliases.get(item[1], item[1])
        props = [{}]
        for field in item[2:]:
            if field == "addsublayer" or (isinstance(field, list) and field[:1] == ["addsublayer"]):
                props.append({})
            elif isinstance(field, list) and len(field) >= 2:
                props[-1][field[0]] = field[1]
        layer_type = props[0].get("type", "")
        kind = "copper" if name in names else "dielectric" if layer_type.casefold() in ("core", "prepreg") else "surface"
        for i, fields in enumerate(props, 1):
            label = name if len(props) == 1 else f"{name} ({i}/{len(props)})"
            result.append(dict(name=label, kind=kind, type=layer_type, material=fields.get("material", ""),
                               thickness_mm=float(fields["thickness"]) if "thickness" in fields else None))
    if result:
        if [r["name"] for r in result if r["kind"] == "copper"] != names:
            raise ValueError("叠层中的铜层与 PCB 启用的铜层顺序不一致。")
    else:
        for i, name in enumerate(names):
            if i:
                result.append(dict(name=f"dielectric {i}", kind="dielectric", type="", material="", thickness_mm=None))
            result.append(dict(name=name, kind="copper", type="copper", material="", thickness_mm=None))
    return result


def extract(path):
    import pcbnew as k
    raw = path.read_bytes()
    board = k.LoadBoard(str(path.resolve()))
    outline = k.SHAPE_POLY_SET()
    if not board.GetBoardPolygonOutlines(outline, False) or outline.IsEmpty():
        raise ValueError("需要可闭合的 Edge.Cuts 板框。")
    ids = list(board.GetEnabledLayers().CuStack())
    names = [k.LayerName(layer) for layer in ids]
    layers = layers_from_file(raw.decode("utf-8-sig"), names,
                              {board.GetLayerName(layer): name for layer, name in zip(ids, names)})
    box = outline.BBox()
    origin = box.GetOrigin()

    def points(ring):
        return [[round(k.ToMM(p.x - origin.x), 3), round(k.ToMM(p.y - origin.y), 3)]
                for p in (ring.CPoint(i) for i in range(ring.PointCount()))]

    def rings(poly):
        for i in range(poly.OutlineCount()):
            yield points(poly.COutline(i))
            for j in range(poly.HoleCount(i)):
                yield points(poly.CHole(i, j))

    def contours(poly):
        return "".join("M" + " ".join(f"{x:g},{y:g}" for x, y in ring) + "Z" for ring in rings(poly))

    drills = {}
    error = k.FromMM(.01)
    for part in board.GetFootprints():
        for pad in part.Pads():
            if pad.GetDrillSize().x > 0:
                span = tuple(sorted((ids.index(pad.GetPrimaryDrillStartLayer()), ids.index(pad.GetPrimaryDrillEndLayer()))))
                pad.TransformHoleToPolygon(drills.setdefault(span, k.SHAPE_POLY_SET()), 0, error)
    for via in board.GetTracks():
        if isinstance(via, k.PCB_VIA) and via.GetDrillValue() > 0:
            span = tuple(sorted((ids.index(via.TopLayer()), ids.index(via.BottomLayer()))))
            via.GetEffectiveHoleShape().TransformToPolygon(drills.setdefault(span, k.SHAPE_POLY_SET()), error, k.ERROR_INSIDE)
    paths, path_ids = [], {}
    pos = -1
    for row in layers:
        if row["kind"] == "surface":
            continue
        if row["kind"] == "copper":
            pos += 1
            poly = k.SHAPE_POLY_SET()
            board.ConvertBrdLayerToPolygonalContours(ids[pos], poly)
            poly.Simplify()
            poly.BooleanIntersection(outline)
            level = pos
        else:
            poly = k.SHAPE_POLY_SET(outline)
            level = pos + .5
        for (first, last), holes in drills.items():
            if first <= level <= last:
                poly.BooleanSubtract(holes)
        vector = contours(poly)
        if vector not in path_ids:
            path_ids[vector] = len(paths)
            paths.append(vector)
        row["shape"] = path_ids[vector]
    from stackup_components import assembly
    parts = assembly(path,board,k,origin,layers)
    if path.read_bytes() != raw:
        raise ValueError("导出期间 PCB 已变化。")
    unfilled = sum(not zone.GetIsRuleArea() and not zone.IsFilled() for zone in board.Zones())
    model = dict(schema="hwflow.pcb-stackup.v1", board_sha256=sha256(raw).hexdigest(),
                kicad=k.GetBuildVersion(), nominal_mm=k.ToMM(board.GetDesignSettings().GetBoardThickness()),
                size_mm=[k.ToMM(box.GetWidth()), k.ToMM(box.GetHeight())], outline=list(rings(outline)),
                layers=layers, paths=paths, unfilled_zones=unfilled)
    if parts["pieces"] or parts["unresolved"]:
        model["assembly"] = dict(parts, board_sha256=model["board_sha256"])
    return model


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("pcb", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    model = extract(args.pcb)
    args.output.write_text(json.dumps(model, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")
