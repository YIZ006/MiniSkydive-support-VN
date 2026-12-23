"""Windows floating controls. All drawing and input stay on the Tk thread."""
from __future__ import annotations

import ctypes
import math
import time
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageTk

from .windows_surface import CaptionFlow, Surface, bubble, face, mask, plate, smooth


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
        for x in (10, 16, 22):
            draw.ellipse(box(x-1.25, 14.75, x+1.25, 17.25), "white")
    elif name == "close":
        line(11.5, 11.5, 20.5, 20.5)
        line(11.5, 20.5, 20.5, 11.5)
    return im.resize((size, size), Image.Resampling.LANCZOS)


def paste(target, artwork, x, y, opacity):
    if opacity < 1:
        artwork = artwork.copy()
        artwork.putalpha(artwork.getchannel("A").point(lambda a: round(a*opacity)))
    target.alpha_composite(artwork,(x-artwork.width//2,y-artwork.height//2))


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
        self.editor = tk.Toplevel(root)
        self.editor.withdraw()
        self.editor.overrideredirect(True)
        self.editor.attributes("-topmost",True, "-alpha",.97)
        self.editor.configure(bg="#202533")
        self.draft = tk.StringVar(master=root)
        self.entry = tk.Entry(self.editor, textvariable=self.draft, font=self.font,
                              relief="flat", bd=0, highlightthickness=0, fg="white",
                              bg="#202533", insertbackground="white", insertwidth=sp(1),
                              selectbackground="#2867ac", selectforeground="white")
        self.entry.pack(fill="both",expand=True)
        self.editing = self.hover = self.folded = False
        self.drag = self.pointer = self.hot = None
        self.targets = {}
        self.layout = self.previous = None
        self.started = self.last_paint = time.monotonic()
        self.mix = 1.
        self.focus_light = self.hover_light = 0.
        self.initial_width = self.width = self.goal_width = sp(240)
        self.w, self.h = sp(240)+2*sp(30), 2*sp(18)
        self.anchor = client.screen_w//2 + sp(240)//2 - self.h//2
        self.top = sp(18)
        if ctypes.windll.user32.FindWindowW(None, "Skydive"):
            if client.screen_w >= sp(960):
                self.anchor += sp(320)
            else:
                self.top = sp(136)
        self.surface = Surface(root)
        self.popup = Surface(root)
        self.flow = CaptionFlow()
        self.cap_state = None
        self.editor_rect = None
        self._dirty = True
        self._last_tick = self.started
        self._dpi_check = self.started
        self.position()
        self.entry.bind("<FocusIn>", lambda _: self.focus_entry())
        self.entry.bind("<Return>", self.submit)
        self.entry.bind("<Escape>", self.escape)
        self.entry.bind("<FocusOut>", self.blur)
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
        menu.add_command(label="Type a request", command=self.edit)
        menu.add_command(label="Expand" if self.compact else "Collapse",
                         command=self.edit if self.compact else self.collapse)
        menu.add_command(label="Mute microphone" if c.live_on else "Start voice",
                         accelerator="Ctrl+D", command=self.mic)
        menu.add_command(label="Stop", command=self.stop)
        menu.add_separator()
        if c.ai_route is not None:
            menu.add_command(label="Khóa AI…", command=c._open_ai_keys)
        menu.add_command(label="Settings", accelerator="Ctrl+,", command=c._open_settings_dialog)
        menu.add_command(label="Clear drawings", command=c.clear_ink)
        menu.add_command(label="Quit MiniSkydive", command=c._quit_app)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
            menu.destroy()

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
        if self.client._on_submit_text():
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
        self.blur()
        self.client._toggle_mic()

    def stop(self):
        c = self.client
        end_voice = c.live_on and not c.task_active
        c._on_stop_clicked()
        if end_voice:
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
                                  and self.y <= y < self.y+self.h):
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
        self.drag = (event.x_root,event.y_root,self.anchor,self.top,self.target(event))
        self._dirty = True

    def motion(self, event):
        if not self.drag:
            return
        x, y, anchor, top, name = self.drag
        dx, dy = event.x_root-x, event.y_root-y
        if name == "drag" or abs(dx)+abs(dy) >= self.sp(3):
            self.drag = (x,y,anchor,top,"drag")
            self.anchor, self.top = anchor+dx, top+dy
            self.position()

    def release(self, event):
        if not self.drag:
            return
        self.motion(event)
        name = self.drag[-1]
        self.drag = None
        self._dirty = True
        if name == "drag":
            self.check_hover()
            return
        if name != self.target(event):
            return
        if name == "more":
            self.menu(event)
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
        self.anchor = max(self.w-sp(30)-self.h//2,
                          min(self.anchor,c.screen_w-sp(30)-self.h//2))
        self.top = min(max(0,self.top),c.screen_h-self.h)
        self.x, self.y = self.anchor+sp(30)+self.h//2-self.w,self.top
        self.root.geometry(f"{self.w}x{self.h}+{self.x}+{self.y}")
        if self.surface.visible:
            self.surface.move(self.x-self.sp(15),self.y-self.sp(15))
        if self.popup.visible:
            self.popup.move(*self._bubble_xy(*self.popup.size))
        if self.editor_rect:
            self._editor()

    def _editor(self):
        sp = self.sp
        if not self.editing and (not self.draft.get() or self.compact):
            if self.editor_rect:
                self.editor.withdraw()
                self.editor_rect = None
            return
        # Fixed space for Send from the first character, so typing never moves the caret.
        count = 2 + int(self.client.task_active or self.client.live_on)
        w = max(sp(8),self.width-sp(24)-count*sp(29))
        h = sp(22)
        x = self.anchor+self.h//2-self.width+sp(15)
        y = self.top+(self.h-h)//2
        rect = (x,y,w,h)
        if rect != self.editor_rect:
            self.editor.geometry(f"{w}x{h}+{x}+{y}")
        if not self.editor_rect:
            self.editor.deiconify()
            self.editor.lift()
        self.editor_rect = rect
        opacity = smooth((self.width/self.sp(240)-.73)/.27)
        light = self.focus_light if self.editing and not self.draft.get() else 1.
        alpha = max(.01,.96*opacity*light)
        if getattr(self,"_editor_opacity",None) != alpha:
            self.editor.attributes("-alpha",alpha)
            self._editor_opacity = alpha

    def refresh(self):
        c, sp = self.client,self.sp
        draft = self.draft.get()
        offline = c.status_label.lower() in ("connecting","reconnecting","offline")
        busy = c.task_active
        compact = not self.editing and (self.folded or ((busy or c.live_on) and not (offline or draft)))
        label = c.status_label if offline or compact else "Control computer"
        if compact and not busy and not offline:
            label = ("Listening" if c.status_label.lower() in ("idle","paused") else c.status_label) if c.live_on else "Control"
        if self.editing or (draft and not compact):
            label = ""
        buttons = ["stop" if compact and (busy or c.live_on) else "live" if c.live_on and not offline else "mic"]
        if not compact:
            if busy or c.live_on:
                buttons.insert(0,"stop")
            if draft.strip():
                buttons.append("send")
        new = (compact, label, tuple(buttons), busy)
        self.compact = compact
        if new != self.layout:
            now = time.monotonic()
            if self.layout is not None and self.mix >= .5:
                self.previous = self.layout
            self.initial_width = self.width
            self.started = now
            self.mix = 0. if self.layout is not None else 1.
            self.layout = new
            self.goal_width = min(sp(240),max(sp(128),round(face(sp(13),True).getlength(label))+sp(81))) if compact else sp(240)
            if self.mix == 1:
                self.width = self.goal_width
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
            self.font.configure(size=-sp(13))
            self.pointer = None
            self.layout = self.previous = None
            self.position()
            self.refresh()
            self.cap_state = None
            c.overlay_win.geometry(f"{w}x{h}+0+0")

    def animate(self):
        now = time.monotonic()
        dt = now-self._last_tick
        self._last_tick = now
        if now-self._dpi_check >= 1. and not self.drag:
            self._dpi_check = now
            self._check_screen()
        focus = float(self.editing)
        hover = float(self.hover)
        changing = self.mix < 1 or self.focus_light != focus or self.hover_light != hover
        if changing or self._dirty or now-self.last_paint >= (.041 if self.compact else .085):
            for key,goal in (("focus_light",focus),("hover_light",hover)):
                old = getattr(self,key)
                value = goal+(old-goal)*math.exp(-dt/.053)
                setattr(self,key,goal if abs(goal-value)<.012 else value)
            self.mix = smooth((now-self.started)/.245) if self.mix < 1 else 1.
            self.width = round(self.initial_width+(self.goal_width-self.initial_width)*self.mix)
            self.render(now)
            self._editor()
            self.last_paint = now
            self._dirty = False
        self._caption_tick(now)
        cost = time.monotonic()-now
        fast = changing or self.drag or self.flow.index < len(self.flow.parts)
        self._timer = self.root.after(max(2,round((.016 if fast else .025)*1000-cost*1000)),self.animate)

    def render(self,now):
        pad = self.sp(15)
        right = self.w-self.sp(30)
        left = right-self.width
        hit = (left-(self.sp(30) if self.hover else 0),0,self.w if self.hover else right,self.h)
        if getattr(self,"_hit",None) != hit:
            self.canvas.coords("hit",*hit)
            self._hit = hit
        self.targets = {}
        im = Image.new("RGBA",(self.w+2*pad,self.h+2*pad))
        im.alpha_composite(plate(self.width,self.h,pad,now*.58,self.focus_light,
                                 float(self.client.task_active)),(left,0))
        y = self.h//2
        pressed = self.drag[-1] if self.drag else None
        def button(name,x,opacity):
            if opacity <= 0:
                return
            if opacity >= .50:
                self.targets[name]=(x,y)
            glyph = _glyph(name,self.sp(32),self.hot==name)
            paste(im,glyph,x+pad,y+pad+(self.sp(1) if name==pressed else 0),opacity)

        def content(layout,opacity):
            compact,label,buttons,busy=layout
            if opacity <= 0:
                return
            text_x = left+self.sp(15)
            if compact:
                text_x = left+self.sp(36)
            if label:
                font = face(self.sp(13),compact)
                allowed = right-self.sp(4+29*len(buttons))-text_x
                while label and font.getlength(label)>allowed:
                    label = label[:-2]+"…" if len(label)>2 else ""
                if label:
                    layer = Image.new("RGBA",(max(1,allowed),self.h))
                    ImageDraw.Draw(layer).text((0,y-1),label,anchor="lm",font=font,fill=(249,251,255,round(255*opacity)))
                    im.alpha_composite(layer,(text_x+pad,pad))

        old = self.previous if self.mix<1 else None
        orb_alpha = float(self.compact)
        if old and old[0] != self.compact:
            orb_alpha = self.mix if self.compact else 1-self.mix
        if orb_alpha:
            orb = _orb(self.sp(25),now*5,self.layout[3])
            paste(im,orb,left+self.sp(18)+pad,y+pad,orb_alpha)
        if old and old[:2] != self.layout[:2]:
            content(old,1-smooth(self.mix/.65))
            content(self.layout,smooth((self.mix-.22)/.78))
        else:
            content(self.layout,1.)
        old_buttons = old[2] if old else ()
        buttons = self.layout[2]
        for i in range(max(len(old_buttons),len(buttons))):
            x = right-y-i*self.sp(29)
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
        self.surface.paint(im,self.x-pad,self.y-pad)

    def _bubble_xy(self,w,h):
        x = min(max(0,self.x+self.sp(30)-self.sp(12)),max(0,self.client.screen_w-w))
        y = self.top+self.h+self.sp(1)
        if y+h > self.client.screen_h:
            y = max(0,self.top-h-self.sp(1))
        return x,y

    def caption(self,text,ttl=6.5,**flags):
        self.flow.push(text,time.monotonic(),ttl,**flags)

    def clear_caption(self):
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
        c = self.client
        if self.pointer is None:
            # The overlay uses a binary color key. Partial alpha creates a
            # black fringe on this surface, so antialias only inside the rim.
            im = Image.new("RGBA", (112, 112))
            coords = [(8, 8), (34, 96), (51, 65), (76, 91),
                      (91, 76), (65, 51), (96, 34)]
            draw = ImageDraw.Draw(im)
            draw.polygon(coords, fill="#161d28")
            draw.line(coords+[coords[0]], fill="#ffffff", width=8, joint="curve")
            im = im.resize((self.sp(28),)*2, Image.Resampling.LANCZOS)
            im.putalpha(im.getchannel("A").point(lambda a: 255 if a >= 128 else 0))
            self.pointer = ImageTk.PhotoImage(im, master=self.root)

        # The hardware cursor is always above Tk. Keep our arrow beside it
        # and mark the exact hotspot with a separate ring.
        r = self.sp(9)
        pos = (x+self.sp(19), y+self.sp(6))
        if pos[0]+self.sp(28) > c.screen_w:
            pos = (x-self.sp(35), pos[1])
        if pos[1]+self.sp(28) > c.screen_h:
            pos = (pos[0], y-self.sp(35))
        ring = (x-r, y-r, x+r, y+r)
        if not c._cursor_item_ids:
            c._cursor_item_ids.append(c.canvas.create_oval(*ring, outline="#268bfa", width=self.sp(2)))
            c._cursor_item_ids.append(c.canvas.create_image(*pos, image=self.pointer, anchor="nw"))
        else:
            c.canvas.coords(c._cursor_item_ids[0], *ring)
            c.canvas.coords(c._cursor_item_ids[1], *pos)
            for item in c._cursor_item_ids:
                c.canvas.tag_raise(item)
