"""Win32 receiver and restricted production executor for the calibration canvas only."""
from __future__ import annotations

import ctypes as ct
from ctypes import wintypes as wt
import os
import time

from .actions import windows_executor as win
from .windows_click_guard import foreground, input_tick, target_at
from .types import ActionCommand

MOVE, DOWN, UP, DOUBLE, RIGHT, RELEASE, WHEEL = 0x200, 0x201, 0x202, 0x203, 0x204, 0x205, 0x20A
EXTRA = {'double_click': 'Bấm đúp', 'right_click': 'Chuột phải', 'drag': 'Kéo thả', 'scroll': 'Cuộn xuống'}


def unpack(pos):
    return ct.c_short(pos).value, ct.c_short(pos >> 16).value


def distance(a, b):
    return max(abs(a[0]-b[0]), abs(a[1]-b[1]))


def received(events, verb, point, end=None):
    """Score actual client messages. A posted command or an isolated release is not a hit."""
    kinds = [e[0] for e in events]
    if verb == 'drag':
        return (end is not None and len(events) >= 3 and kinds[0] == DOWN and kinds[-1] == UP
                and distance(events[0][1], point) <= 2 and distance(events[-1][1], end) <= 2
                and all(kind == MOVE and flags & 1 and abs(pos[1]-point[1]) <= 2
                        and point[0]-2 <= pos[0] <= end[0]+2 for kind, pos, flags in events[1:-1])
                and any(distance(pos, point) > 4 for _, pos, _ in events[1:-1]))
    if not all(distance(pos, point) <= 2 for _, pos, _ in events):
        return False
    if verb == 'scroll':
        return kinds == [WHEEL] and ct.c_short(events[0][2] >> 16).value == -120
    if verb == 'double_click':
        return kinds in ([DOWN, UP, DOUBLE, UP], [DOWN, UP, DOWN, UP])
    return kinds == {'click': [DOWN, UP], 'right_click': [RIGHT, RELEASE]}.get(verb)


def cursor():
    pos = wt.POINT()
    if not ct.windll.user32.GetCursorPos(ct.byref(pos)):
        raise RuntimeError('Không đọc được con trỏ.')
    return pos.x, pos.y


def interrupted(dragging=False):
    keys = (2, 4, 5, 6, 16, 17, 18, 27, 91, 92) + (() if dragging else (1,))
    return any(ct.windll.user32.GetAsyncKeyState(k) & 0x8000 for k in keys)


class QuietStart:
    """Wait for the confirmation gesture to end. No input is sent in this phase."""
    def __init__(self):
        self.since = self.started = time.monotonic()
        self.sample = None

    def ready(self, receiver, center):
        receiver.check(center)
        now = time.monotonic()
        if now - self.started >= 6:
            raise RuntimeError('Chưa thể bắt đầu: chuột hoặc bàn phím chưa nghỉ. Thả tay rồi thử lại.')
        if interrupted() or receiver.user.GetCapture():
            self.sample = None
            return False
        current = cursor(), input_tick()
        if current != self.sample:
            self.sample, self.since = current, now
            return False
        return now - self.since >= .45


class Receiver:
    """Only subclass our own Tk window on its UI thread. Consume test input at the HWND."""
    def __init__(self, board, bounds):
        self.hwnd = board.winfo_id()
        self.bounds = bounds
        self.root = foreground()
        self.events = []
        self.tagged_tick = None
        self.active = self.physical = self.stopped = False
        self.user = ct.WinDLL('user32')
        self.user.GetMessageExtraInfo.restype = wt.LPARAM
        self.user.GetCapture.restype = wt.HWND
        self.user.GetAncestor.restype = wt.HWND
        pid = wt.DWORD()
        self.user.GetWindowThreadProcessId(wt.HWND(self.hwnd), ct.byref(pid))
        if pid.value != os.getpid():
            raise RuntimeError('Không xác minh được tiến trình của bảng thử.')
        if not self.root or self.user.GetAncestor(wt.HWND(self.hwnd), 2) != self.root:
            raise RuntimeError('Bảng thử chưa ở phía trước. Giữ cửa sổ Mini phía trước rồi thử lại.')
        lib = ct.WinDLL('comctl32')
        proc = ct.WINFUNCTYPE(ct.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM, ct.c_size_t, ct.c_size_t)
        lib.SetWindowSubclass.argtypes = [wt.HWND, proc, ct.c_size_t, ct.c_size_t]
        lib.RemoveWindowSubclass.argtypes = [wt.HWND, proc, ct.c_size_t]
        lib.DefSubclassProc.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        lib.DefSubclassProc.restype = ct.c_ssize_t

        @proc
        def observe(hwnd, msg, flags, pos, ident, data):
            if msg == 0x82:  # WM_NCDESTROY: never leave a callback on a recycled handle.
                lib.RemoveWindowSubclass(hwnd, observe, ident)
                self.stopped = True
            elif 0x200 <= msg <= 0x20E and (hwnd == self.hwnd or msg == WHEEL):
                try:
                    tagged = self.user.GetMessageExtraInfo() == win.SYNTHETIC_WIN_TAG
                    if tagged and self.active and self.physical:
                        self.tagged_tick = self.user.GetMessageTime() & 0xffffffff
                    if msg == MOVE and not flags & 1:
                        return 0
                    if not self.active or self.physical != tagged:
                        self.stopped = True
                    else:
                        x, y = unpack(pos)
                        if msg != WHEEL:
                            x, y = x+bounds[0], y+bounds[1]
                        self.events.append((msg, (x, y), flags))
                except Exception:
                    self.stopped = True
                return 0
            return lib.DefSubclassProc(hwnd, msg, flags, pos)

        # Keep the native callback alive through destruction, including parent close.
        board._probe_callback = board.winfo_toplevel()._probe_callback = observe
        for hwnd in {self.hwnd, board.winfo_toplevel().winfo_id()}:
            if not lib.SetWindowSubclass(hwnd, observe, id(self), 0):
                raise RuntimeError('Windows không cho phép đo tại bảng thử.')

    def check(self, point):
        x, y, w, h = self.bounds
        origin, rect = wt.POINT(), wt.RECT()
        handle = wt.HWND(self.hwnd)
        if self.stopped:
            raise RuntimeError('Bảng thử đã đóng hoặc nhận thao tác chuột ngoài lượt đo.')
        if not self.root or foreground() != self.root:
            raise RuntimeError('Bảng thử mất tiêu điểm.')
        if self.physical and self.user.GetCapture() not in (None, self.hwnd):
            raise RuntimeError('Một cửa sổ khác đang giữ chuột.')
        if (not self.user.ClientToScreen(handle, ct.byref(origin))
                or not self.user.GetClientRect(handle, ct.byref(rect))
                or (origin.x, origin.y, rect.right, rect.bottom) != self.bounds
                or not (x+4 <= point[0] < x+w-4 and y+4 <= point[1] < y+h-4)
                or target_at(point) != self.hwnd):
            raise RuntimeError('Bảng thử đã đổi vị trí, mất tiêu điểm hoặc bị che.')


class BoardExecutor(win.WindowsExecutor):
    """No external commands, no cross-window fallback and no physical input by default."""
    def __init__(self, receiver):
        super().__init__(coord_space='pixel')
        self.receiver = receiver
        self.separate_mouse = True
        self.last = self.tick = self.private_stamp = None
        self.dragging = False
        self.desktop = win.get_windows_virtual_bounds()

    def consent(self):
        self.last, self.tick = cursor(), input_tick()
        self.receiver.physical = True
        self.separate_mouse = False

    def guard(self, point):
        self.receiver.check(point)
        if interrupted(self.dragging) or self.desktop != win.get_windows_virtual_bounds():
            raise RuntimeError('Có phím, nút chuột đang giữ hoặc bố cục đã đổi.')
        if self.separate_mouse and self.receiver.active and self.private_stamp != input_tick():
            raise RuntimeError('Có thao tác khác trong khi gửi chuột riêng.')
        if not self.separate_mouse:
            stamp = input_tick()
            # Windows can publish the final timestamp after SendInput returns.
            # Only accept that update for a tagged message from this very gesture.
            if self.receiver.active and stamp == getattr(self.receiver, 'tagged_tick', None):
                self.tick = stamp
            if not self.receiver.physical or self.last is None or cursor() != self.last:
                raise RuntimeError('Con trỏ đã bị di chuyển ngoài lượt đo.')
            if self.tick != stamp:
                raise RuntimeError('Windows ghi nhận thao tác khác. Đã dừng trước lệnh tiếp theo.')

    def _window_mouse(self, verb, point, args, end=None, **kwargs):
        def confine(hwnd, msg, pos):
            x, y = unpack(pos)
            left, top = self.receiver.bounds[:2]
            self.guard((x, y) if msg == WHEEL else (x+left, y+top))
        return super()._window_mouse(verb, point, args, end, expected_hwnd=self.receiver.hwnd, confined=confine)

    def _wait_for_move(self, point):
        # A successful SendInput only queued the move. Never click the old location.
        deadline = time.monotonic() + .080
        while True:
            self.receiver.check(point)
            if interrupted(self.dragging) or self.desktop != win.get_windows_virtual_bounds():
                raise RuntimeError('Có can thiệp hoặc màn hình đổi khi đang di chuột.')
            actual = cursor()
            if distance(actual, point) <= 2 and target_at(actual) == self.receiver.hwnd:
                return actual
            if actual != self.last:
                raise RuntimeError('Con trỏ đã rời đường di chuyển. Chưa bấm tiếp.')
            if time.monotonic() >= deadline:
                raise RuntimeError('Windows chưa di chuyển con trỏ tới đích sau 80 ms. Chưa bấm tiếp.')
            time.sleep(.002)

    def _send_inputs(self, items):
        if self.separate_mouse or not self.receiver.physical or not self.receiver.active:
            raise RuntimeError('Chưa cho phép chạy chuột Windows.')
        flags = [item.u.mi.dwFlags for item in items]
        if self.dragging and flags == [win.MOUSEEVENTF_LEFTUP]:
            # Even after Esc/focus loss, release the button we held; never move again.
            super()._send_inputs(items)
            self.dragging = False
            self.tick = input_tick()
            return
        point = self.point
        moving = flags[0] & win.MOUSEEVENTF_MOVE
        if moving:
            mi = items[0].u.mi
            x, y, w, h = self.desktop
            point = x+round(mi.dx*(w-1)/65535), y+round(mi.dy*(h-1)/65535)
            if self.dragging:
                mi.dwFlags |= 0x2000  # MOVE_NOCOALESCE: preserve drag samples for our receiver.
        self.guard(point)
        if not moving and (distance(self.last, point) > 2 or target_at(self.last) != self.receiver.hwnd):
            raise RuntimeError('Con trỏ lệch khỏi mục tiêu.')
        try:
            super()._send_inputs(items)
        except RuntimeError:
            if len(flags) == 2 and flags[0] in (win.MOUSEEVENTF_LEFTDOWN, win.MOUSEEVENTF_RIGHTDOWN):
                super()._send_inputs([items[-1]])  # partial SendInput: do not leave a button held
            raise
        self.dragging = self.dragging or flags == [win.MOUSEEVENTF_LEFTDOWN]
        actual = self._wait_for_move(point) if moving else cursor()
        if distance(actual, point) > 2 or target_at(actual) != self.receiver.hwnd:
            raise RuntimeError('Chuột đã rời đích. Dừng phép đo.')
        self.tick = input_tick()
        self.last = actual

    def run(self, verb, point, end=None):
        if verb not in ('click', *EXTRA) or (verb == 'drag') != (end is not None):
            raise ValueError('Thao tác không thuộc bài thử.')
        self.guard(point)
        if end:
            self.guard(end)
        self.point = point
        args = dict(x=point[0], y=point[1], dy=60)
        if end:
            args = dict(x1=point[0], y1=point[1], x2=end[0], y2=end[1])
        self.receiver.events.clear()
        self.receiver.tagged_tick = None
        if self.separate_mouse:
            self.private_stamp = input_tick()
        self.receiver.active = True
        try:
            self._exec_win32_sync(ActionCommand(verb=verb, args=args, raw='calibration'), None)
        finally:
            if self.dragging:
                self._send_inputs([self._mouse_input(win.MOUSEEVENTF_LEFTUP)])
