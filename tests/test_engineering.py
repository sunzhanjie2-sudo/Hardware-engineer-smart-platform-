import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QDialog, QPushButton

from acceptance import Acceptance
from engineering import Engineering
from engineering_ui import EngineeringPanel, RequirementDialog, ReviewDialog
from hub import GROUPS, Library
from kicad_review import current_result, inputs, run_review
from workbench import Window


class EngineeringCase(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("hub.installed_cad_tools", return_value=()))
        root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="工程 & QA ")))
        self.lib = Library(root / "平台数据", root / "code")
        self.addCleanup(self.lib.db.close)
        self.ledger = Acceptance(self.lib.db)
        self.flow = Engineering(self.lib, self.ledger)
        self.project = self.lib.add_project("控制板")
        self.revision = self.ledger.new_revision(self.project, "A01")
        self.root = Path(self.lib.projects()[0]["path"])
        self.cad = self.root / "板 卡.kicad_pro"
        self.cad.write_text("{}", encoding="utf-8")
        self.board = self.cad.with_suffix(".kicad_pcb")
        self.board.write_text("(kicad_pcb)", encoding="utf-8")
        self.sch = self.cad.with_suffix(".kicad_sch")
        self.sch.write_text('(property "Sheetfile" "电源/输出.kicad_sch")', encoding="utf-8")
        folder = self.root / "电源"
        folder.mkdir()
        self.child = folder / "输出.kicad_sch"
        self.child.write_text("(kicad_sch)", encoding="utf-8")
        cli = root / "kicad-cli.exe"
        cli.touch()
        self.lib.save_tool("KiCad CLI", GROUPS[3], cli)
        self.flow.bind(self.revision, self.cad)
        self.criterion = dict(code="NET-01", title="未连接", point="整板", condition="全部层",
                              unit="项", maximum=0, source="设计审查", method="unconnected")
        self.voltage = {**self.criterion, "code": "V-01", "title": "输出电压", "unit": "V",
                        "minimum": 4.9, "maximum": 5.1, "method": "measurement"}
        self.ignored = []
        self.unconnected = []
        self.erc = []

    def native(self, cli, args, log, cancelled):
        log.write_text("10.0.7\n", encoding="utf-8")
        if args == ["version"]:
            return 0
        path = args[args.index("-o") + 1]
        if args[1:3] == ["export", "bom"]:
            path.write_text("Reference,Value,Footprint,Qty,DNP\nR1,1k,0603,1,\nR2,0,0603,1,DNP\n",
                            encoding="utf-8")
            return 0
        source = args[-1]
        self.assertFalse(source.is_relative_to(self.root))
        report = {"included_severities": ["error", "warning", "exclusion"], "ignored_checks": self.ignored,
                  "source": source.name, "kicad_version": "10.0.7"}
        if args[:2] == ["sch", "erc"]:
            self.assertTrue((source.parent / "电源/输出.kicad_sch").is_file())
            report["sheets"] = [{"violations": self.erc}]
            code = 5 if self.erc else 0
        else:
            self.assertIn("--schematic-parity", args)
            self.assertNotIn("--save-board", args)
            report.update(violations=[], schematic_parity=[], unconnected_items=self.unconnected)
            code = 5 if self.unconnected else 0
        path.write_text(json.dumps(report), encoding="utf-8")
        return code

    def run_task(self):
        with patch("kicad_review.invoke", self.native):
            return run_review(*self.flow.run_arguments(self.revision))

    def test_requirements_batch_edit_and_inheritance_do_not_transfer_evidence_or_cad(self):
        with self.assertRaises(ValueError):
            self.flow.put_requirements(self.revision, [self.voltage, {**self.criterion, "unit": "V"}])
        self.assertEqual(self.flow.requirements(self.revision), [])
        self.flow.put_requirements(self.revision, [self.voltage, self.criterion])
        original = self.run_task()
        self.flow.put_requirements(self.revision, [{**self.voltage, "maximum": 5.2}])
        self.assertEqual(json.loads(original.read_text("utf-8"))["requirements"][1]["maximum"], 5.1)
        new = self.ledger.new_revision(self.project, "A02", previous=self.revision)
        state = self.flow.status(new)
        self.assertFalse(state["plan"]["ready"])
        self.assertIsNone(state["latest"])
        self.assertEqual([r["assessment"]["state"] for r in state["requirements"]], ["待验证", "待验证"])
        self.assertEqual(state["requirements"][1]["maximum"], 5.2)

    def test_native_findings_exclusions_and_ignored_rules_have_distinct_outcomes(self):
        self.flow.put_requirements(self.revision, [self.voltage, self.criterion])
        self.assertEqual(json.loads(self.run_task().read_text("utf-8"))["state"], "ok")
        self.ignored = [{"key": "missing_courtyard"}]
        self.erc = [{"severity": "warning", "excluded": True}]
        self.run_task()
        state = self.flow.status(self.revision)
        self.assertEqual(state["latest"]["coverage"]["erc"], {"ignored": ["missing_courtyard"], "exclusions": 1})
        self.assertEqual(state["latest"]["state"], "review")
        self.assertEqual(state["requirements"][0]["assessment"]["state"], "规则待复核")
        self.unconnected = [{"severity": "error"}]
        self.run_task()
        state = self.flow.status(self.revision)
        self.assertEqual(len(state["records"]), 3)
        self.assertEqual(state["latest"]["state"], "findings")
        self.assertEqual(state["latest"]["bom"]["dnp_refs"], ["R2"])
        self.assertEqual(state["requirements"][0]["assessment"]["state"], "超限")
        self.assertEqual(state["requirements"][1]["assessment"]["state"], "待验证")

    def test_changed_child_sheet_result_and_rebound_cad_invalidate_latest(self):
        record = self.run_task()
        self.child.write_text("(modified)", encoding="utf-8")
        self.assertEqual(self.flow.status(self.revision)["latest"]["state"], "stale")
        self.child.write_text("(kicad_sch)", encoding="utf-8")
        self.assertEqual(self.flow.status(self.revision)["latest"]["state"], "ok")
        self.assertEqual(current_result(record, self.root, None)["state"], "stale")
        (record.parent / "drc.json").write_text("{}", encoding="utf-8")
        self.assertEqual(self.flow.status(self.revision)["latest"]["state"], "stale")

    def test_missing_dependency_and_outside_reference_are_actionable_before_run(self):
        self.child.unlink()
        self.assertIn("输出.kicad_sch", self.flow.plan(self.revision)["missing"][0])
        self.sch.write_text('(property "Sheetfile" "../outside.kicad_sch")', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "超出"):
            inputs(self.root, self.cad)

    def test_cancel_and_tool_failure_leave_independent_inspectable_records(self):
        args = self.flow.run_arguments(self.revision)
        cancelled = run_review(*args, cancelled=lambda: True)
        self.assertEqual(json.loads(cancelled.read_text("utf-8"))["state"], "cancelled")
        with patch("kicad_review.invoke", return_value=4):
            failed = run_review(*args)
        record = json.loads(failed.read_text("utf-8"))
        self.assertEqual((record["state"], record["stage"]), ("failed", "检测 KiCad"))
        self.assertIn("4", record["error"])
        self.assertTrue((failed.parent / "report.html").is_file())
        self.assertEqual(len(self.flow.status(self.revision)["records"]), 2)

    def test_desktop_project_entry_and_worker_use_the_same_revision_as_cli(self):
        app = QApplication.instance() or QApplication([])
        window = Window(self.lib)
        window.resize(500, 330)
        window.show()
        window.choose_project(self.project)
        entry = next(b for b in window.scroll.widget().findChildren(QPushButton) if b.text() == "进入流程")
        entry.click()
        panel = window.scroll.widget().findChild(EngineeringPanel)
        self.assertEqual(window.page_name, "engineering")
        self.assertTrue(panel.run_button.isEnabled())
        edit = RequirementDialog(self.flow, self.revision, None, panel)
        for key, field in edit.fields.items():
            field.setText(str(self.voltage.get(key, "")))
        edit.save()
        self.assertEqual(edit.result(), QDialog.DialogCode.Accepted, edit.notice.text())
        with patch("kicad_review.invoke", self.native):
            dialog = ReviewDialog(self.flow.run_arguments(self.revision), window)
            self.assertEqual(dialog.execute(), "")
        panel.refresh()
        self.assertEqual(panel.table.rowCount(), 1)
        self.assertIn("检查通过", panel.result.text())
        self.assertTrue(panel.report.isEnabled() and panel.bom.isEnabled())
        panel.copy_command()
        self.assertIn("'--revision' '" + str(self.revision) + "'", app.clipboard().text())
        window.close()


if __name__ == "__main__":
    unittest.main()
