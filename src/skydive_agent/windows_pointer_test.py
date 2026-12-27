"""Voluntary pointer check. Only read the cursor on clicks in Mini's test area."""
from __future__ import annotations

import ctypes
from ctypes.wintypes import POINT
import math

from .windows_theme import BG as _BG, GREEN as _GREEN, INK as _INK, MUTED as _DIM, RULE as _RULE, SURFACE as _PANEL, UI_FONT


_TARGETS = ((58, 45), (234, 145), (410, 45))
_TOLERANCE_PX = 2
_IDLE_MS = 90_000


def _cursor():
    """Return signed screen coordinates and whether Windows used the logical fallback."""
    point = POINT()
    for name in ('GetPhysicalCursorPos', 'GetCursorPos'):
        try:
            read = getattr(ctypes.windll.user32, name)
            if read(ctypes.byref(point)):
                return (point.x, point.y), name == 'GetCursorPos'
        except (AttributeError, OSError):
            continue
    raise OSError('Không đọc được vị trí chuột trên Windows.')


def start(parent, on_done):
    """Call on the Tk thread. Return the Toplevel (or None on setup failure).

    on_done receives one dict, including on external destruction. Aim includes
    misses; mapping and hit-testing use only complete clicks on the three targets.
    No screen coordinates are retained in the result.
    """
    import tkinter as tk

    test = _PointerTest(tk, on_done)
    try:
        test.open(parent)
    except tk.TclError:
        test.finish('Không mở được cửa sổ kiểm tra chuột.')
        return None
    return test.top


class _PointerTest:
    def __init__(self, tk, on_done):
        self.tk, self.on_done = tk, on_done
        self.top = self.timer = self.focus_job = self.press_distance = None
        self.hits = self.misses = self.mismatches = self.hit_test_failures = self.fallbacks = 0
        self.max_mapping = self.max_aim = 0.0

    def open(self, parent):
        tk = self.tk
        top = self.top = tk.Toplevel(parent, bg=_BG)
        top.title('MiniSkydive  ·  Kiểm tra chuột')
        if parent.winfo_viewable():
            top.transient(parent.winfo_toplevel())
        top.resizable(False, False)
        sw, sh = top.winfo_screenwidth(), top.winfo_screenheight()
        scale = min(1.4, round(top.winfo_fpixels('1i')) / 96, (sw-32)/520, (sh-90)/405)

        def p(n):
            return max(1, round(n * scale))

        w, h = p(520), p(405)
        top.geometry(f'{w}x{h}+{(sw-w)//2}+{(sh-h)//2}')
        self.targets = [(p(x), p(y)) for x, y in _TARGETS]
        self.radius = p(23)
        self.number_font = ('Segoe UI', -p(17), 'bold')

        def label(parent, text, size=14, bold=False):
            return tk.Label(parent, text=text, bg=_PANEL if parent is footer else _BG, fg=_INK if bold else _DIM, bd=0,
                            anchor='w', justify='left',
                            font=(UI_FONT, -p(size), 'bold' if bold else 'normal'))

        footer = tk.Frame(top, bg=_PANEL, padx=p(24), pady=p(12))
        footer.pack(side='bottom', fill='x')
        tk.Frame(top, bg=_RULE, height=1).pack(side='bottom', fill='x')
        self.note = label(footer, 'Tự hủy sau 90 giây nếu không bấm.', 12)
        self.note.pack(side='left', fill='x', expand=True)
        tk.Button(footer, text='Hủy (Esc)', command=self.cancel, bg=_INK, fg=_BG, bd=0,
                  relief='flat', highlightthickness=1, highlightbackground=_PANEL, highlightcolor=_INK,
                  activebackground='#303030', activeforeground=_BG, cursor='hand2',
                  font=(UI_FONT, -p(13), 'bold'), padx=p(16), pady=p(8)).pack(side='right')

        body = tk.Frame(top, bg=_BG, padx=p(26), pady=p(16))
        body.pack(fill='both', expand=True)
        self.step = label(body, '', 13)
        self.step.pack(fill='x')
        track = tk.Frame(body, bg=_RULE, height=p(6))
        track.pack(fill='x', pady=(p(8), p(12)))
        self.progress = tk.Frame(track, bg=_GREEN)
        label(body, 'Kiểm tra chuột', 20, True).pack(fill='x')
        label(body, 'Bấm chuột trái vào từng vòng tròn và giữ yên khi bấm.', 13).pack(fill='x', pady=(p(3), p(10)))
        self.board = tk.Canvas(body, bg=_PANEL, bd=0, highlightthickness=1, highlightbackground=_RULE)
        self.board.pack(fill='both', expand=True)
        self.board.bind('<ButtonPress-1>', self.press)
        self.board.bind('<ButtonRelease-1>', self.release)
        top.bind('<Escape>', self.cancel)
        top.protocol('WM_DELETE_WINDOW', self.cancel)
        top.bind('<FocusOut>', self.focus_out)
        top.bind('<Destroy>', self.destroyed)
        self.draw()
        self.reset_timer()
        top.focus_set()

    def draw(self):
        n, total = self.hits + 1, len(self.targets)
        self.step.config(text=f'MiniSkydive · Điểm {n} / {total}')
        self.progress.place(relwidth=n/total, relheight=1)
        x, y = self.targets[self.hits]
        r = self.radius
        self.board.delete('all')
        self.board.create_oval(x-r, y-r, x+r, y+r, fill=_INK, outline='')
        self.board.create_text(x, y, text=str(n), fill=_BG, font=self.number_font)

    def press(self, event):
        self.press_distance = math.dist((event.x, event.y), self.targets[self.hits])

    def release(self, event):
        # Require both ends of a click on the same disk. Don't dismiss the
        # window while the user is still holding the button down.
        if self.on_done is None or self.press_distance is None:
            return
        # A queued release can precede the idle focus check, even on the final point.
        if self.focus_job is not None:
            self.top.after_cancel(self.focus_job)
            self.check_focus()
            if self.on_done is None:
                return
        aim = max(self.press_distance, math.dist((event.x, event.y), self.targets[self.hits]))
        self.press_distance = None
        self.max_aim = max(self.max_aim, aim)
        if aim > self.radius:
            self.misses += 1
            self.note.config(text='Bấm trượt. Hãy thử lại cùng điểm này.')
            self.reset_timer()
            return
        try:
            pos, fallback = _cursor()
            on_board = self.board.winfo_containing(*pos) is self.board
        except (OSError, KeyError, self.tk.TclError):
            self.finish('Không xác minh được vị trí chuột trên Windows.')
            return
        error = math.dist((event.x_root, event.y_root), pos)
        self.max_mapping = max(self.max_mapping, error)
        self.fallbacks += int(fallback)
        self.hit_test_failures += int(not on_board)
        mismatch = error > _TOLERANCE_PX or not on_board
        self.mismatches += int(mismatch)
        self.hits += 1
        if self.hits == len(self.targets):
            self.finish()
            return
        self.note.config(text='Tọa độ chưa khớp. Giữ yên chuột khi bấm.' if mismatch
                         else 'Đã khớp. Hãy bấm điểm tiếp theo.')
        self.draw()
        self.reset_timer()

    def reset_timer(self):
        if self.timer is not None:
            self.top.after_cancel(self.timer)
        self.timer = self.top.after(_IDLE_MS, lambda: self.finish('Đã hủy vì không có thao tác.'))

    def focus_out(self, event):
        # Focus can move between children without leaving this Toplevel.
        if self.on_done is not None and self.focus_job is None:
            self.focus_job = self.top.after_idle(self.check_focus)

    def check_focus(self):
        self.focus_job = None
        try:
            widget = self.top.focus_displayof()
            if widget is not None and widget.winfo_toplevel() is self.top:
                return
        except (KeyError, self.tk.TclError):
            pass
        self.finish('Đã hủy vì rời cửa sổ kiểm tra.')

    def cancel(self, event=None):
        self.finish('Đã hủy kiểm tra chuột.')
        return 'break'

    def destroyed(self, event):
        if event.widget is self.top:
            self.finish('Đã đóng cửa sổ kiểm tra chuột.', destroyed=True)

    def finish(self, reason='', *, destroyed=False):
        if self.on_done is None:
            return
        callback, self.on_done = self.on_done, None  # destroy can re-enter this method
        for job in (self.timer, self.focus_job):
            if job is not None:
                try:
                    self.top.after_cancel(job)
                except self.tk.TclError:
                    pass
        if self.top is not None and not destroyed:
            try:
                self.top.destroy()
            except self.tk.TclError:
                pass
        ok = not reason and self.hits == len(_TARGETS) and not self.mismatches
        if not reason:
            status = 'Khớp tọa độ' if ok else f'Không khớp {self.mismatches}/{self.hits} điểm'
            if self.hit_test_failures:
                status += f' ({self.hit_test_failures} sai vùng)'
            reason = f'{status} · lệch tối đa {self.max_mapping:.1f} px · trượt {self.misses} lần.'
            if self.fallbacks:
                reason += ' (GetCursorPos)'
        callback({'ok': ok, 'summary': reason, 'targets': len(_TARGETS), 'hits': self.hits,
                  'misses': self.misses, 'mapping_mismatches': self.mismatches,
                  'hit_test_failures': self.hit_test_failures, 'fallback_samples': self.fallbacks,
                  'max_mapping_error_px': round(self.max_mapping, 3),
                  'max_aim_error_px': round(self.max_aim, 3)})
