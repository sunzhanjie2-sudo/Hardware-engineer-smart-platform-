import base64
import io
import json
import os
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree
from zipfile import ZipFile

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")

from acceptance import Acceptance
from engineering import Engineering
from hub import Library
import hwflow
from kicad_review import sha256
import power_workflow as workflow
import product_flow
from product_engine import read,write


class PowerWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.lib=Library(self.root/"data",self.root/"tools")
        self.addCleanup(self.lib.db.close)
        self.flow=Engineering(self.lib,Acceptance(self.lib.db))
        self.project=self.lib.add_project("流程验证")
        self.rev=self.flow.acceptance.new_revision(self.project,"A")

    def test_global_cli_and_report_share_one_contract(self):
        with redirect_stdout(io.StringIO()) as stdout:
            self.assertEqual(hwflow.main(["--data",str(self.root/"unused"),"power-workflow"]),0)
        guide=json.loads(stdout.getvalue())
        self.assertNotIn("project_context",guide)
        self.assertFalse((self.root/"unused").exists())
        self.assertEqual(set(product_flow.STAGES),{stage for s in guide["steps"] for stage in s["stages"]})
        sections=[s["id"] for s in guide["report_sections"]]
        template=workflow.report_template(guide)
        for key in sections:self.assertIn('href="#'+key+'"',template)
        self.assertEqual([s[0] for s in workflow.order_report([("decision","结论","实值")],guide)],sections)
        ordered=workflow.order_report([("validation","验证","首件记录")],guide)
        self.assertEqual([s for s in ordered if s[0]=="fabrication"],[("fabrication","制造、样机验证与放行","首件记录")])
        self.assertEqual(sections,["decision","requirements","design","layout","electrical","fra","step","heat","iteration","fabrication","joint","sources"])

    def test_pcb_review_files_and_workbook_follow_the_same_catalog(self):
        guide = read(workflow.GUIDE)
        resources = guide["pcb_review"]
        destination = self.root / "run"
        manifest = workflow.freeze(destination)
        for relative in resources.values():
            name = "workflow/" + relative
            self.assertEqual(manifest[name], sha256(workflow.GUIDE.parent / relative))
            self.assertEqual(sha256(destination / name), manifest[name])
            self.assertIn(f"]({relative})", (destination / workflow.BRIEF).read_text("utf-8"))

        catalog = read(workflow.GUIDE.parent / resources["checklist"])
        sources = {item["id"]: item["url"] for item in catalog["sources"]}
        checks = catalog["checks"]
        self.assertEqual(len(sources), len(catalog["sources"]))
        self.assertEqual(len({row["id"] for row in checks}), len(checks))
        self.assertEqual({key for row in checks for key in row["sources"]}, set(sources))
        ns = {"x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        with ZipFile(destination / "workflow" / resources["workbook"]) as archive:
            strings = ["".join(item.itertext()) for item in
                       ElementTree.fromstring(archive.read("xl/sharedStrings.xml"))]
            sheet = ElementTree.fromstring(archive.read("xl/worksheets/sheet1.xml"))
            for index, row in enumerate(checks, 10):
                for column, expected in (("B", row["id"]), ("E", row["item"]), ("F", "未检查"),
                                         ("L", row["method"]), ("M", row["evidence"]),
                                         ("N", "、".join(row["sources"])), ("O", row["domain"]), ("P", row["stage"])):
                    cell = sheet.find(f".//x:c[@r='{column}{index}']", ns)
                    value = cell.findtext("x:v", namespaces=ns)
                    if cell.get("t") == "s":
                        value = strings[int(value)]
                    elif cell.get("t") == "inlineStr":
                        value = "".join(cell.find("x:is", ns).itertext())
                    self.assertEqual(value, expected)
            links = ElementTree.fromstring(archive.read("xl/worksheets/_rels/sheet3.xml.rels"))
            self.assertEqual({link.attrib["Target"] for link in links}, set(sources.values()))
            paths = ElementTree.fromstring(archive.read("xl/worksheets/sheet4.xml"))
            validations = [v.findtext("x:formula1", namespaces=ns) for v in paths.findall(".//x:dataValidation", ns)]
            self.assertIn('"' + ",".join(catalog["insulation_register"]["mechanisms"]) + '"', validations)
            for identifier in ("E04", "A05", "A06", "A08"):
                index = next(i for i, check in enumerate(checks, 10) if check["id"] == identifier)
                formula = sheet.findtext(f".//x:c[@r='G{index}']/x:f", namespaces=ns)
                self.assertIn("InsulationPaths", formula)

        # Frozen runs from before the safety appendix still expose their original resources.
        old_guide = dict(guide, pcb_review={k: v for k, v in resources.items() if k != "safety"})
        self.assertNotIn(resources["safety"], workflow.as_markdown(old_guide))

    def test_revision_inherits_method_without_project_decisions(self):
        self.assertFalse(workflow.revision_guide(self.flow,self.rev)["project_context"]["workflow_enabled"])
        product_flow.use_power_workflow(self.flow,self.rev)
        child=self.flow.acceptance.new_revision(self.project,"B",previous=self.rev)
        other=self.flow.acceptance.new_revision(self.lib.add_project("其他项目"),"B")
        ctx=workflow.revision_guide(self.flow,child)["project_context"]
        self.assertTrue(ctx["workflow_enabled"]);self.assertEqual(ctx["dispositions"],[])
        self.assertFalse(workflow.revision_guide(self.flow,other)["project_context"]["workflow_enabled"])
        from PySide6.QtWidgets import QApplication
        from product_ui import PowerWorkflowDialog
        app=QApplication.instance() or QApplication([])
        dialog=PowerWorkflowDialog(self.flow,child)
        dialog.copy_button.click()
        self.assertIn('"revision_code": "B"',app.clipboard().text())
        self.assertFalse(dialog.enable_button.isEnabled())
        dialog.close()

    def test_new_power_run_freezes_template_and_detects_tampering(self):
        product_flow.set_generator(self.flow,self.rev)
        args=product_flow.arguments(self.flow,self.rev)
        record=product_flow.execute(args,until="architecture");run=read(record)
        self.assertEqual(run["stages"]["architecture"]["state"],"done")
        self.assertEqual(run["workflow_files"][workflow.SNAPSHOT],sha256(workflow.GUIDE))
        self.assertIn("待填模板",(record.parent/workflow.TEMPLATE).read_text(encoding="utf-8"))
        (record.parent/workflow.SNAPSHOT).write_text("{}",encoding="utf-8")
        self.assertTrue(any("电源设计流程" in e for e in product_flow.changes(run,args,record.parent)))

    def test_joint_html_is_optional_and_only_embeds_verified_native_bytes(self):
        from qr_report_annex import PREFIX, render

        annex = self.root / PREFIX
        annex.mkdir()
        write(annex / "joint-record.json", {"stages": []})
        for name in ("joint.docx", "joint.xlsx"):
            (annex / name).write_bytes(b"test Office attachment")
        index = {"joint": True, "files": {p.name: sha256(p) for p in annex.iterdir()}}
        write(annex / "index.json", index)
        legacy = render(self.root)["joint"]
        self.assertIn("Word 联合报告", legacy)
        self.assertIn("Excel 联合报告", legacy)
        self.assertNotIn("查看 HTML 联合报告", legacy)

        html = annex / "joint.html"
        html.write_text("<!doctype html><h1>计算与波形</h1>", encoding="utf-8")
        index["files"][html.name] = sha256(html)
        write(annex / "index.json", index)
        section = render(self.root)["joint"]
        self.assertIn('href="qr-report/joint.html"', section)
        self.assertIn(base64.b64encode(html.read_bytes()).decode("ascii"), section)
        html.write_bytes(b"Modified attachment")
        with self.assertRaisesRegex(ValueError, "报告附件已变更"):
            render(self.root)

    def test_waiver_preserves_observation_and_is_bound_to_evidence(self):
        rows=[dict(id="T1.local",value=.448,state="超限"),dict(id="T1.temperature",value=39.07,state="通过")]
        decision=dict(check_id="T1.local",decision="项目豁免",authority="项目负责人",date="2026-11-29",
                      reason="本版局部仿真留作备查",evidence="mag.json",evidence_sha256="v1")
        path=self.root/"decision.json"
        write(path,dict(schema="hwflow.check-dispositions.v1",board_sha256="board",project="QR",revision="r07",decisions=[decision]))
        for project,board,version,field in (("A","board","r07","v1"),("QR","B","r07","v1"),
                                            ("QR","board","r08","v1"),("QR","board","r07","v2")):
            with self.assertRaises(ValueError):workflow.apply_dispositions(rows,path,project,board,version,{"mag.json":field})
        self.assertEqual(rows[0]["state"],"超限")
        outcome=workflow.apply_dispositions(rows,path,"QR","board","r07",{"mag.json":"v1"})
        self.assertEqual((len(outcome),rows[0]["observed_state"],rows[0]["state"],rows[0]["value"]),(1,"超限","项目豁免",.448))
        self.assertEqual(rows[1]["state"],"通过")

    def test_source_scoped_decision_survives_a_later_run_on_the_same_board(self):
        from product_engine import history
        from project_report import register_board_report
        root=Path(self.flow.revision(self.rev)["root"])
        cad=root/"sample.kicad_pro"
        for suffix in (".kicad_pro",".kicad_sch",".kicad_pcb"):cad.with_suffix(suffix).write_text("test")
        self.flow.bind(self.rev,cad);pcb=cad.with_suffix(".kicad_pcb");board=sha256(pcb)
        report=root/"报告.html";report.write_text("<html></html>")
        record=root/"核查记录.json"
        write(record,{"board_sha256":board,"report_sha256":sha256(report),"counts":{"waived":1},"physical_release":False,
                      "dispositions":[{"check_id":"same-evidence-only","evidence_sha256":"original"}]})
        package=root/"工程包.zip"
        with ZipFile(package,"w") as z:
            z.write(report,report.name);z.write(record,record.name)
            z.writestr("证据清单.json",json.dumps({"schema":"hardware-workbench.board-evidence.v1","board_sha256":board,
                "report":report.name,"files":{p.name:sha256(p) for p in (report,record)}}))
        card=register_board_report(self.flow,self.rev,report,package)
        newer=card["run"]+"-later"
        write(history(self.flow,self.rev)/newer/"product.json",{"id":newer,"revision":{"id":self.rev},
              "state":"finished","stages":{"release":{"state":"done"}}})
        ctx=workflow.revision_guide(self.flow,self.rev)["project_context"]
        self.assertEqual((ctx["review"]["run"],ctx["disposition_run"]),(newer,card["run"]))
        self.assertEqual(ctx["dispositions"][0]["evidence_sha256"],"original")
        pcb.write_text("new geometry")
        self.assertEqual(workflow.revision_guide(self.flow,self.rev)["project_context"]["dispositions"],[])
