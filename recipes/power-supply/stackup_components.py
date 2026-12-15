"""Offline component meshes. KiCad supplies placement, transforms and STEP tessellation.
Unlinked QR packages are deliberately tagged as schematic bodies, never CAD evidence.
No external modules are needed in KiCad's Python environment.
"""
from base64 import b64encode
from math import cos, sin, pi, sqrt, isfinite
from pathlib import Path
import json
import struct
import subprocess
import sys
import tempfile

# Local board axes in mm: right, down, and up from the mounting surface.
# Position, unit normal (snorm8), sRGB. Three consecutive vertices per triangle.
VERTEX = struct.Struct("<3f3b3B")
LIMIT = 20 * 1024**2
IDENTITY = (1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1)


def norm(v):
    n = sqrt(sum(x*x for x in v)) or 1
    return tuple(x/n for x in v)


def cross(u, v):
    return (u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0])


def vec(m, p, w=0):
    return tuple(p[0]*m[i]+p[1]*m[4+i]+p[2]*m[8+i]+w*m[12+i] for i in range(3))


def matrix(node):
    if 'matrix' in node:
        return node['matrix']
    x,y,z,w = node.get('rotation',(0,0,0,1))
    a,b,c = node.get('scale',(1,1,1))
    return (a*(1-2*y*y-2*z*z),a*2*(x*y+w*z),a*2*(x*z-w*y),0,
            b*2*(x*y-w*z),b*(1-2*x*x-2*z*z),b*2*(y*z+w*x),0,
            c*2*(x*z+w*y),c*2*(y*z-w*x),c*(1-2*x*x-2*y*y),0,
            *node.get('translation',(0,0,0)),1)


def mul(a,b):
    return tuple(sum(a[k*4+i]*b[4*j+k] for k in range(4)) for j in range(4) for i in range(4))


def pack(p,n,rgb):
    if not all(isfinite(f) and abs(f) < 100000 for f in p):
        raise ValueError("invalid component coordinates")
    return VERTEX.pack(*p,*(round(127*f) for f in norm(n)),*rgb)


def model_meshes(raw, parts, origin, height):
    """Read only the indexed triangles in a GLB just written by the local KiCad CLI."""
    magic, version, length, size, kind = struct.unpack_from('<4s4I',raw)
    if (magic,version,length,kind) != (b'glTF',2,len(raw),0x4e4f534a):
        raise ValueError('not a GLB 2.0 file')
    scene = json.loads(raw[20:20+size])
    binary = memoryview(raw)[28+size:]
    result = {}
    total = 0

    def array(i):
        item = scene['accessors'][i]
        view = scene['bufferViews'][item['bufferView']]
        fmt = struct.Struct({(5126,'VEC3'):'<3f',(5125,'SCALAR'):'<I',
                             (5123,'SCALAR'):'<H',(5121,'SCALAR'):'<B'}[item['componentType'],item['type']])
        start = item.get('byteOffset',0)+view.get('byteOffset',0)
        step = view.get('byteStride',fmt.size)
        return [fmt.unpack_from(binary,start+step*j) for j in range(item['count'])]

    def visit(i,parent,ref=None):
        nonlocal total
        node=scene['nodes'][i]
        m=mul(parent,matrix(node))
        if ref is None and node.get('name') in parts:
            ref=node['name']
        if ref is not None and 'mesh' in node:
            dst=result.setdefault(ref,bytearray())
            top=height if parts[ref]['side']=='F' else 0.
            # Inverse transpose for a normal even when a CAD attachment has nonuniform scale.
            a,b,c=m[:3],m[4:7],m[8:11]
            bc=cross(b,c)
            sign=-1 if sum(u*v for u,v in zip(a,bc)) < 0 else 1
            nm=tuple(sign*x for v in (bc,cross(c,a),cross(a,b)) for x in (*v,0))+(0,0,0,1)
            for sub in scene['meshes'][node['mesh']]['primitives']:
                if sub.get('mode',4)!=4:
                    continue
                material=scene.get('materials',[])[sub['material']] if 'material' in sub else {}
                color=material.get('pbrMetallicRoughness',{}).get('baseColorFactor',[.44]*3)
                rgb=tuple(round(255*max(0,min(1,f))**(1/2.2)) for f in color[:3])
                attrs=sub['attributes']
                vertices=[]
                for p,n in zip(array(attrs['POSITION']),array(attrs['NORMAL'])):
                    x,z,y=vec(m,p,1)
                    nx,nz,ny=vec(nm,n)
                    vertices.append(pack((1000*x-origin[0],1000*y-origin[1],1000*z-top),(nx,ny,nz),rgb))
                ids=array(sub['indices']) if 'indices' in sub else [(i,) for i in range(len(vertices))]
                total+=len(ids)*VERTEX.size
                if total>LIMIT or len(ids)%3:
                    raise ValueError('component triangle budget')
                dst.extend(b''.join(vertices[j] for j, in ids))
        for child in node.get('children',[]):
            visit(child,m,ref)

    for root in scene['scenes'][scene.get('scene',0)]['nodes']:
        visit(root,IDENTITY)
    return result


def load_cad(path, parts, origin, height):
    cli=Path(sys.executable).with_name('kicad-cli.exe' if sys.platform=='win32' else 'kicad-cli')
    if not cli.is_file():
        return {}
    with tempfile.TemporaryDirectory() as tmp:
        out=Path(tmp)/'components.glb'
        proc=subprocess.run([str(cli),'pcb','export','glb','--no-board-body','--no-dnp','--subst-models',
                             '--user-origin','0x0mm','-o',str(out),str(path.resolve())],
                            capture_output=True,timeout=108)
        if proc.returncode or not out.is_file() or out.stat().st_size>80*1024**2:
            return {}
        return model_meshes(out.read_bytes(),parts,origin,height)


class Shape:
    """Simple lofted bodies, wire and lead primitives in the footprint's own frame."""
    def __init__(self,xy,angle,bottom):
        self.mesh=bytearray()
        self.x,self.y=xy
        self.c,self.s=cos(angle),sin(angle)
        self.sign=-1 if bottom else 1

    def vertex(self,p,n,color):
        def rotation(x,y,z):
            y*=self.sign
            return self.c*x+self.s*y,self.c*y-self.s*x,z*self.sign
        x,y,z=rotation(*p)
        return pack((self.x+x,self.y+y,z),rotation(*n),color)

    def join(self,rings):
        for a,b in zip(rings,rings[1:]):
            for i in range(len(a)):
                self.mesh.extend(a[i-1]+a[i]+b[i]+a[i-1]+b[i]+b[i-1])

    def box(self,x,y,z,w,d,h,color,r=.09):
        # Rounded corners and bevels catch light at a shallow viewing angle.
        r=min(r,.45*w,.45*d,.48*h)
        bevel=min(r*.55,.38)
        contour=[]
        for q,(u,v) in enumerate(((1,1),(-1,1),(-1,-1),(1,-1))):
            for j in range(5):
                a=(q+j/4)*pi/2
                contour.append((x+u*(w/2-r),y+v*(d/2-r),cos(a),sin(a)))
        def ring(height,rad,nz):
            return [self.vertex((cx+dx*rad,cy+dy*rad,height),(dx,dy,nz),color) for cx,cy,dx,dy in contour]
        self.join([ring(z,r-bevel,-1.4),ring(z+bevel,r,0),ring(z+h-bevel,r,0),ring(z+h,r-bevel,1.4)])
        for level,nz in ((z,-1),(z+h,1)):
            vs=[self.vertex((cx+dx*(r-bevel),cy+dy*(r-bevel),level),(0,0,nz),color)
                for cx,cy,dx,dy in contour]
            center=self.vertex((x,y,level),(0,0,nz),color)
            for j in range(len(vs)):
                self.mesh.extend(center+vs[j]+vs[j-1])

    def tube(self,p,q,r,color,sides=16):
        axis=norm(tuple(b-a for a,b in zip(p,q)))
        u=norm(cross(axis,(0,1,0) if abs(axis[1])<.9 else (1,0,0)))
        v=cross(axis,u)
        normals=[tuple(cos(2*pi*j/sides)*a+sin(2*pi*j/sides)*b for a,b in zip(u,v)) for j in range(sides)]
        rings=[]
        for start,sgn in ((p,-1),(q,1)):
            pts=[tuple(a+r*b for a,b in zip(start,n)) for n in normals]
            rings.append([self.vertex(pt,n,color) for pt,n in zip(pts,normals)])
            cap=tuple(sgn*a for a in axis)
            center=self.vertex(start,cap,color)
            vs=[self.vertex(pt,cap,color) for pt in pts]
            for j in range(sides):
                self.mesh.extend(center+vs[j-1]+vs[j])
        self.join(rings)

    def cylinder(self,x,y,z,r,h,color,sides=24):
        self.tube((x,y,z),(x,y,z+h),r,color,sides)


def qr_body(name,position,angle,flipped):
    """Known QR footprints only. XY is the package drawing, Z is illustrative."""
    f=Shape(position,angle*pi/180,flipped)
    flat,roundpart,wire=f.box,f.cylinder,f.tube
    silver=(193,200,200); graphite=(48,56,64); black=(31,38,43); ivory=(221,222,209)
    blue=(41,102,163); green=(32,142,111); gold=(221,151,50)
    if name in ('MKP_31p5x22_P27p5','MKP_18x9_P15'):
        w,d,h,pitch=(31.5,22,28,27.5) if name.startswith('MKP_31') else (18,9,16,15)
        x=pitch/2
        for cx in (0,pitch):roundpart(cx,0,-2.5,.48,3.6,silver)
        flat(x,0,.32,w,d,h,blue,1.25)
        flat(x,0,.25,w-.72,d-.72,.9,(31,67,105),.35)
        flat(x,0,h+.32,w-1.25,d-1.25,.12,(50,111,169),.5)
    elif name=='PQ32_30_AUX_Primary_Provisional':
        # Horizontal mounting, winding axis Z. Keep the center winding visible at both windows.
        for x,ys in [(-11.43,(-5.08,2.54,7.62,12.7)),(11.43,(5.08,10.16))]:
            for y in ys: roundpart(x,y,-2.6,.54,5.2,silver)
            flat(x,3.8,.18,6.2,22.8,2.4,black,.7)
        roundpart(0,0,6.25,13,19.25,(149,78,26),64)
        for z in (6.2,25.1):roundpart(0,0,z,13.6,1.0,black,64)
        for z in (7.4,8.14,8.88,23.82,24.56):
            roundpart(0,0,z,13.18,.58,(192,105,41),64)
        roundpart(0,0,9.4,13.34,14.18,(243,179,53),64)
        for z in (10,14.5,19.1,22.5): roundpart(0,0,z,13.39,.24,gold,64)
        for z in (1.42,26.12):
            flat(0,0,z,32.2,21.2,5.07,graphite,2.1)
            roundpart(0,0,z,15.7,5.05,graphite,64)
        for sign in (-1,1):
            for z in (6.27,16.47):flat(sign*14.98,0,z,2.24,18.4,10.03,graphite,.52)
            flat(sign*14.98,0,16,2.04,18.0,1,black,.15)
        # Retaining band around the outer limbs of the core.
        flat(0,0,31.18,32.3,8.5,.22,(71,79,85))
        for x in (-16.12,16.12):flat(x,0,1.6,.21,8.5,29.7,(63,73,81))
    elif name=='R_RSF5SS_Upright_P7.62mm':
        roundpart(0,0,-2.5,.43,24.3,silver)
        roundpart(0,0,1.6,3.25,18.0,(116,157,157),32)
        for z in (1.4,19.2):roundpart(0,0,z,3.12,.84,(91,124,125))
        for z in (1.05,20.0):roundpart(0,0,z,2.53,.46,(113,145,147))
        wire((0,0,21.6),(1.0,0,22.4),.43,silver)
        wire((.9,0,22.4),(6.76,0,22.4),.43,silver)
        wire((6.60,0,22.4),(7.62,0,21.4),.43,silver)
        roundpart(7.62,0,-2.5,.43,24,silver)
    elif name=='MKDS5_2P_P7p62':
        flat(3.81,0,.11,16.4,15.6,13.5,green,.38)
        for x in (0,7.62):
            roundpart(x,0,-2.9,.6,3.6,silver)
            flat(x,-.96,13.2,7.33,11.65,4.2,green,.54)
            roundpart(x,0,17.4,2.83,.17,(14,74,65))
            roundpart(x,0,17.53,2.18,.2,silver)
            flat(x,0,17.735,3.98,.54,.06,graphite)
            flat(x,7.8,3.9,5.95,.2,6.7,(12,68,57))
            flat(x,7.92,4.48,4.74,.1,5.26,black)
            flat(x,8.01,4.56,4.1,.08,.54,silver)
    elif name=='D2PAK_HV_Diode_KTab2':
        flat(1.42,0,.02,10.15,9.6,1.25,silver,.28)
        flat(0,0,1.03,9.35,10.4,3.57,graphite,.43)
        for y in (-2.54,2.54):
            flat(-6.79,y,.06,2.25,1.08,.57,silver)
            flat(-5.84,y,.25,.65,1.08,2.24,silver)
            flat(-5.08,y,2,1.9,1.08,.6,silver)
    elif name=='LTO030_P5p08':
        for x in (0,5.08):flat(x,0,-2.45,.76,.59,7.2,silver)
        flat(2.54,-1.0,3.3,10.5,4.6,10,graphite,.28)
        flat(2.54,-2.32,12.8,10.5,1.65,6.2,(135,145,150),.2)
        wire((2.54,-3.19,16.1),(2.54,-1.45,16.1),1.76,black,32)
    elif name=='VO617A_D4_SMD_Option8':
        flat(0,0,.7,6.5,4.6,3.6,ivory,.33)
        roundpart(-2.14,-1.24,4.3,.43,.06,(80,84,86))
        for sign in (-1,1):
            for y in (-1.27,1.27):
                flat(sign*4.1,y,2.05,2.15,.79,.34,silver)
                flat(sign*5.05,y,.12,.34,.79,2.2,silver)
                flat(sign*5.68,y,.04,1.45,.8,.34,silver)
    return f.mesh


def assembly(path,board,k,origin,layers):
    xy=k.ToMM(origin)
    parts={}
    for f in board.GetFootprints():
        if f.IsDNP():
            continue
        key=f.GetReference()
        ident=f.GetFPID()
        def string(v):
            return str(v.wx_str() if hasattr(v,'wx_str') else v)
        lib=string(ident.GetLibNickname())
        item=string(ident.GetLibItemName())
        if not len(f.Models()) and (item.startswith('TestPoint_Pad') or lib in ('MountingHole','Fiducial','Symbol')):
            continue
        if not key or key in parts:
            raise ValueError('ambiguous reference')
        at=[round(c-o,5) for c,o in zip(k.ToMM(f.GetPosition()),xy)]
        parts[key]=dict(ref=key,footprint=lib+':'+item,value=f.GetValue(),side='B' if f.IsFlipped() else 'F',
                        origin_mm=at,angle=f.GetOrientationDegrees(),linked=bool(len(f.Models())))
    h=sum(row['thickness_mm'] or 0 for row in layers if row['kind']!='surface')
    if not h:h=k.ToMM(board.GetDesignSettings().GetBoardThickness())
    cad={}
    if any(p['linked'] for p in parts.values()):
        try:
            cad=load_cad(path,parts,xy,h)
        except (ValueError,KeyError,IndexError,OSError,struct.error,subprocess.TimeoutExpired):
            # Never invent an attachment if the CAD exporter cannot read a library.
            cad={}
    items=[]
    missing=[]
    budget=LIMIT
    for key,p in sorted(parts.items()):
        p.pop('linked')
        raw=cad.get(key)
        mode='kicad'
        if not raw and p['footprint'].startswith('QR:'):
            raw=qr_body(p['footprint'][3:],p['origin_mm'],p['angle'],p['side']=='B')
            mode='package'
        if not raw or len(raw)>budget:
            missing.append(key)
            continue
        budget-=len(raw)
        items.append(dict(p,source=mode,mesh=b64encode(raw).decode('ascii')))
    return dict(schema='hwflow.pcb-parts.v1',pieces=items,unresolved=missing)
