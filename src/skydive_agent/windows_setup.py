"""Per-user configuration for the packaged Windows app. No checkout or dotenv required."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile

from .llm.provider_keys import _protect
from .llm.provider_router import GEMINI, ORDER

PROVIDERS = (*ORDER, "Deepgram")
DEFAULT_MODEL = "gemini-4-hydrogen"
DEEPGRAM = "https://api.deepgram.com/v1/listen"


def data_dir():
    return Path(os.environ["LOCALAPPDATA"]) / "MiniSkydive-VN"


def load_profile():
    try:
        raw = (data_dir() / "profile.dpapi").read_bytes()
        profile = json.loads(_protect(raw, decrypt=True))
        return profile if isinstance(profile, dict) else {}
    except (OSError, ValueError):
        return {}


def save_profile(profile):
    folder = data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    encrypted = _protect(json.dumps(profile, ensure_ascii=False).encode())
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as temp:
        temp.write(encrypted)
    try:
        os.replace(temp.name, folder / "profile.dpapi")
    finally:
        Path(temp.name).unlink(missing_ok=True)


def updated(profile, fields, remove=()):
    new = dict(profile)
    for name in PROVIDERS:
        if name in remove:
            new.pop(name, None)
        key = fields.get(name, "").strip()
        if not key:
            continue
        if len(key) < 16 or not key.isascii() or not key.isprintable() or " " in key:
            raise ValueError(f"Kiểm tra lại khóa {name}. Khóa quá ngắn hoặc chứa ký tự không hợp lệ.")
        if name == "Agnes" and (not key.startswith("sk-") or key.startswith("sk-xt-")):
            raise ValueError("Khóa Agnes AI bắt đầu bằng sk-. Kiểm tra lại ô nhập.")
        if name == "xKiro" and not key.startswith("sk-xt-"):
            raise ValueError("Khóa xKiro bắt đầu bằng sk-xt-.")
        new[name] = key
    if not any(new.get(name) for name in ORDER):
        raise ValueError("Cần ít nhất một khóa Agnes AI, Gemini hoặc xKiro.")
    return new


def settings(profile):
    """Merge named credentials only into their own endpoints."""
    saved = dict(profile.get("settings", {}))
    if saved.get("url", GEMINI).rstrip("/") == GEMINI:
        saved["token"] = profile.get("Gemini", "")
    if saved.get("asr_mode", "deepgram") == "deepgram":
        saved["asr_api_key"] = profile.get("Deepgram", "")
    return saved


def update_settings(profile, changes):
    new = dict(profile)
    saved = dict(profile.get("settings", {}))
    if changes.get("url", saved.get("url", GEMINI)) != saved.get("url", GEMINI):
        saved.pop("token", None)
    if changes.get("asr_mode", saved.get("asr_mode", "deepgram")) != saved.get("asr_mode", "deepgram"):
        saved.pop("asr_api_key", None)
    saved.update({k: v for k, v in changes.items() if v is not None})
    if saved.get("url", GEMINI).rstrip("/") == GEMINI and "token" in saved:
        new["Gemini"] = saved.pop("token")
    if saved.get("asr_mode", "deepgram") == "deepgram" and "asr_api_key" in saved:
        new["Deepgram"] = saved.pop("asr_api_key")
    new["settings"] = saved
    return new


def configuration(profile, port):
    from .config import AppConfig

    cfg = AppConfig()
    saved = settings(profile)
    cfg.server.host, cfg.server.port = "127.0.0.1", port
    cfg.llm.base_url = saved.get("url", GEMINI)
    cfg.llm.dialect = saved.get("dialect", "deepseek")
    cfg.llm.model = saved.get("model", DEFAULT_MODEL)
    cfg.llm.api_key_value = saved.get("token", "")
    cfg.llm.api_key_cleared = not cfg.llm.api_key_value
    cfg.llm.agnes_primary = bool(profile.get('Agnes'))
    cfg.asr.mode = saved.get("asr_mode", "deepgram")
    cfg.asr.endpoint = DEEPGRAM
    cfg.asr.language, cfg.asr.model = "vi", "nova-3"
    cfg.asr.api_key_value = saved.get("asr_api_key", "")
    cfg.asr.api_key_cleared = not cfg.asr.api_key_value
    cfg.context.runs_dir = str(data_dir() / "runs")
    cfg.agent.device_target = "windows"
    cfg.agent.dry_run = False
    cfg.agent.auto_capture_screen = True
    cfg.agent.reflect_mode = "always"
    edge, quality = saved.get('capture_max_edge'), saved.get('capture_jpeg_quality')
    cfg.agent.watch_max_edge = edge if type(edge) is int and 640 <= edge <= 3840 else 1280
    cfg.agent.jpeg_quality = quality if type(quality) is int and 30 <= quality <= 95 else 60
    cfg.agent.allow_slow_bash = False
    return cfg


def serve(port):
    import uvicorn
    from .api.server import create_app

    os.environ["MINISKYDIVE_AUTO_ROUTE"] = "1"
    cfg = configuration(load_profile(), port)
    uvicorn.run(create_app(cfg), host="127.0.0.1", port=port)


def setup_dialog(parent=None):
    import tkinter as tk
    from .actions.windows_executor import enable_windows_dpi_awareness
    from .windows_theme import (
        BG, BORDER_INPUT, ERROR, GREEN, GREEN_TEXT, INK, MONO_FONT, MUTED, RULE, SURFACE,
        UI_FONT, center_window, divider, make_button, make_entry, ui_scale,
    )

    first = parent is None
    if first:
        enable_windows_dpi_awareness()
    root = tk.Tk() if first else tk.Toplevel(parent)
    root.withdraw()
    from .windows_login import brand
    brand(root)
    root.title("MiniSkydive VN · Thiết lập" if first else "MiniSkydive VN · Khóa AI")
    root.configure(bg=BG)
    root.resizable(False, False)
    if not first:
        root.attributes("-topmost", True)
    profile = load_profile()
    saved = False
    scale = ui_scale(root, 540, 560, max_scale=1.45)

    def px(n):
        return max(1, round(n * scale))

    footer = tk.Frame(root, bg=SURFACE, padx=px(24), pady=px(14))
    footer.pack(side="bottom", fill="x")
    divider(tk, root, side="bottom")

    pane = tk.Frame(root, bg=BG, padx=px(26), pady=px(20))
    pane.pack(fill="both", expand=True)

    def label(box, text, size=13, color=MUTED, bold=False, mono=False, **opts):
        family = MONO_FONT if mono else UI_FONT
        return tk.Label(box, text=text, bg=box["bg"], fg=color, justify="left", anchor="w",
                        font=(family, -px(size), "bold" if bold else "normal"), bd=0, **opts)

    head = tk.Frame(pane, bg=BG)
    head.pack(fill="x")
    brand(root, head)
    label(head, "Kết nối trợ lý" if first else "Quản lý khóa API", 20, INK, True).pack(side="left")
    label(head, "Bước đầu tiên" if first else "Hồ sơ Windows", 12, MUTED).pack(side="right")

    if first:
        track = tk.Frame(pane, bg=RULE, height=px(4))
        track.pack(fill="x", pady=(px(10), px(12)))
        tk.Frame(track, bg=GREEN).place(relwidth=0.5, relheight=1)
    else:
        divider(tk, pane, pady=(px(10), px(12)))

    has_saved = any(profile.get(name) for name in PROVIDERS)
    if first:
        intro = "Có khóa Agnes: Mini dùng Agnes cả khi lập kế hoạch. Khi lỗi tạm thời, xKiro có thể nhận ảnh và lịch sử, phát sinh phí."
    elif has_saved:
        intro = "Để trống để giữ khóa cũ. Đánh dấu Xóa nếu muốn gỡ khóa đã lưu."
    else:
        intro = "Nhập ít nhất một khóa AI (Agnes, Gemini hoặc xKiro). Có thể thêm Deepgram để bật giọng nói tiếng Việt."
    label(pane, intro, 13, MUTED, wraplength=px(484)).pack(fill="x", pady=(0, px(8)))

    fields, remove = {}, {}
    titles = ("Agnes AI", "Gemini", "xKiro", "Deepgram (giọng nói tiếng Việt)")
    for n, name in enumerate(PROVIDERS):
        if n:
            divider(tk, pane, pady=(px(8), px(6)))
        row = tk.Frame(pane, bg=BG)
        row.pack(fill="x", pady=(px(2), px(4)))
        label(row, titles[n], 13, INK, True).pack(side="left")
        if profile.get(name):
            remove[name] = tk.BooleanVar(master=root)
            tk.Checkbutton(row, text="Xóa", variable=remove[name], bg=BG, activebackground=BG,
                           fg=MUTED, activeforeground=INK, selectcolor=BG, bd=0,
                           highlightthickness=1, highlightbackground=BG, highlightcolor=INK,
                           cursor="hand2", font=(UI_FONT, -px(12))).pack(side="right", padx=(px(8), 0))
            label(row, "Đã lưu", 12, GREEN_TEXT, True).pack(side="right")
        else:
            label(row, "Tùy chọn" if n == 3 else f"Ưu tiên {n + 1}", 12, MUTED).pack(side="right")

        field_row = tk.Frame(pane, bg=BG)
        field_row.pack(fill="x")
        entry = make_entry(tk, field_row, px, mono=True, secret=True, width=40, name=name.lower(),
                           highlightbackground=BORDER_INPUT, highlightcolor=INK)
        entry.pack(side="left", fill="x", expand=True, ipady=px(6))
        fields[name] = entry

        def make_toggle(target=entry):
            shown = [False]
            def toggle():
                shown[0] = not shown[0]
                target.configure(show="" if shown[0] else "•")
                btn.configure(text="Ẩn" if shown[0] else "Hiện")
            btn = make_button(tk, field_row, "Hiện", toggle, px, width=5,
                              padx=px(8), pady=px(5), highlightbackground=BG)
            btn.configure(font=(UI_FONT, -px(12)))
            btn.pack(side="right", padx=(px(6), 0))
        make_toggle()

    label(pane, "Khóa được mã hóa DPAPI theo tài khoản Windows này. Khi dùng trợ lý, ảnh màn hình hoặc âm thanh được gửi tới dịch vụ đã chọn.",
          12, MUTED, wraplength=px(484)).pack(anchor="w", pady=(px(12), 0))

    status = label(footer, "", 12, MUTED, wraplength=px(270))
    status.pack(side="left", fill="x", expand=True)

    def submit(event=None):
        nonlocal saved
        try:
            values = {name: field.get() for name, field in fields.items()}
            new = updated(profile, values, {n for n, v in remove.items() if v.get()})
            save_profile(new)
        except ValueError as err:
            status.configure(text=str(err), fg=ERROR)
            return
        except OSError:
            status.configure(text="Không thể lưu khóa vào hồ sơ Windows.", fg=ERROR)
            return
        saved = True
        root.destroy()

    make_button(tk, footer, "Lưu và mở" if first else "Lưu khóa", submit, px,
                primary=True, name="save", highlightbackground=SURFACE).pack(side="right", padx=(px(8), 0))
    make_button(tk, footer, "Thoát" if first else "Hủy", root.destroy, px,
                primary=False, name="cancel", bg=BG, highlightbackground=BORDER_INPUT).pack(side="right")

    root.bind("<Escape>", lambda _: root.destroy())
    root.bind("<Return>", submit)
    root.update_idletasks()
    w = max(px(540), root.winfo_reqwidth())
    h = root.winfo_reqheight()
    center_window(root, w, h, parent if not first else None)
    root.deiconify()
    fields["Agnes"].focus_set()
    if first:
        root.mainloop()
    else:
        root.grab_set()
        parent.wait_window(root)
    return saved
