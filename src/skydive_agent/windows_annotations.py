"""Persistent desktop annotations for the native Windows companion."""
from __future__ import annotations

import time
import ctypes as ct
from ctypes import wintypes as wt
from dataclasses import replace
from functools import lru_cache
from math import ceil, floor, hypot
from PIL import Image, ImageColor, ImageDraw

from .annotations import Display, Mark, Notebook
from .windows_surface import Surface, face


def monitors():
    class Info(ct.Structure):
        _fields_ = [("size", wt.DWORD), ("rc", wt.RECT), ("work", wt.RECT),
                    ("flags", wt.DWORD), ("name", wt.WCHAR * 32)]

    result = []
    user = ct.windll.user32

    @ct.WINFUNCTYPE(wt.BOOL, wt.HANDLE, wt.HDC, ct.POINTER(wt.RECT), wt.LPARAM)
    def collect(handle, dc, rect, data):
        info = Info()
        info.size = ct.sizeof(info)
        if user.GetMonitorInfoW(wt.HANDLE(handle), ct.byref(info)):
            dpi, dy = wt.UINT(96), wt.UINT(96)
            try:
                ct.windll.shcore.GetDpiForMonitor(wt.HANDLE(handle), 0, ct.byref(dpi), ct.byref(dy))
            except (OSError, AttributeError):
                pass
            r = info.rc
            result.append((not (info.flags & 1), Display(info.name, r.left, r.top,
                           r.right-r.left, r.bottom-r.top, (dpi.value or 96)/96)))
        return True
    user.EnumDisplayMonitors(None, None, collect, 0)
    return [d for _, d in sorted(result, key=lambda pair: (pair[0], pair[1].name))]


@lru_cache(128)
def label_metrics(text, size, scale):
    font = face(size, True)
    box = ImageDraw.Draw(Image.new("L", (1, 1))).multiline_textbbox((0, 0), text, font=font)
    pad = round(6*scale)
    return box[2]-box[0]+2*pad, box[3]-box[1]+2*pad, pad-box[0], pad-box[1]


def measure(mark, scale):
    return label_metrics(mark.text, round(mark.size*scale), scale)[:2]


def draw_mark(image, mark, scale, x0, y0):
    pts = [(round(x-x0), round(y-y0)) for x, y in mark.points]
    rgb = ImageColor.getrgb(mark.color)
    draw = ImageDraw.Draw(image)
    if mark.kind == "label":
        x, y = pts[0]
        size = round(mark.size*scale)
        w, h, dx, dy = label_metrics(mark.text, size, scale)
        if mark.background:
            light = sum(c*k for c, k in zip(rgb, (.299,.587,.114))) > 141
            bg = (0,0,0,255) if light else (249,251,255,232)
            font = face(size, True)
            pad = round(6*scale)
            step = font.getbbox("A")[3] + 4
            for i, line in enumerate(mark.text.split("\n")):
                if line.strip():
                    l,t,r,b = draw.textbbox((x+dx,y+dy+i*step),line.rstrip(),font=font)
                    draw.rounded_rectangle((l-pad,t-pad,r+pad-1,b+pad-1),round(6*scale),fill=bg)
        draw.multiline_text((x+dx,y+dy), mark.text, fill=rgb, font=face(size, True))
    else:
        width = max(1, round(mark.size*scale))
        color = (*rgb, round((101 if mark.kind == "marker" else 249)*mark.alpha))
        draw.line(pts, fill=color, width=width, joint="curve")
        r = width//2
        for x, y in (pts[0], pts[-1]):
            draw.ellipse((x-r,y-r,x+r,y+r), fill=color)


def render(sheet, items, selected=None):
    """Rasterise only the occupied area. Composite each translucent mark once."""
    d = sheet.display
    s = d.scale
    bounds = [m.bounds(s, measure) for m in items]
    if not bounds:
        return None
    margin = ceil(9*s) if selected is not None else 2
    x = max(0, floor(min(b[0] for b in bounds))-margin)
    y = max(0, floor(min(b[1] for b in bounds))-margin)
    right = min(d.width, ceil(max(b[2] for b in bounds))+margin)
    bottom = min(d.height, ceil(max(b[3] for b in bounds))+margin)
    if x >= right or y >= bottom:
        return None
    im = Image.new("RGBA", (right-x,bottom-y))
    for mark, (l,t,r,b) in zip(items, bounds):
        xx, yy = max(x, floor(l)-2), max(y, floor(t)-2)
        w, h = min(right, ceil(r)+2)-xx, min(bottom, ceil(b)+2)-yy
        if w <= 0 or h <= 0:
            continue
        if len(items) == 1:
            draw_mark(im,mark,s,x,y)
        else:
            layer = Image.new("RGBA",(w,h))
            draw_mark(layer,mark,s,xx,yy)
            im.alpha_composite(layer,(xx-x,yy-y))
    if selected is not None:
        l,t,r,b = bounds[selected]
        draw = ImageDraw.Draw(im)
        draw.rectangle((l-x-2,t-y-2,r-x+2,b-y+2),outline="#2495ff",width=max(1,round(s)))
        radius = round(6*s)
        draw.ellipse((r-x-radius,b-y-radius,r-x+radius,b-y+radius),fill="#1679ee",outline="white",width=2)
    return im, x+d.left, y+d.top


def retract(mark, progress):
    """Trim by arc length so even a two-point line retracts smoothly."""
    pts = mark.points
    keep = 1-progress*progress*(3-2*progress)
    lengths = [hypot(b[0]-a[0],b[1]-a[1]) for a,b in zip(pts,pts[1:])]
    left = sum(lengths)*keep
    result = [pts[0]]
    for a,b,n in zip(pts,pts[1:],lengths):
        if n and left <= n:
            result.append(tuple(x+(y-x)*left/n for x,y in zip(a,b)))
            break
        result.append(b)
        left -= n
    return replace(mark,points=tuple(result),alpha=keep)


class Glass:
    """One retained surface per display plus a small moving preview and one opt-in input plane."""
    def __init__(self, client, resolve_color):
        self.client, self.root, self.tk = client, client.root, client.tk
        self.resolve_color = resolve_color
        self.book = Notebook(monitors(), measure)
        self.layers = {}
        self.preview = Surface(self.root)
        self.active = self.selected = self.gesture = None
        self.plane = self.bar = None
        self.mode = "view"
        self.hidden = False
        self.color = "#38BDF8"
        self.label_color = "#FFFFFF"
        self.dirty = set()
        self.life = {}
        self.fading = []
        self.tick = None
        self.timer = None
        self.watch = self.root.after(1250, self.check)
        self.root.bind("<Destroy>", self.dispose, add="+")

    def dispose(self, event):
        if event.widget == self.root:
            for timer in (self.timer,self.watch,self.tick):
                if timer:
                    self.root.after_cancel(timer)

    def check(self):
        try:
            displays = monitors()
            if displays and displays != self.book.displays:
                self.close()
                self.book.sync(displays)
                for key in list(self.layers):
                    if key not in {d.name for d in displays}:
                        self.layers.pop(key).close()
                for d in displays:
                    self.invalidate(d.name)
        finally:
            self.watch = self.root.after(1250, self.check)

    def menu(self, parent):
        m = self.tk.Menu(parent, tearoff=False)
        for index,d in enumerate(self.book.displays):
            title = f"Màn hình {index+1}   {d.width} × {d.height}"
            m.add_command(label=title,command=lambda name=d.name:self.open(name))
        m.add_separator()
        m.add_command(label="Hiện chú thích" if self.hidden else "Ẩn chú thích", command=self.toggle)
        if self.bar:
            m.add_separator()
            m.add_command(label="Đóng công cụ · Xem xuyên",command=self.close)
        parent.add_cascade(label="Chú thích",menu=m)

    @property
    def sheet(self):
        return self.book.sheets[self.active]

    def animate_ink(self):
        self.tick = None
        now = time.monotonic()
        u = ct.windll.user32
        fg = u.GetForegroundWindow()
        if fg and u.GetAncestor(self.root.winfo_id(),2)==fg:
            fg = 0
        for key,sheet in self.book.sheets.items():
            if self.active==key:
                continue
            for i in reversed(range(len(sheet.items))):
                m = sheet.items[i]
                if id(m) not in self.life:
                    continue
                _,deadline,owner = self.life[id(m)]
                if now >= deadline or (fg and owner and fg!=owner):
                    sheet.items.pop(i)
                    self.life.pop(id(m))
                    if m.kind!="label":
                        self.fading.append((key,m,now))
                    self.invalidate(key)
        current = {id(m) for s in self.book.sheets.values() for m in s.items}
        self.life = {i:v for i,v in self.life.items() if i in current}
        for key,_,_ in self.fading:
            if key in self.book.sheets:
                self.invalidate(key)
        self.fading = [f for f in self.fading if now-f[2]<.42]
        if self.life or self.fading:
            self.tick = self.root.after(16 if self.fading else 120,self.animate_ink)

    def expire_transient(self):
        for i,(m,_,owner) in list(self.life.items()):
            self.life[i]=(m,0,owner)

    def command(self, data):
        try:
            accepted = False
            old = {k:list(s.items) for k,s in self.book.sheets.items()}
            now = time.monotonic()
            for key in self.book.apply(data, self.resolve_color):
                if data["shape"]=="clear":
                    self.fading.extend((key,m,now) for m in old[key] if m.kind!="label")
                else:
                    m = self.book.sheets[key].items[-1]
                    if m.kind=="label" and data.get("rows"):
                        from .actions.windows_access import align_label
                        sheet = self.book.sheets[key]
                        adjusted = align_label(m,sheet.display,data["rows"],measure)
                        if adjusted is None:
                            sheet.items.pop()
                            self.client._show_caption("Không đủ khoảng trống để đặt nhãn an toàn.")
                            continue
                        m = sheet.items[-1] = adjusted
                    ttl = data.get("ttl_ms",0 if m.kind=="label" else 14000)
                    if ttl and ttl>0:
                        u = ct.windll.user32
                        owner = u.GetForegroundWindow()
                        if owner==u.GetAncestor(self.root.winfo_id(),2) or m.kind=="label":
                            owner = 0
                        self.life[id(m)] = (m,now+ttl/1000,owner)
                if self.tick:
                    self.root.after_cancel(self.tick)
                self.tick = self.root.after(16,self.animate_ink)
                if self.active == key and data["shape"] == "clear":
                    self.cancel()
                self.invalidate(key)
                accepted = True
            if data.get("ink_id") and accepted and self.timer:
                self.root.after_cancel(self.timer)
                self.flush()
            return accepted and (not self.hidden or data["shape"]=="clear")
        except (TypeError, KeyError, AttributeError, ValueError, IndexError, OverflowError):
            self.client._show_caption("Tọa độ hoặc định dạng chú thích không hợp lệ.")

    def toggle(self):
        self.close()
        self.hidden = not self.hidden
        for display in self.book.displays:
            self.invalidate(display.name)

    def invalidate(self, key):
        self.dirty.add(key)
        self.schedule()

    def schedule(self):
        if not self.timer:
            self.timer = self.root.after(12,self.flush)

    def flush(self):
        self.timer = None
        while self.dirty:
            key = self.dirty.pop()
            sheet = self.book.sheets[key]
            marks = sheet.items
            selected = self.selected if self.active == key else None
            if selected is not None and self.gesture:
                marks = marks[:selected]+marks[selected+1:]
                selected = None
            marks = marks + [retract(m,min(1,(time.monotonic()-t)/.42))
                             for k,m,t in self.fading if k==key]
            frame = None if self.hidden else render(sheet,marks,selected)
            if frame:
                if key not in self.layers:
                    self.layers[key] = Surface(self.root)
                self.layers[key].paint(*frame)
            elif key in self.layers:
                self.layers[key].hide()
                self.layers[key].free_bitmap()
        if self.gesture and self.gesture.get("preview"):
            mark = self.gesture["preview"]
            frame = render(self.sheet,[mark],0 if self.mode=="select" else None)
            if frame:
                self.preview.paint(*frame)
                return
        self.preview.hide()
        self.preview.free_bitmap()

    def cancel(self):
        self.gesture = self.selected = None
        self.preview.hide()
        if self.active:
            self.invalidate(self.active)

    def close(self):
        self.cancel()
        for win in (self.plane,self.bar):
            if win:
                win.destroy()
        self.plane = self.bar = self.active = None
        self.mode = "view"

    def place(self, win, x, y, w, h, before=-1):
        win.geometry(f"{w}x{h}+0+0")
        win.update_idletasks()
        user = self.preview.user
        hwnd = wt.HWND(user.GetAncestor(wt.HWND(win.winfo_id()),2))
        style = user.GetWindowLongW(hwnd,-20)
        user.SetWindowLongW(hwnd,-20,style | 0x08000080)
        user.SetWindowDisplayAffinity(hwnd,0x11)
        user.SetWindowPos(hwnd,wt.HWND(before),x,y,w,h,0x10)
        win.deiconify()
        user.SetWindowPos(hwnd,wt.HWND(before),x,y,w,h,0x50)

    def open(self, key):
        self.close()
        if self.hidden:
            self.toggle()
        self.active = key
        d = self.sheet.display
        self.bar = bar = self.tk.Toplevel(self.root)
        bar.withdraw()
        bar.overrideredirect(True)
        bar.attributes("-topmost",True)
        bar.configure(bg="#141a26",padx=4,pady=4)
        self.buttons = {}
        font = ("Segoe UI",-round(13*d.scale),"bold")
        def button(title, callback, color="white"):
            b = self.tk.Button(bar,text=title,command=callback,bg="#202a3b",fg=color,
                               activebackground="#335477",activeforeground="white",font=font,
                               relief="flat",bd=0,takefocus=False,padx=round(8*d.scale),pady=round(6*d.scale))
            b.pack(side="left",padx=1)
            return b
        for mode, title in (("view","Xem"),("pen","Bút"),("marker","Tô"),("label","Chữ"),
                            ("select","Chọn"),("erase","Tẩy"),("stroke","Xóa nét")):
            self.buttons[mode] = button(title,lambda m=mode:self.switch(m))
        self.swatch = button("●",self.choose_color,self.color)
        button("Xóa màn "+str(self.book.displays.index(d)+1),self.clear,"#ffa29c")
        button("✕",self.close)
        bar.bind("<Escape>",lambda _:self.close())
        bar.update_idletasks()
        w,h = bar.winfo_reqwidth(),bar.winfo_reqheight()
        self.place(bar,d.left+max(0,(d.width-w)//2),d.top+d.height-h-round(68*d.scale),w,h)
        self.switch("view")

    def clear(self):
        self.cancel()
        self.sheet.items.clear()
        self.switch("view")

    def choose_color(self):
        from tkinter.colorchooser import askcolor
        value = askcolor(self.label_color if self.mode=="label" else self.color,parent=self.bar)[1]
        if value and self.bar:
            if self.mode=="label":
                self.label_color = value
            else:
                self.color = value
            self.swatch.configure(fg=value)
            if self.selected is not None:
                marks = self.sheet.items
                marks[self.selected] = replace(marks[self.selected],color=value)
                self.invalidate(self.active)

    def switch(self, mode):
        self.cancel()
        self.mode = mode
        if self.bar:
            self.swatch.configure(fg=self.label_color if mode=="label" else self.color)
        for key,b in self.buttons.items():
            b.configure(bg="#1562bc" if key==mode else "#202a3b")
        if mode == "view":
            if self.plane:
                self.plane.destroy()
                self.plane = None
            return
        if not self.plane:
            d = self.sheet.display
            self.plane = plane = self.tk.Toplevel(self.root)
            plane.withdraw()
            plane.overrideredirect(True)
            plane.configure(bg="black")
            plane.attributes("-topmost",True,"-alpha",.01)
            plane.bind("<ButtonPress-1>",self.press)
            plane.bind("<B1-Motion>",self.move)
            plane.bind("<ButtonRelease-1>",self.release)
            plane.bind("<Button-3>",lambda _:self.switch("view"))
            plane.bind("<Escape>",lambda _:self.close())
            plane.bind("<Double-Button-1>",self.edit_label)
            self.place(plane,d.left,d.top,d.width,d.height,self.preview.owner.value)
            self.bar.lift()
        self.plane.configure(cursor="fleur" if mode=="select" else "crosshair")

    def point(self, event):
        d = self.sheet.display
        x,y = d.local(event.x_root,event.y_root)
        return max(0,min(d.width-1,x)),max(0,min(d.height-1,y))

    def edit_label(self,event):
        if self.mode != "select":
            return self.press(event)
        index = self.sheet.pick(self.point(event))
        if index is not None and self.sheet.items[index].kind=="label":
            self.prompt(self.sheet.items[index].points[0],index)
        else:
            self.press(event)

    def prompt(self,p,index=None):
        from tkinter.simpledialog import askstring
        sheet = self.sheet
        original = sheet.items[index] if index is not None else None
        text = askstring("MiniSkydive","Nội dung nhãn",parent=self.bar,
                         initialvalue=original.text if original else "")
        if not text or not text.strip() or self.active != sheet.display.name:
            return
        if original is None:
            sheet.items.append(Mark("label",(p,),self.label_color,21,text.strip()[:2048]))
        elif index < len(sheet.items) and sheet.items[index] is original:
            sheet.items[index] = replace(original,text=text.strip()[:2048])
        self.invalidate(self.active)

    def press(self,event):
        p = self.point(event)
        sheet = self.sheet
        scale = sheet.display.scale
        if self.mode == "label":
            self.prompt(p)
            return
        if self.mode == "select":
            resize = False
            if self.selected is not None:
                bounds = sheet.items[self.selected].bounds(scale,measure)
                resize = hypot(p[0]-bounds[2],p[1]-bounds[3]) <= 12*scale
            if not resize:
                self.selected = sheet.pick(p)
            self.invalidate(self.active)
            if self.selected is None:
                return
            mark = sheet.items[self.selected]
            self.gesture = dict(start=p,original=mark,preview=mark,resize=resize)
        elif self.mode in ("pen","marker"):
            mark = Mark(self.mode,(p,p),self.color,18 if self.mode=="marker" else 4)
            self.gesture = dict(start=p,preview=mark)
            self.schedule()
        elif self.mode in ("erase","stroke"):
            self.gesture = dict(start=p)
            self.move(event)

    def move(self,event):
        g = self.gesture
        if not g:
            return
        p = self.point(event)
        sheet = self.sheet
        s = sheet.display.scale
        x,y = g["start"]
        dx,dy = p[0]-x,p[1]-y
        if self.mode == "select":
            mark = g["original"]
            l,t,r,b = mark.bounds(s,measure)
            if g["resize"]:
                factor = hypot(p[0]-l,p[1]-t)/max(1,hypot(x-l,y-t))
                limit = min((sheet.display.width-l)/max(1,r-l),(sheet.display.height-t)/max(1,b-t))
                g["preview"] = mark.transform((l,t),factor=max(.05,min(limit,factor)))
            else:
                dx = min(max(-l,dx),sheet.display.width-r)
                dy = min(max(-t,dy),sheet.display.height-b)
                g["preview"] = mark.transform((l,t),(dx,dy))
        elif self.mode in ("pen","marker"):
            mark = g["preview"]
            if mark.points[-1] != p:
                g["preview"] = replace(mark,points=mark.points+(p,))
        elif self.mode == "erase":
            n = max(1,ceil(hypot(dx,dy)/(8*s)))
            for i in range(1,n+1):
                if sheet.erase((x+dx*i/n,y+dy*i/n),12*s):
                    self.invalidate(self.active)
            g["start"] = p
        elif self.mode == "stroke":
            index = sheet.pick(p)
            if index is not None:
                sheet.items.pop(index)
                self.invalidate(self.active)
                self.gesture = None
        self.schedule()

    def release(self,event):
        if not self.gesture:
            return
        self.move(event)
        g,self.gesture = self.gesture,None
        if g and "preview" in g:
            if self.mode == "select":
                self.sheet.items[self.selected] = g["preview"]
            else:
                self.sheet.items.append(g["preview"])
            self.invalidate(self.active)
