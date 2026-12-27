"""Explicit user actions only. No settings are touched at startup or by the wizard."""
from __future__ import annotations

import ctypes


_BACKUP = 'mini_animation_restore'


def animations():
    flag = ctypes.c_int()
    if not ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(flag), 0):
        raise OSError('Không đọc được hiệu ứng Windows.')
    return bool(flag.value)


def _set_animations(enabled):
    # SPI_SETCLIENTAREAANIMATION; write this user's preference and notify applications.
    if not ctypes.windll.user32.SystemParametersInfoW(0x1043, 0, ctypes.c_void_p(int(enabled)), 3):
        raise OSError('Windows không áp dụng thay đổi.')
    if animations() != enabled:
        raise OSError('Không xác minh được thay đổi.')


def change(restore, save):
    # Never enable animation for someone who turned it off before starting Mini.
    current = animations()
    if restore:
        if not current:
            _set_animations(True)
        save({_BACKUP: False})
    elif current:
        save({_BACKUP: True})
        _set_animations(False)


def show(parent, record, load, save, *, timing=None, restore=None):
    import tkinter as tk
    from tkinter import messagebox
    from .windows_calibration import MODES, LEVELS, show_details
    from .windows_distribution import DIAGNOSTICS
    from .windows_login import brand
    from .windows_theme import (
        BG, ERROR, GREEN_TEXT, INK, MONO_FONT, MUTED, RULE, SURFACE, UI_FONT,
        center_window, divider, make_button, set_button_enabled, ui_scale,
    )

    top = tk.Toplevel(parent, bg=BG)
    top.withdraw()
    brand(top)
    top.title('MiniSkydive · Hiệu chuẩn')
    top.transient(parent)
    top.resizable(False, False)
    factor = ui_scale(top, 570, 595, max_scale=1.45)

    def px(v):
        return max(1, round(v * factor))

    footer = tk.Frame(top, bg=SURFACE, padx=px(24), pady=px(12))
    footer.pack(side='bottom', fill='x')
    divider(tk, top, side='bottom')

    body = tk.Frame(top, bg=BG, padx=px(26), pady=px(18))
    body.pack(fill='both', expand=True)

    def text(container, content, size=13, color=MUTED, bold=False, mono=False, **kw):
        family = MONO_FONT if mono else UI_FONT
        return tk.Label(container, text=content, font=(family, -px(size), 'bold' if bold else 'normal'),
                        fg=color, bg=container['bg'], justify='left', anchor='w', bd=0, **kw)

    def row(label_text, value_text, *, color=INK, mono=False):
        line_box = tk.Frame(body, bg=BG, pady=px(6))
        line_box.pack(fill='x')
        text(line_box, label_text, 13, MUTED).pack(side='left')
        text(line_box, value_text, 13, color, True, mono=mono).pack(side='right')
        divider(tk, body)

    head = tk.Frame(body, bg=BG)
    head.pack(fill='x')
    brand(top, head)
    text(head, 'Hồ sơ hiệu chuẩn', 20, INK, True).pack(side='left')
    divider(tk, body, pady=(px(10), px(10)))

    if record and 'signature' in record:
        spec = record['signature']
        method = 'DXGI' if record['backend'] == 'dxgi' else 'MSS/GDI'
        level = LEVELS.get(record.get('level'))
        row('Mức thiết lập', level[0] if level else MODES.get(record['mode'], record['mode']))
        row('Đường chụp', method, mono=True)
        from .windows_shell_calibration import active, NAMES
        choice = active(record)
        extra = ' · ' + NAMES[choice['mode']] if choice else ''
        row('Ảnh gửi AI', f"{spec['edge']} px, JPEG {spec['quality']}" + extra, mono=True)
        row('Sai số ánh xạ', f"{record['error']:.2f} px", color=GREEN_TEXT, mono=True)
        checks = record.get('tests', {})
        if isinstance(checks, dict) and isinstance(checks.get('actions'), dict):
            action = checks['actions']
            if 'rounds' in action:
                from .windows_action_probe import scores
                row('Ảnh / riêng / Windows', ' · '.join(value.split(' đích')[0] if 'đích' in value else 'Chưa đo' for _, value in scores(action)))
        def inspect():
            show_details(top, record, timing.details() if timing else ['Điều chỉnh thời gian chờ: tắt.'])
        def revert():
            if not messagebox.askokcancel('Khôi phục hồ sơ Mini?',
                'Thay ảnh và hiệu chuẩn bằng bản đã xác minh trước đó từ lần mở sau. Có thể chậm hơn hoặc mất chi tiết. Không đổi khóa AI hay Windows.',
                parent=top, default='cancel'):
                return
            try:
                ok = restore()
                status.config(text='Đã khôi phục. Mở lại Mini để áp dụng.' if ok else 'Không có bản trước phù hợp màn hình này.')
            except (OSError, ValueError):
                status.config(text='Không ghi được hồ sơ Mini.', fg=ERROR)
        tools = tk.Frame(body, bg=BG)
        tools.pack(fill='x', pady=(px(10), 0))
        if DIAGNOSTICS:
            make_button(tk, tools, 'Xem chi tiết', inspect, px).pack(side='left')
        if isinstance(checks.get('ai'), dict) and checks['ai'].get('ok') is False:
            status_text = 'AI chưa đạt bài thử. Tọa độ dự đoán có thể sai.'
            text(body, status_text, color=ERROR, wraplength=px(460)).pack(anchor='w')
        if restore:
            make_button(tk, tools, 'Khôi phục hồ sơ trước', revert, px).pack(side='right')
        if timing and timing.enabled:
            def reset_wait():
                ok = timing.rollback()
                status.config(text='Đã lùi một phiên bản thời gian chờ.' if ok else 'Chưa có điều chỉnh để hoàn tác.')
            def report_miss():
                if messagebox.askyesno('Xác nhận bấm sai?', 'Ghi nhận thao tác chuột gần nhất của Mini bị sai? Chỉ đếm trong phiên, không lưu ảnh.', parent=top, default='no'):
                    status.config(text='Đã ghi nhận.' if timing.confirm_miss() else 'Không có thao tác mới trong 2 phút.')
            def stop_adaptation():
                timing.disable()
                actions.destroy()
                status.config(text='Đã tắt và xóa thống kê trong phiên này.')
            actions = tk.Frame(body, bg=BG)
            actions.pack(fill='x', pady=(px(6),0))
            feedback = [('Báo bấm sai', report_miss)] if DIAGNOSTICS else []
            for name, fn in feedback + [('Hoàn tác chờ', reset_wait), ('Tắt trong phiên', stop_adaptation)]:
                make_button(tk, actions, name, fn, px).pack(side='left',expand=True,fill='x',padx=px(2))
    else:
        text(body, 'Chưa có hồ sơ hiệu chuẩn hợp lệ trong phiên này.', 13, MUTED, wraplength=px(460)).pack(fill='x', pady=(0, px(8)))

    def again():
        try:
            save({'recalibrate': True})
        except (ValueError, OSError):
            status.configure(text='Không ghi được hồ sơ. Kiểm tra quyền ghi.', fg=ERROR)
        else:
            status.configure(text='Đã hẹn. Thoát Mini rồi mở lại để hiệu chuẩn.', fg=GREEN_TEXT)

    def update_motion():
        try:
            restore = load().get(_BACKUP) is True
            active = animations()
            label_txt = 'Khôi phục hiệu ứng đã tắt' if restore else ('Giảm hiệu ứng Windows' if active else 'Windows đã tắt hiệu ứng')
            motion.configure(text=label_txt)
            set_button_enabled(motion, restore or active, primary=False)
        except (ValueError, OSError):
            motion.configure(text='Không đọc được trạng thái hiệu ứng')
            set_button_enabled(motion, False, primary=False)

    def toggle():
        restore = load().get(_BACKUP) is True
        action = 'Khôi phục hiệu ứng cửa sổ về trạng thái bật' if restore else 'Tắt hiệu ứng vùng nội dung cửa sổ'
        if not messagebox.askokcancel(
            'Thay đổi Windows?',
            action + ' cho tài khoản Windows này?\n\nẢnh hưởng cả ứng dụng khác và khả năng tiếp cận. Không đảm bảo Mini nhanh hơn. Có thể khôi phục tại đây hoặc trong Trợ năng của Windows.',
            parent=top, default='cancel',
        ):
            return
        try:
            change(restore, save)
            status.configure(text='Đã cập nhật trạng thái hiệu ứng Windows.', fg=GREEN_TEXT)
        except (OSError, ValueError):
            status.configure(text='Không xác nhận được thay đổi. Kiểm tra Trợ năng trong Windows.', fg=ERROR)
        update_motion()

    recal_btn = make_button(tk, body, 'Hiệu chuẩn lại ở lần mở Mini tiếp theo', again, px, primary=False)
    recal_btn.pack(fill='x', pady=(px(14), px(6)))

    text(body, 'Tùy chọn Windows', 15, INK, True).pack(fill='x', pady=(px(10), px(2)))
    text(body, 'Chỉ thay đổi khi bạn xác nhận; có thể ảnh hưởng đến hiệu ứng của ứng dụng khác.',
         12, MUTED, wraplength=px(460)).pack(fill='x', pady=(0, px(8)))
    motion = make_button(tk, body, 'Kiểm tra hiệu ứng', toggle, px, primary=False)
    motion.pack(fill='x')

    status = text(footer, '', 12, MUTED, wraplength=px(330))
    status.pack(side='left', fill='x', expand=True)
    make_button(tk, footer, 'Đóng', top.destroy, px, primary=True, highlightbackground=SURFACE).pack(side='right')
    update_motion()

    top.bind('<Escape>', lambda _: top.destroy())
    top.update_idletasks()
    w = max(px(570), top.winfo_reqwidth())
    h = top.winfo_reqheight()
    center_window(top, w, h, parent)
    top.deiconify()
    top.grab_set()
    top.focus_set()
