from __future__ import annotations

from pathlib import Path
import sqlite3
import sys

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QComboBox, QDialog, QFileDialog,
    QFrame, QGridLayout, QHBoxLayout, QHeaderView, QInputDialog, QMainWindow, QMenu, QMessageBox,
    QScrollArea, QSizePolicy, QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from acceptance import Acceptance
from acceptance_ui import AcceptancePanel
from appearance import ElidedPath, PALETTE, STYLE, Trace, app_font, button, glyph, label
from dialogs import CheckDialog, ProjectDialog, ToolDialog, footer
from engineering import Engineering
from engineering_ui import EngineeringPanel
from hub import ARG_TYPES, FILE_GROUPS, REPORT_GROUP, Library, app_folder, launch, system_open
from tool_workspace import ToolWorkspace

TITLE = "硬件工程师智能平台"
NAVIGATION = (("library", "软件库", "grid"), ("project", "项目工作台", "folder"),
              ("tools", "软件工作区", "windows"))


def frame(name):
    widget = QFrame()
    widget.setObjectName(name)
    return widget


def panel_layout(widget, horizontal=False):
    layout = (QHBoxLayout if horizontal else QVBoxLayout)(widget)
    layout.setContentsMargins(20, 18, 20, 18)
    layout.setSpacing(10)
    return layout


def heading(layout, text, action=None, primary=False):
    bar = QHBoxLayout()
    bar.addWidget(label(text, "title" if primary else "section"))
    bar.addStretch()
    if action is not None:
        bar.addWidget(action)
    layout.addLayout(bar)


def path_label(path):
    widget = ElidedPath(path)
    widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
    return widget


class Window(QMainWindow):
    def __init__(self, library):
        super().__init__()
        self.library = library
        self.acceptance = Acceptance(library.db)
        self.engineering = Engineering(library, self.acceptance)
        stored = library.db.execute("SELECT value FROM settings WHERE key='active_project'").fetchone()
        self.project_id = int(stored[0]) if stored and str(stored[0]).isdigit() else None
        self.page_name = "library"
        self.table = None
        self.setWindowTitle(TITLE)
        self.setWindowIcon(QIcon(glyph("brand", "#ddfbed", 64, "#146964")))
        screen = self.screen().availableGeometry()
        self.setMinimumSize(350, 235)
        self.resize(min(1110, screen.width() - 16), min(738, screen.height() - 42))
        self.band = self.width_band()
        shell = QWidget()
        shell.setObjectName("shell")
        layout = QHBoxLayout(shell)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.setCentralWidget(shell)
        rail = QWidget()
        self.rail = rail
        rail.setObjectName("rail")
        side = QVBoxLayout(rail)
        self.side = side
        side.setSpacing(8)
        brand = QHBoxLayout()
        brand.setSpacing(9)
        logo = label()
        logo.setPixmap(glyph("brand", "#d2ffe9", 41, "#28655f"))
        brand.addWidget(logo)
        self.brand_name = label("硬件工程师\n智能平台", "brand")
        brand.addWidget(self.brand_name, 1)
        side.addLayout(brand)
        side.addSpacing(20)
        side.addWidget(frame("divider"))
        side.addSpacing(12)
        group = QButtonGroup(self)
        self.nav = {}
        for key, title, icon in NAVIGATION:
            nav = button(title, lambda checked=False, page=key: self.open_page(page), "nav", icon)
            nav.setCheckable(True)
            nav.setAccessibleName(title)
            nav.setToolTip(title)
            nav.setIconSize(QSize(20, 20))
            group.addButton(nav)
            side.addWidget(nav)
            self.nav[key] = nav
        side.addStretch()
        side.addWidget(frame("divider"))
        self.data_button = button("平台数据目录", lambda: self.open_path(self.library.root), "railLink", "folder")
        self.data_button.setToolTip("打开平台数据目录")
        side.addWidget(self.data_button)
        layout.addWidget(rail)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("scroll")
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.content = QStackedWidget()
        self.tools_area = ToolWorkspace(lambda: self.open_page("library"))
        self.content.addWidget(self.scroll)
        self.content.addWidget(self.tools_area)
        layout.addWidget(self.content, 1)
        self.update_rail()
        self.open_page("library")

    def width_band(self):
        return 1 if self.width() < 720 else 2 if self.width() < 960 else 3

    def update_rail(self):
        compact = self.band == 1
        self.rail.setFixedWidth(58 if compact else 180)
        self.side.setContentsMargins(6 if compact else 14, 14 if compact else 26, 6 if compact else 14, 12)
        self.brand_name.setVisible(not compact)
        for key, title, _ in NAVIGATION:
            self.nav[key].setText("" if compact else title)
        self.data_button.setText("" if compact else "平台数据目录")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "scroll") and self.width_band() != self.band:
            self.band = self.width_band()
            self.update_rail()
            if self.page_name != "engineering":
                page = self.page_name
                QTimer.singleShot(0, lambda: self.open_page(page) if self.page_name == page else None)

    def open_page(self, key):
        self.page_name = key
        self.nav["project" if key in ("acceptance", "engineering") else key].setChecked(True)
        self.table = None
        if key == "tools":
            self.content.setCurrentWidget(self.tools_area)
            return
        self.content.setCurrentWidget(self.scroll)
        old = self.scroll.takeWidget()
        if old:
            old.deleteLater()
        page = QWidget()
        page.setObjectName("page")
        layout = QVBoxLayout(page)
        pad = 12 if self.band == 1 else 28
        layout.setContentsMargins(pad, 10 if self.band == 1 else 24, pad, pad)
        layout.setSpacing(8 if self.band == 1 else 15)
        if key == "library":
            self.library_page(layout)
        elif key == "acceptance":
            self.acceptance_page(layout)
        elif key == "engineering":
            self.engineering_page(layout)
        else:
            self.project_page(layout)
        layout.addStretch()
        self.scroll.setWidget(page)
        self.scroll.verticalScrollBar().setValue(0)

    def library_page(self, layout):
        tools = self.library.tools()
        heading(layout, "软件库", button("导入软件", self.edit_tool, "primary", "plus"), True)
        layout.addWidget(label(f"{len(tools)} 个本机软件入口", "muted"))
        if tools:
            grid = QGridLayout()
            grid.setSpacing(6 if self.band == 1 else 12)
            for idx, tool in enumerate(tools):
                grid.addWidget(self.tool_card(tool), idx // self.band, idx % self.band)
            for col in range(self.band):
                grid.setColumnStretch(col, 1)
            layout.addLayout(grid)
        else:
            layout.addWidget(label("点击「导入软件」选择本机程序或快捷方式。", "muted"))
        layout.addSpacing(3)
        heading(layout, "工程联动")
        layout.addWidget(self.flow_card(False))
        projects = self.library.projects()
        heading(layout, "我的项目", button("新建项目", self.new_project, "", "plus"))
        panel = frame("panel")
        stack = panel_layout(panel)
        if projects:
            for proj in projects[:3]:
                line = QHBoxLayout()
                line.addWidget(label(proj["name"]))
                line.addSpacing(8)
                line.addWidget(path_label(proj["path"]), 1)
                line.addWidget(button("进入项目", lambda checked=False, p=proj["id"]: self.choose_project(p), "soft"))
                stack.addLayout(line)
            if len(projects) > 3:
                stack.addWidget(button("查看全部项目", lambda: self.open_page("project")))
        else:
            stack.addWidget(label("还没有项目。可从一个已有的工程目录开始，把设计文件和波形放进同一次校核。", "muted", True))
        layout.addWidget(panel)

    def tool_card(self, tool):
        card = frame("card")
        icon_name, ink, surface = PALETTE.get(tool["kind"], PALETTE["其他工具"])
        compact = self.band == 1
        stack = panel_layout(card, horizontal=compact)
        if compact:
            stack.setContentsMargins(10, 7, 7, 7)
        top = stack if compact else QHBoxLayout()
        icon = label()
        icon.setPixmap(glyph(icon_name, ink, 31 if compact else 45, surface))
        top.addWidget(icon)
        more = button("", lambda: self.tool_menu(more, tool), "more", "more")
        more.setAccessibleName(f"管理{tool['name']}")
        more.setToolTip("编辑或移除软件入口")
        more.setFixedSize(28, 28)
        if compact:
            name = label(tool["name"], "", True)
            name.setToolTip(tool["path"])
            stack.addWidget(name, 1)
        else:
            top.addStretch()
            top.addWidget(more, alignment=Qt.AlignmentFlag.AlignTop)
            stack.addLayout(top)
            stack.addWidget(label(tool["name"], "cardTitle", True))
            stack.addWidget(label(tool["kind"], "small"))
            stack.addWidget(path_label(tool["path"]))
            stack.addStretch()
        exists = Path(tool["path"]).is_file()
        open_btn = button("打开软件" if exists else "修改路径",
                          lambda: self.start_tool(tool) if exists else self.edit_tool(tool=tool),
                          "soft", "launch")
        stack.addWidget(open_btn)
        if compact:
            stack.addWidget(more)
        return card

    def tool_menu(self, anchor, tool):
        menu = QMenu(self)
        menu.addAction("编辑名称与路径", lambda: self.edit_tool(tool=tool))
        menu.addAction("打开程序所在目录", lambda: self.open_path(Path(tool["path"]).parent))
        for editor in self.kicad_editors(tool):
            menu.addAction(f"打开{editor['name']}", lambda checked=False, item=editor: self.start_tool(item))
        menu.addAction("移除软件入口", lambda: self.remove_tool(tool))
        menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    @staticmethod
    def kicad_editors(tool):
        path = Path(tool["path"])
        if path.name.casefold() == "kicad.exe":
            for name, executable in (("KiCad 原理图编辑器", "eeschema.exe"), ("KiCad PCB 编辑器", "pcbnew.exe")):
                target = path.with_name(executable)
                if target.is_file():
                    yield {**dict(tool), "path": str(target), "name": name, "takes_file": True}

    def remove_tool(self, tool):
        self.library.remove_tool(tool["id"])
        self.open_page("library")
        self.statusBar().showMessage(f"已从软件库移除「{tool['name']}」的入口。", 5000)

    def edit_tool(self, checked=False, tool=None):
        if ToolDialog(self.library, self, tool).exec():
            self.open_page("library")

    def start_tool(self, tool, path=None):
        try:
            if Path(tool["path"]).suffix.lower() in ARG_TYPES:
                self.open_page("tools")
                return self.tools_area.open(tool, path).process is not None
            else:
                launch(tool, path)
                self.statusBar().showMessage(f"已通过 Windows 打开「{tool['name']}」。", 5000)
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, "软件未启动", str(error))
            return False
        return True

    def flow_card(self, in_project):
        card = frame("hero")
        bar = panel_layout(card, True)
        words = QVBoxLayout()
        words.setSpacing(7)
        words.addWidget(label("直流输出电压校核", "heroTitle"))
        words.addWidget(label("设计目标   →   采样输入量程   →   示波器实测", "heroText", True))
        words.addSpacing(3)
        go = button("开始校核" if in_project else "进入项目工作台",
                    self.start_check if in_project else lambda: self.open_page("project"), "heroButton")
        words.addWidget(go, alignment=Qt.AlignmentFlag.AlignLeft)
        bar.addLayout(words, 1)
        if self.band != 1:
            bar.addWidget(Trace())
        return card

    def new_project(self):
        dialog = ProjectDialog(self.library, self)
        if dialog.exec():
            self.choose_project(dialog.project_id)

    def choose_project(self, project_id):
        self.project_id = project_id
        with self.library.db:
            self.library.db.execute("INSERT OR REPLACE INTO settings VALUES('active_project',?)", (str(project_id),))
        self.open_page("project")

    def project_page(self, layout):
        heading(layout, "项目工作台", button("新建项目", self.new_project, "primary", "plus"), True)
        from current_delivery import current
        projects = self.library.projects()
        if not projects:
            panel = frame("panel")
            stack = panel_layout(panel)
            stack.addWidget(label("建立第一个硬件项目", "section"))
            stack.addWidget(label("选择已有工程目录，或输入项目名创建文件夹。项目内可关联原始设计、波形和校核记录。", "muted", True))
            stack.addWidget(button("新建项目", self.new_project, "soft", "folder"), alignment=Qt.AlignmentFlag.AlignLeft)
            stack.addWidget(button("AI 电源设计流程",self.open_power_workflow),alignment=Qt.AlignmentFlag.AlignLeft)
            layout.addWidget(panel)
            return
        self.project = next((p for p in projects if p["id"] == self.project_id), projects[0])
        self.project_id = self.project["id"]
        project_bar = QHBoxLayout()
        project_bar.addWidget(label("当前项目", "small"))
        combo = QComboBox()
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        for proj in projects:
            combo.addItem(proj["name"], proj["id"])
            combo.setItemData(combo.count() - 1, proj["path"], Qt.ItemDataRole.ToolTipRole)
        combo.setCurrentIndex(combo.findData(self.project_id))
        combo.currentIndexChanged.connect(lambda index: self.choose_project(combo.itemData(index)))
        project_bar.addWidget(combo, 1)
        project_bar.addWidget(button("打开工程目录", lambda: self.open_path(self.project["path"]), "", "folder"))
        project_bar.addWidget(button("项目总目录", self.open_catalog))
        layout.addLayout(project_bar)
        layout.addWidget(path_label(self.project["path"]))
        engineering = frame("panel")
        engineering_layout = panel_layout(engineering)
        heading(engineering_layout, "工程流程", button("进入流程", lambda: self.open_page("engineering"), "primary"))
        report_row=QHBoxLayout()
        report_row.addWidget(label("需求、图板、仿真与制造结果", "muted", True),1)
        report_row.addWidget(button("AI 电源设计流程",self.open_power_workflow))
        report_row.addWidget(button("项目 HTML 报告",self.open_project_report,"soft"))
        engineering_layout.addLayout(report_row)
        location_error = None
        try:
            entry = current(self.project["path"], self.project_id)
        except (OSError, ValueError, KeyError, TypeError) as error:
            entry, location_error = None, str(error)
        delivery = QHBoxLayout()
        if entry:
            delivery.addWidget(label("当前版　" + entry["revision"] + " · " + entry["status"], "muted"), 1)
            delivery.addWidget(button("打开当前版", lambda: self.open_path(entry["folder"]), "", "folder"))
        elif location_error:
            delivery.addWidget(label("当前版待核对　" + location_error, "muted", True), 1)
        else:
            delivery.addStretch()
        delivery.addWidget(button("发布已完成版", self.publish_current))
        engineering_layout.addLayout(delivery)
        layout.addWidget(engineering)
        review = frame("panel")
        review_layout = panel_layout(review)
        heading(review_layout, "版本与验收",
                button("进入验收", lambda: self.open_page("acceptance"), "soft"))
        layout.addWidget(review)
        layout.addWidget(self.flow_card(True))
        heading(layout, "关联文件与历史记录" if entry else "工程文件", button("关联文件", self.attach_menu, "", "plus"))
        files = self.library.files(self.project_id)
        self.table = QTableWidget(len(files), 3)
        self.table.setHorizontalHeaderLabels(["环节", "文件", "所在目录"])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(33)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setMinimumHeight(122)
        self.table.setFixedHeight(min(263, max(122, 45 + len(files) * 33)))
        for i, note in enumerate(files):
            path = Path(note["path"])
            for j, text in enumerate((note["kind"], path.name, str(path.parent))):
                cell = QTableWidgetItem(text)
                cell.setToolTip(str(path))
                cell.setData(Qt.ItemDataRole.UserRole, dict(note))
                self.table.setItem(i, j, cell)
        self.table.doubleClicked.connect(self.send_file)
        layout.addWidget(self.table)
        if not files:
            layout.addWidget(label("可先关联已有文件，也可在开始校核时直接选择两份工程 JSON 和一份示波器 CSV。", "muted", True))
        actions = QHBoxLayout()
        send = button("交给软件…", self.send_file, "soft", "launch")
        copy = button("复制路径", self.copy_file)
        forget = button("移除关联", self.forget)
        for item in (send, copy, forget):
            actions.addWidget(item)
        actions.addStretch()
        layout.addLayout(actions)

        def enable_actions():
            selected = self.selected_file()
            send.setText("打开校核记录" if selected and selected["kind"] == REPORT_GROUP else "交给软件…")
            for item in (send, copy, forget):
                item.setEnabled(selected is not None)

        self.table.itemSelectionChanged.connect(enable_actions)
        if files:
            self.table.selectRow(0)
        enable_actions()

    def open_power_workflow(self):
        from product_ui import show_power_workflow
        revisions=self.acceptance.revisions(self.project_id) if self.project_id else []
        ids=[r["id"] for r in revisions]
        current=self.acceptance.selected_revision(self.project_id) if ids else None
        show_power_workflow(self.engineering,current if current in ids else next(iter(ids),None),self)

    def open_project_report(self):
        from project_report import export
        try:
            saved=export(self.engineering,project=self.project_id)
            self.open_path(Path(saved["report"]))
        except (ValueError,KeyError,OSError,sqlite3.Error) as exc:
            QMessageBox.information(self,"项目 HTML 报告",str(exc))

    def open_catalog(self):
        from current_delivery import catalog
        try:
            self.open_path(catalog(self.library))
        except (ValueError, OSError) as error:
            QMessageBox.information(self, "项目总目录", str(error))

    def publish_current(self):
        from current_delivery import catalog, publish
        from zipfile import BadZipFile
        revisions = self.acceptance.revisions(self.project_id)
        if not revisions:
            QMessageBox.information(self, "发布已完成版", "请先在版本与验收中建立板次，绑定同版图板。")
            return
        codes = [r["code"] for r in revisions]
        active = self.acceptance.selected_revision(self.project_id)
        index = next((i for i, row in enumerate(revisions) if row["id"] == active), 0)
        code, ok = QInputDialog.getItem(self, "发布已完成版", "选择已完成的板次", codes, index, False)
        if not ok:
            return
        report, _ = QFileDialog.getOpenFileName(self, "选择本版工程报告", self.project["path"], "工程报告 (*.html)")
        if not report:
            return
        evidence, _ = QFileDialog.getOpenFileName(self, "选择本版报告数据或证据包", str(Path(report).parent),
                                                  "报告数据与证据 (*.json *.zip)")
        if not evidence:
            return
        try:
            entry = publish(self.engineering, revisions[codes.index(code)]["id"], report, evidence)
            catalog(self.library)
            self.open_page("project")
            self.statusBar().showMessage("当前版已更新　" + entry["folder"], 9000)
        except (ValueError, OSError, KeyError, TypeError, BadZipFile) as error:
            QMessageBox.information(self, "发布已完成版", str(error))

    def engineering_page(self, layout):
        project = next((p for p in self.library.projects() if p["id"] == self.project_id), None)
        if project is None:
            self.page_name = "project"
            self.project_page(layout)
            return
        heading(layout, "工程流程", button("返回项目", lambda: self.open_page("project")), True)
        layout.addWidget(label(project["name"], "muted", True))
        layout.addWidget(EngineeringPanel(self.engineering, project, self.open_path))

    def acceptance_page(self, layout):
        project = next((row for row in self.library.projects() if row["id"] == self.project_id), None)
        if project is None:
            self.page_name = "project"
            self.project_page(layout)
            return
        heading(layout, "版本与验收", button("返回项目", lambda: self.open_page("project")), True)
        layout.addWidget(label(project["name"], "muted", True))
        tool = next((item for item in self.library.tools() if Path(item["path"]).name.casefold() == "autotesthost.exe"
                     and Path(item["path"]).is_file()), None)
        open_test = (lambda: self.start_tool(tool)) if tool is not None else None
        layout.addWidget(AcceptancePanel(self.acceptance, project, self.open_path, open_test, self.engineering))

    def attach_menu(self):
        menu = QMenu(self)
        for kind in FILE_GROUPS:
            menu.addAction(kind, lambda checked=False, k=kind: self.attach(k))
        anchor = self.sender()
        menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    def attach(self, kind):
        paths, _ = QFileDialog.getOpenFileNames(self, f"关联{kind}文件", self.project["path"], "所有工程文件 (*)")
        if paths:
            try:
                self.library.associate(self.project_id, ((kind, p) for p in paths))
            except (ValueError, OSError, sqlite3.Error) as error:
                QMessageBox.warning(self, "关联失败", str(error))
            self.open_page("project")

    def selected_file(self):
        if self.table is not None:
            item = self.table.item(self.table.currentRow(), 0)
            if item:
                return item.data(Qt.ItemDataRole.UserRole)
        return None

    def copy_file(self):
        item = self.selected_file()
        if item:
            QApplication.clipboard().setText(item["path"])
            self.statusBar().showMessage("已复制工程文件的完整路径。", 5000)

    def forget(self):
        item = self.selected_file()
        if item:
            self.library.forget_file(self.project_id, item["id"])
            self.open_page("project")

    def send_file(self):
        item = self.selected_file()
        if not item:
            return
        path = Path(item["path"])
        if not path.is_file():
            QMessageBox.warning(self, "文件已移动", "请重新关联文件的新位置。")
            return
        if item["kind"] == REPORT_GROUP:
            self.open_path(path)
            return
        tools = self.library.tools()
        matching_editor = {".kicad_sch": "eeschema.exe", ".kicad_pcb": "pcbnew.exe"}.get(path.suffix.lower())
        if matching_editor:
            editors = [editor for tool in tools for editor in self.kicad_editors(tool)
                       if Path(editor["path"]).name == matching_editor]
            tools = [*editors, *tools]
        else:
            tools = sorted(tools, key=lambda t: t["kind"] != item["kind"])
        if not tools:
            QMessageBox.information(self, "软件库为空", "请先在软件库导入目标软件。")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("交给软件")
        dialog.setMinimumWidth(min(450, self.screen().availableGeometry().width() - 24))
        form = panel_layout(dialog)
        form.addWidget(label(path.name, "section", True))
        combo = QComboBox()
        for tool in tools:
            combo.addItem(f"{tool['name']}   ·   {tool['kind']}")
            combo.setItemData(combo.count() - 1, tool["path"], Qt.ItemDataRole.ToolTipRole)
        form.addWidget(combo)
        hint = label("", "muted", True)
        form.addWidget(hint)

        def update_mode(index):
            direct = tools[index]["takes_file"]
            hint.setText("启动时把此文件作为参数传入。" if direct else "启动软件并复制此文件的路径。在该软件的「打开」或「导入」窗口粘贴即可。")

        combo.currentIndexChanged.connect(update_mode)
        update_mode(0)
        form.addWidget(footer(dialog, "打开软件", dialog.accept))
        if dialog.exec():
            target = tools[combo.currentIndex()]
            if target["takes_file"]:
                self.start_tool(target, path)
            elif self.start_tool(target):
                QApplication.clipboard().setText(str(path))
                self.statusBar().showMessage("已复制文件路径，可在目标软件的打开窗口中粘贴。", 8000)

    def start_check(self):
        dialog = CheckDialog(self.library, self.project, self)
        if dialog.exec() and dialog.record:
            self.open_page("project")
            self.statusBar().showMessage("校核记录已保存。双击工程文件列表中的记录即可查看。", 9000)

    def open_path(self, path):
        try:
            system_open(path)
        except OSError as error:
            QMessageBox.warning(self, "打开失败", str(error))

    def closeEvent(self, event):
        try:
            self.tools_area.release()
        except OSError as error:
            event.ignore()
            QMessageBox.warning(self, "软件工作区", f"暂时无法移出软件窗口。\n{error}")
            return
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(TITLE)
    app.setStyle("Fusion")
    app.setFont(app_font())
    app.setStyleSheet(STYLE)
    try:
        library = Library(app_folder() / "平台数据")
        window = Window(library)
    except (OSError, sqlite3.Error) as error:
        QMessageBox.critical(None, TITLE, f"无法打开平台数据目录。\n{error}")
        return 1
    if window.screen().availableGeometry().width() < 720:
        window.showMaximized()
    else:
        window.show()
    result = app.exec()
    library.db.close()
    return result


if __name__ == "__main__":
    raise SystemExit(main())
