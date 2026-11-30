"""Fixed-format issuance, curve decisions and provenance through the public interface."""
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

import hwflow
import power_report as report
import power_workflow as workflow
from kicad_review import sha256
from product_engine import read, write
from power_report_native import from_run


class FixedReportTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.guide=read(workflow.GUIDE)
        self.data=report.blank(self.guide,{"project_name":"格式回归","revision_code":"T","board_sha256":"a"*64})
        d=self.data
        d.update(date="2026-11-30",input="10–20 V",outputs="5 V")
        def attach(key,name):
            d["evidence"][key]=dict(path=name,sha256=sha256(self.root/name))
        write(self.root/"proof.json",{"case":"format regression"})
        attach("proof","proof.json")
        for key,color in (("pcb","green"),("heat","red")):
            Image.new("RGB",(80,50),color).save(self.root/(key+".png"))
            attach(key,key+".png")
        (self.root/"joint.html").write_text('<!doctype html><h1 id="fra">同次环路扫描</h1>',encoding="utf8")
        attach("joint","joint.html")
        write(self.root/"receipt.json",dict(revision="T",board_sha256=d["board_sha256"],run="test-run",
              html_sha256=d["evidence"]["joint"]["sha256"],input_sha256=d["evidence"]["proof"]["sha256"]))
        attach("receipt","receipt.json")
        d["joint"]=dict(html="joint",input="proof",run="test-run",revision="T",board_sha256=d["board_sha256"],
                        receipt="receipt",fra_evidence="proof",fra_anchor="fra")
        for part in self.guide["report_sections"]:
            k=part["id"];sec=d["sections"][k]
            sec.update(summary="规定格式回归",conditions="同一测试工况",evidence=["proof"])
            if k in ("decision","joint","sources"):continue
            sec["rows"]=[["测试"]*len(part["columns"])]
            if k in ("fra","electrical","step"):continue
            for slot in part["figures"]:
                sec["figures"][slot]=dict(evidence="heat" if slot.endswith("b") else "pcb",case="测试工况",
                                          source="测试图",caption="验证模板",coordinates="顶视 0–8 / 0–5 mm")
        common=dict(case="额定",evidence="proof")
        d["plots"]["fra"]={k:dict(common,frequency_Hz=[100,1000,10000],gain_dB=[10,0,-12],
                             phase_deg=[-80,-120,-170],injection="FB 0.1 Vpp",verification="半幅") for k in ("low","high")}
        d["plots"]["electrical"]={k:dict(common,time_ms=[0,1,2,3],bus_V=[0,10,20,20],output_V=[0,3,5.1,5],
            vcc_V=[0,3,12,12],gate_V=[0,10,0,10],first_drive_ms=1,takeover_ms=2,zoom_ms=[1,3],point="J2") for k in ("low","high")}
        d["plots"]["step"]={k:dict(common,time_ms=[-1,0,1,2],load=[1,2,2,2] if k.endswith("up") else [2,1,1,1],
            voltage_V=[5,5.2,4.9,5],load_unit="A",point="J2",edge_us=1,repetition="单次",band_V=[4.75,5.25])
            for k in ("low_up","low_down","high_up","high_down")}
        d["checks"]=[dict(id="cross",section="fra",item="穿越",case="低线",level="板级",use="正式判据",point="R1",
                          window="100–10000 Hz",unit="Hz",source="测试规格",minimum=900,maximum=1100,plot_metric="fra.low.fc_Hz")]

    def cli(self,*args):
        with redirect_stdout(io.StringIO()):
            return hwflow.main(["power-report",*map(str,args)])

    def test_public_render_and_gate(self):
        data=self.root/"data.json"; html=self.root/"output.html";write(data,self.data)
        self.assertEqual(self.cli("--input",data,"--output",html,"--require-complete"),0)
        text=html.read_text(encoding="utf8")
        audit=report.verify_html(text,self.guide,"a"*64,"T")
        self.assertTrue(audit["complete"])
        self.assertEqual(audit["counts"]["板级"]["通过"],1)
        self.assertIn("1000",text);self.assertEqual(text.count("<iframe"),1)
        with self.assertRaisesRegex(ValueError,"正文或核查记录"):
            report.verify_html(text.replace("规定格式回归","改变记录",1),self.guide)
        with self.assertRaisesRegex(ValueError,"正文或核查记录"):
            report.verify_html(text+"<p>附加判定</p>",self.guide)
        self.assertEqual(self.cli("--check-html",html,"--require-complete"),0)
        self.data["checks"][0]["maximum"]=999.9999999
        write(data,self.data)
        self.assertEqual(self.cli("--input",data,"--output",html,"--require-complete"),3)
        self.assertEqual(html.read_text(encoding="utf8"),text)
        self.assertEqual(self.cli("--input",data,"--output",html),0)
        self.assertEqual(self.cli("--check-html",html,"--require-complete"),3)
        self.data["checks"][0]["value"]=800
        write(data,self.data)
        self.assertEqual(self.cli("--input",data),2)

    def test_evidence_identity_and_receipt(self):
        self.data["sections"]["heat"]["figures"]["8-1b"]["coordinates"]="底视"
        with self.assertRaisesRegex(ValueError,"坐标"):report.render(self.guide,self.data,self.root)
        self.data["sections"]["heat"]["figures"]["8-1b"]["coordinates"]="顶视 0–8 / 0–5 mm"
        self.data["joint"]["run"]="other-run"
        with self.assertRaisesRegex(ValueError,"采用凭据"):report.render(self.guide,self.data,self.root)
        self.data["joint"]["run"]="test-run"
        self.data["checks"].append(dict(self.data["checks"][0]))
        with self.assertRaisesRegex(ValueError,"重复"):report.render(self.guide,self.data,self.root)
        self.data["evidence"]["proof"]["sha256"]="0"*64
        with self.assertRaisesRegex(ValueError,"摘要"):report.render(self.guide,self.data,self.root)

    def test_run_merges_platform_exceedances_and_gates_into_supplied_report(self):
        runfolder=self.root/"run"
        source=runfolder/"inputs/spec"
        source.mkdir(parents=True)
        for entry in self.data["evidence"].values():
            shutil.copyfile(self.root/entry["path"],source/entry["path"])
        write(source/"report.json",self.data)
        (runfolder/"workflow").mkdir()
        shutil.copyfile(report.STYLE,runfolder/"workflow/report.css")
        requirement=dict(code="OUT",title="输出峰值",point="J2",condition="高线",method="simulation",
                         minimum=None,maximum=5,unit="V",source="测试规格")
        result=dict(board_sha256="a"*64,matrix=[dict(requirement=requirement,assessment=dict(state="超限",value=6),
                    simulation={"value":6},physical=[])],gates=[dict(id="P1",state="待关闭",description="待提供样机记录")])
        evidence_name="validation/evidence.json"
        write(runfolder/evidence_name,result)
        run=dict(revision={"project_name":"格式回归","code":"T"},profile={"report_input":"spec/report.json"},
                 stages={"validation":{"hashes":{evidence_name:sha256(runfolder/evidence_name)},"result":result}})
        _,audit=from_run(self.guide,runfolder,run,[])
        self.assertFalse(audit["complete"])
        self.assertEqual(audit["counts"]["板级"]["超限"],1)
        self.assertTrue(any("待提供样机记录" in g for g in audit["gaps"]))
        self.data["checks"].append(dict(id="OUT",section="electrical",case="高线",level="板级",use="正式判据",
                                        item="输出峰值",unit="V",maximum=8,value=6,evidence="proof"))
        write(source/"report.json",self.data)
        with self.assertRaisesRegex(ValueError,"判据冲突"):from_run(self.guide,runfolder,run,[])

    def test_desktop_import_uses_the_same_published_format(self):
        os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
        from PySide6.QtWidgets import QApplication,QFileDialog
        from product_ui import PowerWorkflowDialog
        app=QApplication.instance() or QApplication([])
        source=self.root/"report.json";target=self.root/"from-desktop.html"
        write(source,self.data)
        dialog=PowerWorkflowDialog(None)
        try:
            with patch.object(QFileDialog,"getOpenFileName",return_value=(str(source),"JSON")),patch.object(
                    QFileDialog,"getSaveFileName",return_value=(str(target),"HTML")):
                dialog.render_input()
            self.assertIn(str(target),dialog.notice.text())
            desktop=report.verify_html(target.read_text("utf8"),self.guide,"a"*64,"T")
            self.assertTrue(desktop["complete"])
            cli_target=self.root/"from-cli.html"
            self.assertEqual(self.cli("--input",source,"--output",cli_target),0)
            self.assertEqual(target.read_bytes(),cli_target.read_bytes())
        finally:
            dialog.close()
            app.processEvents()

    def test_pending_measurement_and_exemption_cannot_hide_exceedance(self):
        row=self.data["checks"][0]
        row.update(maximum=1000,include_max=False,waiver=dict(check_id="cross",board_sha256="a"*64,
            revision="T",case="低线",level="板级",authority="测试负责人",date="2026-11-30",reason="本次记录",evidence_sha256=self.data["evidence"]["proof"]["sha256"]))
        self.data["checks"].append(dict(id="start",section="electrical",case="高线",level="样机",use="正式判据",item="启动峰值",value=6.0))
        _,a=report.render(self.guide,self.data,self.root)
        self.assertEqual((a["counts"]["板级"]["超限"],a["counts"]["板级"]["其中已豁免"]),(1,1))
        self.assertEqual(a["counts"]["样机"]["待定限值"],1)
        self.assertFalse(a["complete"])
