"""Project views for board revisions and AutoTestHost startup evidence."""
from __future__ import annotations

import math
from pathlib import Path
import sqlite3

from PySide6.QtCore import QThread, Qt
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QDialog, QDialogButtonBox,
    QFileDialog, QFormLayout, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMessageBox, QScrollArea, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from acceptance import recorded_files
from appearance import button, label
from autotest_report import read_report, read_startup
from dialogs import footer, row


def volts(value):
    return "—" if value is None else f"{value:.4f}".rstrip("0").rstrip(".")


class BoardRevisionDialog(QDialog):
    def __init__(self, acceptance, project, revisions, current, parent):
        super().__init__(parent)
        self.acceptance, self.project = acceptance, project
        self.setWindowTitle("新增板卡版本")
        self.resize(min(520, self.screen().availableGeometry().width() - 24), 240)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.code = QLineEdit()
        self.code.setMaxLength(80)
        self.code.setPlaceholderText("PCB 版次或样机配置版本")
        self.note = QLineEdit()
        self.note.setMaxLength(300)
        self.note.setPlaceholderText("本版装配、固件或改动记录")
        self.previous = QComboBox()
        self.previous.addItem("建立空白版本", None)
        for revision in revisions:
            self.previous.addItem(revision["code"], revision["id"])
        self.previous.setCurrentIndex(max(0, self.previous.findData(current)))
        form.addRow("版次", self.code)
        form.addRow("说明", self.note)
        form.addRow("沿用规格与验收项", self.previous)
        layout.addLayout(form)
        layout.addWidget(label("沿用所选版的规格、测点、工况和限值。新版本的图板需重新绑定，样机验收项需复测。", "muted", True))
        layout.addWidget(footer(self, "建立版本", self.save))

    def save(self):
        try:
            self.acceptance.new_revision(self.project, self.code.text(), self.note.text(), self.previous.currentData())
        except (ValueError, OSError, sqlite3.Error) as error:
            QMessageBox.warning(self, "版本未创建", str(error))
            return
        self.accept()


class EvidenceReader(QThread):
    def __init__(self, read, args, parent):
        super().__init__(parent)
        self.read, self.args = read, args
        self.result = None
        self.error = ""

    def run(self):
        try:
            self.result = self.read(*self.args, cancelled=self.isInterruptionRequested)
        except Exception as error:
            self.error = str(error) or type(error).__name__


class ImportStartupDialog(QDialog):
    def __init__(self, acceptance, revision, project_path, parent):
        super().__init__(parent)
        self.acceptance, self.revision, self.project_path = acceptance, revision, project_path
        self.report = self.evidence = self.saved = None
        self.worker = None
        self.cancel_requested = False
        self.setWindowTitle("导入 AutoTestHost 上电工况")
        bounds = self.screen().availableGeometry()
        self.resize(min(710, bounds.width() - 24), min(520, bounds.height() - 44))
        layout = QVBoxLayout(self)
        layout.addWidget(label("启动过冲验收", "section"))
        layout.addWidget(label(f"板卡版本 {revision['code']} · 从原始波形计算启动最高电压。", "muted", True))
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        self.form = QWidget()
        form = QFormLayout(self.form)
        form.setContentsMargins(0, 5, 0, 4)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.report_path = QLineEdit()
        self.report_path.setReadOnly(True)
        self.case = QComboBox()
        self.case.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.wave_path = QLineEdit()
        self.wave_path.setReadOnly(True)
        self.sample = QLineEdit()
        self.sample.setMaxLength(100)
        self.point = QLineEdit()
        self.point.setMaxLength(220)
        self.point.setPlaceholderText("例如输出 OUT+ 对 OUT−")
        self.upper = QLineEdit()
        self.upper.setPlaceholderText("规格规定的绝对峰值上限，单位 V")
        self.limit_source = QLineEdit()
        self.limit_source.setMaxLength(300)
        self.limit_source.setPlaceholderText("规格条款、原测试配置或工程判据")
        form.addRow("测试报告", row(self.report_path, button("浏览…", self.browse_report)))
        form.addRow("报告工况", self.case)
        form.addRow("波形 CSV", row(self.wave_path, button("浏览…", self.browse_csv)))
        form.addRow("样机编号", self.sample)
        form.addRow("测点与参考端", self.point)
        form.addRow("峰值上限 (V)", self.upper)
        form.addRow("限值依据", self.limit_source)
        scroll.setWidget(self.form)
        layout.addWidget(scroll, 1)
        self.notice = label("选择带「执行汇总」的实机黑盒测试报告。", "muted", True)
        self.preview = label("", "section", True)
        layout.addWidget(self.preview)
        layout.addWidget(self.notice)
        actions = footer(self, "保存验收记录", self.save)
        self.save_button = next(btn for btn in actions.buttons()
                                if actions.buttonRole(btn) == QDialogButtonBox.ButtonRole.AcceptRole)
        layout.addWidget(actions)
        for field in (self.sample, self.point, self.upper, self.limit_source):
            field.textChanged.connect(self.update_ready)
        self.case.currentIndexChanged.connect(self.load_case)
        self.update_ready()

    def start_read(self, read, args, done):
        self.form.setEnabled(False)
        self.notice.setText("正在核对原始文件…")
        self.worker = EvidenceReader(read, args, self)
        self.worker.finished.connect(lambda: self.complete_read(done))
        self.update_ready()
        self.worker.start()

    def complete_read(self, done):
        worker, self.worker = self.worker, None
        result, error = worker.result, worker.error
        worker.deleteLater()
        if self.cancel_requested:
            super().reject()
            return
        self.form.setEnabled(True)
        if error:
            self.notice.setText(error)
        else:
            done(result)
        self.update_ready()

    def browse_report(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择 AutoTestHost 报告",
                                             self.report_path.text() or self.project_path, "测试报告 (*.xlsx)")
        if path:
            self.report_path.setText(path)
            self.report_path.setToolTip(path)
            self.report = self.evidence = None
            self.case.clear()
            self.wave_path.clear()
            self.preview.clear()
            self.start_read(read_report, (path,), self.report_loaded)

    def report_loaded(self, report):
        self.report = report
        self.case.blockSignals(True)
        for case in report.cases:
            self.case.addItem(f"第 {case.step} 步 · {case.conditions}")
        self.case.setCurrentIndex(0)
        self.case.blockSignals(False)
        self.load_case(0)

    def load_case(self, index):
        if self.report is None or index < 0:
            return
        case = self.report.cases[index]
        existing = self.acceptance.for_case(self.revision["id"], case)
        self.point.setText(existing["point"] if existing else "")
        self.upper.setText(str(existing["upper_limit"]) if existing else "")
        self.limit_source.setText(existing["limit_source"] if existing else "")
        for field in (self.point, self.upper, self.limit_source):
            field.setReadOnly(existing is not None)
        self.load_wave(case.csv if case.csv and case.csv.is_file() else None)

    def browse_csv(self):
        if self.report is None:
            self.notice.setText("请先选择测试报告和工况。")
            return
        path, _ = QFileDialog.getOpenFileName(self, "选择报告关联的原始波形", self.wave_path.text() or
                                             str(Path(self.report.file.path).parent), "波形 CSV (*.csv)")
        if path:
            self.load_wave(path)

    def load_wave(self, path):
        self.evidence = None
        self.preview.clear()
        self.wave_path.setText(str(path or ""))
        self.wave_path.setToolTip(str(path or ""))
        self.update_ready()
        if not path:
            self.notice.setText("未找到关联的波形 CSV。可浏览选择已迁移的原始文件。")
            return
        case = self.report.cases[self.case.currentIndex()]
        self.start_read(read_startup, (self.report, case, path), self.wave_loaded)

    def wave_loaded(self, evidence):
        self.evidence = evidence
        if not self.upper.text().strip() and evidence.original_limit and evidence.original_limit > 0:
            self.upper.setText(str(evidence.original_limit))
            self.limit_source.setText("AutoTestHost 本次采集 JSON 中的输出电压上限")
        self.notice.setText(f"第 {evidence.case.step} 步 · 原报告 {evidence.case.reported_status} · "
                            f"CSV 共 {evidence.wave.count} 个采样点，极值与报告一致。")

    def update_ready(self):
        try:
            limit = float(self.upper.text())
        except ValueError:
            limit = 0.0
        valid_limit = math.isfinite(limit) and limit > 0
        if self.evidence:
            peak = self.evidence.wave.maximum
            margin = f" · 裕量 {limit - peak:+.4f} V" if valid_limit else ""
            self.preview.setText(f"实测峰值 {volts(peak)} V{margin}")
        self.save_button.setEnabled(bool(self.worker is None and self.evidence and valid_limit and
                                         self.sample.text().strip() and self.point.text().strip() and
                                         self.limit_source.text().strip()))

    def save(self):
        if not self.save_button.isEnabled():
            return
        try:
            self.saved = self.acceptance.save(self.revision["id"], self.evidence, self.sample.text(),
                                              self.point.text(), float(self.upper.text()), self.limit_source.text())
        except (ValueError, PermissionError, sqlite3.Error) as error:
            self.notice.setText(str(error))
            return
        self.accept()

    def reject(self):
        if self.worker is not None:
            self.cancel_requested = True
            self.worker.requestInterruption()
            self.notice.setText("正在取消读取…")
        else:
            super().reject()


class EvidenceDialog(QDialog):
    def __init__(self, item, record, open_path, parent):
        super().__init__(parent)
        self.setWindowTitle("启动波形证据")
        bounds = self.screen().availableGeometry()
        self.resize(min(820, bounds.width() - 24), min(650, bounds.height() - 44))
        files = recorded_files(record)
        layout = QVBoxLayout(self)
        layout.addWidget(label(f"{record['sample']} · 峰值 {volts(record['peak'])} V", "section", True))
        margin = item["upper_limit"] - record["peak"]
        layout.addWidget(label(f"峰值上限 {volts(item['upper_limit'])} V · "
                               f"裕量 {margin:+.4f} V", "small", True))
        scope = record["scope_identity"]
        layout.addWidget(label(f"{record['points']} 点 · 峰值时刻 {record['peak_time'] * 1000:g} ms（波形时轴） · {scope}",
                               "muted", True))
        if record["captured_at"]:
            layout.addWidget(label(f"采集时间 {record['captured_at'].replace('T', ' ')}", "small"))
        preview = files.get("PNG")
        image = QPixmap(preview.path) if preview and preview.unchanged() else QPixmap()
        if not image.isNull():
            scroll = QScrollArea()
            picture = QLabel()
            picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
            width = max(210, self.width() - 42)
            picture.setPixmap(image.scaledToWidth(min(width, image.width()), Qt.TransformationMode.SmoothTransformation))
            scroll.setWidgetResizable(True)
            scroll.setWidget(picture)
            layout.addWidget(scroll, 1)
        else:
            layout.addWidget(label("可以从原始波形 CSV 查看每个采样点。", "muted", True))
        files_row = QHBoxLayout()
        for kind in ("CSV", "NPZ", "JSON"):
            file = files.get(kind)
            if file:
                action = button(f"打开 {kind}" if kind != "NPZ" else "复制 NPZ 路径",
                                (lambda checked=False, path=file.path: QApplication.clipboard().setText(path))
                                if kind == "NPZ" else (lambda checked=False, path=file.path: open_path(path)))
                action.setEnabled(file.unchanged())
                action.setToolTip(file.path)
                files_row.addWidget(action)
        files_row.addStretch()
        layout.addLayout(files_row)


class AcceptancePanel(QWidget):
    def __init__(self, acceptance, project, open_path, open_test_software, engineering=None):
        super().__init__()
        self.acceptance, self.project, self.open_path = acceptance, project, open_path
        self.engineering = engineering
        self.versions, self.items = [], []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        version_bar = QHBoxLayout()
        version_bar.addWidget(label("板卡版本", "small"))
        self.version = QComboBox()
        version_bar.addWidget(self.version, 1)
        version_bar.addWidget(button("新增版本", self.add_version, "", "plus"))
        layout.addLayout(version_bar)
        self.version_note = label("", "muted", True)
        layout.addWidget(self.version_note)
        if engineering is not None:
            history_bar = QHBoxLayout()
            self.change_button = button("记录变更", self.add_change)
            self.stack_button = button("预览 PCB 层叠", self.view_stackup)
            history_bar.addWidget(button("版本与变更记录", self.show_history, "soft"))
            history_bar.addWidget(self.change_button)
            history_bar.addWidget(self.stack_button)
            history_bar.addStretch()
            layout.addLayout(history_bar)
        actions = QHBoxLayout()
        self.import_button = button("导入测试报告", self.import_report, "primary")
        actions.addWidget(self.import_button)
        if open_test_software is not None:
            actions.addWidget(button("打开测试软件", open_test_software, "", "launch"))
        actions.addStretch()
        layout.addLayout(actions)
        self.summary_label = label("", "muted", True)
        layout.addWidget(self.summary_label)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["启动工况", "峰值 (V)", "上限 (V)", "裕量 (V)", "状态"])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        layout.addWidget(self.table)
        self.criterion_note = label("", "muted", True)
        layout.addWidget(self.criterion_note)
        self.record = QComboBox()
        self.record.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        layout.addWidget(self.record)
        self.record_note = label("", "muted", True)
        layout.addWidget(self.record_note)
        evidence_actions = QHBoxLayout()
        self.report_button = button("打开原始报告", self.show_report)
        self.wave_button = button("查看波形", self.show_wave, "soft")
        evidence_actions.addWidget(self.report_button)
        evidence_actions.addWidget(self.wave_button)
        evidence_actions.addStretch()
        layout.addLayout(evidence_actions)
        self.version.currentIndexChanged.connect(self.show_version)
        self.table.itemSelectionChanged.connect(self.show_item)
        self.record.currentIndexChanged.connect(self.show_record)
        self.refresh_versions()

    def refresh_versions(self):
        self.versions = self.acceptance.revisions(self.project["id"])
        selected = self.acceptance.selected_revision(self.project["id"])
        self.version.blockSignals(True)
        self.version.clear()
        for revision in self.versions:
            self.version.addItem(revision["code"], revision["id"])
        if self.versions:
            self.version.setCurrentIndex(max(0, self.version.findData(selected)))
        self.version.blockSignals(False)
        self.show_version(self.version.currentIndex())

    def add_version(self):
        dialog = BoardRevisionDialog(self.acceptance, self.project["id"], self.versions, self.version.currentData(), self)
        if dialog.exec():
            self.refresh_versions()

    def show_history(self):
        from project_versions import refresh
        try:
            self.open_path(refresh(self.acceptance.db,self.project["id"])["history"])
        except (ValueError, OSError, sqlite3.Error) as error:
            QMessageBox.warning(self,"版本与变更记录",str(error))

    def add_change(self):
        from project_versions import record_change
        form = QDialog(self)
        form.setWindowTitle("记录变更 · "+self.version.currentText())
        layout = QVBoxLayout(form)
        fields = QFormLayout()
        summary, reason, verification, evidence = (QLineEdit() for _ in range(4))
        def browse():
            name,_ = QFileDialog.getOpenFileName(form,"选择本项目内的证据",self.project["path"])
            if name:evidence.setText(name)
        for name,widget in (("变更内容",summary),("原因",reason),("验证结果",verification)):
            fields.addRow(name,widget)
        fields.addRow("证据文件",row(evidence,button("选择",browse)))
        layout.addLayout(fields)
        def save():
            try:
                record_change(self.engineering,self.version.currentData(),summary.text(),reason.text(),verification.text(),evidence.text())
            except (ValueError,OSError,sqlite3.Error) as error:
                QMessageBox.warning(form,"记录变更",str(error))
                return
            form.accept()
        layout.addWidget(footer(form,"保存记录",save))
        form.exec()

    def view_stackup(self):
        from current_delivery import current
        from pcb_stackup import export, view_name
        from project_versions import FOLDER
        from kicad_review import sha256
        try:
            rev = self.version.currentData()
            active = current(self.project["path"],self.project["id"])
            if active and active["revision_id"]==rev and active["has_stackup"]:
                from PySide6.QtCore import QUrl
                from PySide6.QtGui import QDesktopServices
                url=QUrl.fromLocalFile(current(self.project["path"],self.project["id"],verify=True)["report"])
                url.setFragment("pcb-stackup")
                if not QDesktopServices.openUrl(url):
                    self.open_path(active["report"])
                return
            cad=self.engineering.plan(rev)["cad"]
            if cad and Path(cad).with_suffix(".kicad_pcb").is_file():
                cached=Path(self.project["path"])/FOLDER/view_name(sha256(Path(cad).with_suffix(".kicad_pcb")))
                if cached.is_file():
                    self.open_path(cached)
                    return
            self.open_path(export(self.engineering,rev)["file"])
        except (ValueError,OSError,sqlite3.Error) as error:
            QMessageBox.warning(self,"PCB 层叠",str(error))

    def show_version(self, index):
        self.items = []
        self.table.setRowCount(0)
        self.summary_label.setStyleSheet("")
        current = self.versions[index] if index >= 0 else None
        if self.engineering is not None:
            self.change_button.setEnabled(current is not None)
            self.stack_button.setEnabled(current is not None and bool(self.engineering.plan(current["id"])["cad"]))
        self.import_button.setEnabled(current is not None)
        self.table.setVisible(current is not None)
        if current is None:
            self.version_note.setText("新增板卡版本后，即可导入对应样机的测试报告。")
            self.summary_label.clear()
            self.show_item()
            return
        self.version_note.setText(current["note"])
        self.acceptance.select_revision(self.project["id"], current["id"])
        self.items = self.acceptance.criteria(current["id"])
        self.table.setRowCount(len(self.items))
        self.table.setFixedHeight(min(272, max(88, 37 + len(self.items) * 40)))
        count = {}
        colors = {"通过": "#08735f", "超限": "#ad3937", "待复测": "#92582c", "证据待核": "#92582c"}
        for index, item in enumerate(self.items):
            summary = self.acceptance.summary(item, self.acceptance.results(item["id"]))
            count[summary.status] = count.get(summary.status, 0) + 1
            condition = f"{item['output']} · {item['stage']}\n{item['vin']:g} V · {item['load']:g} A · {item['temperature']:g} °C"
            margin = item["upper_limit"] - summary.peak if summary.peak is not None else None
            values = (condition, volts(summary.peak), volts(item["upper_limit"]), volts(margin), summary.status)
            for col, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if col == 4 and summary.status in colors:
                    cell.setForeground(QColor(colors[summary.status]))
                cell.setToolTip(value)
                self.table.setItem(index, col, cell)
        if count:
            metrics = " · ".join(f"{name} {total}" for name, total in count.items())
            self.summary_label.setText(metrics)
            self.summary_label.setToolTip("本版峰值取各样机最近记录中的最大值。")
            if count.get("超限"):
                self.summary_label.setStyleSheet("color:#a83a37;font-weight:600;")
            elif count.get("待复测") or count.get("证据待核"):
                self.summary_label.setStyleSheet("color:#865329;font-weight:600;")
            self.table.selectRow(0)
        else:
            self.summary_label.setText("此版本暂无启动过冲验收项。可从已有测试报告导入。")
        self.show_item()

    def import_report(self):
        index = self.version.currentIndex()
        if index < 0:
            return
        dialog = ImportStartupDialog(self.acceptance, self.versions[index], self.project["path"], self)
        if dialog.exec() and dialog.saved:
            self.show_version(index)
            item_id, record_id = dialog.saved
            for index, item in enumerate(self.items):
                if item["id"] == item_id:
                    self.table.selectRow(index)
                    for index, record in enumerate(self.records):
                        if record["id"] == record_id:
                            self.record.setCurrentIndex(index)
                            break
                    break

    def show_item(self):
        index = self.table.currentRow()
        item = self.items[index] if 0 <= index < len(self.items) else None
        self.records = self.acceptance.results(item["id"]) if item else []
        self.record.blockSignals(True)
        self.record.clear()
        for rec in self.records:
            captured = (rec["captured_at"] or rec["imported_at"]).replace("T", " ")
            self.record.addItem(f"{rec['sample']} · {captured[:19]} · {volts(rec['peak'])} V")
        self.record.blockSignals(False)
        self.record.setVisible(bool(self.records))
        self.criterion_note.setText(f"测点 {item['point']}  ·  限值依据 {item['limit_source']}" if item else "")
        self.show_record(self.record.currentIndex())

    def show_record(self, index):
        record = self.records[index] if 0 <= index < len(self.records) else None
        self.report_button.setVisible(record is not None)
        self.wave_button.setVisible(record is not None)
        if record is None:
            self.record_note.clear()
            return
        files = recorded_files(record)
        changed = [name for name, file in files.items() if not file.unchanged()]
        self.report_button.setEnabled("报告" not in changed)
        self.wave_button.setEnabled("CSV" not in changed)
        item = self.items[self.table.currentRow()]
        margin = item["upper_limit"] - record["peak"]
        issue = f" · 待核文件 {'、'.join(changed)}" if changed else ""
        self.record_note.setText(f"样机裕量 {margin:+.4f} V · 报告第 {record['report_step']} 步 "
                                 f"{record['reported_status']} · {record['points']} 点{issue}")

    def show_report(self):
        record = self.records[self.record.currentIndex()]
        source = recorded_files(record)["报告"]
        if source.unchanged():
            self.open_path(source.path)
        else:
            self.show_record(self.record.currentIndex())

    def show_wave(self):
        item = self.items[self.table.currentRow()]
        record = self.records[self.record.currentIndex()]
        EvidenceDialog(item, record, self.open_path, self).exec()
