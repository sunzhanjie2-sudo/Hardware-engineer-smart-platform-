"""Project engineering workflows in the desktop workbench."""
from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import sys

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame, QHBoxLayout,
    QHeaderView, QLineEdit, QMessageBox, QProgressBar, QScrollArea, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from acceptance_ui import BoardRevisionDialog
from appearance import button, label
from dialogs import footer, row
from engineering import METHODS, range_text
from hub import app_folder
from kicad_review import METRICS, STATES, run_review


class RequirementDialog(QDialog):
    def __init__(self, flow, revision, item, parent):
        super().__init__(parent)
        self.flow, self.revision = flow, revision
        self.setWindowTitle("编辑规格" if item else "新增规格")
        bounds = self.screen().availableGeometry()
        self.resize(min(550, bounds.width() - 20), min(465, bounds.height() - 38))
        layout = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        form = QFormLayout(body)
        self.fields = {}
        for key, title, hint in (("code", "需求编号", "例如 OUT-DC"), ("title", "指标名称", "例如 稳态输出电压"),
                                 ("point", "测点或对象", "例如 J2 的 VOUT 对 GND"),
                                 ("condition", "工况", "输入、负载、温度或检查范围"),
                                 ("unit", "单位", "V、W、°C 或 项"), ("minimum", "下限（含）", "可留空"),
                                 ("maximum", "上限（含）", "可留空"), ("source", "判据来源", "规格文件、条款或工程依据")):
            edit = QLineEdit()
            edit.setPlaceholderText(hint)
            if item and item[key] is not None:
                edit.setText(str(item[key]))
            self.fields[key] = edit
            form.addRow(title, edit)
        self.fields["code"].setReadOnly(item is not None)
        self.method = QComboBox()
        for method, title in METHODS.items():
            self.method.addItem(title, method)
        if item:
            self.method.setCurrentIndex(self.method.findData(item["method"]))
        form.addRow("验证方法", self.method)
        self.method.currentIndexChanged.connect(self.update_unit)
        self.update_unit()
        scroll.setWidget(body)
        layout.addWidget(scroll)
        self.notice = label("", "warning", True)
        layout.addWidget(self.notice)
        layout.addWidget(footer(self, "保存规格", self.save))
        self.is_new = item is None

    def update_unit(self):
        field = self.fields["unit"]
        is_count = self.method.currentData() in METRICS
        if is_count:
            field.setText("项")
        field.setReadOnly(is_count)

    def save(self):
        item = {name: field.text() for name, field in self.fields.items()}
        item["method"] = self.method.currentData()
        try:
            if self.is_new and any(r["code"].casefold() == item["code"].strip().casefold()
                                   for r in self.flow.requirements(self.revision)):
                raise ValueError("本版已有这个编号，双击原指标可编辑。")
            self.flow.put_requirements(self.revision, [item])
        except (ValueError, OSError, sqlite3.Error) as error:
            self.notice.setText(str(error))
            return
        self.accept()


class ReviewWorker(QThread):
    stage = Signal(str)

    def __init__(self, arguments, parent, runner=run_review):
        super().__init__(parent)
        self.arguments = arguments
        self.runner = runner
        self.error = ""

    def run(self):
        try:
            self.runner(*self.arguments, progress=self.stage.emit, cancelled=self.isInterruptionRequested)
        except Exception as error:
            self.error = str(error) or type(error).__name__


class ReviewDialog(QDialog):
    def __init__(self, arguments, parent, runner=run_review, title="运行图板审查"):
        super().__init__(parent)
        self.setWindowTitle(title)
        layout = QVBoxLayout(self)
        self.stage = label("准备工程快照…", "section")
        layout.addWidget(self.stage)
        bar = QProgressBar()
        bar.setRange(0, 0)
        layout.addWidget(bar)
        self.cancel = button("取消运行", self.reject)
        layout.addWidget(self.cancel, alignment=Qt.AlignmentFlag.AlignRight)
        self.worker = ReviewWorker(arguments, self, runner)
        self.worker.stage.connect(self.stage.setText)
        self.worker.finished.connect(self.accept)

    def reject(self):
        if self.worker.isRunning():
            self.cancel.setEnabled(False)
            self.stage.setText("正在结束当前步骤…")
            self.worker.requestInterruption()
        else:
            super().reject()

    def execute(self):
        self.worker.start()
        self.exec()
        self.worker.wait()
        return self.worker.error


class EngineeringPanel(QWidget):
    def __init__(self, flow, project, open_path, parent=None):
        super().__init__(parent)
        self.flow, self.project, self.open_path = flow, project, open_path
        self.data = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.version = QComboBox()
        layout.addLayout(row(self.version, button("刷新", self.load_versions), button("新增版本", self.add_version, "", "plus")))
        self.product_button=button("产品全流程",self.product,"primary")
        self.product_hint=label("","muted",True)
        layout.addLayout(row(self.product_hint,self.product_button))
        self.card = QFrame()
        self.card.setObjectName("panel")
        card = QVBoxLayout(self.card)
        card.setContentsMargins(14, 10, 14, 12)
        card.addWidget(label("图板审查与设计 BOM", "section"))
        self.plan = label("", "muted", True)
        card.addWidget(self.plan)
        self.bind_button = button("选择 KiCad 工程", self.bind_cad)
        self.run_button = button("运行图板审查", self.run, "primary")
        actions = QHBoxLayout()
        actions.addWidget(self.run_button)
        actions.addWidget(self.bind_button)
        actions.addStretch()
        card.addLayout(actions)
        self.runs = QComboBox()
        self.runs.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        card.addWidget(self.runs)
        self.result = label("", "", True)
        self.details = label("", "muted", True)
        card.addWidget(self.result)
        card.addWidget(self.details)
        links = QHBoxLayout()
        self.report = button("审查报告", lambda: self.open_record("report.html"), "soft")
        self.bom = button("设计 BOM", lambda: self.open_record("bom.csv"))
        self.folder = button("记录目录", lambda: self.open_record(""))
        for btn in (self.report, self.bom, self.folder):
            links.addWidget(btn)
        links.addStretch()
        card.addLayout(links)
        layout.addWidget(self.card)
        title = QHBoxLayout()
        title.addWidget(label("需求与工况", "section"))
        title.addStretch()
        self.add = button("新增规格", lambda: self.edit_requirement(False), "", "plus")
        title.addWidget(self.add)
        layout.addLayout(title)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["指标", "限值", "当前值", "验证状态"])
        self.table.verticalHeader().hide()
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.setStyleSheet("QTableWidget::item { padding: 0 5px; }")
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        layout.addWidget(self.table)
        self.explanation = label("", "muted", True)
        layout.addWidget(self.explanation)
        self.bench = label("", "muted", True)
        layout.addWidget(self.bench)
        self.ai = button("复制 AI 查询命令", self.copy_command)
        layout.addWidget(self.ai, alignment=Qt.AlignmentFlag.AlignLeft)
        self.version.currentIndexChanged.connect(self.refresh)
        self.runs.currentIndexChanged.connect(self.show_record)
        self.table.cellDoubleClicked.connect(lambda *_: self.edit_requirement(True))
        self.table.itemSelectionChanged.connect(self.show_requirement)
        self.load_versions()

    def load_versions(self):
        ledger = self.flow.acceptance
        self.versions = ledger.revisions(self.project["id"])
        self.version.blockSignals(True)
        self.version.clear()
        for rev in self.versions:
            self.version.addItem(rev["code"], rev["id"])
        self.version.setCurrentIndex(max(0, self.version.findData(ledger.selected_revision(self.project["id"]))))
        self.version.blockSignals(False)
        self.refresh()

    def add_version(self):
        dialog = BoardRevisionDialog(self.flow.acceptance, self.project["id"], self.versions,
                                     self.version.currentData(), self)
        if dialog.exec():
            self.load_versions()

    def refresh(self):
        revision = self.version.currentData()
        self.data = {}
        self.bind_button.setEnabled(revision is not None)
        self.add.setEnabled(revision is not None)
        self.ai.setEnabled(revision is not None)
        self.product_button.setEnabled(revision is not None)
        if revision is not None:
            self.flow.acceptance.select_revision(self.project["id"], revision)
            self.data = self.flow.status(revision)
        product=self.data.get("product",{})
        self.product_hint.setText(product.get("summary") or "架构、设计、仿真、制造与验收")
        plan = self.data.get("plan", {})
        self.run_button.setEnabled(bool(plan.get("ready")))
        self.plan.setText("\n".join(plan.get("missing", [])) or (
            f"{Path(plan['cad']).name}　ERC → DRC 与图板一致性 → BOM"
            if plan.get("cad") else "新增板卡版本后，可登记规格和选择工程。"))
        self.plan.setToolTip(plan.get("cad") or "")
        self.runs.blockSignals(True)
        self.runs.clear()
        for path in self.data.get("records", []):
            name = Path(path).parent.name
            stamp = f"{name[0:4]}-{name[4:6]}-{name[6:8]} {name[9:11]}:{name[11:13]}:{name[13:15]}"
            self.runs.addItem(f"{stamp}　{('最近一次' if self.runs.count() == 0 else '历史记录')}", path)
        self.runs.blockSignals(False)
        self.runs.setVisible(bool(self.runs.count()))
        self.show_record()
        items = self.data.get("requirements", [])
        self.table.setRowCount(len(items))
        self.table.setFixedHeight(min(255, max(66, 38 + len(items) * 32)))
        for ix, item in enumerate(items):
            a = item["assessment"]
            value = "—" if a["value"] is None else f"{a['value']:g} {item['unit']}"
            for col, text in enumerate((item["title"], range_text(item), value, a["state"])):
                entry = QTableWidgetItem(text)
                entry.setToolTip(f"{item['code']} · {text}")
                self.table.setItem(ix, col, entry)
        if items:
            self.table.selectRow(0)
        self.show_requirement()
        bench = self.data.get("startup_acceptance", [])
        self.bench.setText("同版启动验收　" + "、".join(f"{b['output']} {b['state']}" for b in bench) if bench else "")
        self.bench.setVisible(bool(bench))

    def show_record(self):
        path = self.runs.currentData()
        folder = Path(path).parent if path else None
        self.report.setEnabled(folder is not None and (folder / "report.html").is_file())
        self.bom.setEnabled(folder is not None and (folder / "bom.csv").is_file())
        self.folder.setEnabled(folder is not None)
        self.details.clear()
        if not path:
            self.result.setText("此版暂无图板审查记录。")
            self.result.setStyleSheet("")
            return
        try:
            data = self.data["latest"] if self.runs.currentIndex() == 0 else json.loads(Path(path).read_text(encoding="utf-8"))
            state = STATES[data["state"]]
            metrics = data.get("metrics", {})
            counts = "　".join(f"{title} {metrics[key]}" for key, title in METRICS.items() if key in metrics)
            self.result.setText(f"{state}　{counts}")
            color = {"ok": "#08735f", "review": "#875622", "findings": "#a13b36",
                     "failed": "#a13b36", "stale": "#875622"}.get(data["state"], "#25454f")
            self.result.setStyleSheet(f"color:{color};font-weight:600;")
            coverage = data.get("coverage", {})
            detail = "　".join(f"{key.upper()} 忽略 {len(item['ignored'])} 条，豁免 {item['exclusions']} 项"
                               for key, item in coverage.items())
            self.details.setText(data.get("error") or detail or data.get("stage", ""))
        except (OSError, KeyError, ValueError, TypeError) as error:
            self.result.setText(f"记录无法读取：{error}")

    def open_record(self, name):
        if path := self.runs.currentData():
            self.open_path(Path(path).parent / name)

    def copy_command(self):
        runner = app_folder() / "hwflow.exe"
        if getattr(sys, "frozen", False) and not runner.is_file():
            self.window().statusBar().showMessage("请将发布包中的 hwflow.exe 放到桌面程序旁，再复制命令。", 8000)
            return
        args = [runner] if runner.is_file() else [sys.executable, app_folder() / "hwflow.py"]
        args.extend(["--data", self.flow.library.root, "status", "--revision", self.version.currentData()])
        command = "& " + " ".join("'" + str(arg).replace("'", "''") + "'" for arg in args)
        QApplication.clipboard().setText(command)
        self.window().statusBar().showMessage("已复制本版本的 PowerShell 查询命令。", 5500)

    def show_requirement(self):
        index = self.table.currentRow()
        items = self.data.get("requirements", [])
        if index < 0 or index >= len(items):
            self.explanation.setText("可登记设计指标及其验证方法。")
            return
        item = items[index]
        self.explanation.setText(f"{item['code']} · {METHODS[item['method']]}　{item['point']}\n"
                                 f"{item['condition']}\n依据　{item['source']}")

    def edit_requirement(self, existing):
        ix = self.table.currentRow()
        item = self.data["requirements"][ix] if existing and ix >= 0 else None
        dialog = RequirementDialog(self.flow, self.version.currentData(), item, self)
        if dialog.exec():
            self.refresh()

    def bind_cad(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择本版 KiCad 主工程", self.project["path"],
                                               "KiCad 工程 (*.kicad_pro)")
        if path:
            try:
                self.flow.bind(self.version.currentData(), path)
                self.refresh()
            except (OSError, ValueError, sqlite3.Error) as error:
                QMessageBox.warning(self, "工程未绑定", str(error))

    def product(self):
        from product_ui import ProductDialog
        ProductDialog(self.flow,self.version.currentData(),self.open_path,self.window()).exec()
        self.refresh()

    def run(self):
        try:
            args = self.flow.run_arguments(self.version.currentData())
            error = ReviewDialog(args, self.window()).execute()
            if error:
                QMessageBox.warning(self, "图板审查未完成", error)
        except (OSError, ValueError, sqlite3.Error) as error:
            QMessageBox.warning(self, "无法运行图板审查", str(error))
        self.refresh()
