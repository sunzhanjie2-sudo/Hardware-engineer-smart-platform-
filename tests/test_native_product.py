"""Opt-in integration with the installed KiCad, LTspice, Elmer and C compiler."""
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from acceptance import Acceptance
from engineering import Engineering
from hub import Library
from product_engine import RECIPE, read
from product_flow import arguments,configure,execute,preset
from product_release import verify_zip
from power_workflow import SNAPSHOT, TEMPLATE


@unittest.skipUnless(os.environ.get("HWFLOW_NATIVE_TEST")=="1","需要本机工程软件")
class NativeProduct(unittest.TestCase):
    def test_external_tools_and_digital_contract(self):
        root=Path(self.enterContext(tempfile.TemporaryDirectory(dir=os.environ.get("HWFLOW_NATIVE_TEST_ROOT"))))
        board=root/"fixture"
        board.mkdir()
        lib=Library(root/"data")
        self.addCleanup(lib.db.close)
        ledger=Acceptance(lib.db)
        f=Engineering(lib,ledger)
        p=lib.add_project("数字接口联调样例",str(board))
        rev=ledger.new_revision(p,"T01")
        cli=Path(f.plan(rev)["cli"])
        template=cli.parent.parent/"share/kicad/template/STM32H7_DevEBox"
        for ext in ("kicad_pro","kicad_sch","kicad_pcb"):
            shutil.copyfile(template/("DevEBox."+ext),board/("DevEBox."+ext))
        # The carrier template provides a mechanical reference rectangle. This test board uses it as its perimeter.
        pcb=board/"DevEBox.kicad_pcb"
        pcb.write_text(pcb.read_text(encoding="utf-8").replace('(layer "Margin")','(layer "Edge.Cuts")',1),encoding="utf-8")
        f.bind(rev,board/"DevEBox.kicad_pro")
        heat=board/"thermal"
        shutil.copytree(RECIPE.parent.parent/"examples/thermal-reference",heat)
        (board/"divider.cir").write_text("Adapter reference\nVin in 0 10\nR1 in out 1k\nR2 out 0 1k\n.tran 0 1m 0 5u\n"
                                         ".meas tran result AVG V(out) FROM 0.2m TO 1m\n.end\n",encoding="ascii")
        (board/"firmware.c").write_text("volatile unsigned trip;\nvoid Reset_Handler(void){trip=HW_PROTECT_COUNTS;}\n",encoding="ascii")
        cfg=preset("kicad")
        cfg.update(workflow="power-supply",rails=[{"id":"3V3","voltage_V":3.3,"local_W":.165,"capacity_W":.33}],
                   firmware={"pins":[{"signal":"ADC_IN","port":"PA0","ref":"J3","pin":"34","net":"PA0"},
                                     {"signal":"PWM_OUT","port":"PA8","ref":"J2","pin":"20","net":"PA8"}],
                             "timer_Hz":20e6,"pwm_Hz":20e3,"adc_trigger_us":12,"settle_us":8,"conversion_us":3.2,
                             "adc_bits":12,"adc_ref_V":3.3,"protection_input_V":1.65,"files":["firmware.c"],
                             "build":{"sources":["firmware.c"],"target":"x86_64-w64-mingw32","entry":"Reset_Handler"}},
                   spice={"deck":"divider.cir","files":["divider.cir"],"measures":{"REF":{"meas":"result","point":"OUT/GND","case":"10 V","unit":"V"}}},
                   elmer={"sif":"thermal/heat.sif","files":[p.relative_to(board).as_posix() for p in heat.rglob("*") if p.is_file()],
                          "outputs":["mesh/heat.result"]},
                   fabrication={"supplier":"测试工艺窗口","capabilities":{"max_copper_layers":4,"min_track_mm":.10}})
        configure(f,rev,cfg)
        f.put_requirements(rev,[dict(code="REF",title="分压接口检验",point="OUT/GND",condition="10 V",unit="V",minimum=4.99,
                                    maximum=5.01,method="simulation",source="两个等值电阻串联")])
        record=execute(arguments(f,rev))
        data=read(record)
        failures={k:s.get("error") for k,s in data["stages"].items() if s["state"]!="done"}
        self.assertFalse(failures,failures)
        stages={k:s["result"] for k,s in data["stages"].items()}
        self.assertAlmostEqual(stages["simulation"]["metrics"]["REF"]["value"],5)
        self.assertTrue(stages["firmware"]["compiled"])
        self.assertTrue(stages["firmware"]["firmware_sha256"])
        self.assertEqual(stages["firmware"]["constants"]["ADC_TRIGGER_TICKS"],240)
        self.assertEqual(stages["firmware"]["constants"]["PROTECT_COUNTS"],2048)
        heatfile=record.parent/stages["thermal"]["files"][0]
        temperatures=[float(x) for x in heatfile.read_text(encoding="ascii").splitlines()[-6:]]
        for result,expected in zip(sorted(temperatures),[293.15,293.15,303.15,303.15,313.15,313.15]):
            self.assertAlmostEqual(result,expected,places=6)
        self.assertFalse(stages["validation"]["production_ready"])
        package=verify_zip(record.parent/"工程评审包.zip")
        self.assertEqual(package["run"],data["id"])
        self.assertTrue({SNAPSHOT,TEMPLATE}.issubset(package["files"]))
        page=(record.parent/package["report"]).read_text(encoding="utf-8")
        self.assertIn('id="joint"',page)
        self.assertIn('id="pcb-stackup-model"',page)
        self.assertIn("workflow/stackup-view-v1.js",package["files"])
        self.assertEqual(read(record.parent/"validation/pcb-stackup.json")["board_sha256"],package["board_sha256"])
