import json
import os
from pathlib import Path
from shutil import copy2
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QDialog
from openpyxl import Workbook

from acceptance import Acceptance, recorded_files
from acceptance_ui import AcceptancePanel, ImportStartupDialog
from autotest_report import read_report, read_startup
from hub import Library
from workbench import Window


class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="启动 验收 & ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.wave_dir = self.root / "黑盒测试" / "轻载上电"
        self.wave_dir.mkdir(parents=True)
        self.csv = self.wave_dir / "startup.csv"
        self.report = self.root / "用例报告.xlsx"
        self.write_fixture()
        with patch("hub.installed_cad_tools", return_value=()):
            self.library = Library(self.root / "catalogue", self.root)
        self.addCleanup(self.library.db.close)
        self.store = Acceptance(self.library.db)
        self.project = self.library.add_project("BUCK 样机")
        self.previous = self.store.new_revision(self.project, "r01")

    def write_fixture(self, peak=12.8, include_other_steps=True):
        self.csv.write_text(f"Index,Time_s,Voltage_V\n0,-0.001,0.32\n1,0,12.1\n2,0.0026,{peak}\n",
                            encoding="utf-8")
        metadata = dict(format="AutoTestWaveform", version=1, identity="Rigol DS1152E", sample_count=3,
                        task=dict(kind="startup", label="轻载上电", vin=36, temp=25, currents=[.1],
                                  channel=0, limit_hi=12.6),
                        result=dict(status="FAIL", vmax=peak),
                        context=dict(scope=dict(captured_at="2026-10-06T15:44:54")))
        self.csv.with_suffix(".json").write_text(json.dumps(metadata, ensure_ascii=False), encoding="utf-8")
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "执行汇总"
        headers = ("步骤", "测试项", "环温(℃)", "Vin(V)", "通道", "工况", "设定电流(A)",
                   "最小电压(V)", "最大电压(V)", "结果", "波形 CSV")
        for col, value in enumerate(headers, 1):
            sheet.cell(8, col, value)
        sheet.append([10, "启机关机-轻载上电", 25, 36, "CH1", "轻载上电", .1, .32, peak, "FAIL", "CSV"])
        sheet["K9"].hyperlink = str(self.csv.relative_to(self.root))
        if include_other_steps:
            sheet.append([11, "启机关机-轻载下电", 25, 36, "CH1", "轻载下电", .1, .32, peak, "PASS", "CSV"])
            sheet.append([12, "启机关机-轻载上电", 25, 48, "CH1", "轻载上电", .1, None, None, "ERROR", None])
        workbook.save(self.report)
        workbook.close()

    def evidence(self):
        report = read_report(self.report)
        self.assertEqual([case.step for case in report.cases], [10])
        return read_startup(report, report.cases[0], report.cases[0].csv)

    def save(self, revision, evidence, sample="SN01"):
        return self.store.save(revision, evidence, sample, "OUT+ 对 OUT−", 12.6, "原台架规格")

    def test_peak_is_recomputed_from_original_hyperlinked_csv(self):
        evidence = self.evidence()
        self.assertEqual(evidence.case.csv, self.csv)
        self.assertEqual(evidence.wave.count, 3)
        self.assertEqual(evidence.wave.maximum, 12.8)
        self.assertAlmostEqual(evidence.wave.peak_time, .0026)
        self.assertEqual(evidence.original_limit, 12.6)
        item_id, record_id = self.save(self.previous, evidence)
        self.assertEqual(self.save(self.previous, evidence), (item_id, record_id))
        item = self.store.criteria(self.previous)[0]
        records = self.store.results(item_id)
        self.assertEqual(self.store.summary(item, records).status, "超限")
        self.assertAlmostEqual(item["upper_limit"] - records[0]["peak"], -.2)
        self.assertEqual(set(recorded_files(records[0])), {"报告", "CSV", "JSON"})

    def test_new_version_inherits_only_criteria_and_blocks_reuse_of_old_waveform(self):
        evidence = self.evidence()
        item_id, _ = self.save(self.previous, evidence)
        new = self.store.new_revision(self.project, "r02", previous=self.previous)
        copied = self.store.criteria(new)[0]
        self.assertEqual(copied["inherited"], item_id)
        self.assertEqual(copied["upper_limit"], 12.6)
        self.assertEqual(self.store.summary(copied, []).status, "待复测")
        with self.assertRaisesRegex(ValueError, "已登记"):
            self.save(new, evidence)
        self.assertEqual(self.store.results(copied["id"]), [])
        self.assertEqual(len(self.store.results(item_id)), 1)

    def test_wrong_wave_and_changed_report_are_rejected(self):
        report = read_report(self.report)
        case = report.cases[0]
        other = self.wave_dir / "unrelated.csv"
        copy2(self.csv, other)
        with self.assertRaisesRegex(ValueError, "同一工况"):
            read_startup(report, case, other)
        self.csv.write_text("Index,Time_s,Voltage_V\n0,0,0.32\n1,1,12.6\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "极值"):
            read_startup(report, case, self.csv)
        with self.report.open("ab") as stream:
            stream.write(b"changed")
        with self.assertRaisesRegex(ValueError, "报告已变化"):
            read_startup(report, case, self.csv)

    def test_legacy_task_and_result_sidecar_preserves_the_original_limit(self):
        path = self.csv.with_suffix(".json")
        data = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps({key: data[key] for key in ("task", "result")}), encoding="utf-8")
        evidence = self.evidence()
        self.assertEqual(evidence.original_limit, 12.6)
        self.assertEqual(evidence.wave.maximum, 12.8)

    def test_moved_original_can_be_relinked_without_creating_new_result(self):
        evidence = self.evidence()
        item_id, result_id = self.save(self.previous, evidence)
        destination = self.root / "移动归档"
        destination.mkdir()
        new_csv = self.csv.rename(destination / self.csv.name)
        old_meta = self.csv.with_suffix(".json")
        old_meta.rename(destination / old_meta.name)
        item = self.store.criteria(self.previous)[0]
        self.assertEqual(self.store.summary(item, self.store.results(item_id)).status, "证据待核")
        report = read_report(self.report)
        moved = read_startup(report, report.cases[0], new_csv)
        self.assertEqual(self.save(self.previous, moved), (item_id, result_id))
        records = self.store.results(item_id)
        self.assertEqual(self.store.summary(item, records).status, "超限")
        self.assertEqual(Path(recorded_files(records[0])["CSV"].path), new_csv)

    def test_import_dialog_updates_the_revision_page(self):
        app = QApplication.instance() or QApplication([])
        window = Window(self.library)
        window.choose_project(self.project)
        window.open_page("acceptance")
        window.show()
        panel = window.scroll.widget().findChild(AcceptancePanel)
        self.assertIsNotNone(panel)
        dialog = ImportStartupDialog(window.acceptance, panel.versions[0], str(self.root), panel)
        dialog.show()
        with patch("acceptance_ui.QFileDialog.getOpenFileName", return_value=(str(self.report), "")):
            dialog.browse_report()
        deadline = time.monotonic() + 8
        while dialog.worker is not None and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        self.assertIn("实测峰值 12.8 V", dialog.preview.text())
        self.assertFalse(dialog.save_button.isEnabled())
        dialog.sample.setText("SN01")
        dialog.point.setText("OUT+ 对 OUT−")
        dialog.save_button.click()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        panel.refresh_versions()
        self.assertEqual(panel.table.item(0, 2).text(), "12.6")
        self.assertEqual(panel.table.item(0, 4).text(), "超限")
        self.assertTrue(panel.report_button.isEnabled())
        window.close()


if __name__ == "__main__":
    unittest.main()
