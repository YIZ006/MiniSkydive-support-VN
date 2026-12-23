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
    cfg.agent.watch_max_edge = 1280
    cfg.agent.jpeg_quality = 60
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

    first = parent is None
    if first:
        enable_windows_dpi_awareness()
    root = tk.Tk() if first else tk.Toplevel(parent)
    root.withdraw()
    from .windows_login import brand
    brand(root)
    root.title("MiniSkydive VN · Thiết lập" if first else "MiniSkydive VN · Khóa AI")
    root.resizable(False, False)
    if not first:
        root.attributes("-topmost", True)
    profile = load_profile()
    saved = False
    scale = min(root.winfo_fpixels("1i")/96, (root.winfo_screenheight()-90)/590,
                (root.winfo_screenwidth()-40)/520)
    def px(n):
        return max(1, round(n*scale))

    bg, fg, dim, cyan = "#111720", "#f4f7ff", "#abbcd0", "#74cdff"
    root.configure(bg=bg)
    pane = tk.Frame(root, bg=bg, padx=px(26), pady=px(19))
    pane.pack(fill="both", expand=True)

    def label(box, text, size=13, color=dim, bold=False, **opts):
        return tk.Label(box, text=text, bg=bg, fg=color, justify="left", anchor="w",
                        font=("Segoe UI", -px(size), "bold" if bold else "normal"), **opts)

    label(pane, "MINISKYDIVE   /   WINDOWS", 12, cyan, True).pack(anchor="w")
    label(pane, "Kết nối trợ lý" if first else "Quản lý khóa API", 25, fg, True).pack(anchor="w", pady=(px(3),0))
    label(pane, "Nhập ít nhất một khóa AI. Mini ưu tiên Agnes để thao tác nhanh,\nGemini để lập kế hoạch và xKiro để dự phòng." if first else
          "Để trống để giữ khóa cũ. Đánh dấu Xóa để gỡ khóa đã lưu.\nKhóa mới chỉ được kiểm tra khi sử dụng dịch vụ.").pack(anchor="w", pady=(px(3),px(4)))
    fields, remove = {}, {}
    for n, name in enumerate(PROVIDERS):
        row = tk.Frame(pane, bg=bg)
        row.pack(fill="x", pady=(px(8),px(3)))
        title = ("Agnes AI", "Gemini", "xKiro", "Deepgram  ·  Giọng nói tiếng Việt")[n]
        label(row, title, 14, fg, True).pack(side="left")
        if profile.get(name):
            remove[name] = tk.BooleanVar(master=root)
            tk.Checkbutton(row, text="Xóa", variable=remove[name], bg=bg, activebackground=bg,
                           fg=dim, activeforeground=fg, selectcolor="#223049", bd=0,
                           highlightthickness=0, font=("Segoe UI",-px(12))).pack(side="right")
            label(row, "Đã lưu", 12, "#74dfb3").pack(side="right")
        else:
            label(row, "Tùy chọn" if n == 3 else f"Ưu tiên {n+1}", 12).pack(side="right")
        entry = tk.Entry(pane, name=name.lower(), width=53, font=("Segoe UI", -px(14)),
                         fg=fg, bg="#1b2636", insertbackground=fg, show="●", relief="flat", bd=0,
                         highlightthickness=1, highlightcolor=cyan, highlightbackground="#32445b")
        entry.pack(fill="x", ipady=px(6))
        fields[name] = entry

    label(pane, "Windows mã hóa khóa theo tài khoản này. Khi thực hiện lệnh, AI có thể nhận ảnh màn hình và điều khiển máy. Khi bật mic, âm thanh được gửi tới Deepgram.",
          12, dim, wraplength=px(425)).pack(anchor="w", pady=(px(11),0))
    status = label(pane, "Có thể dùng bàn phím nếu chưa có Deepgram.", 12, cyan, wraplength=px(425))
    status.pack(anchor="w",pady=(px(5),px(8)))
    actions = tk.Frame(pane,bg=bg)
    actions.pack(fill="x")

    def submit(event=None):
        nonlocal saved
        try:
            values = {name: field.get() for name,field in fields.items()}
            new = updated(profile, values, {n for n,v in remove.items() if v.get()})
            save_profile(new)
        except ValueError as err:
            status.configure(text=str(err), fg="#ffaba6")
            return
        except OSError:
            status.configure(text="Không thể lưu khóa vào hồ sơ Windows.", fg="#ffaba6")
            return
        saved = True
        root.destroy()

    def button(text, fn, color, name):
        tk.Button(actions, text=text, command=fn, bg=color, fg=fg, bd=0, name=name,
                  font=("Segoe UI Semibold",-px(14)), padx=px(16), pady=px(7), cursor="hand2",
                  activebackground="#325782",activeforeground=fg).pack(side="right",padx=(px(8),0))
    button("Lưu và mở" if first else "Lưu khóa",submit,"#1765ce","save")
    button("Thoát" if first else "Hủy",root.destroy,"#283445","cancel")
    root.bind("<Escape>",lambda _:root.destroy())
    root.bind("<Return>",submit)
    root.update_idletasks()
    w,h = root.winfo_reqwidth(),root.winfo_reqheight()
    root.geometry(f"+{max(0,(root.winfo_screenwidth()-w)//2)}+{max(0,(root.winfo_screenheight()-h)//2)}")
    root.deiconify()
    fields["Agnes"].focus_set()
    if first:
        root.mainloop()
    else:
        root.grab_set()
        parent.wait_window(root)
    return saved
