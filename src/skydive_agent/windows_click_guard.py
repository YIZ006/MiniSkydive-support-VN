"""Bind Windows pointer actions to an observed frame, not the latest video packet."""
from __future__ import annotations

import ctypes as ct
from ctypes import wintypes as wt
from dataclasses import dataclass, replace
import io
import time

import numpy as np
from PIL import Image

from .types import ScreenFrame

GUARDED = frozenset(('click', 'right_click', 'double_click', 'drag', 'mouse_down'))


class _LastInput(ct.Structure):
    _fields_ = [('size', wt.UINT), ('tick', wt.DWORD)]


def input_tick():
    # Timestamp only. Do not observe keystrokes or capture user input content.
    info = _LastInput(ct.sizeof(_LastInput), 0)
    if not ct.windll.user32.GetLastInputInfo(ct.byref(info)):
        raise RuntimeError('Không kiểm tra được thao tác người dùng.')
    return info.tick


def foreground():
    from .actions.windows_dialogs import _user
    return _user().GetForegroundWindow()


def target_at(point):
    from .actions.windows_dialogs import _user
    user = _user()
    hwnd = user.WindowFromPoint(wt.POINT(*point))
    if not hwnd or user.GetAncestor(wt.HWND(hwnd), 2) != foreground():
        raise RuntimeError('Vị trí không thuộc cửa sổ phía trước. Mini chưa bấm.')
    return hwnd


def check_pointer(point, expected):
    cursor = wt.POINT()
    if (not ct.windll.user32.GetCursorPos(ct.byref(cursor)) or
            max(abs(point[0]-cursor.x), abs(point[1]-cursor.y)) > 2 or
            target_at(point) != expected):
        raise RuntimeError('Con trỏ hoặc cửa sổ đã di chuyển. Mini dừng bấm.')


def changed(before, after, points, bounds, mode='standard'):
    """Compare an inner target and surrounding context; tolerate mild JPEG noise."""
    if (before.width, before.height) != (after.width, after.height):
        return True
    ox, oy, w, h = bounds
    thresholds = {'precision': (24, .06), 'standard': (36, .12), 'performance': (36, .12)}
    level, fraction = thresholds[mode]
    with Image.open(io.BytesIO(before.jpeg_bytes)) as a, Image.open(io.BytesIO(after.jpeg_bytes)) as b:
        if a.size != b.size or a.size != (before.width, before.height):
            return True
        if before.jpeg_bytes == after.jpeg_bytes:
            return False
        for px, py in points:
            x, y = int((px-ox)*a.width/w), int((py-oy)*a.height/h)
            for radius in (6, 24):
                box = max(0, x-radius), max(0, y-radius), min(a.width,x+radius+1), min(a.height,y+radius+1)
                left, right = (np.asarray(img.crop(box).convert('RGB'), dtype=np.int16) for img in (a,b))
                diff = np.abs(left-right).max(axis=2)
                if not diff.size or np.mean(diff >= level) >= fraction:
                    return True
    return False


@dataclass(frozen=True)
class Observation:
    frame: ScreenFrame
    foreground: int
    at: float


class ClickGuard:
    """Short-lived reference ring, reset on each WebSocket connection."""
    def __init__(self, capture, mode='standard', stopped=lambda: False, last_stop=lambda: 0.):
        self.capture, self.mode, self.stopped = capture, mode, stopped
        self.last_stop = last_stop
        self.refs = {}
        self.total = 0
        self.region_changed = False

    def remember(self, seq, frame, window):
        if not window or window != foreground():
            return
        observation = Observation(replace(frame, seq=seq), window, time.monotonic())
        self.refs[seq] = observation
        self.total += len(frame.jpeg_bytes)
        while len(self.refs) > 24 or self.total > 16*1024*1024:
            self.total -= len(self.refs.pop(next(iter(self.refs))).frame.jpeg_bytes)

    def lookup(self, seq):
        ref = self.refs.get(seq) if type(seq) is int else None
        return ref.frame if ref else None

    def verify(self, frame, points, bounds):
        from .windows_calibration import verify_display
        ref = self.refs.get(frame.seq) if frame else None
        if not ref or ref.frame is not frame or time.monotonic()-ref.at > 30:
            raise RuntimeError('Thiếu ảnh tham chiếu hoặc ảnh quá cũ. Cần quan sát lại trước khi bấm.')
        if self.stopped() or ref.at <= self.last_stop() or ref.foreground != foreground():
            raise RuntimeError('Đã dừng hoặc chuyển cửa sổ. Mini chưa bấm.')
        stamp = input_tick()
        handles = [target_at(point) for point in points]
        fresh = self.capture()
        self.region_changed = bool(fresh and changed(frame, fresh, points, bounds, self.mode))
        if not fresh or self.region_changed:
            raise RuntimeError('Vùng sắp bấm đã thay đổi. Cần quan sát lại.')
        verify_display()
        if (self.stopped() or ref.at <= self.last_stop() or input_tick() != stamp or
                self.refs.get(frame.seq) is not ref or ref.foreground != foreground() or
                handles != [target_at(point) for point in points]):
            raise RuntimeError('Cửa sổ đã đổi trong lúc xác minh. Mini chưa bấm.')
        return handles[0]
