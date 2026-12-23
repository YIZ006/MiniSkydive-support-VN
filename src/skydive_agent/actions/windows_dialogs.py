"""Small, time-bounded Win32 checks for classic Notepad and common Save As dialogs."""
from __future__ import annotations

import ctypes as ct
from ctypes import wintypes as wt
import math
import os
import sys
import time
from functools import lru_cache
from pathlib import PureWindowsPath


@lru_cache(maxsize=1)
def _user():
    u = ct.WinDLL("user32", use_last_error=True)
    for name in ("FindWindowExW", "GetForegroundWindow", "WindowFromPoint", "GetParent",
                 "GetDlgItem", "GetWindow", "GetAncestor"):
        getattr(u, name).restype = wt.HWND
    u.SendMessageTimeoutW.argtypes = (wt.HWND, wt.UINT, ct.c_size_t, ct.c_ssize_t,
                                      wt.UINT, wt.UINT, ct.POINTER(ct.c_size_t))
    return u


def _msg(hwnd, message, wp=0, lp=0):
    value = ct.c_size_t()
    if not _user().SendMessageTimeoutW(hwnd, message, wp, lp, 2, 175, ct.byref(value)):
        raise OSError("Windows không phản hồi.")
    return value.value


def _text(hwnd, limit=1024):
    buf = ct.create_unicode_buffer(limit)
    _msg(hwnd, 0x000D, limit, ct.addressof(buf))  # WM_GETTEXT
    return buf.value


def _class(hwnd):
    buf = ct.create_unicode_buffer(128)
    _user().GetClassNameW(wt.HWND(hwnd), buf, len(buf))
    return buf.value


def _child(hwnd, name):
    return _user().FindWindowExW(wt.HWND(hwnd), None, name, None)


def _save_field(hwnd):
    """Only the standard File name combo, never the Explorer address bar."""
    u = _user()
    if not hwnd or _class(hwnd) != "#32770":
        return None
    ok = u.GetDlgItem(wt.HWND(hwnd), 1)
    if not ok or _text(ok).replace("&", "").strip().casefold() not in {"save", "lưu", "save as", "lưu thành"}:
        return None
    for cid in (0x47C, 0x480):  # cmb13, edt1
        field = u.GetDlgItem(wt.HWND(hwnd), cid)
        if field and _class(field) in ("ComboBox", "ComboBoxEx32"):
            field = _child(field, "ComboBox") or field
            field = _child(field, "Edit")
        if field and _class(field) == "Edit" and u.IsWindowVisible(wt.HWND(field)):
            return field
    # Explorer-style IFileDialog nests its file combo below FloatNotifySink.
    # Skip the search/address edit and refuse an ambiguous control tree.
    matches = []
    @ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def visit(child, _):
        h = wt.HWND(child)
        if u.IsWindowVisible(h) and u.GetDlgCtrlID(h) == 1001 and _class(child) == "Edit":
            combo = u.GetParent(h)
            if _class(combo) == "ComboBox" and _class(u.GetParent(wt.HWND(combo))) == "FloatNotifySink":
                matches.append(child)
        return True
    u.EnumChildWindows(wt.HWND(hwnd), visit, 0)
    if len(matches) == 1:
        return matches[0]
    return None


class _ThreadInfo(ct.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("flags", wt.DWORD),
                ("active", wt.HWND), ("focus", wt.HWND), ("reserved", wt.HWND*4),
                ("rcCaret", wt.RECT)]


def save_filename(text, type_text):
    """Replace a stale absolute path when correcting the File name field."""
    if sys.platform != "win32" or not text or any(c in text for c in '\n\r\t'):
        return False
    u = _user()
    hwnd = u.GetForegroundWindow()
    if _class(hwnd) != "#32770":
        return False
    field = _save_field(hwnd)
    if not field:
        owner = u.GetWindow(wt.HWND(hwnd), 4)
        if _save_field(owner):
            raise RuntimeError("Hộp thoại lưu vẫn có thông báo. Kiểm tra thông báo trước khi nhập lại tên tệp.")
        return False
    name = PureWindowsPath(text)
    if name.is_absolute() and name.drive.endswith(":") and not os.path.isdir(str(name.parent)):
        raise RuntimeError("Thư mục đích không tồn tại. Bạn muốn lưu ở thư mục nào?")
    old = PureWindowsPath(_text(field))
    if not old.is_absolute() or name.name != text:
        return False
    if old.name != text and not (name.suffix and old.drive.endswith(":") and
                                  not os.path.isdir(str(old.parent))):
        return False
    if u.GetForegroundWindow() != hwnd:
        raise RuntimeError("Cửa sổ lưu đã thay đổi.")
    # WM_SETTEXT alone can leave IFileDialog's internal name unchanged even
    # when WM_GETTEXT returns the new value. Use real keyboard notifications.
    _msg(hwnd, 0x0028, field, 1)  # WM_NEXTDLGCTL
    _msg(field, 0x00B1, 0, -1)  # EM_SETSEL
    info = _ThreadInfo(cbSize=ct.sizeof(_ThreadInfo))
    if not u.GetGUIThreadInfo(0, ct.byref(info)) or info.focus != field or info.active != hwnd:
        raise RuntimeError("Chưa đặt được con trỏ vào ô File name.")
    type_text(text)
    for _ in range(15):
        time.sleep(.02)
        if u.GetForegroundWindow() == hwnd and _text(field) == text:
            return True
    raise RuntimeError("Chưa xác nhận được tên mới trong ô File name.")


def text_bounds(goal):
    """Get a unique, visible, single-line match. No document data leaves this helper."""
    if sys.platform != "win32":
        return None
    u = _user()
    window = u.FindWindowExW(None, None, "Notepad", None)
    if not window or not u.IsWindowVisible(wt.HWND(window)) or u.IsIconic(wt.HWND(window)):
        return None
    edit = _child(window, "Edit")
    if not edit or _msg(edit, 0x000E) > 65535:
        return None
    text = _text(edit, 65537)
    candidates = [line.strip() for line in text.splitlines() if 2 <= len(line.strip()) <= 240
                  and line.strip().casefold() in goal.casefold()]
    if len(candidates) != 1 or text.count(candidates[0]) != 1:
        return None
    line = candidates[0]
    start = len(text[:text.index(line)].encode("utf-16-le")) // 2
    end = start + len(line.encode("utf-16-le")) // 2 - 1
    def pos(index):
        point = _msg(edit, 0x00D6, index)  # EM_POSFROMCHAR
        if point & 0xffffffff == 0xffffffff:
            raise OSError("Character is not visible")
        return ct.c_short(point & 65535).value, ct.c_short(point >> 16).value
    x, y = pos(start)
    last, bottom = pos(end)
    if y != bottom or last <= x or min(x, y) < 0:
        return None
    width = (last - x) / max(1, len(line)-1)
    height = round(width*2)
    if start >= 2:
        previous = pos(start-2)[1]
        if 0 < y-previous < width*4:
            height = y-previous
    origin = wt.POINT(x,y)
    if not u.ClientToScreen(wt.HWND(edit), ct.byref(origin)):
        return None
    left, top = origin.x, origin.y
    right = left+round(last-x+width)
    if left < 0 or top < 0 or right >= u.GetSystemMetrics(0) or top+height >= u.GetSystemMetrics(1):
        return None
    for px in (left, (left+right)//2, right):
        pt = wt.POINT(px, top+height//2)
        if u.WindowFromPoint(pt) != edit:
            # Topmost overlays can win WindowFromPoint even over the active
            # document. Check the editor client area as well in that case.
            rect = wt.RECT()
            if (u.GetForegroundWindow() != window or not u.GetWindowRect(wt.HWND(edit), ct.byref(rect))
                    or not (rect.left <= px < rect.right and rect.top <= pt.y < rect.bottom)):
                return None
    return left, top, right, top+height


def align_ellipse(data, bounds, width, height):
    """Convert physical bounds to normalized coordinates exactly once."""
    left, top, right, bottom = bounds
    cx, cy = (left+right)/2, (top+bottom)/2
    h = bottom-top
    rx, ry = (right-left)*.60+h*.25, h*.84
    points = [[(cx+rx*math.cos(i*math.tau/64))/width,
               (cy+ry*math.sin(i*math.tau/64))/height] for i in range(65)]
    return {**data, "params": {**data["params"], "norm_points": points}}


def align_notepad(data, width, height):
    goal = data.get("outline_goal")
    if not goal or data.get("display", 0) != 0 or data["params"].get("space") == "desktop":
        return data
    try:
        bounds = text_bounds(goal)
    except OSError:
        return data
    return align_ellipse(data, bounds, width, height) if bounds else data
