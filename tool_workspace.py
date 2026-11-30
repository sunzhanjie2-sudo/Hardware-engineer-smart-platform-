"""Persistent tabs for desktop applications started by the workbench."""
from __future__ import annotations

from pathlib import Path
import time

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractScrollArea, QApplication, QFrame, QHBoxLayout, QTabWidget, QVBoxLayout, QWidget,
)

from appearance import button, label
from hub import full_path, launch
from native_window import HostedWindow, Win32


class SoftwareTab(QWidget):
    dismissed = Signal()

    def __init__(self, tool, document, win):
        super().__init__()
        self.tool, self.document, self.win = tool, document, win
        self.process = None
        self.hosted = None
        self.candidate = None
        self.closing = False
        self.close_when_ready = False
        self.wait_until = 0.0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        bar = QWidget()
        bar.setObjectName("softwareBar")
        toolbar = QHBoxLayout(bar)
        toolbar.setContentsMargins(10, 3, 8, 3)
        self.status = label("", "small", True)
        self.action = button("", self.handle_action)
        toolbar.addWidget(self.status, 1)
        toolbar.addWidget(self.action)
        layout.addWidget(bar)
        self.canvas = QAbstractScrollArea()
        self.canvas.setFrameShape(QFrame.Shape.NoFrame)
        self.surface = self.canvas.viewport()
        self.surface.setObjectName("softwareSurface")
        self.surface.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors)
        self.surface.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
        layout.addWidget(self.canvas, 1)
        self.horizontal = self.canvas.horizontalScrollBar()
        self.vertical = self.canvas.verticalScrollBar()
        for scroll in (self.horizontal, self.vertical):
            scroll.setSingleStep(40)
            scroll.valueChanged.connect(self.queue_position)

        self.timer = QTimer(self, interval=100)
        self.timer.timeout.connect(self.poll)

    def message(self, text="", action=""):
        self.status.setText(text)
        self.action.setText(action)
        self.action.setVisible(bool(action))

    def start(self):
        try:
            self.process = launch(self.tool, self.document)
        except (OSError, ValueError) as error:
            self.message(str(error), "重新启动")
            return
        self.wait_for_window()

    def wait_for_window(self):
        self.candidate = None
        self.wait_until = time.monotonic() + 25
        self.message("正在启动软件并查找主窗口…")
        self.timer.start()

    def poll(self):
        if self.hosted:
            if not self.hosted.exists():
                exit_code = self.process.poll()
                if exit_code and not self.closing:
                    self.release()
                    self.hosted = self.process = None
                    self.timer.stop()
                    self.message(f"软件已退出（{exit_code}）。", "重新启动")
                else:
                    self.remove()
            else:
                self.update_position()
            return
        candidate = self.win.main_window(self.process.pid)
        if candidate is not None and candidate == self.candidate:
            self.hosted = HostedWindow(self.win, *candidate)
            if self.close_when_ready:
                self.request_close()
            else:
                self.dock()
        elif time.monotonic() >= self.wait_until:
            self.timer.stop()
            if self.close_when_ready:
                self.remove()
            elif (exit_code := self.process.poll()) is None:
                self.message("等待软件主窗口。可先完成软件自己的启动提示，然后继续查找。", "继续查找")
            else:
                self.process = None
                self.message(f"启动进程已退出（{exit_code}）。可查看软件自己的启动提示或重新启动。", "重新启动")
        self.candidate = candidate

    def dock(self):
        self.closing = False
        try:
            # Leave toolkits' independent project/instrument dialogs with a
            # top-level application window when they close.
            keep_top_level = Path(self.tool["path"]).name.casefold() in ("elmergui.exe", "autotesthost.exe")
            self.hosted.mount(int(self.surface.winId()), int(self.window().winId()), keep_top_level=keep_top_level)
        except (OSError, ValueError) as error:
            self.message(f"暂时无法嵌入此窗口。{error}", "嵌回工作台")
            return
        self.message(action="弹出窗口")
        self.update_position()

    def update_position(self):
        if not self.hosted or self.hosted.original is None:
            return
        visible = (self.surface.isVisible() and not self.window().isMinimized()
                   and QApplication.activeModalWidget() is None)
        try:
            geometry = self.hosted.sync(visible, self.horizontal.value(), self.vertical.value())
        except OSError as error:
            self.message(f"无法调整软件窗口。{error}", "弹出窗口")
            return
        if geometry:
            width, height, content_width, content_height = geometry
            for scroll, extent, content in ((self.horizontal, width, content_width),
                                            (self.vertical, height, content_height)):
                scroll.setPageStep(extent)
                scroll.setRange(0, max(0, content - extent))

    def queue_position(self):
        QTimer.singleShot(0, self, self.update_position)

    def showEvent(self, event):
        super().showEvent(event)
        self.queue_position()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.update_position()

    def handle_action(self):
        if self.hosted is None:
            if self.process is None:
                self.start()
            else:
                self.wait_for_window()
        elif self.hosted.original is None:
            self.dock()
        else:
            try:
                self.hosted.restore(activate=True)
            except OSError as error:
                self.message(f"无法弹出软件。{error}", "弹出窗口")
                return
            self.message("软件在独立窗口中运行。", "嵌回工作台")

    def request_close(self):
        if self.hosted is None:
            if self.timer.isActive():
                self.close_when_ready = True
                self.message("正在等待软件完成启动并关闭…")
            else:
                self.remove()
            return
        if self.closing:
            self.hosted.restore(activate=True)
            return
        try:
            self.hosted.close()
        except OSError as error:
            self.message(f"无法关闭软件。{error}", "嵌回工作台")
            return
        self.closing = True
        self.message("请在软件窗口中完成关闭。取消关闭后可嵌回工作台。", "嵌回工作台")

    def remove(self):
        self.timer.stop()
        self.release()
        self.dismissed.emit()

    def release(self):
        if self.hosted:
            self.hosted.restore()


class ToolWorkspace(QWidget):
    def __init__(self, open_library):
        super().__init__()
        self.win = None
        self.sessions = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("softwareTabs")
        self.tabs.setDocumentMode(True)
        self.tabs.setMovable(True)
        self.tabs.setTabsClosable(True)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setElideMode(Qt.TextElideMode.ElideMiddle)
        self.tabs.tabCloseRequested.connect(lambda index: self.tabs.widget(index).request_close())
        layout.addWidget(self.tabs, 1)
        self.tabs.hide()
        self.empty = QWidget()
        empty = QVBoxLayout(self.empty)
        empty.addStretch()
        empty.addWidget(label("当前没有打开的软件", "section"), alignment=Qt.AlignmentFlag.AlignHCenter)
        empty.addWidget(button("去软件库", open_library, "soft", "grid"), alignment=Qt.AlignmentFlag.AlignHCenter)
        empty.addStretch()
        layout.addWidget(self.empty, 1)

    def open(self, tool, document=None):
        path = full_path(tool["path"])
        document = full_path(document) if document is not None else None
        key = (path, document)
        # Opening a tool from the library returns to its current working tab.
        page = self.sessions.get(key)
        if page is None and document is None:
            page = next((page for (exe, _), page in self.sessions.items() if exe == path), None)
        if page is None:
            if self.win is None:
                self.win = Win32()
            page = SoftwareTab(tool, document, self.win)
            self.sessions[key] = page
            page.dismissed.connect(lambda: self.remove(key))
            title = tool["name"]
            if document:
                title += " · " + Path(document).stem
            index = self.tabs.addTab(page, title)
            self.tabs.setTabToolTip(index, str(document or path))
            self.empty.hide()
            self.tabs.show()
            self.tabs.setCurrentWidget(page)
            page.start()
        else:
            self.tabs.setCurrentWidget(page)
        return page

    def remove(self, key):
        page = self.sessions.pop(key)
        self.tabs.removeTab(self.tabs.indexOf(page))
        page.deleteLater()
        if not self.sessions:
            self.tabs.hide()
            self.empty.show()

    def release(self):
        # Detach live applications before destroying the native tab surfaces.
        for page in self.sessions.values():
            page.release()
