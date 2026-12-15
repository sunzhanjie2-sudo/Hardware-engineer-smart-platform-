"""Offline component export, legacy reports, and board coordinates."""
from base64 import b64encode
from copy import deepcopy
from pathlib import Path
from runpy import run_path
from struct import pack,iter_unpack
import json
import unittest
from pcb_stackup import ASSETS, SCHEMA, component, validate

CAD=run_path(str(ASSETS/'stackup_components.py'))
HASH='5'*64

def fixture():
    mesh=CAD['qr_body']('MKP_18x9_P15',(5,5),0,False)
    part=dict(ref='C3',source='package',side='F',footprint='QR:MKP_18x9_P15',value='15n',mesh=b64encode(mesh).decode())
    return dict(schema=SCHEMA,board_sha256=HASH,size_mm=[22,12],outline=[[[0,0],[22,0],[22,12],[0,12]]],
                nominal_mm=1.6,paths=['M0,0 22,0 22,12 0,12Z'],
                layers=[dict(kind='copper',name='F.Cu',type='copper',material='',shape=0,thickness_mm=.07)],
                assembly=dict(schema='hwflow.pcb-parts.v1',board_sha256=HASH,pieces=[part],unresolved=[]))

class TestParts(unittest.TestCase):
    def test_body_and_legacy(self):
        data=fixture()
        old=deepcopy(data);del old['assembly']
        html,h=component(old,HASH)
        self.assertNotIn('显示器件',html)
        self.assertIn((ASSETS/'stackup-view-v1.js').read_text('utf8'),html)
        new,digest=component(data,HASH)
        self.assertNotEqual(h,digest)
        self.assertIn('显示器件',new)
        self.assertIn('C3 按封装示意',new)
        self.assertEqual(data['layers'],old['layers'])
        data['assembly'].update(pieces=[],unresolved=['C3'])
        missing,_=component(data,HASH)
        self.assertIn('未取得三维模型的位号有 C3',missing)
        self.assertNotIn('显示器件',missing)

    def test_bad_board_and_bad_buffers(self):
        for error in ('board','nan','empty','corrupt','duplicates'):
            data=fixture()
            group=data['assembly']
            if error=='board':group['board_sha256']='b'*64
            if error=='duplicates':group['unresolved']=['C3']
            if error=='corrupt':group['pieces'][0]['mesh']='Zg=='
            if error=='empty':group['pieces'][0]['mesh']=''
            if error=='nan':group['pieces'][0]['mesh']=b64encode(pack('<f50x',float('nan'))).decode()
            with self.assertRaises(ValueError,msg=error):validate(data,HASH)

    def test_package_transform_and_unassigned(self):
        body=CAD['qr_body']
        self.assertFalse(body('Unknown',(0,0),0,False))
        pts=list(iter_unpack('<3f6x',body('MKP_18x9_P15',(24,8),180,False)))
        self.assertAlmostEqual(min(t[0] for t in pts),7.5)
        self.assertAlmostEqual(max(t[0] for t in pts),25.5)
        pts=list(iter_unpack('<3f6x',body('LTO030_P5p08',(36,53),90,False)))
        self.assertAlmostEqual(min(t[1] for t in pts),45.21,places=4)
        self.assertAlmostEqual(max(t[1] for t in pts),55.71,places=4)

    def test_glb_rotation_mounting_side_and_origin(self):
        # A nested, 90 degree rotated 1 mm triangle in KiCad's Y-up glTF frame.
        raw=pack('<18f3H',0,0,0,.001,0,0,0,0,.001,*(0,1,0)*3,0,1,2)
        doc=dict(nodes=[dict(name='Q1',children=[1],translation=[.010,.0016,.020]),
                        dict(mesh=0,rotation=[0,.5**.5,0,.5**.5])],
                 scene=0,scenes=[dict(nodes=[0])],meshes=[dict(primitives=[dict(
                     attributes={'POSITION':0,'NORMAL':1},indices=2)])],
                 bufferViews=[dict(byteOffset=0)],
                 accessors=[dict(bufferView=0,byteOffset=i,componentType=t,count=3,type=k)
                            for i,t,k in ((0,5126,'VEC3'),(36,5126,'VEC3'),(72,5123,'SCALAR'))])
        js=json.dumps(doc).encode()
        raw=pack('<4s4I',b'glTF',2,28+len(js)+len(raw),len(js),0x4e4f534a)+js+pack('<2I',len(raw),0x004e4942)+raw
        for side,z in [('F',0),('B',1.6)]:
            bodies=CAD['model_meshes'](raw,dict(Q1=dict(side=side)),(4,7),1.6)
            pts=list(iter_unpack('<3f3b3B',bodies['Q1']))
            self.assertEqual([p[:2] for p in pts],[(6.,13.),(6.,12.),(7.,13.)])
            self.assertAlmostEqual(pts[0][2],z,places=5)
            self.assertEqual(pts[0][3:6],(0,0,127))

if __name__=='__main__':
    unittest.main()
