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
from report_figure_fixture import prepare,legacy_input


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
        prepare(self.root,self.guide,self.data)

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

    def test_template_sidebar_and_legacy_rendering(self):
        legacy=report.guide_for_version(self.guide,"1.0")
        older=legacy_input(self.data)
        old_html,old_audit=report.render(legacy,older,self.root)
        self.assertEqual(report.verify_html(old_html,self.guide),old_audit)
        self.assertNotIn('id="report-sidebar"',old_html)
        rendered,audit=report.render(self.guide,older,self.root)
        template=workflow.report_template(self.guide)
        for html in (rendered,template):
            mark=report.Markup()
            mark.feed(html)
            self.assertEqual(mark.tocs,[("report-toc",True)])
            self.assertEqual(mark.links,["#"+p["id"] for p in self.guide["report_sections"]])
            self.assertEqual(len(mark.nav_scripts),1)
            self.assertLess(html.index('<aside'),html.index('<main'))
        self.assertEqual(audit["template_version"],"1.2")
        self.assertEqual(audit["counts"],old_audit["counts"])
        with self.assertRaisesRegex(ValueError,"左侧章节导航"):
            report.verify_html(rendered.replace('id="report-sidebar"','id="moved-sidebar"',1),self.guide)
        with self.assertRaisesRegex(ValueError,"左侧章节导航"):
            report.verify_html(rendered.replace('<script id="report-navigation">','<script id="report-navigation"> ',1),self.guide)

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

    def test_r08_golden_figure_layout_and_substitutions(self):
        from power_report import text_digest
        import json
        contract=self.guide["report_format"]["figure_profile"]
        reference=read(workflow.GUIDE.parent/contract["reference"])
        for name,digest in reference["renderer_sha256"].items():
            self.assertEqual(text_digest((Path(report.__file__).parent/name).read_text("utf-8")),digest,name)
        html,_=report.render(self.guide,self.data,self.root)
        page=report.Markup();page.feed(html)
        self.assertEqual(page.headings,reference["headings"])
        self.assertEqual(page.links,reference["navigation"])
        self.assertEqual(page.tables,reference["tables"])
        self.assertEqual(json.loads(json.dumps(page.figure_media)),reference["figures"])
        with self.assertRaisesRegex(ValueError,"表位"):
            report.verify_html(html.replace("表 附录 A-1　","表 附录 A-2　",1),self.guide)
        self.data["plots"]["electrical"]["low"]["output_V"][1]+=.1
        with self.assertRaisesRegex(ValueError,"5-1.*固定图式"):
            report.render(self.guide,self.data,self.root)
        self.data["plots"]["electrical"]["low"]["output_V"][1]-=.1
        # Even an image with exactly the reference dimensions cannot replace a registered schematic.
        screenshot=self.root/"screenshot.png"
        Image.new("RGB",tuple(reference["figures"]["3-1"][1]),"white").save(screenshot)
        self.data["evidence"]["截图"]={"path":screenshot.name,"sha256":sha256(screenshot)}
        self.data["sections"]["design"]["figures"]["3-1"]["evidence"]="截图"
        with self.assertRaisesRegex(ValueError,"3-1.*固定图式"):
            report.render(self.guide,self.data,self.root)

    def test_freeze_and_replay_from_cli(self):
        from copy import deepcopy
        d=deepcopy(self.data)
        for sec in d["sections"].values():sec["figures"]={}
        d["evidence"]={k:e for k,e in d["evidence"].items() if not k.startswith("固定图 ")}
        source=self.root/"source.json";frozen=self.root/"frozen.json";html=self.root/"frozen.html"
        write(source,d)
        self.assertEqual(self.cli("--input",source,"--freeze-input",frozen,"--output",html),0)
        before=html.read_bytes()
        with patch("power_report_r08.startup",side_effect=AssertionError("缓存应直接离线复用")):
            self.assertEqual(self.cli("--input",frozen,"--output",html),0)
        self.assertEqual(html.read_bytes(),before)
        self.assertEqual(read(source),d)

    def test_inapplicable_and_missing_sections_keep_their_positions(self):
        d=self.data
        d["sections"]["heat"]={"not_applicable":"测试工况不含热模型"}
        del d["figure_inputs"]["heat"]
        d["sections"]["design"]={}
        del d["figure_inputs"]["design"]
        html,audit=report.render(self.guide,d,self.root)
        self.assertFalse(audit["complete"])
        p=report.Markup();p.feed(html)
        self.assertEqual(len(p.tables),13)
        self.assertEqual(len(p.figures),7)
        self.assertEqual(p.inapplicable,{"heat"})
        for slot in ("3-1","8-1a","8-1b"):
            self.assertEqual(p.figure_media[slot],("missing",None))

    def test_joint_board_scan_keeps_the_r08_table_and_inline_bode(self):
        from power_joint_fra import panel,PanelShape,verify_native
        sweep={"f":[100,1000,3000],"db":[12,0,-8],"phase":[-81,-117,-150]}
        case=dict(case="测试工况",working_point_valid=True,full=sweep,half=sweep)
        model=dict(anchor="board-fra",revision="T",point="FB",target_Hz=1000,band_Hz=[900,1100],
                   minimum_pm_deg=45,half_max_dB=1,half_max_deg=8,cases={"low":case,"high":case},
                   conditions="同板",review="半幅复查",model="闭环",provenance="测试证据")
        raw=panel(model);shape=PanelShape("board-fra");shape.feed(raw);shape.verify()
        native='<select id="chart-choice"></select>'+raw
        scope=dict(board_sha256="a"*64,revision="T",joint_sha256="b"*64)
        profile=self.guide["report_format"]["figure_profile"]
        verify_native(native,"board-fra",profile,scope)
        with self.assertRaisesRegex(ValueError,"六列表"):
            verify_native(native.replace("<figure>","<aside>").replace("</figure>","</aside>"),"board-fra",profile,scope)

    def test_run_merges_platform_exceedances_and_gates_into_supplied_report(self):
        runfolder=self.root/"run"
        source=runfolder/"inputs/spec"
        source.mkdir(parents=True)
        for entry in self.data["evidence"].values():
            (source/entry["path"]).parent.mkdir(parents=True,exist_ok=True)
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

    def delivery_project(self):
        from hub import Library
        from engineering import Engineering
        from acceptance import Acceptance
        self.lib = Library(self.root / "平台数据", self.root)
        self.addCleanup(self.lib.db.close)
        self.ledger = Acceptance(self.lib.db)
        self.flow = Engineering(self.lib, self.ledger)
        self.owner = self.lib.add_project("格式回归")
        self.home = Path(self.lib.projects()[0]["path"])

    def delivery_candidate(self, code):
        from current_delivery import REPORT
        rev = self.ledger.new_revision(self.owner, code)
        cad = self.home / "改版" / code / "电源.kicad_pro"
        cad.parent.mkdir(parents=True)
        cad.write_text("{}", encoding="utf-8")
        cad.with_suffix(".kicad_sch").write_text("(kicad_sch)", encoding="utf-8")
        board = cad.with_suffix(".kicad_pcb")
        board.write_text(f'(kicad_pcb (version "{code}"))', encoding="utf-8")
        self.flow.bind(rev, cad)
        ref = dict(revision=code, board_sha256=sha256(board))
        self.data.update(ref)
        self.data["joint"].update(ref)
        receipt = self.root / "receipt.json"
        write(receipt, {**read(receipt), **ref})
        self.data["evidence"]["receipt"]["sha256"] = sha256(receipt)
        prepare(self.root,self.guide,self.data)
        data, html = self.root / "report.json", self.root / REPORT
        write(data, self.data)
        report.render_file(self.guide, data, html)
        return rev, cad, html, data

    def test_current_replaces_whole_delivery_and_rejects_incomplete_or_unrelated_inputs(self):
        from current_delivery import publish, current, CURRENT, CARD, CONTROL, make_evidence
        from project_report import export
        self.delivery_project()
        rev1, cad1, html, data = self.delivery_candidate("A01")
        cad1.with_suffix(".kicad_dru").write_text("(version 1)", encoding="utf-8")
        first = publish(self.flow, rev1, html, data)
        live = self.home / CURRENT
        self.assertEqual(first["folder"], str(live))
        self.assertTrue(Path(first["cad"]).with_suffix(".kicad_dru").is_file())
        first_hash = sha256(live / CARD)
        # A changed working board must not alter the delivered snapshot.
        cad1.with_suffix(".kicad_pcb").write_text("edited", encoding="utf-8")
        self.assertEqual(current(self.home, self.owner, verify=True), first)
        old_evidence = self.root / "old.zip"
        make_evidence(data, old_evidence)
        rev2, _, html, data = self.delivery_candidate("A02")
        with self.assertRaisesRegex(ValueError, "不一致"):
            publish(self.flow, rev2, html, old_evidence)
        self.data["checks"][0]["maximum"] = 900
        write(data, self.data)
        report.render_file(self.guide, data, html)
        with self.assertRaisesRegex(ValueError, "待关闭"):
            publish(self.flow, rev2, html, data, initial_review=True)
        self.assertEqual(sha256(live / CARD), first_hash)
        self.data["checks"][0]["maximum"] = 1100
        write(data, self.data)
        report.render_file(self.guide, data, html)
        rename = Path.rename
        def fail_install(path, destination):
            if path.name == CURRENT and path.parent.parent == self.home / CONTROL:
                raise PermissionError("文件占用")
            return rename(path, destination)
        with patch.object(Path, "rename", fail_install), self.assertRaises(PermissionError):
            publish(self.flow, rev2, html, data)
        self.assertEqual(current(self.home, self.owner, verify=True), first)
        second = publish(self.flow, rev2, html, data)
        self.assertEqual(first["report"], second["report"])
        self.assertFalse(Path(second["cad"]).with_suffix(".kicad_dru").exists())
        self.assertEqual(export(self.flow, project=self.owner)["revision"], "A02")
        self.assertEqual(publish(self.flow, rev2, html, data), second)
        with self.assertRaisesRegex(ValueError, "早于"):
            publish(self.flow, rev1, html, data)
        live.rename(self.home / CONTROL / "替换前")
        self.assertEqual(current(self.home, self.owner, verify=True), second)

    def test_layout_update_preserves_evidence_and_board_and_can_be_retried(self):
        from current_delivery import CARD,CURRENT,REPORT,EVIDENCE,publish,refresh_report_layout
        from project_versions import FOLDER,JSON
        self.delivery_project()
        rev,cad,html,source=self.delivery_candidate("A01")
        legacy=report.guide_for_version(self.guide,"1.0")
        self.data=legacy_input(self.data)
        self.data["checks"][0]["maximum"]=900
        write(source,self.data)
        report.render_file(legacy,source,html)
        first=publish(self.flow,rev,html,source,initial_review=True)
        folder=self.home/CURRENT
        before=read(folder/CARD)
        self.assertFalse(first["complete"])
        cad.with_suffix(".kicad_pcb").write_text("new revision in progress",encoding="utf-8")
        result=refresh_report_layout(self.flow,rev)
        after=read(folder/CARD)
        self.assertEqual(after["template_version"],"1.2")
        self.assertEqual(result["board_sha256"],first["board_sha256"])
        self.assertEqual(after["files"][EVIDENCE],before["files"][EVIDENCE])
        self.assertEqual({p for p,h in after["files"].items() if before["files"][p]!=h},{REPORT})
        self.assertEqual(after["publication"]["diff"]["修改"],[REPORT])
        self.assertFalse(result["complete"])
        self.assertEqual(refresh_report_layout(self.flow,rev),result)
        self.assertEqual(after,read(folder/CARD))
        changes=read(self.home/FOLDER/JSON)["changes"]
        self.assertEqual([e["key"] for e in changes].count(after["publication"]["key"]),1)

    def test_stackup_enrichment_of_a_draft_keeps_engineering_evidence_and_is_idempotent(self):
        from current_delivery import add_current_stackup, make_evidence, publish, CARD, CURRENT, REPORT, EVIDENCE
        from pcb_stackup import SCHEMA
        from project_versions import FOLDER, JSON
        from zipfile import ZipFile
        self.delivery_project()
        rev,cad,html,data = self.delivery_candidate("A01")
        self.data["checks"][0]["maximum"] = 900
        write(data,self.data)
        report.render_file(self.guide,data,html)
        source=self.root/"original.zip"
        make_evidence(data, source)
        with ZipFile(source,"a") as archive:
            archive.writestr("未在报告引用的原始证据.bin",b"source")
        original=publish(self.flow,rev,html,source,initial_review=True)
        old_audit=report.verify_html(html.read_text(encoding="utf-8"),self.guide)
        live=self.home/CURRENT
        digest=original["board_sha256"]
        self.assertFalse(original["complete"])
        model=dict(schema=SCHEMA,board_sha256=digest,size_mm=[10,6],nominal_mm=1.6,
                   outline=[[[0,0],[10,0],[10,6],[0,6]]],paths=["M0,0 10,0 10,6 0,6Z"],
                   layers=[dict(kind="copper",name="F.Cu",type="copper",material="",thickness_mm=None,shape=0)])
        cad.with_suffix(".kicad_pcb").write_text("new working design",encoding="utf-8")
        with patch("pcb_stackup.from_board",return_value=dict(model,board_sha256="0"*64)):
            with self.assertRaisesRegex(ValueError,"图板与交付摘要"):
                add_current_stackup(self.flow,rev)
        self.assertEqual(sha256(live/REPORT),original["sha256"])
        with patch("pcb_stackup.from_board",return_value=model) as derive:
            upgraded=add_current_stackup(self.flow,rev)
            self.assertEqual(derive.call_args.args[2],Path(original["cad"]).with_suffix(".kicad_pcb"))
            first=sha256(live/CARD)
            again=add_current_stackup(self.flow,rev)
            self.assertEqual(again,upgraded)
            self.assertEqual(sha256(live/CARD),first)
            derive.assert_called_once()
        self.assertEqual(upgraded["board_sha256"],digest)
        text=(live/REPORT).read_text(encoding="utf-8")
        new_audit=report.verify_html(text,self.guide)
        self.assertEqual(old_audit["counts"],new_audit["counts"])
        self.assertEqual(old_audit["gaps"],new_audit["gaps"])
        self.assertIn('id="pcb-stackup"',text)
        self.assertIn("未登记",text)
        with self.assertRaisesRegex(ValueError,"层叠模型"):
            report.verify_html(text.replace("M0,0 10,0","M3,0 10,0",1),self.guide)
        with ZipFile(source) as before,ZipFile(live/EVIDENCE) as after:
            self.assertTrue(all(before.read(n)==after.read(n) for n in before.namelist() if n!="report.json"))
        changes=read(self.home/FOLDER/JSON)["changes"]
        upgrades=[c for c in changes if c["kind"]=="同版报告更新"]
        self.assertEqual(len(upgrades),1)
        self.assertEqual(set(upgrades[0]["diff"]["修改"]),{REPORT,EVIDENCE})

    def test_owned_history_projects_board_parent_and_retains_evidence(self):
        from project_versions import record_change, refresh, FOLDER, JSON
        self.delivery_project()
        a,cad,_,_=self.delivery_candidate("A01")
        b=self.ledger.new_revision(self.owner,"A02","修改补偿",previous=a)
        step=("替换补偿电阻","提高带宽","1 kHz",cad)
        record_change(self.flow,b,*step)
        result=record_change(self.flow,b,*step)
        records=read(Path(result["json"]))
        self.assertEqual(records["versions"][1]["previous"],"A01")
        self.assertEqual(records["versions"][1]["note"],"修改补偿")
        manual=[c for c in records["changes"] if c["kind"]=="工程变更"]
        self.assertEqual(len(manual),1)
        self.assertEqual(manual[0]["evidence"]["sha256"],sha256(cad))
        with self.assertRaisesRegex(ValueError,"工程目录"):
            record_change(self.flow,b,"错误证据",evidence=self.root/"outside")
        self.flow.bind(a,cad)
        self.assertEqual(result["changes"],refresh(self.lib.db,self.owner)["changes"])
        cad.write_text("changed",encoding="utf-8")
        result=refresh(self.lib.db,self.owner)
        self.assertIn("原件待核对",Path(result["history"]).read_text(encoding="utf-8"))
        self.assertEqual(read(self.home/FOLDER/JSON)["changes"],records["changes"])

    def test_stackup_layers_without_fabrication_parameters_and_multi_ply(self):
        from runpy import run_path
        from pcb_stackup import ASSETS
        layers=run_path(str(ASSETS/"export_stackup.py"))["layers_from_file"]
        names=["F.Cu","B.Cu"]
        implicit=layers("(kicad_pcb (setup))", names,{})
        self.assertEqual([r["kind"] for r in implicit],["copper","dielectric","copper"])
        self.assertTrue(all(r["thickness_mm"] is None for r in implicit))
        src='(kicad_pcb (setup (stackup (layer "Top" (type "copper") (thickness 0.035)) (layer "dielectric 1" (type "prepreg") (thickness 0.3) addsublayer (thickness 0.8)) (layer "B.Cu" (type "copper") (thickness 0.07)))))'
        rows=layers(src,names,{"Top":"F.Cu"})
        self.assertEqual([r["thickness_mm"] for r in rows],[.035,.3,.8,.07])

    def test_history_indexes_prior_board_without_changing_active_revision(self):
        from project_versions import historical_board
        from project_report import local_receipt
        self.delivery_project()
        rev,cad,_,_=self.delivery_candidate("A02")
        proof=self.home/"修改记录.md"
        proof.write_text("原始记录",encoding="utf-8")
        archived=self.home/"原始板.kicad_pcb"
        archived.write_text("historical",encoding="utf-8")
        def archive(code,parent,pcb):
            return historical_board(self.lib.db,self.owner,code,parent,pcb.relative_to(self.home),"变更","复核",proof.name)
        archive("A01",None,archived)
        entry=archive("A02","A01",cad.with_suffix(".kicad_pcb"))
        data=read(Path(entry["json"]))
        self.assertEqual([r["code"] for r in data["versions"]],["A01","A02"])
        self.assertTrue(data["versions"][0]["archived"])
        self.assertEqual(data["versions"][1]["previous"],"A01")
        self.assertEqual(self.ledger.selected_revision(self.owner),rev)
        with self.assertRaisesRegex(ValueError,"摘要与该板次"):
            archive("A02","A01",archived)
        stale=self.root/"moved-project"
        card={"report":str(stale/proof.name),"package":str(stale/archived.name),
              "report_sha256":sha256(proof),"package_sha256":sha256(archived)}
        local=local_receipt(self.flow.revision(rev),card)
        self.assertEqual([Path(local[key]) for key in ("report","package")],[proof,archived])

    def test_completed_native_run_uses_frozen_board_and_verified_archive(self):
        from current_delivery import publish_finished_run, current
        from product_engine import history
        from zipfile import ZipFile
        from project_report import render as render_run
        self.delivery_project()
        rev, cad, _, _ = self.delivery_candidate("A01")
        folder = history(self.flow, rev) / "native-01"
        source = folder / "inputs" / "spec"
        source.mkdir(parents=True)
        for entry in self.data["evidence"].values():
            (source/entry["path"]).parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(self.root / entry["path"], source / entry["path"])
        write(source / "report.json", self.data)
        shutil.copytree(cad.parent, folder / "work" / "board")
        workflow.freeze(folder)
        validation = dict(matrix=[], gates=[], board_sha256=self.data["board_sha256"], production_ready=True)
        e = "validation/evidence.json"
        write(folder / e, validation)
        info = self.flow.revision(rev)
        run = dict(id=folder.name, state="finished", revision=info, profile=dict(report_input="spec/report.json", template="kicad"),
                   cad_relative="board/" + cad.name, workflow_files={workflow.SNAPSHOT: sha256(folder / workflow.SNAPSHOT)},
                   stages={"validation": {"result": validation, "hashes": {e: sha256(folder / e)}}})
        html = folder / "工程验证报告.html"
        html.write_text(render_run(folder, run), encoding="utf-8")
        self.assertTrue(report.verify_html(html.read_text("utf-8"), self.guide)["complete"])
        files = {p.relative_to(folder).as_posix(): sha256(p) for p in folder.rglob("*") if p.is_file()}
        index = dict(schema="hwflow.package.v1", run=run["id"], revision=info, report=html.name,
                     board_sha256=validation["board_sha256"], report_complete=True, files=files)
        write(folder / "manifest.json", index)
        archive = folder / "工程评审包.zip"
        with ZipFile(archive, "w") as output:
            for name in [*files, "manifest.json"]:
                output.write(folder / name, name)
        run["stages"]["release"] = {"state": "done", "result": {"archive": archive.name, "archive_sha256": sha256(archive)}}
        write(folder / "product.json", run)
        cad.with_suffix(".kicad_pcb").write_text("new work in progress", encoding="utf-8")
        result = publish_finished_run(self.lib.root, folder, run)
        self.assertTrue(result["complete"])
        self.assertEqual(result, current(self.home, self.owner, verify=True))
        self.assertEqual(sha256(Path(result["cad"]).with_suffix(".kicad_pcb")), validation["board_sha256"])

    def test_pending_measurement_and_exemption_cannot_hide_exceedance(self):
        row=self.data["checks"][0]
        row.update(maximum=1000,include_max=False,waiver=dict(check_id="cross",board_sha256="a"*64,
            revision="T",case="低线",level="板级",authority="测试负责人",date="2026-11-30",reason="本次记录",evidence_sha256=self.data["evidence"]["proof"]["sha256"]))
        self.data["checks"].append(dict(id="start",section="electrical",case="高线",level="样机",use="正式判据",item="启动峰值",value=6.0))
        _,a=report.render(self.guide,self.data,self.root)
        self.assertEqual((a["counts"]["板级"]["超限"],a["counts"]["板级"]["其中已豁免"]),(1,1))
        self.assertEqual(a["counts"]["样机"]["待定限值"],1)
        self.assertFalse(a["complete"])
