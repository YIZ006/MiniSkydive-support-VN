"""Premultiplied Win32 surfaces and small, DPI-native drawing primitives."""
from __future__ import annotations

import ctypes as ct
from ctypes import wintypes as wt
from functools import lru_cache
import math
import os
import struct
import re
import unicodedata

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont


def restore_stack(user, handles):
    """Repair a covered HUD, front to back. Never activate, move or show a window."""
    foreground = user.GetForegroundWindow()
    if not foreground or not handles:
        return
    pid = wt.DWORD()
    user.GetWindowThreadProcessId(wt.HWND(foreground), ct.byref(pid))
    if pid.value == os.getpid():
        return  # Mini's menus, editor and settings own their stacking order.
    topmost = 0x0008
    missing = {h for h in handles if user.IsWindowVisible(wt.HWND(h))}
    if not missing:
        return
    layers = [h for h in handles if h in missing]
    if all(user.GetWindowLongW(wt.HWND(h), -20) & topmost for h in layers):
        if not user.GetWindowLongW(wt.HWND(foreground), -20) & topmost:
            return
        # A fullscreen window can also be TOPMOST. The flag alone does not
        # tell us which window is in front. Bound the walk if the list changes.
        current = foreground
        for _ in range(96):
            current = user.GetWindow(wt.HWND(current), 3)  # GW_HWNDPREV
            if not current:
                break
            missing.discard(current)
            if not missing:
                return
    if user.GetForegroundWindow() != foreground:
        return
    after = -1  # HWND_TOPMOST
    for h in layers:
        # SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE | SWP_NOOWNERZORDER
        if not user.SetWindowPos(wt.HWND(h), wt.HWND(after), 0, 0, 0, 0, 0x213):
            break
        after = h


class Surface:
    """A click-through picture behind the Tk hit surface. Reuse its DIB between frames."""
    def __init__(self, root):
        self.root = root
        self.user = u = ct.WinDLL("user32", use_last_error=True)
        self.gdi = g = ct.WinDLL("gdi32", use_last_error=True)
        u.CreateWindowExW.restype = wt.HWND
        u.GetParent.restype = wt.HWND
        u.GetAncestor.restype = wt.HWND
        u.GetWindow.restype = wt.HWND
        u.GetForegroundWindow.restype = wt.HWND
        self.owner = wt.HWND(u.GetAncestor(wt.HWND(root.winfo_id()),2))
        self.map_id = root.bind("<Map>",self.mapped,add="+")
        self.hwnd = wt.HWND(u.CreateWindowExW(
            0x080800A0, "STATIC", "", 0x80000000, 0, 0, 1, 1, None, None, None, None))
        if not self.hwnd:
            raise ct.WinError(ct.get_last_error())
        u.SetWindowDisplayAffinity(self.hwnd, 0x11)
        g.CreateCompatibleDC.restype = wt.HDC
        g.CreateDIBSection.restype = wt.HBITMAP
        g.SelectObject.restype = wt.HANDLE
        self.dc = wt.HDC(g.CreateCompatibleDC(None))
        self.bitmap = self.size = self.xy = None
        self.visible = False
        self.destroy_id = root.bind("<Destroy>", self.destroy, add="+")

    def mapped(self, event):
        if event.widget == self.root:
            self.owner = wt.HWND(self.user.GetAncestor(wt.HWND(self.root.winfo_id()),2))
            if self.visible:
                self.move(*self.xy)

    def free_bitmap(self):
        if self.bitmap:
            self.gdi.SelectObject(self.dc, self.old)
            self.gdi.DeleteObject(self.bitmap)
            self.bitmap = None
            self.size = self.bits = None

    def destroy(self, event):
        if event.widget == self.root:
            self._release()

    def close(self):
        self.root.unbind("<Map>", self.map_id)
        self.root.unbind("<Destroy>", self.destroy_id)
        self._release()

    def _release(self):
        if self.hwnd:
            self.free_bitmap()
            self.gdi.DeleteDC(self.dc)
            self.user.DestroyWindow(self.hwnd)
            self.hwnd = None

    def hide(self):
        if self.visible:
            self.user.ShowWindow(self.hwnd, 0)
            self.visible = False

    def move(self, x, y):
        if not self.visible:
            self.user.SetWindowPos(self.hwnd, wt.HWND(-1), x, y, 0, 0, 0x51)
        self.user.SetWindowPos(self.hwnd, self.owner, x, y, 0, 0, 0x51)
        self.xy, self.visible = (x, y), True

    def paint(self, image, x, y):
        w, h = image.size
        if not self.bitmap or self.size != image.size:
            self.free_bitmap()
            self.bits = ct.c_void_p()
            info = struct.pack("<IiiHH6I", 40, w, -h, 1, 32, *([0]*6))
            self.bitmap = wt.HBITMAP(self.gdi.CreateDIBSection(
                self.dc, info, 0, ct.byref(self.bits), None, 0))
            if not self.bitmap:
                raise ct.WinError(ct.get_last_error())
            self.old = wt.HANDLE(self.gdi.SelectObject(self.dc, self.bitmap))
            self.size = image.size
        pixels = image.convert("RGBa").tobytes("raw", "BGRa")
        ct.memmove(self.bits, pixels, len(pixels))
        blend = (ct.c_ubyte*4)(0, 0, 255, 1)
        if not self.user.UpdateLayeredWindow(
            self.hwnd, None, ct.byref(wt.POINT(x, y)), ct.byref(wt.SIZE(w, h)),
            self.dc, ct.byref(wt.POINT()), 0, ct.byref(blend), 2
        ):
            raise ct.WinError(ct.get_last_error())
        if not self.visible:
            self.move(x, y)
        self.xy = x, y


def smooth(t):
    t = min(1., max(0., t))
    return t*t*(3-2*t)


@lru_cache(24)
def face(size, bold=False):
    names = ("seguisb.ttf", "tahomabd.ttf") if bold else ("segoeui.ttf", "tahoma.ttf")
    variant = "Arial Bold.ttf" if bold else "Arial.ttf"
    for name in (*names, "/System/Library/Fonts/Supplemental/" + variant,
                 "/Library/Fonts/" + variant, "DejaVuSans.ttf", "Arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def display_text(text):
    """Keep Vietnamese accents, tabs, line breaks and emoji joiners intact."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    return unicodedata.normalize("NFC", re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", "", text))


@lru_cache(32)
def _extra_face(name, size):
    try:
        return ImageFont.truetype(name, size)
    except OSError:
        return None


@lru_cache(2048)
def _font_for(char, size, bold=False):
    """Pillow has no Windows font linking. Compare to the font's missing glyph."""
    primary = face(size, bold)
    if ord(char) < 128:
        return primary
    for name in (None, "seguisym.ttf", "seguiemj.ttf", "msyh.ttc", "malgun.ttf", "msgothic.ttc",
                 "/System/Library/Fonts/Supplemental/Arial Unicode.ttf", "/System/Library/Fonts/Helvetica.ttc"):
        font = primary if name is None else _extra_face(name, size)
        if font and bytes(font.getmask(char)) != bytes(font.getmask("\u0378")):
            return font
    return primary


class CaptionFont:
    def __init__(self, size, bold=False):
        self.size = size
        self.bold = bold
        self.primary = face(size, bold)

    def runs(self, text):
        if not text:
            return
        if text.isascii():
            yield self.primary, text
            return
        font, run = None, []
        for part in clusters(text):
            selected = _font_for(part[0], self.size, self.bold)
            if run and selected is not font:
                yield font, "".join(run)
                run = []
            font = selected
            run.append(part)
        yield font, "".join(run)

    def getlength(self, text):
        return sum(f.getlength(run) for f, run in self.runs(text))


@lru_cache(96)
def mask(w, h, radius, inset=0):
    if w > 2*h:
        # Only the middle strip stretches. Never rescale the curved end caps.
        caps = mask(2*h,h,radius,inset)
        m = Image.new("L",(w,h))
        m.paste(caps.crop((0,0,h,h)))
        m.paste(caps.crop((h,0,h+1,h)).resize((w-2*h,h)), (h,0))
        m.paste(caps.crop((h,0,2*h,h)),(w-h,0))
        return m
    m = Image.new("L", (w*4, h*4))
    i = round(4*inset)
    ImageDraw.Draw(m).rounded_rectangle((i, i, 4*w-1-i, 4*h-1-i), max(0, 4*radius-i), 255)
    return m.resize((w, h), Image.Resampling.LANCZOS)


@lru_cache(16)
def shade(w, h, pad, radius):
    shadow = Image.new("L", (w+pad*2, h+pad*2))
    shadow.paste(mask(w, h, radius), (pad, pad+pad//5))
    shadow = shadow.filter(ImageFilter.GaussianBlur(pad*.34))
    out = Image.new("RGBA", shadow.size, (3, 7, 17, 0))
    out.putalpha(shadow.point(lambda a: a*0.34))
    return out


@lru_cache(12)
def halo(h,pad,radius):
    width = int(6*radius)
    light = Image.new("L",(width+pad*2,h+pad*2))
    light.paste(mask(width,h,radius),(pad,pad))
    glow = light.filter(ImageFilter.GaussianBlur(max(1,pad*.24)))
    return shade(width,h,pad,radius),glow


def stretch(caps,w,pad):
    h = caps.height
    mid = caps.width//2
    im = Image.new(caps.mode,(w+2*pad,h))
    im.paste(caps.crop((0,0,mid,h)))
    if im.width > caps.width:
        im.paste(caps.crop((mid,0,mid+1,h)).resize((im.width-caps.width,h)), (mid,0))
    im.paste(caps.crop((mid,0,caps.width,h)),(im.width-caps.width+mid,0))
    return im


EDITOR_FILL = "#202533"


@lru_cache(12)
def _editor_mask(w, h, radius):
    fill = mask(w, h, radius, max(2, round(radius * .16)))
    return fill.filter(ImageFilter.GaussianBlur(max(.6, radius * .065)))


def plate(w, h, pad, phase, focus, active, radius=None, *, editing=False):
    """4x spatial coverage, including the outside edge. No colour key on the artwork."""
    radius = radius or h/2
    edge = mask(w, h, radius)
    inner = mask(w, h, radius, max(1., radius/16))
    # A small colour field is interpolated separately from the full-resolution masks.
    x = np.linspace(0, 1, 48)[None, :]
    y = np.linspace(0, 1, 10)[:, None]
    wave = .5 + .5*np.cos(5*x + phase + y*1.5)
    accent = .5 + .5*np.sin(4*x-phase*.75-y*2)
    strength = .42 + .46*focus + .17*active
    def field(channels):
        return Image.fromarray(np.clip(np.stack(channels, axis=-1), 0, 255).astype("uint8")).resize((w,h), Image.Resampling.BILINEAR)
    rim = field([(115+53*accent)*strength+16, (149+83*wave)*strength+17, (209+45*wave)*strength+20])
    base = field([24+10*(1-y)+5*accent, 28+10*(1-y)+6*wave+4*focus, 38+12*(1-y)+9*accent+8*focus])
    rgb = Image.composite(base, rim, inner)
    rgb.putalpha(edge.point(lambda a: round(.913*a)))
    dark,light = halo(h,pad,radius)
    result = stretch(dark,w,pad)
    glow = rim.resize(result.size,Image.Resampling.BILINEAR)
    glow.putalpha(stretch(light,w,pad).point(lambda a:a*(.10+.21*focus+.06*active)))
    result.alpha_composite(glow)
    result.alpha_composite(rgb, (pad,pad))
    if editing:
        # The native Tk editor is a separate window. Give the whole pill
        # one continuous interior in input mode, including behind the IME.
        # Keep the animated rim and feather the transition inside its edge.
        result.paste(EDITOR_FILL, (pad, pad, pad+w, pad+h), _editor_mask(w, h, radius))
    return result


def clusters(text):
    """Keep Vietnamese combining marks, emoji joiners and variation selectors together."""
    out = []
    for ch in text:
        if out and (unicodedata.category(ch).startswith("M") or ch == "\u200d"
                    or out[-1].endswith("\u200d") or "\U0001f3fb" <= ch <= "\U0001f3ff"):
            out[-1] += ch
        else:
            out.append(ch)
    return out


class CaptionFlow:
    """One ordered timeline. Hypotheses are replaceable, committed replies never are."""
    def __init__(self):
        self.parts = []
        self.layout_key = None
        self.index = 0
        self.preview = ""
        self.last = self.until = self.credit = 0.
        self.ttl = 6.5

    def push(self, text, now, ttl=6.5, partial=False, transcript=False):
        if not text:
            return
        if partial:
            self.preview = text
        else:
            keep_preview = transcript and self.preview and self.index == len(self.parts)
            if transcript:
                self.preview = ""
            if self.index == len(self.parts):
                self.last, self.credit = now, 1.
            if self.parts:
                self.parts.append("\n")
            self.parts.extend(clusters(text))
            if keep_preview:
                self.index = len(self.parts)
        self.ttl = min(30., max(2., ttl))
        self.until = now+self.ttl

    def advance(self, now):
        remaining = len(self.parts)-self.index
        if remaining:
            self.credit += max(0, now-self.last)*min(95, 36+remaining*.075)
            count = min(int(self.credit), remaining)
            self.index += count
            self.credit -= count
            self.last = now
            self.until = now+self.ttl
        elif now >= self.until:
            self.__init__()
        return self.index, self.preview

    def visible(self):
        return "".join(self.parts[:self.index])


def wrap_lines(text, font, cap):
    """Wrap once using the complete message. Offsets keep partially shown words on their final line."""
    result, base = [], 0
    for para in text.split("\n"):
        line = ""
        for part in re.findall(r"\S+|[^\S\n]+",para):
            if line and font.getlength(line+part)>cap:
                result.append((base,line))
                base += len(line)
                line = ""
            if font.getlength(part) > cap:
                for unit in clusters(part):
                    if line and font.getlength(line+unit)>cap:
                        result.append((base,line))
                        base += len(line)
                        line = ""
                    line += unit
            else:
                line += part
        result.append((base,line))
        base += len(line)+1
    return result


def bubble(flow, width, sp):
    font = CaptionFont(sp(20), True)
    cap = width-sp(32)
    key = (len(flow.parts),cap,sp(20))
    if flow.layout_key != key:
        flow.layout = wrap_lines(display_text("".join(flow.parts)).expandtabs(4),font,cap)
        flow.layout_key = key
    length = len(display_text(flow.visible()).expandtabs(4))
    rows = [(line[:length-offset],line) for offset,line in flow.layout if offset<=length]
    if flow.preview:
        rows.extend((line,line) for _,line in wrap_lines(display_text(flow.preview).expandtabs(4),font,cap))
    rows = rows[-7:]
    lines = [shown for shown,_ in rows]
    line_h = sum(font.primary.getmetrics())+sp(9)
    w = min(width, max(sp(105), math.ceil(max(font.getlength(full) for _,full in rows))+sp(32)))


    h = len(lines)*line_h+sp(18)
    pad = sp(12)
    im = Image.new("RGBA",(w+2*pad,h+2*pad))
    draw = ImageDraw.Draw(im)
    for i,line in enumerate(lines):
        if not line.strip():
            continue
        x = pad+sp(9)
        top = pad+sp(5)+i*line_h
        bw = math.ceil(font.getlength(line.rstrip())) + sp(18)
        bh = line_h-sp(3)
        bg = Image.new("RGBA",(bw,bh),"black")
        bg.putalpha(mask(bw,bh,sp(7)))
        im.alpha_composite(bg,(pad,top))
        baseline = top+sp(3)+font.primary.getmetrics()[0]
        for selected, run in font.runs(line):
            draw.text((round(x), baseline), run, anchor="ls", font=selected, fill="#ffffff")
            x += selected.getlength(run)
    return im
