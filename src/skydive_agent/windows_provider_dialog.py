"""Local credential editor for the Windows provider chain."""
from .llm.provider_keys import save_key


def show_provider_dialog(client):
    tk, sp = client.tk, client._sp
    route = client.ai_route or {}
    win = tk.Toplevel(client.root)
    win.title("MiniSkydive • Khóa AI")
    win.attributes("-topmost", True)
    win.resizable(False, False)
    bg, fg, muted = "#16191e", "#f6f8fa", "#b2bfcc"
    win.configure(bg=bg)
    pane = tk.Frame(win, bg=bg)
    pane.pack(fill="both", expand=True, padx=sp(22), pady=sp(18))

    def label(text, color=muted, size=13, bold=False, gap=0):
        item = tk.Label(pane, text=text, font=("Segoe UI", -sp(size), "bold" if bold else "normal"),
                        bg=bg, fg=color, anchor="w", justify="left", wraplength=sp(405))
        item.pack(fill="x", pady=(sp(gap), sp(2)))
        return item

    label("Agnes AI   →   Gemini   →   xKiro", fg, 19, True)
    if route.get("enabled"):
        label("Khi gặp giới hạn, MiniSkydive tự chuyển dịch vụ. Ảnh và yêu cầu có thể được gửi đến dịch vụ kế tiếp.", gap=5)
    else:
        label("Đang dùng cấu hình riêng. Chọn lại HTTP VLM với địa chỉ Gemini trong Settings để bật chuyển tự động.", "#ffd276", gap=5)

    fields = {}
    for provider in route.get("providers", []):
        name = provider["name"]
        if name not in ("Agnes", "Gemini", "xKiro"):
            continue
        row = tk.Frame(pane, bg=bg)
        row.pack(fill="x", pady=(sp(14), sp(4)))
        tk.Label(row, bg=bg, fg=fg, text=name, font=("Segoe UI Semibold", -sp(14))).pack(side="left")
        ready = provider["configured"]
        seconds = provider["retry_in"]
        state = f"Chờ {seconds} giây" if seconds else ("Đã có khóa" if ready else "Chưa có khóa")
        tk.Label(row, bg=bg, fg="#7ee2b0" if ready and not seconds else "#ffd276",
                 text=state, font=("Segoe UI", -sp(12))).pack(side="right")
        if name == "Gemini":
            label("Dùng khóa và mô hình trong Settings.")
            continue
        entry = tk.Entry(pane, show="•", font=("Segoe UI", -sp(14)), width=38,
                         bg="#272d36", fg=fg, insertbackground=fg, relief="flat",
                         highlightthickness=1, highlightbackground="#444d5c", highlightcolor="#75b8ff")
        entry.pack(fill="x", ipady=sp(6))
        fields[name] = entry

    status = label("Để trống để giữ nguyên. Windows mã hóa khóa mới trên máy này.", gap=14)
    buttons = tk.Frame(pane, bg=bg)
    buttons.pack(fill="x", pady=(sp(12), 0))

    def save():
        try:
            for name, entry in fields.items():
                value = entry.get().strip()
                if value:
                    save_key(name, value)
                    entry.delete(0, "end")
        except ValueError as exc:
            status.configure(text=str(exc), fg="#ffacac")
            return
        except OSError:
            status.configure(text="Windows không lưu được khóa. Hãy kiểm tra quyền ghi.", fg="#ffacac")
            return
        win.destroy()
        client._sync_runtime_config_from_backend()

    for text, command, color in (("Lưu khóa", save, "#2364bf"), ("Đóng", win.destroy, "#363c46")):
        tk.Button(buttons, text=text, command=command, fg=fg, bg=color, activebackground="#455672",
                  activeforeground=fg, font=("Segoe UI Semibold", -sp(13)), bd=0, padx=sp(14),
                  pady=sp(6), cursor="hand2").pack(side="right", padx=(sp(8), 0))
    win.bind("<Escape>", lambda _: win.destroy())
    win.bind("<Return>", lambda _: save())
    win.update_idletasks()
    x = max(0, (client.screen_w - win.winfo_reqwidth()) // 2)
    y = max(0, (client.screen_h - win.winfo_reqheight()) // 2)
    win.geometry(f"+{x}+{y}")
    if "xKiro" in fields:
        fields["xKiro"].focus_set()

