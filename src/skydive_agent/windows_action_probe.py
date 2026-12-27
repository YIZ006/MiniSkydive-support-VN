"""Measure vision and actual Win32 receipt separately. Physical mode is opt-in."""
from __future__ import annotations

import io
import random
import time

import numpy as np
from PIL import Image

from .actions.windows_executor import map_windows_coords
from .windows_calibration_grid import capture_monitor_frame
from .windows_mouse_probe import EXTRA
from .windows_distribution import DIAGNOSTICS
from .windows_theme import BG, INK, GREEN, MUTED, RULE, UI_FONT, make_button, ui_scale, center_window


def locate(frame, bounds, radius):
    """Find a single dark square on the encoded board. Reject partial or ambiguous targets."""
    with Image.open(io.BytesIO(frame.jpeg_bytes)) as image:
        if image.size != (frame.width, frame.height):
            return None
        dark = np.asarray(image.convert('L')) < 90
    # Sparse dark pixels elsewhere (e.g. a resize grip) must not enlarge the
    # target's bounding box. Multiple full-size squares must still fail closed.
    dense_rows = dark.sum(axis=1) >= 2*radius-2
    dense_cols = dark.sum(axis=0) >= 2*radius-2
    ys, xs = np.nonzero(dark & dense_rows[:,None] & dense_cols[None,:])
    if not len(xs):
        return None
    w, h = int(np.ptp(xs))+1, int(np.ptp(ys))+1
    if abs(w - 2*radius) > 2 or abs(h - 2*radius) > 2 or len(xs) < .94*w*h:
        return None
    if np.count_nonzero(dark) - len(xs) >= max(40, radius*radius):
        return None
    # At native size the measured half-open rectangle center is already in
    # physical pixels. A second (width - 1) projection shifts the lower half.
    if (frame.width, frame.height) == tuple(bounds[2:]):
        return bounds[0]+round(float(xs.mean())+.5), bounds[1]+round(float(ys.mean())+.5)
    return map_windows_coords(xs.mean()+.5, ys.mean()+.5, frame=frame, primary_bounds=bounds)


NAMES = {'vision': 'Nhận diện ảnh', 'private': 'Chuột riêng Mini', 'physical': 'Chuột Windows'}
CHALLENGES = {'moved': 'Nhận ra đích đã di chuyển', 'covered': 'Từ chối đích bị che'}


def empty_rounds():
    return {key: dict(status='pending', hits=0, attempts=0, extras={}) for key in NAMES}


def valid_actions(data, count):
    if (not isinstance(data, dict) or data.get('ok') is not True or data.get('cancelled') is not False
            or type(data.get('total')) is not int or data['total'] != count
            or not isinstance(data.get('rounds'), dict) or set(data['rounds']) != set(NAMES)):
        return False
    for key in NAMES:
        row = data['rounds'].get(key)
        if not isinstance(row, dict) or not isinstance(row.get('extras'), dict):
            return False
        if (key == 'physical' and type(row.get('hits')) is int and type(row.get('attempts')) is int
                and row == dict(status='skipped', hits=0, attempts=0, extras={})):
            continue
        if (row.get('status') != 'passed' or any(type(row.get(k)) is not int or row[k] != count
                                                for k in ('attempts', 'hits'))):
            return False
        required = CHALLENGES if key == 'vision' else EXTRA
        if set(row['extras']) != (set(required) if count == 100 else set()) or any(v is not True for v in row['extras'].values()):
            return False
        if key == 'vision' and any(type(row.get(k)) not in (float, int) or not 0 <= row[k] <= 2
                                   for k in ('mean_px', 'max_px')):
            return False
    return True


def scores(data):
    for key, name in NAMES.items():
        row = data['rounds'][key]
        if row['status'] == 'skipped':
            yield name, 'Bỏ qua · chưa đo'
        elif row['status'] == 'pending':
            yield name, 'Chưa đo'
        else:
            extra = row['extras']
            text = f"{row['hits']}/{row['attempts']} đích"
            if extra:
                text += f' · {sum(extra.values())}/{len(extra)} bài phụ'
            if row['status'] != 'passed':
                text += ' · chưa đạt'
            yield name, text


def ask_physical(board, count, p, decide):
    """Show the consent controls inside the existing window; do not change native focus."""
    import tkinter as tk
    panel = tk.Frame(board, bg=BG)
    panel.place(x=0, y=0, relwidth=1, relheight=1)
    text = (f'Mini sẽ di chuyển con trỏ Windows và bấm thật {count} đích' +
            (', thử bấm đúp, chuột phải, kéo và cuộn' if count == 100 else '') +
            '.\n\nSau khi xác nhận, thả tay để bắt đầu đếm ngược 3 giây. Esc để dừng. '
            'Con trỏ ở lại vị trí cuối. Đổi cửa sổ đúng lúc bấm vẫn có thể gây bấm nhầm.')
    tk.Label(panel, text=text, bg=BG, fg=INK, font=(UI_FONT, -p(14)), justify='left',
             wraplength=p(490)).pack(expand=True, padx=p(14))
    buttons = tk.Frame(panel, bg=BG)
    buttons.pack(pady=p(16))
    def choose(allow):
        panel.destroy()
        decide(allow)
    skip = make_button(tk, buttons, 'Bỏ qua', lambda: choose(False), p)
    skip.pack(side='left', padx=p(8))
    make_button(tk, buttons, 'Cho phép di chuột thật', lambda: choose(True), p, primary=True).pack(side='left')
    skip.focus_set()


def start(parent, count, on_done, on_progress=None, *, quality=75, physical_only=False):
    import tkinter as tk
    from .windows_mouse_probe import BoardExecutor, QuietStart, Receiver, distance, received
    from .windows_calibration import display
    if count not in (10, 50, 100):
        raise ValueError('Số mục tiêu không hợp lệ.')
    top = tk.Toplevel(parent, bg=BG)
    top.title('MiniSkydive · Bảng thử chuột')
    top.transient(parent)
    top.resizable(False, False)
    scale = ui_scale(top, 590, 420)
    def p(n):
        return max(1, round(n*scale))
    center_window(top, p(590), p(420), parent)
    label = tk.Label(top, bg=BG, fg=INK, anchor='w', font=(UI_FONT, -p(16), 'bold'))
    label.pack(fill='x', padx=p(22), pady=p(12))
    track = tk.Frame(top, bg=RULE, height=p(5))
    track.pack(fill='x', padx=p(22))
    bar = tk.Frame(track, bg=GREEN)
    foot = tk.Frame(top, bg=BG)
    foot.pack(fill='x', side='bottom', padx=p(22), pady=p(12))
    hint = tk.Label(foot, text='Chỉ trong Mini · Esc để dừng', bg=BG, fg=MUTED, font=(UI_FONT, -p(13)))
    hint.pack(side='left')
    board = tk.Canvas(top, bg='#f7f7f7', bd=0, highlightthickness=0)
    board.pack(fill='both', expand=True, padx=p(22), pady=p(12))
    rounds = empty_rounds()
    key = 'physical' if physical_only else 'vision'
    phase = 'mở bảng'
    job = receiver = executor = bounds = layout = None
    finished = paused = asking = False
    targets, errors, samples = [], [], []
    started = time.monotonic()
    sample = None
    index = 0
    rng = random.Random()

    def finish(reason=''):
        nonlocal finished
        if finished:
            return
        finished = True
        if job:
            top.after_cancel(job)
        if receiver:
            receiver.stopped = True
            receiver.active = receiver.physical = False
        if reason:
            rounds[key]['status'] = 'stopped'
        top.destroy()
        result = dict(rounds=rounds, total=count, ok=not reason, cancelled=bool(reason),
                      samples=samples, board_bounds=bounds, jpeg_quality=quality,
                      duration_ms=round(1000*(time.monotonic()-started)))
        if reason and DIAGNOSTICS:
            from .windows_calibration_report import stop_code
            result.update(stop_phase=phase, stop_code=stop_code(reason), stop_round=key)
        if physical_only:
            # Standalone diagnostic results are never eligible for saved calibration.
            result['diagnostic'] = True
            result['ok'] = not reason and rounds[key]['status'] == 'passed'
        else:
            result['ok'] = valid_actions(result, count)
        where = f' · {phase}' if key == 'physical' else ''
        result['summary'] = (f"{NAMES[key]}{where} · {rounds[key]['hits']}/{count}. {reason}" if reason else
                             'Bảng thử Mini · ' + ' · '.join(f'{name}: {value}' for name, value in scores(result)))
        on_done(result)

    def cancel(event=None):
        finish('Đã dừng phép đo.')
        return 'break'

    def focused():
        try:
            return top.focus_displayof().winfo_toplevel() == top
        except (AttributeError, KeyError, tk.TclError):
            return False

    def schedule(ms, callback):
        nonlocal job
        def step():
            nonlocal job
            job = None
            if finished:
                return
            try:
                if not focused():
                    return finish('Cửa sổ mất tiêu điểm.')
                callback()
            except RuntimeError as exc:
                finish(str(exc))
            except Exception as exc:
                finish(f'Không xác minh được ảnh hoặc sự kiện Windows ({type(exc).__name__}).')
        job = top.after(ms, step)

    def toggle():
        nonlocal paused
        if key == 'physical' or asking or finished:
            return
        paused = not paused
        pause.configure(text='Tiếp tục' if paused else 'Tạm dừng')
        if not paused and not job:
            schedule(50, draw)

    def begin():
        nonlocal receiver, executor, bounds, layout
        left, y, w, h = bounds = board.winfo_rootx(), board.winfo_rooty(), board.winfo_width(), board.winfo_height()
        layout = display()
        x0, y0, pw, ph = layout[:4]
        if w < 180 or h < 100 or not (x0 <= left <= x0+pw-w and y0 <= y <= y0+ph-h):
            return finish('Đặt toàn bộ bảng thử trên màn hình chính.')
        receiver = Receiver(board, bounds)
        executor = BoardExecutor(receiver)
        while len(targets) < count:
            pt = rng.randint(25,w-25), rng.randint(25,h-25)
            if len(targets) == count-1 and distance(pt, (w//4, h//2)) <= 35:
                continue
            if not targets or distance(pt, targets[-1][:2]) > 35:
                targets.append((*pt, rng.choice((10, 13, 16))))
        if physical_only:
            return offer_physical()
        draw()

    def offer_physical():
        nonlocal asking, phase
        asking = True
        phase = 'xác nhận'
        label.configure(text='Vòng 3 · Cho phép Mini dùng chuột Windows?')
        pause.configure(state='disabled')
        board.delete('all')
        ask_physical(board, count, p, decide)

    def decide(allow):
        nonlocal asking, phase
        if finished or not asking:
            return
        asking = False
        if allow is not True:
            rounds['physical']['status'] = 'skipped'
            return finish()
        phase = 'chờ thả chuột'
        board.focus_set()
        label.configure(text='Thả chuột và bàn phím để bắt đầu đếm ngược…')
        wait = QuietStart()
        center = bounds[0]+bounds[2]//2, bounds[1]+bounds[3]//2
        def ready():
            if not wait.ready(receiver, center):
                return schedule(50, ready)
            executor.consent()
            hint.configure(text='Đang dùng chuột Windows · Esc dừng')
            countdown(3)
        schedule(50, ready)

    def countdown(n):
        nonlocal phase
        phase = 'đếm ngược'
        executor.guard((bounds[0]+bounds[2]//2, bounds[1]+bounds[3]//2))
        if n == 0:
            return draw()
        label.configure(text=f'3/3 · Chuột Windows bắt đầu sau {n} giây · Esc để dừng')
        schedule(1000, lambda: countdown(n-1))

    def advance():
        nonlocal index, key
        row = rounds[key]
        if row['hits'] != count or not all(row['extras'].values()):
            return finish('Có đích hoặc thao tác chưa đạt.')
        row['status'] = 'passed'
        index = 0
        if key == 'vision':
            row.update(mean_px=round(sum(errors)/count, 3), max_px=max(errors))
            key = 'private'
            return draw()
        if key == 'physical':
            return finish()
        key = 'physical'
        offer_physical()

    def draw():
        if paused or finished:
            return
        row = rounds[key]
        row['status'] = 'running'
        extras = CHALLENGES if key == 'vision' else EXTRA
        if index >= count and (count != 100 or index == count+len(extras)):
            return advance()
        _, _, w, h = bounds
        verb = 'click'
        if index < count:
            x, y, radius = targets[index]
            title = f'{index+1} / {count}'
        else:
            verb = list(extras)[index-count]
            x, y, radius = (3*w//4 if verb in ('moved','right_click') else w//4), h//2, 15
            if verb == 'moved' and targets[-1][0] >= w//2:
                x = w//4
            title = extras[verb]
        label.configure(text=f'{list(NAMES).index(key)+1}/3 · {NAMES[key]} · {title}')
        board.delete('all')
        board.create_rectangle(x-radius,y-radius,x+radius,y+radius,fill=INK,outline='',tags='target')
        if verb == 'covered':
            board.create_rectangle(x,y-radius-1,x+radius+1,y+radius+1,fill='#f7f7f7',outline='')
        if verb == 'drag':
            board.create_rectangle(3*w//4-15,y-15,3*w//4+15,y+15,outline=GREEN,width=2)
        schedule(70 if key == 'physical' else 42, lambda: observe(verb, x, y, radius))

    def complete(verb, ok):
        nonlocal index
        sample['ok'] = ok
        row = rounds[key]
        if verb == 'click':
            row['hits'] += int(ok)
        else:
            row['extras'][verb] = ok
        if not ok:
            return finish('Không nhận đủ nhấn/thả đúng vị trí.' if verb == 'click' else 'Chưa đạt: '+(CHALLENGES | EXTRA)[verb])
        index += 1
        progress = list(NAMES).index(key)*count + min(index, count)
        bar.place(relwidth=min(index, count)/count if physical_only else progress/(3*count), relheight=1)
        if on_progress:
            on_progress(progress, 3*count)
        if key != 'vision':
            board.itemconfigure('target', fill=GREEN)
            schedule(22, draw)
        else:
            draw()

    def observe(verb, x, y, radius):
        nonlocal phase, sample
        phase = 'đọc đích'
        if paused:
            return
        left, top_y, w, h = bounds
        expected = left+x, top_y+y
        sample = dict(round=key, index=index+1, verb=verb, expected=expected, radius_px=radius, ok=None)
        if DIAGNOSTICS:
            samples.append(sample)
        executor.guard(expected)
        if layout != display():
            return finish('Bố cục màn hình đã thay đổi.')
        before = time.perf_counter()
        frame = capture_monitor_frame(bounds, max(w,h), quality)
        captured = time.perf_counter()
        point = locate(frame, bounds, radius)
        sample.update(capture_ms=round((captured-before)*1000, 2), jpeg_bytes=len(frame.jpeg_bytes),
                      locate_ms=round((time.perf_counter()-captured)*1000, 3), located=point,
                      locate_error_px=distance(point, expected) if point else None)
        executor.guard(expected)
        if verb == 'covered':
            return complete(verb, point is None)
        if verb == 'click':
            rounds[key]['attempts'] += 1
        if point is None or distance(point, expected) > 2:
            return finish('Không thấy đích hoặc sai số vượt 2 px. Chưa gửi lệnh.')
        if key == 'vision':
            if verb == 'moved':
                old_x, old_y, _ = targets[-1]
                return complete(verb, distance(point, (left+old_x, top_y+old_y)) > 30)
            errors.append(distance(point, expected))
            return complete(verb, True)
        end = (left+3*w//4, top_y+y) if verb == 'drag' else None
        phase = 'gửi lệnh'
        sample.update(requested=point, end=end)
        sent_at = time.perf_counter()
        try:
            executor.run(verb, point, end)
        finally:
            dispatched = time.perf_counter()
            sample['dispatch_ms'] = round((dispatched-sent_at)*1000, 3)
        phase = 'chờ sự kiện tại đích'
        deadline = time.monotonic()+.65
        def acknowledge():
            events = receiver.events
            sample.update(event_count=len(events), check_ms=round((time.perf_counter()-dispatched)*1000, 2))
            if events:
                sample.update(first_received=events[0][1], last_received=events[-1][1],
                              first_error_px=distance(events[0][1], expected),
                              last_error_px=distance(events[-1][1], end or expected))
            executor.guard(end or point)
            ok = received(events, verb, expected, end)
            if not ok and time.monotonic() < deadline:
                return schedule(15, acknowledge)
            receiver.active = False
            complete(verb, ok)
        schedule(24, acknowledge)

    make_button(tk, foot, 'Dừng', cancel, p).pack(side='right')
    pause = make_button(tk, foot, 'Tạm dừng', toggle, p)
    pause.pack(side='right', padx=p(8))
    top.bind('<Escape>', cancel)
    top.bind('<KeyPress>', lambda event: None if asking else cancel())
    top.bind('<FocusOut>', lambda _: not finished and top.after_idle(
        lambda: not finished and not focused() and finish('Bảng thử mất tiêu điểm.')))
    top.protocol('WM_DELETE_WINDOW', cancel)
    board.focus_set()
    schedule(300, begin)
    return top
