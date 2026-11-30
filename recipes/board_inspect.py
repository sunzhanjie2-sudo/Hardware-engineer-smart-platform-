"""Read native PCB placement and DFM dimensions, in mm relative to upper-left board bounds."""
import json
import sys
from pathlib import Path
import pcbnew as k

board=k.LoadBoard(sys.argv[1])
perimeter=k.SHAPE_POLY_SET()
if not board.GetBoardPolygonOutlines(perimeter,False):
    raise ValueError("Edge.Cuts must form a closed board outline")
edges=perimeter.BBox()
origin=edges.GetOrigin()
def xy(p):
    return [k.ToMM(p.x-origin.x),k.ToMM(p.y-origin.y)]

def box(b):
    return [*xy(b.GetOrigin()),*xy(b.GetEnd())]

parts={}
drills=[]
rings=[]
holes=[]
for fp in board.GetFootprints():
    ref=fp.GetReference()
    parts[ref]={"at_mm":xy(fp.GetPosition()),"bounds_mm":box(fp.GetBoundingBox(False,False)),
                "side":"top" if fp.GetLayer()==k.F_Cu else "bottom",
                "models":[str(m.m_Filename) for m in fp.Models()],"dnp":bool(fp.GetAttributes()&k.FP_DNP)}
    for pad in fp.Pads():
        size=pad.GetDrillSize()
        d=min(size.x,size.y)
        if d>0:
            drills.append(k.ToMM(d))
            holes.append({"ref":ref,"pin":pad.GetNumber(),"at_mm":xy(pad.GetPosition()),
                          "drill_mm":[k.ToMM(size.x),k.ToMM(size.y)],"plated":pad.GetAttribute()!=k.PAD_ATTRIB_NPTH})
tracks=[]
for t in board.GetTracks():
    if isinstance(t,k.PCB_VIA):
        drills.append(k.ToMM(t.GetDrillValue()))
        rings.append(k.ToMM(t.GetWidth(k.F_Cu)-t.GetDrillValue())/2)
    else:
        tracks.append(k.ToMM(t.GetWidth()))
layers=[board.GetLayerName(i) for i in board.GetEnabledLayers().CuStack()]
out={"schema":"hwflow.board-geometry.v1","frame":"PCB 上方看，板框包围盒左上角为原点，X 向右，Y 向下，mm",
     "size_mm":[k.ToMM(edges.GetWidth()),k.ToMM(edges.GetHeight())],
     "thickness_mm":k.ToMM(board.GetDesignSettings().GetBoardThickness()),"copper_layers":layers,
     "footprints":parts,"holes":holes,"min_track_mm":min(tracks,default=None),
     "min_drill_mm":min(drills,default=None),"min_via_annular_mm":min(rings,default=None)}
Path(sys.argv[2]).write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
