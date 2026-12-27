"""Tk view of local search results. Send only an opaque selection token."""
from __future__ import annotations


def update_picker(client, kind, data):
    current = getattr(client, "_local_picker", None)
    key = data.get("key")
    if current and (not key or key == current.key or kind == "local.results"):
        if kind == "local.progress":
            current.progress(data["count"])
            return
        if kind == "local.results" and key == current.key:
            current.update(data)
            return
        current.window.destroy()
        client._local_picker = None
    if kind == "local.results":
        client._local_picker = Picker(client, data)


class Picker:
    def __init__(self, client, data):
        from .windows_login import brand
        from .windows_theme import (
            BG, BORDER_INPUT, INK, MONO_FONT, MUTED, RULE, SURFACE, UI_FONT,
            center_window, divider, make_button, set_button_enabled,
        )

        self.client, self.key = client, data["key"]
        tk, sp = client.tk, client._sp
        win = self.window = tk.Toplevel(client.root)
        win.withdraw()
        brand(win)
        win.title("MiniSkydive · Tìm trên máy")
        win.configure(bg=BG)
        win.attributes("-topmost", True)
        w, h = min(sp(680), client.screen_w - 48), min(sp(440), client.screen_h - 90)

        bar = tk.Frame(win, bg=SURFACE, padx=sp(20), pady=sp(12))
        bar.pack(fill="x", side="bottom")
        divider(tk, win, side="bottom")

        pane = tk.Frame(win, bg=BG, padx=sp(22), pady=sp(16))
        pane.pack(fill="both", expand=True)

        def label(parent, text, size=13, color=MUTED, bold=False):
            widget = tk.Label(parent, text=text, bg=parent["bg"], fg=color,
                              font=(UI_FONT, -sp(size), "bold" if bold else "normal"),
                              anchor="w", justify="left", wraplength=w - sp(54), bd=0)
            widget.pack(fill="x", pady=sp(2))
            return widget

        label(pane, data["title"][:85], 17, INK, True)
        self.state = label(pane, "", 13, MUTED)

        self.detail = tk.Label(bar, text="", bg=SURFACE, fg=MUTED,
                               font=(UI_FONT, -sp(12)), anchor="w", justify="left",
                               wraplength=w - sp(210), bd=0)
        self.detail.pack(side="left", fill="x", expand=True)

        self.open_button = make_button(tk, bar, "Mở", self.choose, sp, primary=True, highlightbackground=SURFACE)
        self.open_button.pack(side="right", padx=(sp(8), 0))
        make_button(tk, bar, "Hủy", self.cancel, sp, primary=False,
                    bg=BG, highlightbackground=BORDER_INPUT).pack(side="right")

        frame = tk.Frame(pane, bg=SURFACE, highlightthickness=1, highlightbackground=RULE)
        frame.pack(fill="both", expand=True, pady=(sp(10), 0))
        scroll = tk.Scrollbar(frame, orient="vertical")
        scroll.pack(side="right", fill="y")
        self.list = tk.Listbox(frame, activestyle="none", bg=BG, fg=INK,
                               selectbackground=INK, selectforeground=BG,
                               highlightthickness=1, highlightbackground=BG, highlightcolor=INK,
                               font=(MONO_FONT, -sp(13)), relief="flat", bd=0, exportselection=False,
                               yscrollcommand=scroll.set)
        self.list.pack(fill="both", expand=True, padx=sp(2), pady=sp(2))
        scroll.configure(command=self.list.yview)
        self.rows = []
        self.list.bind("<<ListboxSelect>>", self.selection)
        self.list.bind("<Double-1>", self.choose)
        win.bind("<Return>", self.choose)
        win.bind("<Escape>", self.cancel)
        win.protocol("WM_DELETE_WINDOW", self.cancel)
        self.update(data)
        center_window(win, w, h)
        win.deiconify()
        self.list.focus_set()

    def selected(self):
        ids = self.list.curselection()
        return self.rows[ids[0]] if ids and ids[0] < len(self.rows) else None

    def selection(self, *_):
        from .windows_theme import set_button_enabled
        row = self.selected()
        set_button_enabled(self.open_button, bool(row), primary=True)
        self.detail.configure(text=(("Xác nhận trước khi chạy: " if row["confirm"] else "")
                                    + row["detail"]) if row else "Chọn một kết quả để xem đường dẫn.")

    def progress(self, count):
        self.state.configure(text=f"Đang tìm ({count:,} thư mục). Chọn kết quả hoặc nhấn Esc để dừng.")

    def update(self, data):
        previous = self.selected()
        self.rows = data["rows"]
        self.list.delete(0, "end")
        for i, row in enumerate(self.rows):
            title = row["title"][:24]
            self.list.insert("end", f"  {row['kind']:<9}  {title:<24}  {row['detail']}")
            if previous and previous["token"] == row["token"]:
                self.list.selection_set(i)
                self.list.see(i)
        self.selection()
        if data["done"]:
            self.state.configure(text="Hiển thị 200 kết quả. Nhập tên cụ thể hơn để thu hẹp."
                                 if data["truncated"] else f"{len(self.rows)} kết quả")
        else:
            self.progress(data["count"])

    def choose(self, *_):
        row = self.selected()
        if row and self.client._post_net("json", {"type": "local.choose",
                                                "data": {"key": self.key, "token": row["token"]}}):
            self.open_button.configure(state="disabled")

    def cancel(self, *_):
        self.client._on_stop_clicked()
        update_picker(self.client, "local.dismiss", {"key": self.key})
