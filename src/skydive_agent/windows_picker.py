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
        self.client, self.key = client, data["key"]
        tk, sp = client.tk, client._sp
        win = self.window = tk.Toplevel(client.root)
        win.title("MiniSkydive • Tìm trên máy")
        win.configure(bg="#171a1f")
        win.attributes("-topmost", True)
        w, h = min(sp(680), client.screen_w - 48), min(sp(430), client.screen_h - 90)
        win.geometry(f"{w}x{h}+{(client.screen_w-w)//2}+{(client.screen_h-h)//2}")
        pane = tk.Frame(win, bg="#171a1f")
        pane.pack(fill="both", expand=True, padx=sp(18), pady=sp(14))

        def label(text, bold=False):
            widget = tk.Label(pane, text=text, bg="#171a1f", fg="#f1f5fa" if bold else "#bbc6d4",
                              font=("Segoe UI", -sp(17 if bold else 13), "bold" if bold else "normal"),
                              anchor="w", justify="left", wraplength=w-sp(50))
            widget.pack(fill="x", pady=sp(3))
            return widget

        label(data["title"][:85], True)
        self.state = label("")
        bar = tk.Frame(pane, bg="#171a1f")
        bar.pack(fill="x", side="bottom", pady=sp(6))
        for text, function, color in (("Mở", self.choose, "#2165be"), ("Hủy", self.cancel, "#384353")):
            button = tk.Button(bar, text=text, command=function, font=("Segoe UI Semibold", -sp(14)),
                               bg=color, fg="white", activebackground="#446597", activeforeground="white",
                               relief="flat", padx=sp(20), pady=sp(5))
            button.pack(side="right", padx=sp(3))
            if text == "Mở":
                self.open_button = button
        self.detail = label("")
        self.detail.pack_configure(side="bottom")
        frame = tk.Frame(pane, bg="#242933")
        frame.pack(fill="both", expand=True, pady=sp(6))
        scroll = tk.Scrollbar(frame, orient="vertical")
        scroll.pack(side="right", fill="y")
        self.list = tk.Listbox(frame, activestyle="none", bg="#242933", fg="#eff3f9",
                               selectbackground="#235b9c", selectforeground="white", highlightthickness=0,
                               font=("Segoe UI", -sp(15)), relief="flat", exportselection=False,
                               yscrollcommand=scroll.set)
        self.list.pack(fill="both", expand=True)
        scroll.configure(command=self.list.yview)
        self.rows = []
        self.list.bind("<<ListboxSelect>>", self.selection)
        self.list.bind("<Double-1>", self.choose)
        win.bind("<Return>", self.choose)
        win.bind("<Escape>", self.cancel)
        win.protocol("WM_DELETE_WINDOW", self.cancel)
        self.update(data)
        self.list.focus_set()

    def selected(self):
        ids = self.list.curselection()
        return self.rows[ids[0]] if ids and ids[0] < len(self.rows) else None

    def selection(self, *_):
        row = self.selected()
        self.open_button.configure(state="normal" if row else "disabled")
        self.detail.configure(text=(("Kiểm tra trước khi chạy • " if row["confirm"] else "")
                                    + row["detail"]) if row else "Chọn một kết quả để xem đường dẫn.")

    def progress(self, count):
        self.state.configure(text=f"Đang tìm • Đã duyệt {count:,} thư mục. Có thể chọn ngay hoặc nhấn Esc để dừng.")

    def update(self, data):
        previous = self.selected()
        self.rows = data["rows"]
        self.list.delete(0, "end")
        for i, row in enumerate(self.rows):
            self.list.insert("end", f"  {row['kind']}   ·   {row['title']}     —     {row['detail']}")
            if previous and previous["token"] == row["token"]:
                self.list.selection_set(i)
                self.list.see(i)
        self.selection()
        if data["done"]:
            self.state.configure(text="Hiển thị 200 kết quả. Nhập tên cụ thể hơn để thu hẹp."
                                 if data["truncated"] else f"{len(self.rows)} kết quả • Chọn mục cần mở")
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
