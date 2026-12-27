"""Unified Windows settings. The UI only sees key presence, never stored credentials."""
from __future__ import annotations

import queue
import sys
import threading
import webbrowser

from .actions.windows_executor import get_windows_primary_bounds, is_windows_admin_or_high_integrity
from .llm.provider_keys import save_key
from .llm.provider_router import GEMINI
from .windows_setup import DEFAULT_MODEL, load_profile, save_profile, settings, update_settings, updated

CAPTURE = ("capture_max_edge", "capture_jpeg_quality")
MODES = {
    "deepseek": ("HTTP VLM", GEMINI, DEFAULT_MODEL),
    "openai_realtime": ("OpenAI Realtime", "wss://api.openai.com/v1/realtime", "gpt-4o-realtime-preview"),
    "gemini_live": ("Gemini Live", "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent", "gemini-2.0-flash-live-001"),
}


def screen_preset(width, height):
    """Match the current primary display in physical pixels, within the API limit."""
    if min(width, height) <= 0:
        raise ValueError("Không đọc được kích thước màn hình chính.")
    return {CAPTURE[0]: max(640, min(3840, max(width, height))), CAPTURE[1]: 75}


def capture_values(edge, quality):
    try:
        edge, quality = int(edge), int(quality)
    except (ValueError, TypeError):
        raise ValueError("Nhập số nguyên cho cạnh dài và chất lượng JPEG.") from None
    if not 640 <= edge <= 3840 or not 30 <= quality <= 95:
        raise ValueError("Cạnh dài từ 640 đến 3840 px. JPEG từ 30 đến 95.")
    return dict(zip(CAPTURE, (edge, quality)))


def output_size(width, height, edge):
    factor = min(1, edge / max(width, height))
    return max(2, round(width * factor)), max(2, round(height * factor))


def persist_changes(changes, keys, remove, standalone, save):
    """Build a partial runtime update. Never send a stored key to a different service."""
    rec = dict(changes)
    if standalone:
        profile = load_profile()
        if keys or remove:
            profile = updated(profile, keys, remove)
        profile = update_settings(profile, rec)
        merged = settings(profile)
        if "url" in rec or "Gemini" in keys or "Gemini" in remove:
            rec["token"] = merged.get("token", "")
        if "asr_mode" in rec or "Deepgram" in keys or "Deepgram" in remove:
            rec["asr_api_key"] = merged.get("asr_api_key", "")
        save_profile(profile)
    else:
        extra = {k: v for k, v in keys.items() if k in ("Agnes", "xKiro")}
        if extra:
            updated({}, extra)  # validate all before writing any
        if "Gemini" in keys:
            rec["token"] = keys["Gemini"]
        if "Deepgram" in keys:
            rec["asr_api_key"] = keys["Deepgram"]
        for provider, value in extra.items():
            save_key(provider, value)
        if rec:
            save(rec)
    payload = {k: rec[k] for k in ("dialect", "url", "model", "token", "virtual_cursor", "separate_mouse") if k in rec}
    for prefix in ("capture", "asr"):
        section = {k[len(prefix)+1:]: v for k, v in rec.items() if k.startswith(prefix + "_")}
        if section:
            payload[prefix] = section
    return payload


def show_settings(client, win, config, device, online, standalone):
    from .windows_theme import (
        BG, BORDER_INPUT, DISABLED_BG, ERROR, GREEN_TEXT, INK, INK_HOVER,
        MONO_FONT, MUTED, RULE, SUBTLE, SURFACE, SURFACE_ACTIVE, UI_FONT, WARN,
        make_button, make_entry, set_button_enabled,
    )

    tk = client.tk
    scale = min(client._sp(100) / 100, (client.screen_w - 36) / 650, (client.screen_h - 86) / 565)

    def px(n):
        return max(1, round(n * scale))

    win.title("MiniSkydive · Cài đặt")
    win.configure(bg=BG)
    if hasattr(win, "resizable"):
        win.resizable(True, True)

    def frame(parent, color=BG, **kw):
        return tk.Frame(parent, bg=color, bd=0, **kw)

    def label(parent, text, size=13, color=MUTED, bold=False, mono=False, **kw):
        family = MONO_FONT if mono else UI_FONT
        return tk.Label(parent, text=text, bg=parent.kw.get("bg", BG) if hasattr(parent, "kw") else parent["bg"],
                        fg=color, anchor="w", justify="left",
                        font=(family, -px(size), "bold" if bold else "normal"), bd=0,
                        highlightthickness=0, padx=0, pady=0, **kw)

    def button(parent, title, fn, primary=False, color=None, ink=None):
        bg_c = color if color is not None else (INK if primary else SURFACE)
        fg_c = ink if ink is not None else (BG if primary else INK)
        return make_button(tk, parent, title, fn, px, primary=primary, bg=bg_c, fg=fg_c,
                           highlightbackground=parent.kw.get("bg", BG) if hasattr(parent, "kw") else parent["bg"])

    def row(parent, gap=0, color=BG):
        item = frame(parent, color=color)
        item.pack(fill="x", pady=(px(gap) if gap else 0, 0))
        return item

    def hairline(parent, pad_top=0, pad_bottom=0):
        line_f = frame(parent, RULE, height=1)
        line_f.pack(fill="x", pady=(px(pad_top), px(pad_bottom)))
        return line_f

    footer = frame(win, SURFACE, padx=px(24), pady=px(12))
    footer.pack(side="bottom", fill="x")
    frame(win, RULE, height=1).pack(side="bottom", fill="x")

    controls = frame(footer, SURFACE)
    controls.pack(fill="x")
    note = label(controls, "" if online else "Đang dùng cài đặt lưu trên máy.", 12,
                 MUTED if online else WARN, wraplength=px(320))
    note.pack(side="left", fill="x", expand=True)

    body = frame(win, padx=px(26), pady=px(18))
    body.pack(fill="both", expand=True)
    head = row(body)
    from . import windows_login
    windows_login.brand(win, head)
    label(head, "Cài đặt", 22, INK, True).pack(side="left")
    label(head, "Đã kết nối" if online else "Ngoại tuyến",
          12, GREEN_TEXT if online else WARN, True).pack(side="right")

    nav = row(body, 12)
    hairline(body, 10, 0)
    page_area = frame(body)
    page_area.pack(fill="both", expand=True, pady=(px(14), 0))

    pages, tabs, tab_bars = {}, {}, {}
    tab_keys = ("ai", "voice", "ui", "startup", "advanced")
    fields = win.fields = {}
    original = {}
    removals = {}
    route = config.get("ai_route") or {}
    providers = {p["name"]: p for p in route.get("providers", [])}
    llm, asr, capture = (config.get(k) or {} for k in ("llm", "asr", "capture"))
    initial_url = llm.get("base_url") or config.get("url") or GEMINI
    saved = set(config.get("saved_names", []))

    def show(name):
        for key, page in pages.items():
            page.pack_forget()
            active = key == name
            tabs[key].configure(
                bg=INK if active else SURFACE,
                fg=BG if active else MUTED,
                activebackground=INK_HOVER if active else SURFACE_ACTIVE,
                activeforeground=BG if active else INK,
                font=(UI_FONT, -px(13), "bold" if active else "normal"),
            )
            tab_bars[key].configure(bg=INK if active else RULE)
        pages[name].pack(fill="both", expand=True)
        win.current_page = name

    win.show_page = show
    for key, name in (("ai", "Khóa AI"), ("voice", "Giọng nói"), ("ui", "Giao diện"), ("startup", "Khởi động"), ("advanced", "Nâng cao")):
        pages[key] = frame(page_area)
        slot = frame(nav)
        slot.pack(side="left", expand=True, fill="x", padx=px(2))
        btn = make_button(tk, slot, name, lambda k=key: show(k), px, primary=False, padx=px(8), pady=px(7))
        btn.pack(fill="x")
        tabs[key] = btn
        bar = frame(slot, RULE, height=2)
        bar.pack(fill="x")
        tab_bars[key] = bar

    def move_tab(delta):
        idx = tab_keys.index(getattr(win, "current_page", "ai"))
        show(tab_keys[(idx + delta) % len(tab_keys)])

    win.bind("<Alt-Left>", lambda _: move_tab(-1))
    win.bind("<Alt-Right>", lambda _: move_tab(1))
    ai, voice, ui, startup, advanced = pages.values()

    def field(parent, key, value="", secret=False, mono=False):
        original[key] = str(value)
        entry = fields[key] = make_entry(tk, parent, px, mono=mono, secret=secret, width=12)
        if value != "":
            entry.insert(0, str(value))
        entry.pack(side="left" if secret else "top", fill="x", expand=True, ipady=px(6))
        return entry

    def replace(k, value):
        fields[k].delete(0, "end")
        fields[k].insert(0, str(value))

    def choices(parent, key, current, options, callback=None):
        original[key] = current
        var = fields[key] = tk.StringVar(value=current)
        strip = row(parent, 6)
        for value, text in options:
            tk.Radiobutton(strip, text=text, variable=var, value=value, bg=BG, fg=INK,
                           activebackground=BG, activeforeground=INK, selectcolor=BG,
                           highlightthickness=1, highlightbackground=BG, highlightcolor=INK,
                           bd=0, command=callback, cursor="hand2",
                           font=(UI_FONT, -px(13))).pack(side="left", padx=(0, px(16)))
        return var

    def secret(parent, key, text, present, retry=0, with_divider=True):
        if with_divider:
            hairline(parent, 10, 0)
        top = row(parent, 8 if with_divider else 4)
        title = label(top, text, 13, INK, True)
        title.pack(side="left")
        if standalone and key in saved:
            var = removals[key] = tk.BooleanVar(master=win)
            tk.Checkbutton(top, text="Xóa khóa", variable=var, selectcolor=BG,
                           bg=BG, fg=MUTED, activebackground=BG, activeforeground=INK,
                           highlightthickness=1, highlightbackground=BG, highlightcolor=INK,
                           cursor="hand2", font=(UI_FONT, -px(12)), bd=0).pack(side="right", padx=(px(10), 0))
        state = f"Chờ {retry} giây" if retry else ("Đã lưu" if present else "Chưa có khóa")
        state_color = WARN if retry else (GREEN_TEXT if present else MUTED)
        label(top, state, 12, state_color, present and not retry).pack(side="right")
        field_row = row(parent, 5)
        entry = field(field_row, key, secret=True, mono=True)
        shown = [False]
        toggle_btn = make_button(tk, field_row, "Hiện", None, px, width=5, padx=px(8), pady=px(5))
        toggle_btn.configure(font=(UI_FONT, -px(12)))

        def toggle_secret():
            shown[0] = not shown[0]
            entry.configure(show="" if shown[0] else "•")
            toggle_btn.configure(text="Ẩn" if shown[0] else "Hiện")

        toggle_btn.configure(command=toggle_secret)
        toggle_btn.pack(side="right", padx=(px(6), 0))
        return title, toggle_btn

    def section(parent, title, hint="", gap=0):
        item = label(parent, title, 15, INK, True)
        item.pack(anchor="w", pady=(px(gap) if gap else 0, 0))
        if hint:
            label(parent, hint, 13, MUTED, wraplength=px(580)).pack(anchor="w", pady=(px(4), 0))
        return item

    # --- Tab: Khóa AI ---
    section(ai, "Dịch vụ AI và thứ tự dự phòng" if route.get("enabled") else "Dịch vụ AI",
            ("Agnes chính cả khi lập kế hoạch. Khi lỗi tạm thời, xKiro có thể nhận ảnh và lịch sử, phát sinh phí. Để trống để giữ khóa cũ."
             if route.get('agnes_primary') else "Agnes thao tác nhanh, Gemini lập kế hoạch, xKiro dự phòng. Để trống để giữ khóa cũ.")
            if route.get("enabled") else "Đang dùng địa chỉ riêng trong tab Nâng cao. Để trống để giữ khóa cũ.")
    titles = {}
    for idx, (provider, title) in enumerate((("Agnes", "Agnes AI"), ("Gemini", "Gemini"), ("xKiro", "xKiro"))):
        info = providers.get(provider, {})
        has_key = info.get("configured") or provider in saved
        if provider == "Gemini":
            has_key = has_key or llm.get("has_api_key") or config.get("has_token")
        titles[provider], _ = secret(ai, provider, title, has_key, info.get("retry_in", 0), with_divider=bool(idx))

    # --- Tab: Giọng nói ---
    section(voice, "Nhận dạng giọng nói",
            "Deepgram Nova-3 hỗ trợ tiếng Việt. Khi bật mic, âm thanh được gửi tới dịch vụ đã chọn.")
    speech_entry = [None]
    speech_toggle = [None]

    def update_speech():
        cur = mode.get()
        is_local = cur == "local"
        speech_title.configure(text="Khóa Deepgram" if cur == "deepgram" else ("Không cần khóa (chạy trên máy)" if is_local else "Khóa dịch vụ nhận dạng"))
        if speech_entry[0] is not None:
            speech_entry[0].configure(state="disabled" if is_local else "normal")
        if speech_toggle[0] is not None:
            set_button_enabled(speech_toggle[0], not is_local, primary=False)

    mode = choices(voice, "asr_mode", asr.get("mode") or "local",
                   [("deepgram", "Deepgram (tiếng Việt)"), ("local", "Trên máy"), ("http", "API từ xa")], update_speech)
    speech_title, speech_toggle_btn = secret(
        voice, "Deepgram", "Khóa Deepgram",
        asr.get("has_api_key") or config.get("asr_has_token") or "Deepgram" in saved,
        with_divider=True,
    )
    speech_entry[0] = fields["Deepgram"]
    speech_toggle[0] = speech_toggle_btn
    update_speech()
    label(voice, "Để trống để giữ nguyên khóa.", 12, MUTED, wraplength=px(560)).pack(anchor="w", pady=(px(10), 0))

    # --- Tab: Giao diện ---
    from .windows_quick import DEFAULT_KEY, shortcut_name
    active = getattr(getattr(client, "companion", None), "shortcut", "")
    preferred = getattr(client, "preferred_key", DEFAULT_KEY)
    original["quick_key"] = preferred
    shortcut = fields["quick_key"] = tk.StringVar(value=preferred)
    key_row = row(ui)
    label(key_row, "Phím tắt gọi hoặc ẩn Mini", 14, INK, True).pack(side="left")
    recording = retry_key = False

    def done_recording(name=None):
        nonlocal recording, retry_key
        recording = False
        if name:
            retry_key = name == preferred and active != preferred
            shortcut.set(name)
        key_button.configure(text=shortcut.get(), bg=SURFACE, fg=INK,
                             activebackground=SURFACE_ACTIVE, activeforeground=INK)
        if retry_key or shortcut.get() != original["quick_key"]:
            hint = "Nhấn Lưu và áp dụng để lưu phím mới."
        elif not active:
            hint = "Chưa đăng ký được phím này. Bấm vào nút phím để chọn tổ hợp khác."
        elif active != shortcut.get():
            hint = f"Đang tạm dùng {active}. Bấm vào nút phím để đổi."
        else:
            hint = "Bấm vào tổ hợp phím để thay đổi."
        key_hint.configure(text=hint, fg=MUTED)

    def start_recording():
        nonlocal recording
        if recording:
            done_recording()
            return
        recording = True
        if hasattr(key_button, "focus_set"):
            key_button.focus_set()
        key_button.configure(text="Nhấn tổ hợp phím…", bg=INK, fg=BG,
                             activebackground=INK_HOVER, activeforeground=BG)
        key_hint.configure(text="Giữ Ctrl hoặc Alt rồi bấm phím, hoặc nhấn F1–F11. Esc để hủy.", fg=INK)

    def record_current(name):
        # Windows consumes WM_HOTKEY before Tk can see the active combo.
        if recording:
            done_recording(name)
            return True
        return False
    win.record_shortcut = record_current

    def capture_key(event):
        if not recording:
            return
        vk = event.keycode
        if vk == 27:
            done_recording()
        elif vk not in (16, 17, 18, 160, 161, 162, 163, 164, 165):
            # Windows Tk reports Alt as Mod1 or the high Alt flag.
            flags = (2 if event.state & 4 else 0) | (1 if event.state & 0x20008 else 0)
            if event.state & 1:
                flags |= 4
            try:
                done_recording(shortcut_name(vk, flags))
            except ValueError as exc:
                key_hint.configure(text=str(exc), fg=ERROR)
        return "break"

    button(key_row, "Mặc định", lambda: done_recording(DEFAULT_KEY)).pack(side="right")
    key_button = button(key_row, "", start_recording)
    key_button.configure(width=18, font=(MONO_FONT, -px(13), "bold"))
    key_button.pack(side="right", padx=px(8))
    key_button.bind("<KeyPress>", capture_key)
    key_button.bind("<FocusOut>", lambda _: done_recording() if recording else None)
    key_button.bind("<Unmap>", lambda _: done_recording() if recording else None)
    key_hint = label(ui, "", 12)
    key_hint.pack(anchor="w", pady=(px(4), 0))
    done_recording()

    hairline(ui, 10, 10)
    section(ui, "Ảnh màn hình gửi cho AI")
    screen = row(ui, 6)
    size_label = label(screen, "", 13, INK, True, mono=True)
    size_label.pack(side="left")

    def screen_info(width, height):
        size_label.configure(text=f"Màn hình chính: {width} × {height} px")

    screen_info(client.screen_w, client.screen_h)
    cols = row(ui, 8)
    for idx, (name, text_lbl, initial) in enumerate((
        (CAPTURE[0], "Cạnh dài (640–3840 px)", capture.get("max_edge", client.max_edge)),
        (CAPTURE[1], "Chất lượng JPEG (30–95)", capture.get("jpeg_quality", client.jpeg_quality)),
    )):
        col = frame(cols)
        col.pack(side="left", expand=True, fill="x", padx=(0, px(6)) if idx == 0 else (px(6), 0))
        label(col, text_lbl, 12, MUTED).pack(anchor="w", pady=(0, px(4)))
        field(col, name, initial, mono=True)

    preview = label(ui, "", 12, GREEN_TEXT, True, mono=True)
    preview.pack(anchor="w", pady=(px(6), 0))

    def update_preview(*_):
        try:
            edge = int(fields[CAPTURE[0]].get())
        except ValueError:
            edge = 0
        if 640 <= edge <= 3840:
            w, h = output_size(client.screen_w, client.screen_h, edge)
            preview.configure(text=f"Ảnh gửi AI: {w} × {h} px", fg=GREEN_TEXT)
        else:
            preview.configure(text="Cạnh dài hợp lệ từ 640 đến 3840 px.", fg=ERROR)

    fields[CAPTURE[0]].bind("<KeyRelease>", update_preview)
    update_preview()

    hairline(ui, 10, 10)
    pointer_row = row(ui)
    label(pointer_row, "Con trỏ ảo của Mini", 13, INK, True).pack(side="left", padx=(0, px(16)))
    pointer_choices = frame(pointer_row)
    pointer_choices.pack(side="left")
    choices(pointer_choices, "virtual_cursor", "1" if client.virtual_cursor_enabled else "0",
            [("1", "Hiện"), ("0", "Ẩn")])

    mouse_row = row(ui, 8)
    label(mouse_row, "Phương thức bấm chuột", 13, INK, True).pack(anchor="w")
    separate = getattr(getattr(client, "executor", None), "separate_mouse", True)
    choices(mouse_row, "separate_mouse", "1" if separate else "0",
            [("1", "Chuột riêng của Mini"), ("0", "Dùng chuột Windows")])
    label(ui, "Chọn Dùng chuột Windows nếu ứng dụng đích không nhận cú bấm.",
          12, MUTED, wraplength=px(560)).pack(anchor="w", pady=(px(3), 0))

    # --- Tab: Khởi động ---
    section(startup, "Mở MiniSkydive khi đăng nhập Windows",
            "Chỉ áp dụng cho tài khoản Windows hiện tại.")
    choices(startup, "launch_login", "1" if windows_login.enabled(standalone) else "0",
            [("0", "Mở thủ công"), ("1", "Tự mở khi đăng nhập")])
    hairline(startup, 14, 14)
    section(startup, "Thanh điều khiển khi mở Mini",
            "Áp dụng từ lần mở tiếp theo.")
    choices(startup, "start_compact", "1" if getattr(client, "start_compact", False) else "0",
            [("0", "Bình thường"), ("1", "Thu gọn")])
    hairline(startup, 14, 14)

    from . import windows_updates as updates
    update_row = row(startup)
    kind_text = "Bản cài đặt" if standalone else "Bản mã nguồn"
    label(update_row, f"MiniSkydive v{updates.VERSION} ({kind_text})", 14, INK, True).pack(side="left")
    button(update_row, "Trang tải", lambda: webbrowser.open(updates.PAGE)).pack(side="right")
    if standalone:
        has_update = bool(getattr(client, "available_tag", "")) and not getattr(client, "_updating", False)
        client.update_button = button(update_row, "Cập nhật", lambda: updates.install(client), primary=True)
        client.update_button.pack(side="right", padx=px(6))
        set_button_enabled(client.update_button, has_update, primary=True)

    def check_release():
        if getattr(client, "_updating", False):
            return
        client.update_label.configure(text="Đang kiểm tra GitHub…")
        updates.background(client, manual=True)

    button(update_row, "Kiểm tra cập nhật", check_release).pack(side="right", padx=px(6))
    client.update_label = label(startup, getattr(client, "update_text", "Tự kiểm tra khi mở Mini."),
                                12, MUTED, wraplength=px(560))
    client.update_label.pack(anchor="w", pady=(px(6), 0))

    # --- Tab: Nâng cao ---
    def protocol_changed():
        current = fields["url"].get().strip().rstrip("/")
        if current in {v[1] for v in MODES.values()} | {"", "http://127.0.0.1:8000/v1"}:
            _, url, mod_name = MODES[dialect.get()]
            replace("url", url)
            replace("model", original["model"] if url == initial_url.rstrip("/") else mod_name)
        update_title()

    def update_title(*_):
        gemini = fields["url"].get().strip().rstrip("/") == GEMINI
        titles["Gemini"].configure(text="Gemini" if gemini else "Khóa dịch vụ AI tùy chỉnh")

    section(advanced, "Kết nối AI")
    dialect = choices(advanced, "dialect", llm.get("dialect") or "deepseek",
                      [(k, v[0]) for k, v in MODES.items()], protocol_changed)
    for key, name, value in (("url", "Địa chỉ API hoặc WebSocket", initial_url),
                             ("model", "Tên mô hình", llm.get("model") or config.get("model") or "")):
        label(advanced, name, 12, MUTED).pack(anchor="w", pady=(px(10), px(4)))
        field(advanced, key, value, mono=True)
    fields["url"].bind("<KeyRelease>", update_title)
    update_title()
    hairline(advanced, 14, 12)
    target = "android" if device.get("configured_target") == "android" else "windows"
    label(advanced, "Thiết bị điều khiển", 13, INK, True).pack(anchor="w")
    choices(advanced, "device_target", target, [("windows", "Máy tính Windows"), ("android", "Điện thoại Android (ADB)")])
    hairline(advanced, 14, 12)
    actions = row(advanced)
    button(actions, "Mở bảng điều khiển web", lambda: webbrowser.open(client._http_base() + "/console")).pack(side="left")

    def elevate():
        if not client._restart_admin(win):
            note.configure(text="Chưa cấp quyền quản trị.", fg=WARN)

    if sys.platform == "win32" and not is_windows_admin_or_high_integrity():
        button(actions, "Mở lại với quyền quản trị", elevate).pack(side="left", padx=px(8))

    def dirty():
        return (retry_key or str(save_button.cget("state")) == "disabled"
                or any(widget.get() != original[k] for k, widget in fields.items())
                or any(var.get() for var in removals.values()))
    client.update_dirty = dirty

    def collect():
        values = {k: widget.get().strip() for k, widget in fields.items()}
        changed = {k: v for k, v in values.items() if v != original[k]}
        if retry_key:
            changed["quick_key"] = shortcut.get()
        keys = {name: changed.pop(name) for name in (*titles, "Deepgram") if name in changed}
        remove = {k for k, v in removals.items() if v.get()}
        if remove.intersection(keys):
            raise ValueError("Chọn xóa hoặc nhập khóa mới cho từng dịch vụ.")
        for value in keys.values():
            if not value.isascii() or not value.isprintable() or " " in value:
                raise ValueError("Khóa API có khoảng trắng hoặc ký tự không hợp lệ.")
        for key in ("launch_login", "start_compact"):
            if key in changed:
                changed[key] = changed[key] == "1"
        if "separate_mouse" in changed:
            changed["separate_mouse"] = changed["separate_mouse"] == "1"
        if "virtual_cursor" in changed:
            changed["virtual_cursor"] = changed["virtual_cursor"] == "1"
        for k, v in capture_values(*(values[k] for k in CAPTURE)).items():
            if k in changed:
                changed[k] = v
        if "url" in changed and not values["url"].startswith(("https://", "http://", "wss://", "ws://")):
            raise ValueError("Kiểm tra địa chỉ API trong Nâng cao.")
        if "model" in changed and not values["model"]:
            raise ValueError("Nhập tên mô hình trong Nâng cao.")
        for service, field_name, selector, named in (
            ("Gemini", "token", "url", values["url"].rstrip("/") == GEMINI),
            ("Deepgram", "asr_api_key", "asr_mode", values["asr_mode"] == "deepgram"),
        ):
            if not named and service in keys:
                changed[field_name] = keys.pop(service)
            if selector in changed and not standalone and service not in keys and field_name not in changed:
                if selector == "url" and not config.get("has_token"):
                    changed[field_name] = ""
                elif values[selector] != "local" and not (selector == "asr_mode" and original[selector] == "local"):
                    raise ValueError("Đổi dịch vụ cần khóa tương ứng. Khóa cũ vẫn được giữ.")
        return changed, keys, remove

    def apply(auto=False):
        if recording:
            done_recording()
        if getattr(client, "_updating", False):
            note.configure(text="Đang tải bản cập nhật.", fg=MUTED)
            return
        try:
            if auto:
                _, _, width, height = get_windows_primary_bounds()
                changed, keys, remove = screen_preset(width, height), {}, set()
                screen_info(width, height)
            else:
                changed, keys, remove = collect()
        except ValueError as exc:
            note.configure(text=str(exc), fg=ERROR)
            return
        if not (changed or keys or remove):
            win.destroy()
            return
        note.configure(text="Đang lưu…", fg=MUTED)
        for btn in (save_button, auto_button, close_button):
            set_button_enabled(btn, False, primary=(btn is save_button))
        result = queue.SimpleQueue()

        def run():
            try:
                result.put(client._save_changes(changed, keys, remove))
            except ValueError as exc:
                result.put((False, str(exc) if not isinstance(exc, UnicodeError) else "Kiểm tra lại dữ liệu nhập."))
            except Exception:
                result.put((False, "Không thể lưu. Hãy kiểm tra hồ sơ Windows."))

        def finish():
            try:
                ok, msg = result.get_nowait()
            except queue.Empty:
                win.after(30, finish)
                return
            for btn in (save_button, auto_button, close_button):
                set_button_enabled(btn, True, primary=(btn is save_button))
            if not ok:
                note.configure(text=msg, fg=ERROR)
                return
            if "virtual_cursor" in changed and not changed["virtual_cursor"]:
                client._clear_virtual_cursor()
            if not auto:
                win.destroy()
                return
            for key in CAPTURE:
                original[key] = str(changed[key])
                replace(key, changed[key])
            update_preview()
            note.configure(text=f"Đã áp dụng {changed[CAPTURE[0]]} px, JPEG 75", fg=GREEN_TEXT)

        if hasattr(win, "tk"):
            threading.Thread(target=run, daemon=True, name="save-settings").start()
            win.after(30, finish)
        else:
            run()
            finish()

    auto_button = button(screen, "Theo màn hình", lambda: apply(True))
    auto_button.pack(side="right")
    if hasattr(client, "_open_calibration"):
        def calibration_settings():
            if dirty():
                note.configure(text="Lưu hoặc hủy các thay đổi trước khi mở hiệu chuẩn.", fg=WARN)
            else:
                client._open_calibration(win)
        button(screen, "Hiệu chuẩn…", calibration_settings).pack(side="right", padx=px(6))
    save_button = make_button(tk, controls, "Lưu và áp dụng", apply, px, primary=True, highlightbackground=SURFACE)
    save_button.pack(side="right")
    close_button = make_button(tk, controls, "Đóng", win.destroy, px, primary=False,
                               bg=BG, highlightbackground=BORDER_INPUT)
    close_button._normal_bg = BG
    close_button.pack(side="right", padx=px(8))
    win.bind("<Escape>", lambda _: win.destroy())
    show("ai")
    w, h = px(650), px(565)
    win.geometry(f"{w}x{h}+{max(0, (client.screen_w - w) // 2)}+{max(0, (client.screen_h - h) // 2)}")
    if hasattr(win, "minsize"):
        win.minsize(w, h)
        win.lift()
