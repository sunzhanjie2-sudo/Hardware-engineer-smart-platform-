"""Host a newly launched Windows desktop application without loading its code."""
from __future__ import annotations

import ctypes as c
from ctypes import wintypes as w
from dataclasses import dataclass


GWL_STYLE = -16
GWL_EXSTYLE = -20
GWLP_HWNDPARENT = -8
GW_OWNER = 4
WS_VISIBLE = 0x10000000
WS_CHILD = 0x40000000
WS_POPUP = 0x80000000
WS_MAXIMIZE = 0x01000000
WS_MINIMIZE = 0x20000000
WS_SYSMENU = 0x00080000
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WINDOW_FRAME = WS_CAPTION | WS_THICKFRAME | WS_SYSMENU | 0x00030000
WS_EX_APPWINDOW = 0x00040000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_FRAME = 0x00020301  # modal, window, client and static edges

SW_HIDE, SW_RESTORE, SW_SHOWMAXIMIZED = 0, 9, 3
SWP_NOZORDER, SWP_NOACTIVATE = 0x0004, 0x0010
SWP_FRAMECHANGED, SWP_SHOWWINDOW = 0x0020, 0x0040
SWP_NOOWNERZORDER = 0x0200
WM_CLOSE = 0x0010

WindowCallback = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)


class ProcessEntry(c.Structure):
    _fields_ = [
        ("size", w.DWORD), ("usage", w.DWORD), ("pid", w.DWORD),
        ("heap", c.c_size_t), ("module", w.DWORD), ("threads", w.DWORD),
        ("parent", w.DWORD), ("priority", w.LONG), ("flags", w.DWORD),
        ("image", w.WCHAR * 260),
    ]


def api(dll, name, result, *arguments):
    fn = getattr(dll, name)
    fn.restype = result
    fn.argtypes = arguments
    return fn


def checked_zero(fn, *args):
    """Several Win32 setters return the previous value, where zero is valid."""
    c.set_last_error(0)
    value = fn(*args)
    if not value and (error := c.get_last_error()):
        raise c.WinError(error)
    return value


class Win32:
    def __init__(self):
        user = c.WinDLL("user32", use_last_error=True)
        kernel = c.WinDLL("kernel32", use_last_error=True)
        gdi = c.WinDLL("gdi32", use_last_error=True)
        self.enum_windows = api(user, "EnumWindows", w.BOOL, WindowCallback, w.LPARAM)
        self.window_thread = api(user, "GetWindowThreadProcessId", w.DWORD, w.HWND, c.POINTER(w.DWORD))
        self.is_window = api(user, "IsWindow", w.BOOL, w.HWND)
        self.visible = api(user, "IsWindowVisible", w.BOOL, w.HWND)
        self.hung = api(user, "IsHungAppWindow", w.BOOL, w.HWND)
        self.iconic = api(user, "IsIconic", w.BOOL, w.HWND)
        self.zoomed = api(user, "IsZoomed", w.BOOL, w.HWND)
        self.get_window = api(user, "GetWindow", w.HWND, w.HWND, w.UINT)
        self.get_parent = api(user, "GetParent", w.HWND, w.HWND)
        self.menu = api(user, "GetMenu", w.HMENU, w.HWND)
        self.window_rect = api(user, "GetWindowRect", w.BOOL, w.HWND, c.POINTER(w.RECT))
        self.client_rect = api(user, "GetClientRect", w.BOOL, w.HWND, c.POINTER(w.RECT))
        self.client_to_screen = api(user, "ClientToScreen", w.BOOL, w.HWND, c.POINTER(w.POINT))
        self.set_parent = api(user, "SetParent", w.HWND, w.HWND, w.HWND)
        self.get_class = api(user, "GetClassNameW", c.c_int, w.HWND, w.LPWSTR, c.c_int)
        self.title_size = api(user, "GetWindowTextLengthW", c.c_int, w.HWND)
        self.show = api(user, "ShowWindow", w.BOOL, w.HWND, c.c_int)
        self.show_async = api(user, "ShowWindowAsync", w.BOOL, w.HWND, c.c_int)
        self.foreground = api(user, "SetForegroundWindow", w.BOOL, w.HWND)
        self.post = api(user, "PostMessageW", w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
        self.position = api(user, "SetWindowPos", w.BOOL, w.HWND, w.HWND, c.c_int, c.c_int,
                            c.c_int, c.c_int, w.UINT)
        self.get_dpi = api(user, "GetWindowDpiAwarenessContext", w.HANDLE, w.HWND)
        self.same_dpi = api(user, "AreDpiAwarenessContextsEqual", w.BOOL, w.HANDLE, w.HANDLE)
        self.get_region = api(user, "GetWindowRgn", c.c_int, w.HWND, w.HRGN)
        self.set_region = api(user, "SetWindowRgn", c.c_int, w.HWND, w.HRGN, w.BOOL)
        self.create_region = api(gdi, "CreateRectRgn", w.HRGN, c.c_int, c.c_int, c.c_int, c.c_int)
        self.combine_region = api(gdi, "CombineRgn", c.c_int, w.HRGN, w.HRGN, w.HRGN, c.c_int)
        self.delete_region = api(gdi, "DeleteObject", w.BOOL, w.HRGN)
        suffix = "PtrW" if c.sizeof(c.c_void_p) == 8 else "W"
        self.get_long = api(user, "GetWindowLong" + suffix, c.c_ssize_t, w.HWND, c.c_int)
        self.set_long = api(user, "SetWindowLong" + suffix, c.c_ssize_t, w.HWND, c.c_int, c.c_ssize_t)
        self.process_snapshot = api(kernel, "CreateToolhelp32Snapshot", w.HANDLE, w.DWORD, w.DWORD)
        self.process_first = api(kernel, "Process32FirstW", w.BOOL, w.HANDLE, c.POINTER(ProcessEntry))
        self.process_next = api(kernel, "Process32NextW", w.BOOL, w.HANDLE, c.POINTER(ProcessEntry))
        self.close_handle = api(kernel, "CloseHandle", w.BOOL, w.HANDLE)

    def process_family(self, pid):
        snapshot = self.process_snapshot(2, 0)  # TH32CS_SNAPPROCESS
        known = {pid}
        if snapshot == c.c_void_p(-1).value:
            return known
        entry = ProcessEntry(size=c.sizeof(ProcessEntry))
        children = {}
        try:
            present = self.process_first(snapshot, c.byref(entry))
            while present:
                children.setdefault(entry.parent, []).append(entry.pid)
                present = self.process_next(snapshot, c.byref(entry))
        finally:
            self.close_handle(snapshot)
        pending = [pid]
        while pending:
            unvisited = set(children.get(pending.pop(), ())) - known
            known.update(unvisited)
            pending.extend(unvisited)
        return known

    def identity(self, hwnd):
        pid = w.DWORD()
        thread = self.window_thread(hwnd, c.byref(pid))
        return (pid.value, thread)

    def style(self, hwnd, index=GWL_STYLE):
        return self.get_long(hwnd, index) & 0xFFFFFFFF

    def rect(self, hwnd):
        rect = w.RECT()
        if not self.window_rect(hwnd, c.byref(rect)):
            raise c.WinError(c.get_last_error())
        return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top

    def viewport(self, hwnd):
        rect, origin = w.RECT(), w.POINT()
        if not self.client_rect(hwnd, c.byref(rect)) or not self.client_to_screen(hwnd, c.byref(origin)):
            raise c.WinError(c.get_last_error())
        return origin.x, origin.y, rect.right, rect.bottom

    def window_region(self, hwnd):
        copy = self.create_region(0, 0, 0, 0)
        if not copy:
            raise c.WinError(c.get_last_error())
        if self.get_region(hwnd, copy):
            return copy
        self.delete_region(copy)
        return None

    def clip_window(self, hwnd, clip, original):
        region = None
        if clip is not None or original:
            region = self.create_region(*(clip or (0, 0, 0, 0)))
            if not region:
                raise c.WinError(c.get_last_error())
        if original:
            # RGN_AND preserves a pre-existing region, RGN_COPY restores it.
            merged = self.combine_region(region, region if clip else original, original, 1 if clip else 5)
            if not merged:
                self.delete_region(region)
                raise c.WinError(c.get_last_error())
        if not self.set_region(hwnd, region, True):
            error = c.get_last_error()
            if region:
                self.delete_region(region)
            raise c.WinError(error)
        # On success the OS owns the region passed to SetWindowRgn.

    def main_window(self, root_pid):
        pids = self.process_family(root_pid)
        entries = []
        klass = c.create_unicode_buffer(160)

        @WindowCallback
        def inspect(hwnd, _):
            identity = self.identity(hwnd)
            if (identity[0] not in pids or not self.visible(hwnd) or self.get_window(hwnd, GW_OWNER)
                    or self.iconic(hwnd) or not self.title_size(hwnd)):
                return True
            self.get_class(hwnd, klass, len(klass))
            if klass.value in ("#32770", "ConsoleWindowClass", "TkSplashWindow"):
                return True
            style = self.style(hwnd)
            if style & WS_CHILD or self.style(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
                return True
            rect = w.RECT()
            if self.client_rect(hwnd, c.byref(rect)) and rect.right >= 120 and rect.bottom >= 80:
                entries.append((bool(style & WS_THICKFRAME or self.menu(hwnd)), rect.right * rect.bottom, hwnd, identity))
            return True

        self.enum_windows(inspect, 0)
        if not entries:
            return None
        _, _, hwnd, identity = max(entries)
        return (hwnd, identity) if not self.hung(hwnd) else None


@dataclass(frozen=True)
class OriginalWindow:
    style: int
    extended: int
    owner: int | None
    rect: tuple[int, int, int, int]
    maximized: bool
    region: int | None


class HostedWindow:
    def __init__(self, win, hwnd, identity):
        self.win, self.hwnd, self.identity = win, hwnd, identity
        self.original = None
        self.child = False
        self.viewport_hwnd = None
        self.placement = None
        self.clip = None

    def exists(self):
        return self.win.is_window(self.hwnd) and self.win.identity(self.hwnd) == self.identity

    def mount(self, viewport, owner, *, keep_top_level=False):
        hwnd, win = self.hwnd, self.win
        if not self.exists():
            raise ValueError("软件窗口已关闭。")
        if self.original is not None:
            return
        if win.hung(hwnd):
            raise ValueError("软件窗口没有响应。请等待它恢复后再嵌入。")
        maximized = win.zoomed(hwnd)
        if maximized or win.iconic(hwnd):
            win.show(hwnd, SW_RESTORE)
        # Native menus and apps that rely on top-level modal behavior use a
        # clipped, borderless owned window in the same tab rectangle.
        self.child = (not keep_top_level and not win.menu(hwnd)
                      and win.same_dpi(win.get_dpi(hwnd), win.get_dpi(viewport)))
        original = OriginalWindow(win.style(hwnd), win.style(hwnd, GWL_EXSTYLE), win.get_window(hwnd, GW_OWNER),
                                  win.rect(hwnd), maximized, None if self.child else win.window_region(hwnd))
        self.original, self.viewport_hwnd = original, viewport
        style = original.style & ~(WINDOW_FRAME | WS_MINIMIZE | WS_MAXIMIZE | WS_VISIBLE)
        try:
            win.show(hwnd, SW_HIDE)
            checked_zero(win.set_long, hwnd, GWL_EXSTYLE, original.extended & ~(WS_EX_APPWINDOW | WS_EX_FRAME))
            if self.child:
                checked_zero(win.set_long, hwnd, GWL_STYLE, (style & ~WS_POPUP) | WS_CHILD)
                checked_zero(win.set_parent, hwnd, viewport)
                if win.get_parent(hwnd) != viewport:
                    raise ValueError("Windows 未将软件窗口放入工作台。")
            else:
                checked_zero(win.set_long, hwnd, GWL_STYLE, style)
                checked_zero(win.set_long, hwnd, GWLP_HWNDPARENT, owner)
                if win.get_window(hwnd, GW_OWNER) != owner:
                    raise ValueError("Windows 未将软件窗口绑定到工作台。")
            self.sync(False)
        except (OSError, ValueError):
            self.restore()
            raise

    def sync(self, visible, left=0, top=0):
        if self.original is None or not self.exists():
            return
        win, hwnd = self.win, self.hwnd
        if not visible:
            if win.style(hwnd) & WS_VISIBLE:
                hide = win.show_async if win.hung(hwnd) else win.show
                hide(hwnd, SW_HIDE)
            self.placement = None
            return
        x, y, width, height = win.viewport(self.viewport_hwnd)
        if not width or not height:
            return
        request = (x - left, y - top, width, height)
        current = win.rect(hwnd)
        if not (self.placement == (request, current) and win.visible(hwnd)):
            if win.hung(hwnd):
                return
            coords = (-left, -top, width, height) if self.child else request
            flags = SWP_NOACTIVATE | SWP_SHOWWINDOW | SWP_NOOWNERZORDER
            if self.placement is None:
                flags |= SWP_FRAMECHANGED
            if not win.position(hwnd, None, *coords, flags):
                raise c.WinError(c.get_last_error())
            current = win.rect(hwnd)
        self.placement = request, current
        actual_width, actual_height = current[2:]
        if not self.child:
            clip = None
            if left or top or actual_width > width or actual_height > height:
                clip = left, top, left + width, top + height
            if clip != self.clip:
                win.clip_window(hwnd, clip, self.original.region)
                self.clip = clip
        return width, height, actual_width, actual_height

    def restore(self, activate=False):
        original = self.original
        hwnd, win = self.hwnd, self.win
        if original is not None and self.exists():
            if win.hung(hwnd):
                raise OSError("软件窗口没有响应。请等待它恢复后再移出。")
            win.show(hwnd, SW_HIDE)
            if self.child and win.get_parent(hwnd) == self.viewport_hwnd:
                checked_zero(win.set_parent, hwnd, None)
            checked_zero(win.set_long, hwnd, GWL_STYLE, original.style & ~WS_VISIBLE)
            checked_zero(win.set_long, hwnd, GWL_EXSTYLE, original.extended)
            if win.get_window(hwnd, GW_OWNER) != original.owner:
                checked_zero(win.set_long, hwnd, GWLP_HWNDPARENT, original.owner or 0)
            if self.clip is not None:
                win.clip_window(hwnd, None, original.region)
            if not win.position(hwnd, None, *original.rect,
                                SWP_FRAMECHANGED | SWP_SHOWWINDOW | SWP_NOZORDER | SWP_NOACTIVATE):
                raise c.WinError(c.get_last_error())
            if original.maximized:
                win.show(hwnd, SW_SHOWMAXIMIZED)
        if original is not None and original.region:
            win.delete_region(original.region)
        self.original, self.placement, self.clip = None, None, None
        if activate and self.exists():
            if win.iconic(hwnd):
                win.show(hwnd, SW_RESTORE)
            win.foreground(hwnd)

    def close(self):
        self.restore(activate=True)
        if self.exists() and not self.win.post(self.hwnd, WM_CLOSE, 0, 0):
            raise c.WinError(c.get_last_error())
