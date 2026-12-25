"""Windows floating controls. All drawing and input stay on the Tk thread."""
from __future__ import annotations

import ctypes
import math
import re
import time
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .windows_surface import (
    EDITOR_FILL, CaptionFlow, Surface, bubble, display_text, face, mask, plate, restore_stack, smooth,
)
from .windows_ime import VietnameseIME


def _orb(size, phase, active):
    """A soft, rotating wave of blue with a scalloped, illuminated rim."""
    y, x = np.mgrid[-1:1:complex(size), -1:1:complex(size)]
    t = phase * math.tau / 36
    a = np.arctan2(y, x)
    r = np.hypot(x, y)
    boundary = .89 + .058*np.cos(6*a + t) + .027*np.sin(3*a - 2*t)
    d = r / boundary
    light = np.clip(.18 + .62*d**2 - .14*y + .09*np.sin(3*a + 5*r - t)*r, 0, 1)
    light += .18*np.exp(-((d - .92)/.08)**2)
    glint = np.exp(-((x-.32*np.cos(t))**2 + (y-.3*np.sin(t))**2)/.18)
    light = np.clip(light + .22*glint, 0, 1)
    colors = (["#2b2283", "#4253e8", "#67bcff", "#ecf9ff"] if active else
              ["#0040aa", "#008ded", "#5fdcff", "#f3fcff"])
    palette = np.array([list(bytes.fromhex(c[1:])) for c in colors])
    rgb = [np.interp(light, [0, .36, .68, 1], channel) for channel in palette.T]
    return Image.fromarray(np.dstack([*rgb, np.clip((1-d)*size*.45+.5,0,1)*255]).astype("uint8"))


@lru_cache(maxsize=64)
def _glyph(name, size, hover=False):
    """Rasterise the small line icons at 4x for fractional monitor scales."""
    n = size * 4
    k = n / 32
    im = Image.new("RGBA", (n, n))
    draw = ImageDraw.Draw(im)
    def box(*args):
        return tuple(round(v*k) for v in args)
    def line(*args, width=1.35):
        draw.line(box(*args), fill="white", width=round(width*k), joint="curve")

    if hover and name not in ("stop", "send"):
        draw.ellipse(box(3, 3, 29, 29), "#ffffff35")
    if name in ("mic", "live"):
        if name == "live":
            draw.ellipse(box(3, 3, 29, 29), "#327dd3" if not hover else "#1e65b5")
        draw.rounded_rectangle(box(13.2, 8.7, 18.8, 17.8), 2.8*k,
                               outline="white", width=round(1.2*k))
        draw.arc(box(10.5, 9.7, 21.5, 20.7), 0, 180, fill="white", width=round(1.2*k))
        line(16, 20, 16, 23)
    elif name in ("stop", "send"):
        draw.ellipse(box(5, 5, 27, 27), "#dbe6f0" if hover else "#fcfcfd")
        if name == "stop":
            draw.rounded_rectangle(box(12, 12, 20, 20), 1.7*k, fill="#1d2126")
        else:
            draw.ellipse(box(5, 5, 27, 27), "#1d2126")
            line(16, 21, 16, 11, width=1.8)
            line(11.5, 15.5, 16, 11, 20.5, 15.5, width=1.8)
    elif name == "more":
        for y, x in ((11,13),(16,19),(21,14)):
            line(9,y,23,y)
            draw.ellipse(box(x-2,y-2,x+2,y+2), "white")
    elif name == "close":
        line(11.5, 11.5, 20.5, 20.5)
        line(11.5, 20.5, 20.5, 11.5)
    return im.resize((size, size), Image.Resampling.LANCZOS)


def paste(target, artwork, x, y, opacity):
    if opacity < 1:
        artwork = artwork.copy()
        artwork.putalpha(artwork.getchannel("A").point(lambda a: round(a*opacity)))
    target.alpha_composite(artwork,(x-artwork.width//2,y-artwork.height//2))


def spring(value, velocity, goal, elapsed, speed=25.):
    """Critically damped motion, continuous even when new keystrokes retarget it."""
    delta = value - goal
    b = velocity + speed * delta
    decay = math.exp(-speed * elapsed)
    value = goal + (delta + b*elapsed)*decay
    velocity = (velocity - speed*b*elapsed)*decay
    if abs(value-goal)<(.002 if goal in (0.,1.) else .25) and abs(velocity)<(.1 if goal in (0.,1.) else 10):
        return float(goal), 0.
    return value, velocity


def make_input(tk, parent, **kwargs):
    class Composer(tk.Text):
        # Same interface as the legacy single-line entry for the submit handler.
        def get(self, index1="1.0", index2="end-1c"):
            return super().get(index1,index2)

        def delete(self, index1, index2=None):
            return super().delete("1.0" if index1==0 else index1,index2)

        def insert(self, index, chars, *args):
            return super().insert("1.0" if index==0 else index, display_text(chars), *args)

        def paste_text(self, event):
            # Clean pasted controls once. Never rewrite an active IME composition.
            try:
                text = display_text(self.clipboard_get())
            except tk.TclError:
                return
            if text:
                self.edit_separator()
                if self.tag_ranges("sel"):
                    self.delete("sel.first", "sel.last")
                self.insert("insert", text)
                self.see("insert")
                self.edit_separator()
            return "break"

        def icursor(self,index):
            self.mark_set("insert","end-1c" if index=="end" else index)
            self.see("insert")

        def select_all(self,event):
            self.tag_add("sel","1.0","end-1c")
            return "break"

        def trim_selection(self, event):
            # Tk double/triple click can include the mandatory final newline,
            # painting a full-width blue block even in an empty editor.
            if "sel" in self.tag_names("end-1c"):
                self.tag_remove("sel", "end-1c", "end")
            # Keep real line breaks in the selection for copying, but don't
            # paint from the last character to the right edge of the widget.
            self.tag_remove("line_breaks", "1.0", "end")
            selected = self.tag_ranges("sel")
            if selected:
                first, last = (int(str(index).split(".")[0]) for index in (selected[0], selected[-1]))
                if first < last:
                    spans = [index for n in range(first, last)
                             for index in (f"{n}.end", f"{n+1}.0")]
                    self.tag_add("line_breaks", *spans)

    entry = Composer(parent, wrap="word", width=1, height=1, padx=0, pady=0,
                     undo=True, maxundo=100, **kwargs)
    entry.tag_configure("line_breaks", background=entry["background"])
    entry.tag_raise("line_breaks", "sel")
    entry.bind("<Control-a>",entry.select_all)
    entry.bind("<<Selection>>", entry.trim_selection)
    entry.bind("<<Paste>>",entry.paste_text)
    entry.bind("<Shift-Return>",lambda e: (entry.insert("insert","\n"),"break")[1])
    return entry


class FloatingCompanion:
    """The right control is stationary. Only the left edge changes with mode."""
    def __init__(self, client, key):
        from tkinter import font
        self.client, self.root, self.sp = client, client.root, client._sp
        tk, root, sp = client.tk, client.root, client._sp
        # Tk's colour key only handles input. The picture lives on a true alpha
        # window underneath it, and the native IME editor has its own surface.
        root.configure(bg=key)
        root.attributes("-transparentcolor", key, "-alpha", .01)
        self.canvas = tk.Canvas(root, bg=key, bd=0, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.create_rectangle(0,0,1,1,tags="hit",fill="#202124",outline="")
        self.font = font.Font(root=root, family="Segoe UI", size=-sp(13))
        if self.font.actual("family").casefold() != "segoe ui":
            self.font.configure(family="Tahoma")
        self.editor = tk.Toplevel(root)
        self.editor.withdraw()
        self.editor.overrideredirect(True)
        self.editor.attributes("-topmost",True, "-alpha",.97)
        self.editor.configure(bg=EDITOR_FILL)
        self.draft = tk.StringVar(master=root)
        self.entry = make_input(tk,self.editor, font=self.font,
                              relief="flat", bd=0, highlightthickness=0, fg="white",
                              bg=EDITOR_FILL, insertbackground="white", insertwidth=sp(1),
                              selectbackground="#2867ac", selectforeground="white")
        self.entry.pack(fill="both",expand=True)
        self.ime = VietnameseIME(self.editor)
        self.preedit = None
        self.composing = ""
        self.editing = self.hover = self.folded = False
        self.drag = self.pointer = self.hot = None
        self.targets = {}
        self.layout = self.previous = None
        self.last_paint = time.perf_counter()
        self.mix = 1.
        self.focus_light = self.hover_light = 0.
        self.width = self.goal_width = sp(240)
        self.extent, self.speed = float(self.width), 0.
        self.extra = self.extra_goal = self.height_speed = self.height_float = 0
        self.flower = self.flower_speed = self.flower_goal = 0.
        self.header = 0
        self.rebound = None
        self._measure_key = None
        self.w, self.h = sp(240)+2*sp(30), 2*sp(18)
        self.anchor = client.screen_w//2 + sp(240)//2 - self.h//2
        self.dock = self.top = sp(18)
        if ctypes.windll.user32.FindWindowW(None, "Skydive"):
            self.anchor += sp(320) if client.screen_w >= sp(960) else sp(248)
        self.surface = Surface(root)
        from .windows_notes import Notes
        self.notes = Notes(client)
        self.popup = Surface(root)
        self.pointer_surface = Surface(root)
        self.flow = CaptionFlow()
        self.cap_state = None
        self.editor_rect = None
        self.shortcut = ""
        self.shown = True
        self.visibility = 0.
        self.welcome = None
        self._dirty = True
        self._last_tick = self._dpi_check = self._stack_check = self.last_paint
        self.position()
        self.entry.bind("<FocusIn>", lambda _: self.focus_entry())
        self.entry.bind("<Return>", self.submit)
        self.entry.bind("<Escape>", self.escape)
        self.entry.bind("<FocusOut>", self.blur)
        self.entry.bind("<<Modified>>",self._modified)
        self.draft.trace_add("write", lambda *_: self.refresh())
        for win in (root,self.editor):
            win.bind("<Control-comma>", lambda _: client._open_settings_dialog())
            win.bind("<Control-d>", lambda _: self.mic())
            win.bind("<Button-3>", self.menu)
            win.bind("<Enter>", lambda _: self.set_hover(True))
            win.bind("<Leave>", self._leave)
        self.canvas.bind("<ButtonPress-1>", self.press)
        self.canvas.bind("<B1-Motion>", self.motion)
        self.canvas.bind("<ButtonRelease-1>", self.release)
        self.canvas.bind("<Motion>", self.point)
        self.refresh()
        self._timer = None
        self._hover_after = None
        root.bind("<Destroy>", self._teardown, add="+")
        self.animate()

    def _modified(self,event=None):
        if self.entry.edit_modified():
            self.entry.edit_modified(False)
            self.draft.set(self.entry.get())

    def _show_composition(self):
        text = self.ime.pending if self.editing else ""
        if text == self.composing:
            return
        self.composing = text
        if text:
            if self.preedit is None:
                if self.entry.tag_ranges("sel"):
                    self.entry.edit_separator()
                    self.entry.delete("sel.first", "sel.last")
                # An embedded window occupies space without inserting any
                # characters in the draft, clipboard or submitted request.
                self.preedit = self.client.tk.Label(
                    self.entry, font=self.font, fg="#ddf1ff", bg=self.entry["background"],
                    borderwidth=0, highlightthickness=0, padx=0, pady=0, takefocus=False,
                )
                self.entry.window_create("insert", window=self.preedit, align="center")
            self.preedit.configure(text=text)
            self.entry.see("insert")
        elif self.preedit is not None:
            # Destroying the label alone leaves an invisible character in
            # Tk's index space, costing one extra Backspace per word.
            if self.preedit.winfo_exists():
                self.entry.configure(undo=False)
                try:
                    self.entry.delete(str(self.preedit))
                finally:
                    self.entry.configure(undo=True)
            self.preedit = None
        self.refresh()

    def _leave(self,event):
        if self._hover_after:
            self.root.after_cancel(self._hover_after)
        self._hover_after = self.root.after(90,self.check_hover)

    def _teardown(self,event):
        if event.widget == self.root and self._hover_after:
            self.root.after_cancel(self._hover_after)
        if event.widget == self.root and self._timer:
            self.root.after_cancel(self._timer)
            self._timer = None

    def menu(self, event):
        c = self.client
        menu = c.tk.Menu(self.root, tearoff=False, font=self.font)
        menu.add_command(label="Nhập yêu cầu", command=self.edit)
        if self.shortcut:
            menu.add_command(label="Ẩn Mini", accelerator=self.shortcut, command=self.toggle)
        else:
            menu.add_command(label="Phím gọi Mini chưa khả dụng", state="disabled")
        menu.add_command(label="Xem lại ghi chú gần nhất", command=self.notes.replay,
                         state="normal" if self.notes.last else "disabled")
        menu.add_command(label="Ẩn ghi chú", command=self.notes.hide)
        menu.add_command(label="Gọi lại yêu cầu gần nhất", command=c._recall_request,
                         state="normal" if c._last_request else "disabled")
        menu.add_command(label="Mở rộng" if self.compact else "Thu gọn",
                         command=self.edit if self.compact else self.collapse)
        menu.add_command(label="Tắt mic" if c.live_on else "Bật mic",
                         accelerator="Ctrl+D", command=self.mic)
        menu.add_command(label="Dừng", command=self.stop)
        menu.add_separator()
        menu.add_command(label="Cài đặt", accelerator="Ctrl+,", command=c._open_settings_dialog)
        if getattr(c, "glass", None):
            c.glass.menu(menu)
        menu.add_command(label="Xóa chú thích màn hình chính", command=c.clear_ink)
        menu.add_command(label="Thoát MiniSkydive", command=c._quit_app)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
            menu.destroy()

    def welcome_today(self):
        if self.welcome and self.shown:
            message = self.welcome.message(self.shortcut)
            if message:
                self.notes.add(message, remember=False)

    def toggle(self):
        self.shown = not self.shown
        self.drag = self.hot = None
        self.set_hover(False)
        self._dirty = True
        if self.shown:
            self.root.deiconify()
            self.canvas.itemconfigure("hit", state="normal")
            if not self.client.task_active and not self.client.live_on:
                self.focus_entry()
                self._editor()
                self.entry.focus_force()
            self.welcome_today()
        else:
            self.canvas.itemconfigure("hit", state="hidden")
            self.notes.hide()
            self.popup.hide()
            self.pointer_surface.hide()
            self.cap_state = None
            self.editor.withdraw()
            self.editor_rect = None
            self.editing = False
            self.refresh()

    def collapse(self):
        self.folded = True
        self.blur()

    def focus_entry(self):
        self.editing = True
        self.folded = False
        self.refresh()

    def edit(self):
        self.focus_entry()
        self._editor()
        self.entry.focus_force()
        self.entry.icursor("end")

    def blur(self, _event=None):
        self.editing = False
        self.refresh()

    def submit(self, _event=None):
        if self.ime.pending:
            self.ime.complete()
            self.entry.after_idle(self._submit_committed)
            return "break"
        return self._submit_committed()

    def _submit_committed(self):
        if self.ime.pending:
            return "break"
        self._show_composition()
        if self.client._on_submit_text():
            self._modified()
            self.entry.edit_reset()
            self.blur()
            self.root.focus_set()
        return "break"

    def escape(self, _event=None):
        if self.client.task_active:
            self.stop()
        self.blur()
        self.root.focus_set()
        return "break"

    def mic(self):
        # Voice can cover a draft. Clicking the flower restores it.
        self.folded = False
        self.blur()
        self.client._toggle_mic()

    def stop(self):
        c = self.client
        end_voice = c.live_on and not c.task_active
        c._on_stop_clicked()
        if end_voice:
            self.folded = False
            c._toggle_mic()

    def set_hover(self, value):
        if self.hover != value:
            self.hover = value
            if not value:
                self.hot = None
            self._dirty = True

    def check_hover(self):
        x, y = self.root.winfo_pointerxy()
        if not self.drag and not (self.anchor+self.h//2-self.width-self.sp(30) <= x < self.x+self.w
                                  and self.y <= y < self.y+self.header+self.h+self.extra):
            self.set_hover(False)

    def target(self, event):
        for name, (cx, cy) in self.targets.items():
            if abs(event.x-cx) < self.sp(14) and abs(event.y-cy) < self.sp(15):
                return name
        return "body"

    def point(self, event):
        name = self.target(event)
        if self.hot != name:
            self.hot = name
            self.canvas.configure(cursor="hand2" if name != "body" or self.compact else "xterm")
            self._dirty = True

    def press(self, event):
        self.rebound = None
        self.drag = (event.x_root,event.y_root,self.anchor,self.top,self.target(event))
        self._dirty = True

    def motion(self, event):
        if not self.drag:
            return
        x, y, anchor, top, name = self.drag
        dx, dy = event.x_root-x, event.y_root-y
        if name in ("more", "close"):
            return
        if name == "drag" or abs(dx)+abs(dy) >= self.sp(3):
            self.drag = (x,y,anchor,top,"drag")
            self.anchor = anchor+dx
            # The stored vertical position is always docked. Show only a small elastic pull.
            self.top = self.dock + round(self.sp(9)*math.tanh((top-self.dock+dy)/self.sp(105)))
            self.position()
            self._resize_goal()

    def release(self, event):
        if not self.drag:
            return
        self.motion(event)
        name = self.drag[-1]
        self.drag = None
        self._dirty = True
        if self.top != self.dock:
            self.rebound = (time.perf_counter(),self.top)
        if name == "drag":
            self.check_hover()
            return
        if name != self.target(event):
            return
        if name == "more":
            self.root.after_idle(lambda: self.client._open_settings_dialog("ui"))
        elif name == "close":
            self.client._quit_app()
        elif name in ("mic", "live"):
            self.mic()
        elif name == "stop":
            self.stop()
        elif name == "send":
            self.submit()
        else:
            self.edit()

    def position(self):
        c, sp = self.client, self.sp
        radius, rail = self.h//2, sp(30)
        self.anchor = max(sp(240)+rail-radius,min(self.anchor,c.screen_w-rail-radius))
        self.top = max(0,min(self.top,self.dock+sp(9)))
        self.width = min(self.width,self.anchor+radius-rail)
        self.w = max(self.width,sp(240))+2*rail
        self.x, self.y = self.anchor+rail+radius-self.w,self.top
        geometry = (self.w,self.header+self.h+self.extra,self.x,self.y)
        if geometry != getattr(self,"geometry",None):
            self.geometry = geometry
            self.root.geometry(f"{geometry[0]}x{geometry[1]}+{self.x}+{self.y}")
        if self.surface.visible and self.surface.size == (self.w+2*sp(15), self.header+self.h+self.extra+2*sp(15)):
            dest = self.x-sp(15),self.y-sp(15)
            if self.surface.xy != dest:
                self.surface.move(*dest)
        if self.popup.visible:
            dest = self._bubble_xy(*self.popup.size)
            if self.popup.xy != dest:
                self.popup.move(*dest)
        if self.editor_rect:
            self._editor()

    def _resize_goal(self):
        sp = self.sp
        draft = self.draft.get()
        if self.composing:
            draft = self.entry.get("1.0", "insert")+self.composing+self.entry.get("insert", "end-1c")
        self.extra_goal = 0
        self.flower_goal = float(self.compact and (self.client.live_on or self.client.task_active))
        if self.compact:
            label = self.layout[1]
            self.goal_width = min(sp(240),max(sp(110),round(face(sp(13),True).getlength(label))+sp(60)))
        elif self.editing or draft:
            # Measure rendered text, not character count. Leave room before the caret
            # hits the edge so normal typing never scrolls the line horizontally.
            limit = min(sp(700), self.anchor+self.h//2-sp(30))
            key = (draft,limit,sp(13),self.client.live_on,self.client.task_active)
            if key != self._measure_key:
                spare = self._reserve()
                lengths = [self.font.measure(line) for line in draft.split("\n")]
                longest = min(max(lengths), limit)
                target = min(limit,sp(294)+max(0,longest-sp(24)))
                rows = len(lengths)
                if longest > target-spare-sp(8):
                    # Match native Tk word wrapping, including long tokens with no spaces.
                    rows = 0
                    for line in draft.split("\n"):
                        rows += 1
                        if self.font.measure(line) <= target-spare-sp(8):
                            continue
                        width = 0
                        for word in re.findall(r"\S+|\s+",line):
                            pixels = self.font.measure(word)
                            if width and width+pixels>target-spare-sp(8):
                                rows += 1
                                width = 0
                            width += pixels
                            if width>target-spare-sp(8):
                                add,width = divmod(width,target-spare-sp(8))
                                rows += add
                            if rows >= 5:
                                break
                        if rows >= 5:
                            break
                self._measure_key = key
                self._measured = target,(min(5,rows)-1)*self.font.metrics("linespace")
            self.goal_width,self.extra_goal = self._measured
        else:
            self.goal_width = sp(240)

    def _reserve(self):
        return self.sp(24)+(2+int(self.client.task_active or self.client.live_on))*self.sp(29)

    def _editor(self):
        sp = self.sp
        if not self.shown or (not self.editing and (not self.draft.get() or self.compact)):
            if self.editor_rect:
                self.editor.withdraw()
                self.editor_rect = None
            return
        # Fixed space for Send from the first character, so typing never moves the caret.
        w = max(sp(8),self.width-self._reserve())
        line = self.font.metrics("linespace")
        h = line+self.extra
        x = self.anchor+self.h//2-self.width+sp(15)
        y = self.top+self.header+(self.h-line)//2
        rect = (x,y,w,h)
        if rect != self.editor_rect:
            self.editor.geometry(f"{w}x{h}+{x}+{y}")
        if not self.editor_rect:
            self.editor.deiconify()
            self.editor.lift()
        if rect != self.editor_rect and self.editing:
            self.entry.after_idle(self.entry.see,"insert")
        self.editor_rect = rect
        opacity = smooth((self.width/self.sp(240)-.73)/.27)
        light = self.focus_light if self.editing and not self.draft.get() else 1.
        alpha = max(.01,.96*opacity*light*smooth((self.visibility-.78)/.22))
        if getattr(self,"_editor_opacity",None) != alpha:
            self.editor.attributes("-alpha",alpha)
            self._editor_opacity = alpha

    def refresh(self):
        c, sp = self.client,self.sp
        draft = self.draft.get()
        offline = c.status_label.lower() in ("connecting","reconnecting","offline")
        busy = c.task_active
        compact = not self.editing and (self.folded or (not offline and (c.live_on or (busy and not draft))))
        label = c.status_label if offline or compact else "Control computer"
        if compact and not busy and not offline:
            label = ("Listening" if c.status_label.lower() in ("idle","paused") else c.status_label) if c.live_on else "Control"
        if self.editing or (draft and not compact):
            label = ""
        buttons = ["stop" if compact and (busy or c.live_on) else "live" if c.live_on and not offline else "mic"]
        if not compact:
            if busy or c.live_on:
                buttons.insert(0,"stop")
            if draft.strip() or self.composing:
                buttons.append("send")
        new = (compact, label, tuple(buttons), busy)
        self.compact = compact
        if new != self.layout:
            if self.layout is not None and self.mix >= .5:
                self.previous = self.layout
            self.mix = 0. if self.layout is not None else 1.
            self.layout = new
        self._resize_goal()
        self._dirty = True

    def _check_screen(self):
        user = self.surface.user
        w,h = user.GetSystemMetrics(0),user.GetSystemMetrics(1)
        dpi = user.GetDpiForWindow(self.surface.owner) if hasattr(user,"GetDpiForWindow") else 0
        scale = dpi/96 if dpi else self.client.dpi_scale
        c = self.client
        if w and h and (w,h,scale) != (c.screen_w,c.screen_h,c.dpi_scale):
            c.screen_w,c.screen_h,c.dpi_scale = w,h,scale
            sp = self.sp
            self.w,self.h = sp(240)+2*sp(30),2*sp(18)
            self.top = self.dock = sp(18)
            self.rebound = None
            self._measure_key = None
            self.font.configure(size=-sp(13))
            self.pointer = None
            self.layout = self.previous = None
            self.position()
            self.refresh()
            self.cap_state = None
            c.overlay_win.geometry(f"{w}x{h}+0+0")

    def _check_stack(self):
        if not self.surface.visible or not self.root.winfo_ismapped():
            return
        user = self.surface.user
        layers = []
        def widget(win):
            if win is not None and win.winfo_ismapped():
                layers.append(user.GetAncestor(ctypes.c_void_p(win.winfo_id()), 2))
        def picture(surface):
            if surface.visible and surface.hwnd:
                layers.append(surface.hwnd.value)
        glass = getattr(self.client, "glass", None)
        if glass:
            widget(glass.bar)
        widget(self.editor)
        layers.append(self.surface.owner.value)
        for surface in (self.surface, self.popup, self.notes.surface, self.pointer_surface):
            picture(surface)
        if glass:
            widget(glass.plane)
            picture(glass.preview)
            for surface in glass.layers.values():
                picture(surface)
        restore_stack(user, layers)

    def animate(self):
        now = time.perf_counter()
        self._show_composition()
        dt = min(.034, now-self._last_tick)
        self._last_tick = now
        if self.shown:
            self.visibility = min(1., self.visibility+dt/.34)
        else:
            self.visibility = max(0., self.visibility-dt/.30)
        if not self.shown and self.visibility == 0:
            if self.surface.visible:
                self.surface.hide()
                self.root.withdraw()
            self._timer = self.root.after(32, self.animate)
            return
        if self.visibility != 1:
            self._dirty = True
        if now-self._stack_check >= .20:
            self._stack_check = now
            self._check_stack()
        if now-self._dpi_check >= 1. and not self.drag:
            self._dpi_check = now
            self._check_screen()
        focus = float(self.editing)
        hover = float(self.hover)
        moving = self.extent!=self.goal_width or self.height_float!=self.extra_goal or self.flower!=self.flower_goal
        if self.rebound:
            start,top = self.rebound
            t = min(1.,(now-start)/.245)
            self.top = self.dock+round((top-self.dock)*(1-smooth(t)))
            self.position()
            if t>=1:
                self.rebound = None
        changing = moving or self.mix < 1 or self.focus_light != focus or self.hover_light != hover
        if changing or self._dirty or now-self.last_paint >= (.041 if self.compact else .085):
            for key,goal in (("focus_light",focus),("hover_light",hover)):
                old = getattr(self,key)
                value = goal+(old-goal)*math.exp(-dt/.053)
                setattr(self,key,goal if abs(goal-value)<.012 else value)
            self.mix = min(1.,self.mix+dt/.245)
            self.extent,self.speed = spring(self.extent,self.speed,self.goal_width,dt)
            self.height_float,self.height_speed = spring(self.height_float,self.height_speed,self.extra_goal,dt)
            self.flower,self.flower_speed = spring(self.flower,self.flower_speed,self.flower_goal,dt,23.)
            self.header = round(self.sp(50)*self.flower)
            self.width = max(self.sp(110),round(self.extent))
            self.extra = max(0,round(self.height_float))
            self.position()
            self.render(now)
            if not self.editor_rect:
                self._editor()
            self.last_paint = now
            self._dirty = self.visibility < 1.
        if self.shown:
            self._caption_tick(now)
            self.notes.tick(now)
        cost = time.perf_counter()-now
        fast = self.visibility < 1. or changing or self.notes.animating or self.drag or self.rebound or self.flow.index < len(self.flow.parts)
        self._timer = self.root.after(max(2,round((.016 if fast else .025)*1000-cost*1000)),self.animate)

    def render(self,now):
        pad = self.sp(15)
        right = self.w-self.sp(30)
        left = right-self.width
        total = self.h+self.extra
        hit = (left-(self.sp(30) if self.hover else 0),0,self.w if self.hover else right,total+self.header)
        if getattr(self,"_hit",None) != hit:
            self.canvas.coords("hit",*hit)
            self._hit = hit
        self.targets = {}
        im = Image.new("RGBA",(self.w+2*pad,total+self.header+2*pad))
        background = plate(self.width,total,pad,now*.58,self.focus_light,
                           float(self.client.task_active),self.h//2,
                           editing=self.editing or bool(self.draft.get() and not self.compact))
        im.paste(background,(left,self.header))
        y = self.h//2+self.header
        pressed = self.drag[-1] if self.drag else None
        def button(name,x,opacity):
            if opacity <= 0:
                return
            if opacity >= .50 or (name in ("more", "close") and self.hover):
                self.targets[name]=(x,y)
            glyph = _glyph(name,self.sp(32),self.hot==name)
            paste(im,glyph,x+pad,y+pad+(self.sp(1) if name==pressed else 0),opacity)

        def content(layout,opacity):
            compact,label,buttons,busy=layout
            if opacity <= 0:
                return
            text_x = left+self.sp(15)
            if compact:
                text_x = left+self.sp(14)
            if label:
                font = face(self.sp(13),compact)
                allowed = right-self.sp(4+29*len(buttons))-text_x
                while label and font.getlength(label)>allowed:
                    label = label[:-2]+"…" if len(label)>2 else ""
                if label:
                    layer = Image.new("RGBA",(max(1,allowed),self.h))
                    ImageDraw.Draw(layer).text((0,self.h//2-1),label,anchor="lm",font=font,fill=(249,251,255,round(255*opacity)))
                    im.alpha_composite(layer,(text_x+pad,pad+self.header))

        old = self.previous if self.mix<1 else None
        if self.flower > .02:
            # Keep the bloom separate from the text. The dock itself never moves.
            voice = self.client.status_label.lower()=="hearing"
            diameter = self.sp((53 if voice else 51)*self.flower)
            orb = _orb(max(4,diameter),now*6,self.layout[3])
            paste(im,orb,left+self.width//2+pad,self.header//2+pad,smooth(self.flower))
        if old and old[:2] != self.layout[:2]:
            content(old,1-smooth(self.mix/.65))
            content(self.layout,smooth((self.mix-.22)/.78))
        else:
            content(self.layout,1.)
        old_buttons = old[2] if old else ()
        buttons = self.layout[2]
        for i in range(max(len(old_buttons),len(buttons))):
            x = right-self.h//2-i*self.sp(29)
            a = old_buttons[i] if i<len(old_buttons) else None
            b = buttons[i] if i<len(buttons) else None
            if a and a!=b:
                button(a,x,1-self.mix)
            if b:
                button(b,x,self.mix if a!=b and old else 1.)
        if self.hover_light:
            for name,x in (("more",left-self.sp(15)),("close",right+self.sp(15))):
                d=self.sp(23)
                circle=Image.new("RGBA",(d,d),(36,41,53))
                circle.putalpha(mask(d,d,d/2))
                paste(im,circle,x+pad,y+pad,self.hover_light*.94)
                button(name,x,self.hover_light)
        if self.visibility < 1:
            from .windows_quick import droplet
            layer = droplet(self.width,total,pad,self.h,self.visibility,now)
            transition = Image.new("RGBA",im.size)
            transition.alpha_composite(layer,(left,self.header))
            im = Image.blend(transition,im,smooth((self.visibility-.78)/.22))
        self.surface.paint(im,self.x-pad,self.y-pad)

    def _bubble_xy(self,w,h):
        x = min(max(0,self.anchor+self.h//2-self.sp(252)),max(0,self.client.screen_w-w))
        y = self.top+self.header+self.h+self.extra+self.sp(1)
        if y+h > self.client.screen_h:
            y = max(0,self.top-h-self.sp(1))
        return x,y

    def caption(self,text,ttl=6.5,**flags):
        self.flow.push(text,time.perf_counter(),ttl,**flags)

    def clear_caption(self):
        self.notes.clear()
        self.flow = CaptionFlow()
        self.cap_state = None
        self.popup.hide()

    def _caption_tick(self,now):
        state = self.flow.advance(now)
        if state == self.cap_state:
            return
        self.cap_state = state
        if state == (0,""):
            self.popup.hide()
            return
        image = bubble(self.flow,
                       min(self.sp(520),self.client.screen_w-self.sp(50)),self.sp)
        self.popup.paint(image,*self._bubble_xy(*image.size))


    def draw_pointer(self, x, y):
        if not self.shown:
            return
        # Keep the tip at the click coordinate. The compositor clips edges.
        size = self.sp(24)
        if self.pointer is None or self.pointer.width != size:
            self.pointer = pointer_image(size)
            self.pointer_surface.paint(self.pointer, x-self.sp(3), y-self.sp(3))
        else:
            self.pointer_surface.move(x-self.sp(3), y-self.sp(3))


@lru_cache(maxsize=8)
def pointer_image(size):
    """Small curved arrow on a transparent, per-pixel alpha surface."""
    k = 8
    mask = Image.new("L", (24*k, 24*k))
    path = [(3, 3)]
    def curve(p, q, end):
        a = path[-1]
        for t in np.linspace(0, 1, 15)[1:]:
            u = 1-t
            path.append(tuple(u**3*a[i]+3*t*u*u*p[i]+3*t*t*u*q[i]+t**3*end[i] for i in (0,1)))
    curve((3.6,2.3),(4.7,2.6),(6,3.1))
    path.append((18.2,8.4))
    curve((20.6,9.4),(20.3,11.5),(18.3,12.2))
    path.append((13.7,13.6))
    path.append((12,18.1))
    curve((11.2,20.4),(9.2,20.3),(8.3,18.1))
    path.append((3.1,6))
    curve((2.6,4.7),(2.3,3.6),(3,3))
    ImageDraw.Draw(mask).polygon([(round(x*k),round(y*k)) for x,y in path],fill=255)
    shadow = Image.new("RGBA",mask.size,(0,0,0,0))
    shadow.paste((0,0,0,115),(0,k,24*k,25*k),mask.filter(ImageFilter.GaussianBlur(k)))
    shadow.paste((250,251,255,255),(0,0,24*k,24*k),mask)
    shadow.paste((24,27,34,255),(0,0,24*k,24*k),mask.filter(ImageFilter.MinFilter(19)))
    return shadow.resize((size,size),Image.Resampling.LANCZOS)
