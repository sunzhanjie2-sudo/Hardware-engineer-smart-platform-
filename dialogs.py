from pathlib import Path
import csv
import sqlite3

from PySide6.QtCore import QThread, Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QFrame, QHBoxLayout, QLineEdit, QMessageBox, QScrollArea, QVBoxLayout, QWidget,
)

from appearance import button, label
from hub import ARG_TYPES, FILE_GROUPS, GROUPS, LAUNCH_TYPES
from voltage_check import evaluate, power_target, sampling_ranges, save_record, scope_channels


def row(*widgets):
    layout = QHBoxLayout()
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)
    for index, widget in enumerate(widgets):
        layout.addWidget(widget, 1 if index == 0 else 0)
    return layout


def footer(dialog, title, on_save):
    box = QDialogButtonBox()
    save = box.addButton(title, QDialogButtonBox.ButtonRole.AcceptRole)
    save.setObjectName("primary")
    box.addButton("取消", QDialogButtonBox.ButtonRole.RejectRole)
    box.accepted.connect(on_save)
    box.rejected.connect(dialog.reject)
    return box


class ToolDialog(QDialog):
    def __init__(self, library, parent, tool=None):
        super().__init__(parent)
        self.library = library
        self.tool = tool
        self.setWindowTitle("编辑软件入口" if tool else "导入软件")
        self.setMinimumWidth(min(530, self.screen().availableGeometry().width() - 24))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(15)
        form = QFormLayout()
        self.path = QLineEdit(tool["path"] if tool else "")
        self.path.setPlaceholderText("粘贴完整启动路径，或浏览本机文件")
        self.name = QLineEdit(tool["name"] if tool else "")
        self.group = QComboBox()
        self.group.addItems(GROUPS)
        self.group.setCurrentText(tool["kind"] if tool else GROUPS[-1])
        form.addRow("启动文件", row(self.path, button("浏览…", self.browse)))
        form.addRow("软件名称", self.name)
        form.addRow("用途", self.group)
        layout.addLayout(form)
        self.args = QCheckBox("支持以文件路径作为首个启动参数")
        self.args.setChecked(bool(tool and tool["takes_file"]))
        self.path.textChanged.connect(self.update_type)
        self.update_type()
        layout.addWidget(self.args)
        layout.addWidget(label("用于项目中的「交给软件」。未启用时会复制文件路径，并打开该软件。", "small", True))
        layout.addWidget(footer(self, "保存入口", self.save))

    def update_type(self):
        self.args.setEnabled(Path(self.path.text().strip().strip('"')).suffix.lower() in ARG_TYPES)

    def browse(self):
        pattern = " ".join("*" + ext for ext in LAUNCH_TYPES)
        path, _ = QFileDialog.getOpenFileName(self, "选择启动文件", self.path.text(), f"软件入口 ({pattern})")
        if path:
            self.path.setText(path)
            if not self.name.text().strip():
                self.name.setText(Path(path).stem)

    def save(self):
        try:
            path = self.path.text().strip().strip('"')
            self.library.save_tool(self.name.text().strip() or Path(path).stem, self.group.currentText(),
                                   path, self.args.isEnabled() and self.args.isChecked(),
                                   self.tool["id"] if self.tool else None)
        except (ValueError, OSError, sqlite3.Error) as error:
            QMessageBox.warning(self, "入口未保存", str(error))
            return
        self.accept()


class ProjectDialog(QDialog):
    def __init__(self, library, parent):
        super().__init__(parent)
        self.library = library
        self.project_id = None
        self.setWindowTitle("新建项目")
        self.setMinimumWidth(min(505, self.screen().availableGeometry().width() - 24))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(14)
        form = QFormLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText("例如 48 V 转 12 V 辅助电源")
        self.folder = QLineEdit()
        self.folder.setPlaceholderText("留空时在平台数据目录下新建文件夹")
        form.addRow("项目名称", self.name)
        form.addRow("项目目录", row(self.folder, button("选择已有目录…", self.browse)))
        layout.addLayout(form)
        layout.addWidget(label("可以关联现有工程目录。生成的电压校核记录将保存在项目目录中。", "muted", True))
        layout.addWidget(footer(self, "建立项目", self.save))

    def browse(self):
        path = QFileDialog.getExistingDirectory(self, "选择已有工程目录", self.folder.text())
        if path:
            self.folder.setText(path)
            if not self.name.text().strip():
                self.name.setText(Path(path).name)

    def save(self):
        try:
            self.project_id = self.library.add_project(self.name.text(), self.folder.text().strip())
        except (OSError, ValueError, sqlite3.Error) as error:
            QMessageBox.warning(self, "项目未建立", str(error))
            return
        self.accept()


class Evaluation(QThread):
    def __init__(self, params, parent):
        super().__init__(parent)
        self.params = params
        self.result = None
        self.error = ""

    def run(self):
        try:
            self.result = evaluate(**self.params, cancelled=self.isInterruptionRequested)
        except Exception as error:
            self.error = str(error) or type(error).__name__


class CheckDialog(QDialog):
    def __init__(self, library, project, parent):
        super().__init__(parent)
        self.library, self.project = library, project
        self.record = None
        self.worker = None
        self._cancelled = False
        self.digests = [None, None]
        self.setWindowTitle("直流输出电压校核")
        screen = self.screen().availableGeometry()
        width = min(640, screen.width() - 24)
        self.setMinimumWidth(width)
        layout = QVBoxLayout(self)
        pad = 10 if screen.height() < 500 else 18
        layout.setContentsMargins(pad, pad, pad, pad)
        layout.setSpacing(6 if screen.height() < 500 else 12)
        layout.addWidget(label("直流输出电压校核", "section"))
        layout.addWidget(label("选择同一输出节点、参考端和工况的三份文件。示波器通道应记录采样前端输入侧的电压（V）。",
                               "muted", True))
        self.body = QWidget()
        form = QFormLayout(self.body)
        form.setContentsMargins(0, 4, 0, 4)
        form.setVerticalSpacing(8)
        self.inputs = []
        self.hints = []
        self.route = QComboBox()
        self.channel = QComboBox()
        self.condition = QLineEdit()
        self.condition.setPlaceholderText("例如 Vin = 24 V，负载 1 A，探头跨接 OUT+ 与 OUT−")
        files = library.files(project["id"])
        for index, (kind, title, ext) in enumerate(zip(FILE_GROUPS, ("电源工程", "采样工程", "示波器波形"),
                                                      (".json", ".json", ".csv"))):
            combo = QComboBox()
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.addItem("请选择文件", None)
            for item in files:
                path = Path(item["path"])
                if item["kind"] == kind and path.suffix.lower() == ext:
                    self.add_path(combo, path)
            if combo.count() > 1:
                combo.setCurrentIndex(1)
            self.inputs.append(combo)
            hint = label("", "small", True)
            self.hints.append(hint)
            form.addRow(title, row(combo, button("浏览…", lambda checked=False, i=index: self.browse(i))))
            form.addRow("", hint)
            if index == 1:
                form.addRow("采样输入测点", self.route)
            if index == 2:
                form.addRow("实测通道", self.channel)
            combo.currentIndexChanged.connect(lambda value, i=index: self.preview(i))
        form.addRow("工况与测点", self.condition)
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setMinimumHeight(68)
        scroll.setWidget(self.body)
        layout.addWidget(scroll, 1)
        self.status = label("", "muted", True)
        self.status.hide()
        layout.addWidget(self.status)
        self.actions = QDialogButtonBox()
        self.save_button = self.actions.addButton("生成校核记录", QDialogButtonBox.ButtonRole.AcceptRole)
        self.save_button.setObjectName("primary")
        self.actions.addButton("取消", QDialogButtonBox.ButtonRole.RejectRole)
        self.actions.accepted.connect(self.start)
        self.actions.rejected.connect(self.reject)
        layout.addWidget(self.actions)
        self.route.currentIndexChanged.connect(self.update_ready)
        self.channel.currentIndexChanged.connect(self.update_ready)
        self.condition.textChanged.connect(self.update_ready)
        for index in range(3):
            self.preview(index)
        self.resize(width, min(560, screen.height() - 40))

    @staticmethod
    def add_path(combo, path):
        path = Path(path).resolve()
        index = combo.findData(str(path))
        if index < 0:
            combo.addItem(path.name, str(path))
            index = combo.count() - 1
            combo.setItemData(index, str(path), Qt.ItemDataRole.ToolTipRole)
        return index

    def browse(self, index):
        ext = "*.csv" if index == 2 else "*.json"
        path, _ = QFileDialog.getOpenFileName(self, "选择工程输入文件",
                                              self.inputs[index].currentData() or self.project["path"], f"工程文件 ({ext})")
        if path:
            combo = self.inputs[index]
            combo.setCurrentIndex(self.add_path(combo, path))
            self.preview(index)

    def preview(self, index):
        path = self.inputs[index].currentData()
        self.inputs[index].setToolTip(path or "")
        if index in (0, 1):
            self.digests[index] = None
        if index == 1:
            self.route.clear()
            self.route.addItem("选择对应的直流测点", None)
        elif index == 2:
            self.channel.clear()
            self.channel.addItem("选择探头所在通道", None)
        info = ""
        if path:
            try:
                if index == 0:
                    source, rail, target = power_target(path)
                    self.digests[0] = source.digest
                    info = f"{rail}  ·  目标 {target:.8g} V"
                elif index == 1:
                    source, spans = sampling_ranges(path)
                    self.digests[1] = source.digest
                    for key, span in spans.items():
                        self.route.addItem(f"{span.label}   ({span.low:g} 至 {span.high:g} V)", key)
                    info = f"可用直流电压测点 {len(spans)} 个"
                else:
                    channels = scope_channels(path)
                    for channel in channels:
                        self.channel.addItem(channel, channel)
                    info = f"时间单位 s  ·  电压通道 {len(channels)} 个"
            except (ValueError, OSError, OverflowError, csv.Error) as error:
                info = str(error)
        self.hints[index].setText(info)
        self.hints[index].setVisible(bool(info))
        self.update_ready()

    def update_ready(self):
        ready = all(self.digests) and self.route.currentData() and self.channel.currentData() and self.condition.text().strip()
        self.save_button.setEnabled(bool(ready) and self.worker is None)

    def start(self):
        if self.worker is not None or not self.save_button.isEnabled():
            return
        power, sampling, capture = [item.currentData() for item in self.inputs]
        params = dict(power=power, sampling=sampling, capture=capture, route=self.route.currentData(),
                      channel=self.channel.currentData(), condition=self.condition.text(), expected=tuple(self.digests))
        self.worker = Evaluation(params, self)
        self.body.setEnabled(False)
        self.save_button.setEnabled(False)
        self.status.show()
        self.status.setText("正在读取波形并核对量程…")
        self.worker.finished.connect(self.finished_check)
        self.worker.start()

    def finished_check(self):
        worker, self.worker = self.worker, None
        worker.deleteLater()
        if self._cancelled:
            super().reject()
            return
        self.body.setEnabled(True)
        self.update_ready()
        if worker.error:
            self.status.setText(worker.error)
            return
        try:
            self.record = save_record(self.library, self.project, worker.result)
        except (ValueError, OSError, sqlite3.Error) as error:
            self.status.setText(str(error))
            return
        self.accept()

    def reject(self):
        if self.worker is not None:
            self._cancelled = True
            self.worker.requestInterruption()
            self.status.setText("正在取消…")
        else:
            super().reject()
