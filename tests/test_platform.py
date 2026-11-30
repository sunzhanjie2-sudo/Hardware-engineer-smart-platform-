import hashlib
import json
import os
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication, QDialog, QPushButton

from appearance import STYLE, app_font
from dialogs import CheckDialog, ProjectDialog, ToolDialog
from hub import FILE_GROUPS, GROUPS, Library, launch
from voltage_check import evaluate, power_target, read_wave, sampling_ranges, save_record
from workbench import Window


class PlatformCase(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("hub.installed_cad_tools", return_value=()))
        temp = tempfile.TemporaryDirectory(prefix="硬件 测试 & ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.lib = Library(self.root / "平台数据", self.root / "code")
        self.addCleanup(self.lib.db.close)
        self.power = self.root / "电源.json"
        self.sample = self.root / "采样.json"
        self.csv = self.root / "实测 & 原始.csv"
        self.power.write_text(json.dumps({"topology": "BUCK", "V_out": {"v": 12000, "u": "m"}}))
        self.ranges = {"bus_voltage": {"method": "differential", "values": {"input_min": 0, "input_max": 12.1}}}
        self.write_sampling()
        self.csv.write_text("Time_s,CH1_V,CH2_V\n-1,2,11.8\n0,2,12.0\n1,3,12.2\n", encoding="utf-8-sig")

    def write_sampling(self, topology="dc_single", version=4):
        self.sample.write_text(json.dumps(dict(format="power-sampling-project", topology=topology,
                                               version=version, channels=self.ranges)))

    def review(self, **overrides):
        params = dict(power=self.power, sampling=self.sample, capture=self.csv, route="bus_voltage",
                      channel="CH2_V", condition="测试夹具，OUT+ 对 OUT−")
        return evaluate(**(params | overrides))

    def test_voltage_chain_and_exact_evidence(self):
        r = self.review()
        self.assertEqual(r.target, 12)
        self.assertAlmostEqual(r.wave.mean, 12)
        self.assertAlmostEqual(r.wave.maximum-r.wave.minimum, .4)
        self.assertEqual(r.observation, "实测样本超出采样声明量程")
        self.assertEqual((r.wave.first, r.wave.last, r.wave.count), (-1, 1, 3))
        self.assertEqual(r.wave.source.digest, hashlib.sha256(self.csv.read_bytes()).hexdigest())

    def test_uses_selected_feedback_rail_not_old_secondary_setpoint(self):
        self.power.write_text(json.dumps(dict(topology="FLYBACK", V_out=48, feedback_output={"v": 2},
                                              outputs=[{"V_out": 9}, {"name": "feedback", "V_out": 12}])))
        _, label, value = power_target(self.power)
        self.assertEqual(value, 12)
        self.assertIn("OUT2", label)

    def test_inactive_voltage_points_are_filtered(self):
        for key in ("pv_voltage_1", "upper_bus_voltage", "bdc_current"):
            self.ranges[key] = self.ranges["bus_voltage"]
        self.write_sampling(topology="ac_single")
        self.assertEqual(list(sampling_ranges(self.sample)[1]), ["bus_voltage"])

    def test_v1_saved_input(self):
        self.ranges = {"voltage": self.ranges["bus_voltage"]}
        self.write_sampling(version=1)
        self.assertEqual(sampling_ranges(self.sample)[1]["voltage"].high, 12.1)

    def test_nan_cannot_turn_incomplete_record_into_unqualified_pass(self):
        self.csv.write_text("Time_s,CH2_V\n0,NaN\n1,12\n2,12\n", encoding="utf-8")
        r = self.review()
        self.assertEqual((r.wave.mean, r.wave.missing), (12, 1))
        self.assertIn("待复核", r.observation)

    def test_invalid_or_cancelled_capture(self):
        for payload in ("t,CH2_V\n0,1", "Time_s,CH2_V,CH2_V\n0,1,2", "Time_s,CH2_V\n0,1\n0,2",
                        "Time_s,CH2_V\n0,inf\n1,2", "Time_s,CH2_V\n0,1\n1"):
            with self.subTest(payload=payload):
                self.csv.write_text(payload)
                with self.assertRaises(ValueError):
                    self.review()
        with self.assertRaises(InterruptedError):
            read_wave(self.csv, "CH2_V", lambda: True)

    def test_changed_design_requires_new_selection(self):
        p, *_ = power_target(self.power)
        s, _ = sampling_ranges(self.sample)
        self.power.write_text('{"topology":"BUCK","V_out":13}')
        with self.assertRaisesRegex(ValueError, "已更新"):
            self.review(expected=(p.digest, s.digest))

    def test_repeatable_reports_and_reopen(self):
        # Use an existing path so the independent display name can include markup.
        self.lib.add_project("调板 <A>", str(self.root))
        project = self.lib.projects()[0]
        first = save_record(self.lib, project, self.review())
        second = save_record(self.lib, project, self.review())
        self.assertNotEqual(first, second)
        self.assertIn("调板 &lt;A&gt;", first.read_text(encoding="utf-8"))
        reopened = Library(self.lib.root, self.root / "code")
        self.addCleanup(reopened.db.close)
        self.assertEqual(len(reopened.files(project["id"])), 5)
        self.assertEqual(reopened.projects()[0]["name"], project["name"])

    def test_association_batch_rolls_back_without_copied_or_removed_source(self):
        self.lib.add_project("样机")
        project = self.lib.projects()[0]
        with self.assertRaises(ValueError):
            self.lib.associate(project["id"], [(FILE_GROUPS[0], self.power), (FILE_GROUPS[1], self.root / "missing")])
        self.assertEqual(self.lib.files(project["id"]), [])
        self.lib.associate(project["id"], [(FILE_GROUPS[0], self.power)])
        self.lib.forget_file(project["id"], self.lib.files(project["id"])[0]["id"])
        self.assertTrue(self.power.is_file())

    def test_registry_path_validation_and_real_argument_handoff(self):
        app = self.root / "接收 路径.py"
        app.write_text("import json,os,sys\nfrom pathlib import Path\n"
                       "Path('received.json').write_text(json.dumps([os.getcwd(),sys.argv[1:]]))\n", encoding="utf-8")
        self.lib.save_tool("文件接收", GROUPS[-1], f'"{app}"', True)
        with self.assertRaisesRegex(ValueError, "已在"):
            self.lib.save_tool("重复", GROUPS[-1], app)
        tool = self.lib.tools()[0]
        child = launch(tool, self.csv)
        self.assertEqual(child.wait(timeout=12), 0)
        working_dir, arguments = json.loads((self.root / "received.json").read_text())
        self.assertEqual(Path(working_dir), self.root)
        self.assertEqual([Path(arg) for arg in arguments], [self.csv])
        self.lib.remove_tool(tool["id"])
        self.assertTrue(app.exists())
        self.assertEqual(self.lib.tools(), [])

    def test_shortcut_handoff_respects_capability(self):
        app = self.root / "示例.lnk"
        app.touch()
        self.lib.save_tool("软件", GROUPS[0], app, True)
        tool = self.lib.tools()[0]
        self.assertFalse(tool["takes_file"])
        with self.assertRaises(ValueError):
            launch(tool, self.csv)
        with patch("hub.system_open") as opener:
            launch(tool)
            opener.assert_called_once_with(app)

    def test_existing_catalog_adds_cad_tools_once_and_preserves_user_paths(self):
        custom = self.root / "kicad.exe"
        installed = self.root / "Program Files" / "kicad.exe"
        installed.parent.mkdir()
        elmer = self.root / "ElmerGUI.exe"
        for path in (custom, installed, elmer):
            path.touch()
        self.lib.save_tool("我的 KiCad", GROUPS[3], custom, False)
        self.lib.add_project("已有项目")
        with self.lib.db:
            self.lib.db.execute("DELETE FROM settings WHERE key='cad_tools_registered'")
        presets = (("KiCad", GROUPS[3], installed, True), ("Elmer", GROUPS[3], elmer, False))
        with patch("hub.installed_cad_tools", return_value=presets):
            for _ in range(2):
                updated = Library(self.lib.root, self.root / "code")
                self.addCleanup(updated.db.close)
                self.assertEqual([(row["name"], Path(row["path"]), row["takes_file"]) for row in updated.tools()],
                                 [("我的 KiCad", custom, 0), ("Elmer", elmer, 0)])
                self.assertEqual(updated.projects()[0]["name"], "已有项目")

    def test_open_software_keeps_the_same_tab_after_using_the_project_page(self):
        app = QApplication.instance() or QApplication([])
        path = self.root / "工具.exe"
        path.touch()
        self.lib.save_tool("桌面工具", GROUPS[-1], path)
        tool = self.lib.tools()[0]
        window = Window(self.lib)
        window.show()
        with patch("tool_workspace.Win32") as native, patch("tool_workspace.launch",
                                                           return_value=SimpleNamespace(pid=455)) as launcher:
            native.return_value.main_window.return_value = None
            self.assertTrue(window.start_tool(tool))
            self.assertEqual(window.page_name, "tools")
            opened = window.tools_area.tabs.currentWidget()
            window.open_page("project")
            self.assertTrue(window.start_tool(tool))
            self.assertIs(window.tools_area.tabs.currentWidget(), opened)
            self.assertEqual(window.tools_area.tabs.count(), 1)
            launcher.assert_called_once_with(tool, None)
        opened.timer.stop()
        opened.request_close()
        self.assertEqual(window.tools_area.tabs.count(), 0)
        window.close()

    def test_three_launch_buttons_fit_a_small_remote_screen(self):
        app = QApplication.instance() or QApplication([])
        for kind in GROUPS[:3]:
            path = self.root / (kind + ".exe")
            path.touch()
            self.lib.save_tool(kind, kind, path)
        window = Window(self.lib)
        window.resize(500, 310)
        window.show()
        app.processEvents()
        app.processEvents()
        self.assertEqual(window.band, 1)
        view = window.scroll.viewport()
        buttons = [b for b in window.scroll.widget().findChildren(QPushButton) if b.text() == "打开软件"]
        self.assertEqual(len(buttons), 3)
        for b in buttons:
            position = b.mapTo(view, QPoint(0, 0))
            self.assertGreaterEqual(position.x(), 0)
            self.assertLessEqual(position.x() + b.width(), view.width())
            self.assertLessEqual(position.y() + b.height(), view.height())
        window.close()

    def test_ui_import_project_and_background_check(self):
        app = QApplication.instance() or QApplication([])
        app.setStyle("Fusion")
        app.setFont(app_font())
        app.setStyleSheet(STYLE)
        window = Window(self.lib)
        window.show()
        tool_file = self.root / "自定义.exe"
        tool_file.touch()
        importer = ToolDialog(self.lib, window)
        importer.path.setText(str(tool_file))
        importer.name.setText("软件入口")
        importer.save()
        self.assertEqual(importer.result(), QDialog.DialogCode.Accepted)
        project_ui = ProjectDialog(self.lib, window)
        project_ui.name.setText("样机联测")
        project_ui.save()
        self.assertEqual(project_ui.result(), QDialog.DialogCode.Accepted)
        window.choose_project(project_ui.project_id)
        self.lib.associate(project_ui.project_id, zip(FILE_GROUPS, (self.power, self.sample, self.csv)))
        dialog = CheckDialog(self.lib, window.project, window)
        dialog.open()
        self.assertFalse(dialog.save_button.isEnabled())
        dialog.route.setCurrentIndex(dialog.route.findData("bus_voltage"))
        dialog.channel.setCurrentIndex(dialog.channel.findData("CH2_V"))
        dialog.condition.setText("台架样本，OUT+ 对 OUT−，负载 1 A")
        self.assertTrue(dialog.save_button.isEnabled())
        dialog.save_button.click()
        deadline = time.monotonic() + 10
        while dialog.worker is not None and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.005)
        self.assertTrue(dialog.record and dialog.record.is_file(), dialog.status.text())
        window.open_page("project")
        self.assertEqual(window.table.rowCount(), 4)
        self.assertEqual(window.selected_file()["kind"], "校核记录")
        window.close()


if __name__ == "__main__":
    unittest.main()
