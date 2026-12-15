"""Regression coverage for the two mutually exclusive startup records."""
from unittest import TestCase
from copy import deepcopy
import fastjsonschema
from power_report_digital import events,draw
from power_report_data import schema
from power_workflow import read,GUIDE

class Digital(TestCase):
    def setUp(self):
        self.d=dict(evidence="D",case="bus",point="J2",command_V=30,first_drive_ms=.2,zoom_ms=[0,.4],
                    time_ms=[0,.2,.4,.6,1],bus_V=[51]*5,vcc_V=[3.3]*5,
                    pwm_duty=[0,0,.5,.54,.6],output_V=[0,0,23,28.49,28.5])
        self.validate=fastjsonschema.compile(schema(read(GUIDE))["properties"]["plots"]["properties"]["electrical"])
    def test_95_only(self):
        p={'low':self.d,'high':deepcopy(self.d)}
        self.validate(p)
        self.assertEqual(draw("electrical",p)[3]["low.t95_ms"],1)
        self.assertNotIn("接管",draw("electrical",p)[1])
        p['high']['takeover_ms']=.5
        with self.assertRaises(fastjsonschema.JsonSchemaException):self.validate(p)
    def test_no_unreached_or_unknown(self):
        for key,val in [('first_drive_ms',.01),('pwm_duty',[0,0,0,0,0]),('command_V',31),('bus_V',[0]*5)]:
            with self.assertRaises(ValueError):events({**self.d,key:val})
    def test_mixed_endpoints(self):
        h=dict(self.d);h.pop('command_V');h.pop('pwm_duty');h.update(takeover_ms=.5,gate_V=[0,0,12,0,12])
        with self.assertRaises(ValueError):draw('electrical',{'low':h,'high':self.d})
