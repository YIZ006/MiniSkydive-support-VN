"""Notification-area access to the Windows companion, including while hidden."""
import ctypes as ct
from ctypes import wintypes as wt

from .windows_login import app_icon

_CALLBACK = 0x8000 + 173  # WM_APP + private offset
_ACTIONS = {0x0202: "tray.toggle", 0x0205: "tray.settings"}  # left/right button up
_ADD, _DELETE = 0, 2


class _IconData(ct.Structure):
    _fields_ = [
        ("size", wt.DWORD), ("hwnd", wt.HWND), ("id", wt.UINT),
        ("flags", wt.UINT), ("message", wt.UINT), ("icon", wt.HICON),
        ("tip", wt.WCHAR * 128), ("state", wt.DWORD), ("mask", wt.DWORD),
        ("info", wt.WCHAR * 256), ("version", wt.UINT), ("title", wt.WCHAR * 64),
        ("info_flags", wt.DWORD), ("guid", ct.c_byte * 16), ("balloon", wt.HICON),
    ]


class TrayIcon:
    """Attach to the Tk wrapper on its own UI thread. Never run Tk inside a Win32 callback."""

    def __init__(self, owner, events):
        self.events = events
        self.user = ct.WinDLL("user32")
        self.controls = ct.WinDLL("comctl32")
        self.notify = ct.WinDLL("shell32").Shell_NotifyIconW
        self.controls.DefSubclassProc.restype = wt.LPARAM
        self.created = self.user.RegisterWindowMessageW("TaskbarCreated")
        self.user.LoadImageW.restype = wt.HICON
        # IMAGE_ICON, LR_LOADFROMFILE. Request the small icon for the current DPI.
        handle = self.user.LoadImageW(None, str(app_icon()), 1, self.user.GetSystemMetrics(49),
                                     self.user.GetSystemMetrics(50), 0x10)
        self.data = _IconData(ct.sizeof(_IconData), owner, 1, 7, _CALLBACK, handle,
                              "MiniSkydive VN · Nhấp để ẩn/hiện · Chuột phải để mở cài đặt")
        self.callback = ct.WINFUNCTYPE(wt.LPARAM, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM,
                                      ct.c_size_t, ct.c_size_t)(self._message)
        self.attached = bool(handle and self.controls.SetWindowSubclass(owner, self.callback, 1, 0))
        self.visible = False
        if self.attached:
            self._show()

    def _show(self):
        self.visible = bool(self.notify(_ADD, ct.byref(self.data)))

    def _message(self, hwnd, message, wparam, lparam, _id, _ref):
        if message == _CALLBACK and wparam == self.data.id:
            if lparam in _ACTIONS:
                self.events.put((_ACTIONS[lparam], None))
            return 0
        if message == self.created and self.created:
            self._show()
        elif message == 0x0082:  # WM_NCDESTROY
            self.close()
        return self.controls.DefSubclassProc(wt.HWND(hwnd), message, wt.WPARAM(wparam), wt.LPARAM(lparam))

    def close(self):
        if self.attached:
            self.notify(_DELETE, ct.byref(self.data))
            self.visible = False
            self.controls.RemoveWindowSubclass(wt.HWND(self.data.hwnd), self.callback, 1)
            self.attached = False
        if self.data.icon:
            self.user.DestroyIcon(wt.HICON(self.data.icon))
            self.data.icon = None
