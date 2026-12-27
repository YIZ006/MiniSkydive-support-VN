"""Versioned MiniSkydive preflight. Only measured, explicitly accepted settings are persisted."""
from __future__ import annotations

import ctypes
import threading
import queue
import time
from . import windows_action_probe as actions_probe, windows_shell_calibration as shell_test
from .windows_distribution import DIAGNOSTICS
if DIAGNOSTICS:
    from .windows_calibration_report import export as export_report
    from . import windows_vision_preview as preview
from .actions.windows_executor import (enable_windows_dpi_awareness,
    get_windows_primary_bounds, get_windows_virtual_bounds)
from .windows_theme import (
    BG, ERROR, GREEN, GREEN_TEXT, INK, MUTED as DIM, RULE, SURFACE as PANEL, UI_FONT,
    center_window, divider, make_button, ui_scale,
)
from . import windows_calibration_grid as grid
from . import windows_hardware_probe as machine, windows_image_probe as image_probe
from . import windows_app_profiles as apps, windows_model_probe as models
from .windows_capture_probe import benchmark

LEVELS = {'quick': ('Nhanh', 9, 10), 'standard': ('Tiêu chuẩn', 25, 50), 'advanced': ('Chuyên sâu', 81, 100)}


def display():
    user = ctypes.windll.user32
    dpi = getattr(user, 'GetDpiForSystem', lambda: 96)()
    layout = grid.topology(grid.enumerate_monitors(details=False))
    return [*get_windows_primary_bounds(), *get_windows_virtual_bounds(), dpi, user.GetSystemMetrics(80), *layout]


MODES = {'standard': 'Tiêu chuẩn', 'precision': 'Chính xác', 'performance': 'Nhẹ'}


def signature(settings):
    def value(key, default, low, high):
        v = settings.get(key)
        return v if type(v) is int and low <= v <= high else default
    return {'version': 4, 'display': display(), 'edge': value('capture_max_edge', 1280, 640, 3840),
            'quality': value('capture_jpeg_quality', 60, 30, 95)}


def preset(spec, mode):
    if mode == 'precision':
        return dict(spec, edge=min(3840, max(1280, *spec['display'][2:4])), quality=85)
    if mode == 'performance':
        return dict(spec, edge=1280, quality=60)
    return dict(spec)


def capture_settings(record):
    spec = record['signature']
    return {'capture_max_edge': spec['edge'], 'capture_jpeg_quality': spec['quality']}


def targets(w, h, count=9):
    return grid.grid_points(w, h, count)


def measure(frame, bounds, count=9):
    return grid.measure_grid(frame, bounds, count)['max_error_px']


def can_use(record, current):
    return (isinstance(record, dict) and record.get('signature') == current
            and type(record.get('error')) in (int, float) and 0 <= record['error'] <= 2
            and isinstance(current, dict) and current.get('version') == 4)


def valid_profile(record, spec):
    if not can_use(record, spec) or record.get('mode') not in tuple(MODES):
        return False
    stats = record.get('stats')
    backend = record.get('backend')
    if backend not in ('mss', 'dxgi') or not isinstance(stats, dict):
        return False
    for key in ('mss', backend):
        sample = stats.get(key)
        if not isinstance(sample, dict):
            return False
        ms, error = sample.get('median_ms'), sample.get('error')
        if not (type(ms) in (int, float) and 0 <= ms < 60000 and
                type(error) in (int, float) and 0 <= error <= 2):
            return False
    if not isinstance(spec.get('display'), list) or len(spec['display']) <= 10:
        return False
    level = record.get('level')
    if level not in tuple(LEVELS):
        return False
    checks = record.get('tests')
    action = checks.get('actions') if isinstance(checks, dict) else None
    if not actions_probe.valid_actions(action, LEVELS[level][2]):
        return False
    if not isinstance(record.get('virtual'), dict) or record['virtual'].get('ok') is not True:
        return False
    measurements = record.get('measurements')
    if not isinstance(measurements, list) or not measurements:
        return False
    expected = spec['display'][10:]
    if len(measurements) != (len(expected) if level == 'advanced' else 1):
        return False
    for idx, result in enumerate(measurements):
        if not isinstance(result, dict) or not isinstance(result.get('grid'), dict):
            return False
        g = result['grid']
        if (type(result.get('error')) not in (int, float) or not 0 <= result['error'] <= 2 or
                g.get('count') != LEVELS[level][1] or g.get('passes') != 3 or
                type(g.get('max_error_px')) not in (int, float) or not 0 <= g['max_error_px'] <= 2 or
                idx >= len(expected) or result.get('bounds') != expected[idx][1:5]):
            return False
    if measurements[0].get('stats') != stats or measurements[0].get('backend') != backend:
        return False
    if 'shell' in record:
        shell = record['shell']
        if not isinstance(shell, dict) or shell.get('status') not in tuple(shell_test.STATES):
            return False
        if (shell['status'] == 'verified' or shell.get('applied')) and not shell_test.active(record):
            return False
    return True


_verified = None


def arm(spec):
    global _verified
    _verified = tuple(spec['display'])


def locked():
    return _verified == ()


def verify_display():
    if _verified == ():
        raise RuntimeError('Chưa xác minh màn hình. Mở lại Mini để thử lại trước khi bấm.')
    if _verified is not None and tuple(display()) != _verified:
        raise RuntimeError('Cấu hình màn hình đã đổi. Mở lại Mini để kiểm tra trước khi bấm.')


def details(record):
    if not DIAGNOSTICS:
        return []
    lines = []
    if record.get('hardware'):
        lines.extend(machine.format_hardware(record['hardware']))
    if record.get('monitors'):
        lines.extend(grid.format_monitors(record['monitors'], record.get('virtual')))
    for i, result in enumerate(record.get('measurements', []), 1):
        g = result['grid']
        if 'drift_note' not in g:
            lines.append(f"Màn {i} · {g['count']} điểm × {g['passes']} lượt · lệch tối đa {g['max_error_px']:.2f} px")
            continue
        lines.append(f"Màn {i} · {g['count']} điểm × 3 lượt · TB {g['mean_error_px']:.2f} px · cạnh/góc tối đa {g['edge_corner_max_error_px']:.2f} px · giữa {g['center_max_error_px']:.2f} px")
        lines.append(g['drift_note'])
        for name, row in result['stats'].items():
            lines.append(f"{name.upper()} · trung vị {row['median_ms']} ms · chậm nhất {row['max_ms']} ms · lệch tối đa {row['error']:.2f} px")
        if g.get('systematic_drift'):
            lines.append('Bản đồ (dx, dy) theo hàng, đơn vị px. Không tự bù sai số.')
            side = round(g['count'] ** .5)
            pairs = [f"({v['dx']:g},{v['dy']:g})" for v in g['vectors']]
            lines += ['  '.join(pairs[j:j+side]) for j in range(0,len(pairs),side)]
    if record.get('image'):
        lines.extend(image_probe.format_image(record['image']))
    if record.get('shell'):
        from .windows_calibration_report import _shell
        lines.extend(shell_test.describe(_shell(record['shell'])))
    for key, test in record.get('tests', {}).items():
        lines.append(test.get('summary') or ('Đạt' if test.get('ok') else 'Chưa đạt'))
        if key == 'actions' and 'rounds' in test:
            vision = test['rounds']['vision']
            if 'mean_px' in vision:
                lines.append(f"Tìm tâm trên JPEG vùng thử 1:1 · sai số trục lớn nhất: TB {vision['mean_px']:.2f} px, tối đa {vision['max_px']} px.")
            for method, row in test['rounds'].items():
                names = actions_probe.CHALLENGES if method == 'vision' else actions_probe.EXTRA
                for verb, ok in row['extras'].items():
                    lines.append(f"{actions_probe.NAMES[method]} · {names[verb]}: {'Đạt' if ok else 'Chưa đạt'}")
            lines.append('Chỉ đo thông điệp nhận tại bảng Mini. Ứng dụng khác có thể bỏ qua chuột riêng; chuột Windows chiếm con trỏ. Không tự đổi chế độ.')
        if key == 'ai':
            lines.extend(models.format_benchmark(test))
        for label, ok in test.get('extras', {}).items():
            lines.append(f"{label}: {'Đạt' if ok else 'Chưa đạt'}")
    if record.get('environment'):
        lines.extend(machine.format_environment(record['environment']))
    if record.get('apps'):
        lines.extend(apps.format_profiles(record['apps']))
    return lines


def show_details(parent, record, extra=()):
    if not DIAGNOSTICS:
        return
    import tkinter as tk
    win = tk.Toplevel(parent, bg=BG)
    win.title('MiniSkydive · Chi tiết phép đo')
    win.transient(parent)
    scale = ui_scale(win, 680, 550)
    def p(n):
        return max(1, round(n*scale))
    center_window(win, p(680), p(550), parent)
    footer = tk.Frame(win, bg=BG)
    footer.pack(side='bottom', fill='x', padx=p(20), pady=p(12))
    make_button(tk, footer, 'Xuất báo cáo', lambda: export_report(win, record), p).pack(side='left')
    if record.get('tests', {}).get('ai', {}).get('routes'):
        make_button(tk, footer, 'Xem vị trí', lambda: preview.show(win,record['tests']['ai']), p).pack(side='left',padx=p(6))
    make_button(tk, footer, 'Đóng', win.destroy, p, primary=True).pack(side='right')
    scroll = tk.Scrollbar(win)
    scroll.pack(side='right', fill='y')
    text = tk.Text(win, wrap='word', bg=BG, fg=INK, bd=0, padx=p(22), pady=p(15),
                   font=(UI_FONT, -p(14)), spacing3=p(6), yscrollcommand=scroll.set)
    text.pack(fill='both', expand=True)
    scroll.config(command=text.yview)
    text.insert('end', '\n'.join([*details(record), *extra]) or 'Chưa có số liệu.')
    text.configure(state='disabled')
    win.bind('<Escape>', lambda _: win.destroy())
    win.grab_set()
    win.focus_set()


STAGES = ('Phân tích phần cứng', 'Màn hình và DPI', 'Chất lượng ảnh', 'Hiệu chuẩn tọa độ',
          'Ba vòng trên bảng thử', 'Kiểm tra bổ sung', 'Windows và hồ sơ ứng dụng', 'Xác minh cấu hình')


class Wizard:
    def __init__(self, root, spec, save=None, profile=None):
        import tkinter as tk
        from .windows_login import brand
        self.tk, self.root, self.save = tk, root, save
        self.profile = profile or {}
        self.ai_only = False
        self.initial_spec = spec
        self.accepted = False
        self.closing = threading.Event()
        self.pending = None
        self.scale = ui_scale(root, 628, 540, max_scale=1.5)
        brand(root)
        root.title('MiniSkydive · Thiết lập' + ('' if save else ' / Demo'))
        root.configure(bg=BG)
        root.resizable(False, False)
        center_window(root, self.p(628), self.p(540))
        root.protocol('WM_DELETE_WINDOW', self.close)
        root.bind('<Escape>', lambda _: self.close())
        old = self.profile.get('calibration') or {}
        self.strict = tk.BooleanVar(master=root, value=isinstance(old, dict) and old.get('mode') == 'precision')
        self.level = old['level'] if valid_profile(old, spec) and 'level' in old else 'standard'
        self.auto = tk.BooleanVar(master=root, value=True)
        self.adapt = tk.BooleanVar(master=root, value=False)
        self.intro()

    def p(self, n):
        return max(1, round(n*self.scale))

    def text(self, parent, msg, size=14, color=INK, bold=False, **kw):
        return self.tk.Label(parent, text=msg, font=(UI_FONT, -self.p(size), 'bold' if bold else 'normal'),
            bg=parent['bg'], fg=color, bd=0, anchor='w', justify='left', **kw)

    def button(self, box, name, fn, primary=False):
        return make_button(self.tk, box, name, fn, self.p, primary=primary, highlightbackground=box['bg'])

    def check(self, box, title, variable, command=None):
        self.tk.Checkbutton(box, text=title, variable=variable, command=command, bg=BG, fg=INK,
            activebackground=BG, selectcolor=BG, font=(UI_FONT, -self.p(13)), anchor='w',
            highlightthickness=0, bd=0, wraplength=self.p(530), justify='left').pack(fill='x', pady=self.p(5))

    def close(self):
        self.closing.set()
        if hasattr(self,'ai_stop'):
            self.ai_stop.set()
        if self.pending:
            self.root.after_cancel(self.pending)
        self.root.destroy()

    def page(self, title, subtitle, fraction=0, *, can_export=False):
        tk, p = self.tk, self.p
        for child in self.root.winfo_children():
            child.destroy()
        self.footer = tk.Frame(self.root, bg=PANEL, padx=p(22), pady=p(13))
        self.footer.pack(side='bottom', fill='x')
        divider(tk, self.root, side='bottom')
        self.body = tk.Frame(self.root, bg=BG, padx=p(26), pady=p(20))
        self.body.pack(fill='both', expand=True)
        head = tk.Frame(self.body, bg=BG)
        head.pack(fill='x')
        self.text(head, 'MiniSkydive  /  Thử AI' if self.ai_only else 'MiniSkydive' if self.save else 'MiniSkydive  /  Demo', 13, DIM, True).pack(side='left')
        self.percent = self.text(head, '', 13, DIM)
        self.percent.pack(side='right')
        if can_export and DIAGNOSTICS:
            make_button(tk, head, 'Xuất báo cáo', lambda: export_report(self.root, self.record), p,
                        pady=p(2), padx=p(9)).pack(side='right', padx=p(14))
        track = tk.Frame(self.body, height=p(5), bg=RULE)
        track.pack(fill='x', pady=(p(10),p(17)))
        self.bar = tk.Frame(track, bg=GREEN)
        self.progress(fraction)
        self.text(self.body, title, 23, INK, True).pack(fill='x')
        self.text(self.body, subtitle, 13, DIM, wraplength=p(570)).pack(fill='x', pady=(p(4),p(12)))
        self.status = self.text(self.body, '', 13, DIM, wraplength=p(570))
        self.status.pack(side='bottom', fill='x')

    def progress(self, fraction):
        self.percent.configure(text=f'{int(100*fraction)}%' if fraction else 'Thiết lập')
        self.bar.place(relwidth=fraction, relheight=1)

    def row(self, label, value):
        box = self.tk.Frame(self.body, bg=BG, pady=self.p(5))
        box.pack(fill='x')
        self.text(box, label, 14, DIM).pack(side='left')
        right = self.text(box, value, 13, INK, True)
        right.pack(side='right')
        divider(self.tk, self.body)
        return right

    def foot(self, name, fn, main=False):
        btn = self.button(self.footer, name, fn, main)
        btn.pack(side='right' if main else 'left', padx=self.p(3))
        return btn

    def intro(self, level=None):
        if level:
            self.level = level
        self.spec = dict(self.initial_spec)
        self.record = {'signature': self.spec, 'level': self.level, 'tests': {}, 'measurements': []}
        label, points, count = LEVELS[self.level]
        self.points, self.count = points, count
        d = self.spec['display']
        self.page('Tối ưu hóa máy tính', 'Chọn mức kiểm tra trước khi mở Mini. Không đổi cài đặt Windows.')
        box = self.tk.Frame(self.body, bg=BG)
        box.pack(fill='x', pady=(0,self.p(12)))
        for key, (name, _, _) in LEVELS.items():
            self.button(box, name, lambda k=key: self.intro(k), key == self.level).pack(side='left', expand=True, fill='x', padx=self.p(3))
        self.row('Màn hình chính', f'{d[2]} × {d[3]} px   ·   DPI {round(d[8]*100/96)}%')
        self.row('Lưới toàn màn hình', f"{points} điểm × {d[9] if self.level == 'advanced' else 1} màn hình")
        self.row(f'Ba vòng · {count} đích/vòng', 'Ảnh → Chuột riêng → Chuột Windows (hỏi trước)')
        self.row('Thử AI', 'Không gọi API' if self.level == 'quick' or not self.save else
                 'Tùy chọn · 1 hoặc 3 lượt / model')
        self.check(self.body, f'Tự chọn ảnh theo phép đo (bỏ chọn để giữ {self.spec["edge"]} px, JPEG {self.spec["quality"]})', self.auto)
        if self.level != 'advanced':
            self.check(self.body, 'Kiểm tra vùng bấm chặt hơn (dễ dừng nhầm khi có chuyển động)', self.strict)
        if self.level != 'quick' and self.save:
            self.check(self.body, 'Đo và chỉnh thời gian chờ theo ứng dụng trong phiên (có thể chậm hơn)', self.adapt)
        note = 'Giữ cửa sổ thử ở phía trước. Ảnh chỉ ở RAM. Ảnh nét hơn có thể tăng chi phí khi dùng AI.'
        self.status.configure(text=note if self.save else 'Demo: không lưu, không gọi AI. Bảng đo sẽ phủ màn hình. Esc để dừng.')
        self.foot('Thoát', self.close)
        if not self.save:
            self.foot('Chỉ thử 3 vòng', self.mouse_demo)
            self.foot('Thử riêng vòng 3', lambda: self.mouse_demo(True))
        self.foot('Bắt đầu kiểm tra', self.start, True)

    def mouse_demo(self, physical_only=False):
        if self.save:
            return
        self.record = {'signature': self.spec, 'level': self.level, 'tests': {}, 'measurements': []}
        self.page('Thử riêng vòng 3' if physical_only else 'Thử ba vòng', 'Đây là bài thử riêng, không xác minh lưới toàn màn hình và không lưu hồ sơ.')
        def done(data):
            if self.closing.is_set():
                return
            self.record['tests']['actions'] = data
            skipped = data['rounds']['physical']['status'] == 'skipped'
            title = 'Đã bỏ qua vòng 3' if physical_only and skipped else 'Đã dừng bài thử'
            self.page('Kết quả trên bảng thử' if data['ok'] else title,
                      data['summary'] if data['cancelled'] else 'Không đo lưới màn hình, không lưu hồ sơ và không gọi AI.',
                      1 if data['ok'] else 0, can_export=True)
            for name, value in actions_probe.scores(data):
                self.row(name, value)
            self.status.config(text='Điểm chỉ áp dụng cho bảng Mini. Ứng dụng khác có thể bỏ qua sự kiện chuột riêng.')
            self.foot('Quay lại', self.intro)
            self.foot('Xem chi tiết', lambda: show_details(self.root, self.record))
            if not physical_only:
                self.foot('Thử lại', self.mouse_demo)
            self.foot('Thử riêng vòng 3', lambda: self.mouse_demo(True))
            self.foot('Đóng demo', self.close, True)
        actions_probe.start(self.root, self.count, done, quality=self.spec['quality'], physical_only=physical_only)

    def worker(self, task, done, progress=None):
        # The worker owns only data and a queue. All Tk calls stay on the main thread.
        q = queue.SimpleQueue()
        def work():
            try:
                result = task(lambda a,b: q.put(('progress', (a,b)))) if progress else task()
            except Exception:
                result = None
            q.put(('done', result))
        def poll():
            self.pending = None
            while not self.closing.is_set():
                try:
                    kind, data = q.get_nowait()
                except queue.Empty:
                    self.pending = self.root.after(35, poll)
                    break
                if kind == 'done':
                    done(data)
                    break
                progress(*data)
        threading.Thread(target=work, name='MiniPreflight', daemon=True).start()
        poll()

    def start(self):
        self.started = time.monotonic()
        self.paused = False
        self.waiting = None
        self.labels = ['Chưa đo']*len(STAGES)
        self.overview()
        self.stage(0, lambda: self.worker(lambda: machine.hardware(self.level != 'quick', self.closing), self.hardware_done))

    def overview(self):
        self.page('Đang kiểm tra máy tính', 'Tiến trình theo các bước đã xử lý, không phải thời gian còn lại.')
        self.rows = [self.row(name, value) for name, value in zip(STAGES, self.labels)]
        self.foot('Hủy', self.close)
        self.pause_button = self.foot('Tạm dừng', self.pause, True)
        self.status.configure(text='Ảnh đo không được gửi đi. Esc để thoát.')

    def pause(self):
        self.paused = not self.paused
        self.pause_button.config(text='Tiếp tục' if self.paused else 'Tạm dừng')
        self.status.configure(text='Sẽ dừng sau phép đo hiện tại.' if self.paused else 'Đang tiếp tục…')
        if not self.paused and self.waiting:
            fn, self.waiting = self.waiting, None
            fn()

    def mark(self, i, msg):
        self.labels[i] = msg
        self.rows[i].configure(text=msg, fg=GREEN_TEXT if msg == 'Xong' else INK)

    def stage(self, i, fn):
        if self.paused:
            self.waiting = lambda: self.stage(i, fn)
            return
        self.progress((3.5 if i == 3 and self.record.get('shell') else i)/8)
        self.mark(i, 'Đang đo…')
        self.pending = self.root.after(80, fn)

    def hardware_done(self, data):
        if not data:
            return self.failed('Không đọc được phần cứng hoặc không tạo được ảnh mẫu.')
        self.record['hardware'] = data
        self.mark(0, f"{data['threads']} luồng · RAM trống {data['ram_free_mb'] or '—'} MB")
        self.stage(1, lambda: self.worker(grid.enumerate_monitors, self.monitors_done))

    def monitors_done(self, monitors):
        d = self.spec['display']
        if (not monitors or len(monitors) != d[9] or grid.topology(monitors) != d[10:]
                or not monitors[0]['primary'] or d[:4] != d[10][1:5]):
            return self.failed('Không xác nhận được bố cục màn hình. Mở lại trình thiết lập.')
        virtual = grid.check_virtual_desktop_mapping(monitors, tuple(d[4:8]))
        self.record.update(monitors=monitors, virtual=virtual)
        if not virtual['ok']:
            return self.failed('Tọa độ desktop ảo vượt ngưỡng sai số.')
        self.monitors = monitors if self.level == 'advanced' else monitors[:1]
        self.mark(1, f"{len(monitors)} màn hình · DPI chính {monitors[0]['dpi_pct']}%")
        manual = None if self.auto.get() else (self.spec['edge'], self.spec['quality'])
        self.stage(2, lambda: self.worker(lambda: image_probe.evaluate(tuple(d[2:4]), self.level,
                    self.record['hardware'], self.closing, manual=manual), self.image_done))

    def image_done(self, data):
        if not data:
            return self.failed('Không đo được chất lượng ảnh. Hãy thử lại.')
        self.record['image'] = data
        if self.auto.get():
            self.spec.update(edge=data['edge'], quality=data['quality'])
        self.record['mode'] = 'precision' if self.level == 'advanced' or self.strict.get() else 'standard'
        self.mark(2, f"{self.spec['edge']} px · JPEG {self.spec['quality']}")
        if self.level == 'quick':
            return self.stage(3, self.board)
        if self.paused:
            self.waiting = self.shell_intro
        else:
            self.shell_intro()

    def shell_intro(self):
        self.page('Hiệu chuẩn nhận diện giao diện',
                  'Mini thử tối đa 3 cấu hình trên ảnh mẫu rồi kiểm chứng bằng bố cục khác. Không gọi AI hoặc bấm chuột.', .375)
        mon = self.monitors[0]
        self.row('Màn hình chính', f"{mon['width']} × {mon['height']} · {mon['dpi_pct']}%")
        self.row('Ảnh ban đầu', f"{self.spec['edge']} px · JPEG {self.spec['quality']}")
        self.text(self.body, 'Đo riêng icon Desktop, ứng dụng trên thanh tác vụ và khay hệ thống (kể cả đồng hồ). '
                  'Điểm mẫu không đảm bảo tìm đúng trên nền thật.', 14, wraplength=self.p(540)).pack(anchor='w', pady=self.p(12))
        sparse = self.tk.BooleanVar(master=self.root, value=False)
        self.check(self.body, 'Máy có ít biểu tượng (một cột hoặc chỉ 3 ứng dụng trên thanh tác vụ)', sparse)
        self.status.config(text='Ảnh nét hơn có thể tăng độ trễ và chi phí AI. Bạn chọn có áp dụng hay không trước khi kiểm tra tọa độ.')
        self.foot('Bỏ qua', lambda: self.shell_next(False))
        self.foot('Bắt đầu đo', lambda: self.shell_start(sparse.get()), True)

    def shell_start(self, sparse):
        self.page('Đang thử nhận diện', 'Chỉ dùng ảnh mẫu trên máy. Esc để thoát thiết lập.', .375)
        value = self.row('Nhận diện biểu tượng', 'Đang chuẩn bị…')
        size = tuple(self.spec['display'][2:4])
        dpi = self.monitors[0]['dpi']
        def progress(i, n):
            value.config(text='Kiểm chứng trên mẫu mới' if i == n else f'Cấu hình {i}/3')
            self.progress((3 + (i-1)/(n*2))/8)
        def done(data):
            self.record['shell'] = data or dict(status='failed', rounds=[])
            self.shell_result()
        self.worker(lambda report: shell_test.evaluate(size, dpi, self.record['image'], self.closing,
                                                      report, sparse=sparse), done, progress)

    def shell_result(self, note=''):
        data = self.record['shell']
        selected = shell_test.selection(data)
        self.page('Nhận diện · ' + shell_test.STATES[data['status']],
                  'Đúng / tổng số trên ảnh mẫu. Điểm thừa tính riêng, không bù cho điểm thiếu.', .43, can_export=True)
        for i, row in enumerate(data['rounds'] + ([data['validation']] if 'validation' in data else [])):
            label = 'Mẫu mới' if i == len(data['rounds']) else f'Lượt {i+1}'
            scores = ' · '.join(f"{n} {row[k]['hits']}/{row[k]['total']}" for n,k in
                                zip(('Desktop','App','Khay'), shell_test.GROUPS))
            self.row(f"{label} · {shell_test.NAMES[row['mode']]}", scores + f" · Dư {sum(row[k]['extra'] for k in shell_test.GROUPS)}")
        if selected:
            self.row('Đề xuất', f"{selected['edge']} px · JPEG {selected['quality']} · {shell_test.NAMES[selected['mode']]}")
            if self.save and data['review'] == 'not_run':
                self.foot('Thử màn hình thật…', self.shell_preview)
            self.foot('Giữ ban đầu', lambda: self.shell_next(False))
            self.foot('Dùng đề xuất', lambda: self.shell_next(True), True)
        else:
            self.foot('Tiếp tục', lambda: self.shell_next(False), True)
        self.status.config(text=note or ('Chưa lưu. Ảnh lớn hơn có thể tăng phí AI. Không tự bấm theo điểm dò.' if selected else
            'Giữ ảnh ban đầu, không bật bộ dò mới. Kiểm tra tọa độ và chuột vẫn bắt buộc như cũ.'))

    def shell_preview(self):
        from tkinter import messagebox
        from .windows_shell_preview import show
        if not messagebox.askokcancel('Chụp màn hình chính một lần',
                'Mini sẽ ẩn sau khi bạn đồng ý và chụp sau 4 giây. Hãy để lộ Desktop, đóng nội dung riêng tư. '
                'Ảnh có thể gồm thông báo và cửa sổ khác. Chỉ xem trong RAM, không lưu, không gửi AI, không bấm.',
                parent=self.root, default='cancel'):
            return
        def reviewed(answer):
            if answer is False:
                self.record['shell'].update(review='rejected', status='declined')
            elif answer is True:
                self.record['shell']['review'] = 'confirmed'
            self.shell_result('Bạn đã xác nhận các điểm trên ảnh.' if answer is True else
                              'Đã từ chối đề xuất, giữ ảnh ban đầu.' if answer is False else 'Chưa xác nhận màn hình thật.')
        show(self, shell_test.selection(self.record['shell']), reviewed)

    def shell_next(self, use):
        data = self.record.setdefault('shell', dict(status='skipped', rounds=[]))
        choice = shell_test.selection(data)
        if use and choice:
            data['applied'] = True
            if (choice['edge'], choice['quality']) != (self.spec['edge'], self.spec['quality']):
                self.page('Đo lại ảnh đã chọn', 'Kiểm tra độ nét trước khi đo lưới tọa độ.', .44)
                size = tuple(self.spec['display'][2:4])
                return self.worker(lambda: image_probe.evaluate(size, self.level, self.record['hardware'],
                                   self.closing, manual=(choice['edge'], choice['quality'])), self.shell_board)
        elif choice:
            data['status'] = 'declined'
        self.shell_board(self.record['image'])

    def shell_board(self, image):
        if not image:
            return self.failed('Không xác minh được cấu hình ảnh. Hãy thử lại.')
        self.record['image'] = image
        self.spec.update(edge=image['edge'], quality=image['quality'])
        self.overview()
        self.mark(2, f"{self.spec['edge']} px · JPEG {self.spec['quality']}")
        self.stage(3, self.board)

    def board(self):
        idx = len(self.record['measurements'])
        mon = self.monitors[idx]
        attempt = dict(monitor=idx+1, count=self.points, status='setup', passes=[])
        if DIAGNOSTICS:
            self.record.setdefault('grid_checks', []).append(attempt)
        bounds = tuple(mon[k] for k in ('left','top','width','height'))
        left, y0, w, h = bounds
        if display() != self.spec['display']:
            attempt['status'] = 'layout_changed'
            return self.failed('Màn hình đã thay đổi. Hãy mở lại Mini.')
        top = self.tk.Toplevel(self.root, bg=BG)
        top.overrideredirect(True)
        # Tk interprets negative geometry as distance from the right/bottom edge.
        top.geometry(f'{w}x{h}+0+0')
        canvas = self.tk.Canvas(top, bg=BG, bd=0, highlightthickness=0)
        canvas.pack(fill='both', expand=True)
        r = grid.marker_radius(w,h,self.spec['edge'],self.points)
        for x,y in targets(w,h,self.points):
            canvas.create_rectangle(x-r,y-r,x+r+1,y+r+1,fill=INK,outline='')
        hint = canvas.create_text(w//2, round(h*(.30 if self.points == 9 else .16 if self.points == 25 else .105)),
            text=f'Màn hình {idx+1} · {self.points} điểm · Esc để hủy', fill='#888888', font=(UI_FONT,-self.p(15)))
        top.bind('<Escape>', lambda _: self.close())
        top.update_idletasks()
        if left or y0:
            user = ctypes.WinDLL('user32')
            user.GetAncestor.restype = ctypes.c_void_p
            handle = user.GetAncestor(ctypes.c_void_p(top.winfo_id()), 2)
            if not handle or not user.SetWindowPos(ctypes.c_void_p(handle), None, left,y0,w,h,0x0040):
                top.destroy()
                return self.failed('Không đặt được bảng lên màn hình phụ. Thử mức Tiêu chuẩn.')
        top.lift()
        top.focus_set()
        lost = threading.Event()
        top.bind('<FocusOut>', lambda _: lost.set())
        def valid():
            return (not lost.is_set() and top.focus_displayof() == top and display() == self.spec['display']
                    and (canvas.winfo_rootx(),canvas.winfo_rooty(),canvas.winfo_width(),canvas.winfo_height()) == bounds)
        def done(result):
            good = valid()
            attempt['status'] = ('focus_or_layout' if not good else 'pass' if result else 'failed')
            top.destroy()
            if not good or not result:
                return self.failed(f'Màn {idx+1}: không xác minh đủ {self.points} điểm × 3 lượt trong 2 px. Bỏ lớp phủ, giữ tiêu điểm hoặc thử ảnh nét hơn.')
            self.record['measurements'].append(dict(result, bounds=list(bounds)))
            if not idx:
                self.record.update({key: result[key] for key in ('backend','stats','error')})
            if idx+1 < len(self.monitors):
                self.pending = self.root.after(120, self.board)
                return
            self.mark(3, f'{self.points} điểm × {idx+1} màn hình')
            self.stage(4, self.actions)
        def progress(i, n):
            share = (idx+i/n)/len(self.monitors)
            self.progress((3.5+share/2 if self.record.get('shell') else 3+share)/8)
            canvas.itemconfigure(hint, text=f'Màn {idx+1} · {self.points} điểm · lượt {i}/{n} · Esc để hủy')
        def capture():
            if not valid():
                return done(None)
            self.worker(lambda report: benchmark(self.spec, lambda f,b: grid.measure_grid(f,b,self.points),
                            lost, monitor=bounds, progress=report, diagnostics=attempt['passes'] if DIAGNOSTICS else None), done, progress)
        top.bind('<Destroy>', lambda _: lost.set())
        self.pending = self.root.after(420, capture)

    def actions(self):
        def done(data):
            if self.closing.is_set():
                return
            self.record['tests']['actions'] = data
            if not data['ok']:
                return self.failed(data['summary'] + ' Chưa xác minh đủ thao tác.', retry=self.retry_actions)
            self.mark(4, '2/3 · bỏ qua chuột Windows' if data['rounds']['physical']['status'] == 'skipped' else '3/3 vòng')
            self.stage(5, self.options)
        def progress(i, n):
            self.mark(4, f'Vòng {(i-1)//self.count+1} · {(i-1)%self.count+1}/{self.count}')
            self.progress((4+i/n)/8)
        actions_probe.start(self.root, self.count, done, progress, quality=self.spec['quality'])

    def retry_actions(self):
        self.overview()
        self.paused = False
        self.stage(4, self.actions)

    def options(self, message=''):
        self.page('Kiểm tra bổ sung', 'Có thể bỏ qua. Các phép thử này không xác nhận khả năng điều khiển ứng dụng khác.', .69, can_export=True)
        routes = models.targets(self.profile) if self.save and self.level != 'quick' else []
        for key, title, fn in [('pointer','Thủ công · bạn tự bấm 3 điểm',self.pointer),
                               ('uia','UI Automation · chỉ cửa sổ Mini',self.uia),
                               ('ai','So sánh AI bằng ảnh mẫu',lambda: self.model(routes))]:
            box = self.tk.Frame(self.body, bg=BG, pady=self.p(7))
            box.pack(fill='x')
            self.text(box,title,14).pack(side='left')
            result = self.record['tests'].get(key)
            if key == 'ai' and not routes:
                reason = 'Tắt trong demo' if not self.save else 'Tắt ở mức Nhanh' if self.level == 'quick' else 'Chưa có cấu hình phù hợp'
                self.text(box,reason,13,DIM).pack(side='right')
            else:
                self.button(box, 'Thử lại' if result else 'Thử',fn).pack(side='right')
                if result:
                    self.text(box,'Đạt' if result['ok'] else 'Chưa đạt',13,GREEN_TEXT if result['ok'] else ERROR).pack(side='right',padx=self.p(12))
            divider(self.tk,self.body)
        self.status.config(text=message or 'Không gửi màn hình cho AI khi hiệu chuẩn. Mỗi yêu cầu thử có thể tính phí.')
        self.foot('Đo lại 3 vòng',self.retry_actions)
        if DIAGNOSTICS:
            self.foot('Xem chi tiết',lambda: show_details(self.root,self.record))
        self.foot('Xác minh',self.verify,True)

    def complete(self,key,data):
        if self.closing.is_set():
            return
        result = data or {'ok':False,'summary':'Không chạy được bài thử.'}
        if key == 'ai' and not DIAGNOSTICS:
            result = {'ok': result['ok'], 'summary': result['summary']}
        self.record['tests'][key] = result
        self.options(result['summary'])

    def pointer(self):
        from .windows_pointer_test import start
        self.page('Thử ngắm thủ công','Chỉ bấm trong cửa sổ thử. Esc để hủy bài thử.',.69)
        start(self.root,lambda data: self.complete('pointer',data))

    def uia(self):
        from .windows_uia_probe import probe
        self.page('Kiểm tra giao diện','Đang đọc khả năng truy cập cửa sổ Mini…',.69)
        hwnd = self.root.winfo_id()
        self.worker(lambda: probe(hwnd),lambda data: self.complete('uia',data))

    def vision_only(self):
        if not DIAGNOSTICS:
            return
        self.ai_only = True
        self.root.title('MiniSkydive · Thử riêng AI')
        self.record = {'tests': {}, 'scope': 'ai_only'}
        self.model(models.targets(self.profile))

    def ai_result(self, data):
        if not self.ai_only:
            return self.complete('ai', data)
        if not data:
            self.page('Không đo được AI', 'Cấu hình có thể đã thay đổi. Không có điểm để xuất.')
        else:
            self.record['tests']['ai'] = data
            self.page('Kết quả thử AI' if not data['cancelled'] else 'Đã dừng thử AI',
                      data['summary'] + ' · Không thay đổi cấu hình Mini.', 1, can_export=True)
            for row in data['routes'].values():
                label = row['label'].split(' · ')[0]
                status = f"{row['passed']}/{row['attempts']} đạt" if row['valid'] else 'Chưa chấm được'
                self.row(label, status)
                self.text(self.body, models.vision.describe(row['trials'][-1]), 12, DIM,
                          wraplength=self.p(550)).pack(anchor='w')
            self.status.config(text='Mỗi dòng mô tả lượt cuối. Xem chi tiết từng lượt hoặc xuất JSON trước khi thử lại. Không lưu vào hồ sơ.')
            self.foot('Xem chi tiết', lambda: show_details(self.root, self.record))
            if any(row['valid'] for row in data['routes'].values()):
                self.foot('Xem vị trí', lambda: preview.show(self.root, data))
        self.foot('Thử lại', self.vision_only)
        self.foot('Đóng', self.close, True)

    def model(self, routes):
        from tkinter import messagebox
        self.page('Thử thị giác AI', 'Chỉ gửi PNG tạo sẵn. Không gửi màn hình, không bấm chuột, không tự chuyển dịch vụ.',
                  0 if self.ai_only else .69)
        if DIAGNOSTICS:
            self.foot('Xem ảnh mẫu', lambda: preview.show(self.root))
        if not routes:
            self.text(self.body, 'Không tìm thấy dịch vụ phù hợp trong hồ sơ Windows. Kiểm tra khóa AI trong Mini rồi mở lại bài thử.',
                      wraplength=self.p(535)).pack(anchor='w')
            self.foot('Đóng', self.close)
            return
        checks = {key: self.tk.BooleanVar(master=self.root) for key,_ in routes}
        for key,label in routes:
            self.check(self.body, label, checks[key])
        plan = self.tk.StringVar(master=self.root, value='single' if self.ai_only or self.level != 'advanced' else 'repeat')
        choices = [('single','1 lượt'), ('repeat','Lặp 3 lượt'), ('sizes','3 độ phân giải'), ('layouts','3 bố cục')]
        box = self.tk.Frame(self.body, bg=BG)
        box.pack(fill='x', pady=self.p(7))
        for value, label in choices:
            self.tk.Radiobutton(box, variable=plan, value=value, text=label, bg=BG, activebackground=BG,
                                font=(UI_FONT,-self.p(13))).pack(side='left', padx=self.p(5))
        self.text(self.body, 'Lặp: 768×432. So sánh: 768×432, 1280×720, 1920×1080. Ba bố cục: ảnh gốc, đổi bên, nút nhỏ ở 1280×720. Ảnh lớn có thể tốn thêm phí.',
                  13, DIM, wraplength=self.p(545)).pack(anchor='w')
        self.status.config(text='Chờ đọc: Gemini 30 giây, dịch vụ khác 15 giây. Mạng chậm có thể hết giờ. Chưa gửi yêu cầu.')
        self.ai_stop = threading.Event()
        def run_selected():
            ids = [k for k,_ in routes if checks[k].get()]
            if not ids:
                self.status.config(text='Hãy chọn ít nhất một dịch vụ.')
                return
            mode = plan.get()
            repeats = 1 if mode == 'single' else 3
            compare = mode == 'sizes'
            total = len(ids)*repeats
            names = '\n'.join(name for k,name in routes if k in ids)
            layouts = mode == 'layouts'
            sizes = '1280×720 × 3 bố cục' if layouts else '768 / 1280 / 1920 px' if compare else f'768 px × {repeats}'
            if not messagebox.askokcancel('Xác nhận gửi ảnh mẫu',
                    f'{names}\n\nPNG {sizes} · tối đa {total} yêu cầu có thể tính phí. Ảnh lớn có thể tốn thêm quota. '
                    'Không gửi màn hình, không thực thi kết quả. Dừng không thu hồi yêu cầu đã gửi.', parent=self.root, default='cancel'):
                return
            self.page('Đang thử AI', f'Tối đa {total} yêu cầu. Hết giờ hoặc lỗi mạng sẽ bỏ các lượt còn lại của dịch vụ đó.', 0)
            self.status.config(text='Đang chờ lượt đầu…')
            self.foot('Dừng sau lượt này', self.ai_stop.set)
            def progress(i, n):
                self.progress(i/n)
                self.status.config(text=f'Đã xử lý {i} / tối đa {n} lượt')
            self.worker(lambda report: models.benchmark(self.profile, ids, repeats, self.ai_stop, report, compare=compare, layouts=layouts),
                        self.ai_result, progress)
        self.foot('Đóng' if self.ai_only else 'Quay lại', self.close if self.ai_only else self.options)
        self.foot('Thử lựa chọn', run_selected, True)

    def verify(self):
        self.labels[5] = 'Đã thử' if len(self.record['tests']) > 1 else 'Bỏ qua'
        self.overview()
        def collect():
            return (machine.environment() if self.level != 'quick' else {}, apps.build_profiles(self.level))
        def done(data):
            if not data:
                return self.failed('Không kiểm tra được môi trường. Thử mức Nhanh.')
            self.record.update(environment=data[0], apps=data[1], adaptive=self.level != 'quick' and self.adapt.get(),
                               measured_at=int(time.time()), duration_s=round(time.monotonic()-self.started,1))
            self.mark(6, 'Xong' if self.level != 'quick' else 'Bỏ qua')
            self.stage(7,self.results)
        self.stage(6,lambda: self.worker(collect,done))

    def current(self):
        return valid_profile(self.record, dict(self.spec,display=display()))

    def results(self):
        if not self.current():
            return self.failed('Hồ sơ không khớp màn hình hiện tại. Hãy mở lại Mini.')
        rec = self.record
        g = rec['measurements'][0]['grid']
        action = rec['tests']['actions']
        backend = rec['backend']
        failed = sum(not t['ok'] for t in rec['tests'].values())
        self.page('Kết quả kiểm tra' if failed else 'Đã xác minh cấu hình Mini',
                  f"{LEVELS[self.level][0]} · {rec['duration_s']} giây gồm cả lúc chờ · Không thay đổi Windows.",1, can_export=True)
        self.row('Tọa độ đã kiểm tra', f"{self.points} điểm × {len(rec['measurements'])} màn hình × 3 lượt")
        self.row('Sai số màn hình chính',f"TB {g['mean_error_px']:.2f} px · tối đa {rec['error']:.2f} px")
        self.row('Chụp và nén ảnh tĩnh',f"{'DXGI' if backend == 'dxgi' else 'MSS/GDI'} · {rec['stats'][backend]['median_ms']} ms")
        for name, score in actions_probe.scores(action):
            self.row(name, score)
        shell_info = ' · ' + shell_test.STATES[rec['shell']['status']] if rec.get('shell') else ''
        self.row('Ảnh dùng khi mở Mini', f"{self.spec['edge']} px · JPEG {self.spec['quality']}" + shell_info)
        ai = rec['tests'].get('ai')
        self.row('Kiểm tra AI', ai['summary'] if ai else 'Không chạy')
        note = f'{failed} bài bổ sung chưa đạt. ' if failed else ''
        if ai and not ai.get('ok'):
            self.status.config(text='AI chưa đạt bài thử. Vị trí dự đoán có thể sai dù chuột đã hiệu chuẩn. Hãy kiểm tra trước khi cho phép thao tác.', fg=ERROR)
        else:
            self.status.config(text=note+('Ưu tiên chuột riêng để không chiếm con trỏ. Ứng dụng khác có thể bỏ qua. Không tự đổi chế độ.' if self.save else 'Demo: không lưu hồ sơ, không gọi AI, không mở trợ lý.'))
        self.foot('Làm lại',self.intro)
        if DIAGNOSTICS:
            self.foot('Xem chi tiết',lambda: show_details(self.root,rec))
        self.foot('Quay lại', self.options)
        self.foot('Lưu và mở Mini' if self.save else 'Đóng demo', self.accept,True)

    def accept(self):
        if not self.current():
            return self.failed('Màn hình đã thay đổi. Hãy mở lại Mini.')
        if self.save:
            try:
                self.save(self.record)
            except (ValueError, OSError):
                self.status.config(text='Không lưu được hồ sơ hoặc hồ sơ đã thay đổi. Mở lại Mini để kiểm tra.',fg=ERROR)
                return
        self.accepted = True
        self.close()

    def failed(self, msg, retry=None):
        self.page('Chưa xác minh được cấu hình', msg, can_export=True)
        self.status.config(text='Không lưu kết quả chưa đạt. Mở với khóa click vẫn cho phép bàn phím và các lệnh khác.' if self.save else 'Demo không lưu kết quả.')
        self.foot('Thoát', self.close)
        if self.save:
            self.foot('Mở • khóa click', self.limited)
        if not self.save and not retry:
            self.foot('Chỉ thử 3 vòng', self.mouse_demo)
        if not retry and self.record.get('image') and not self.record['tests'].get('actions'):
            self.foot('Ảnh nét hơn', self.retry_sharp)
        self.foot('Thử lại', retry or self.intro, True)
        if retry:
            self.foot('Đổi mức',self.intro)

    def retry_sharp(self):
        # Requires a fresh measurement of every display and every action, never reuse failed samples.
        self.intro()
        self.spec = preset(self.spec, 'precision')
        self.record['signature'] = self.spec
        self.auto.set(False)
        self.start()

    def limited(self):
        from tkinter import messagebox
        if messagebox.askokcancel('Chưa hiệu chuẩn','Khóa click và kéo trong phiên này. Bàn phím và lệnh khác vẫn hoạt động. Không lưu kết quả. Tiếp tục?',parent=self.root,default='cancel'):
            arm({'display':[]})
            self.accepted = True
            self.close()


def run_vision_test(profile):
    import tkinter as tk
    root = tk.Tk()
    wizard = Wizard(root, signature({}), profile=profile)
    wizard.vision_only()
    root.mainloop()


def run(spec, save=None, profile=None):
    import tkinter as tk
    root = tk.Tk()
    wizard = Wizard(root, spec, save, profile)
    root.mainloop()
    return wizard.accepted


if __name__ == '__main__':
    enable_windows_dpi_awareness()
    run(signature({}))
