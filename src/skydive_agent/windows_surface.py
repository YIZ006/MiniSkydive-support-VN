"""Premultiplied Win32 surfaces and small, DPI-native drawing primitives."""
from __future__ import annotations

import ctypes as ct
from ctypes import wintypes as wt
from functools import lru_cache
import math
import struct
import re
import unicodedata

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont


class Surface:
    """A click-through picture behind the Tk hit surface. Reuse its DIB between frames."""
    def __init__(self, root):
        self.root = root
        self.user = u = ct.WinDLL("user32", use_last_error=True)
        self.gdi = g = ct.WinDLL("gdi32", use_last_error=True)
        u.CreateWindowExW.restype = wt.HWND
        u.GetParent.restype = wt.HWND
        u.GetAncestor.restype = wt.HWND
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
    try:
        return ImageFont.truetype("seguisb.ttf" if bold else "segoeui.ttf", size)
    except OSError:
        return ImageFont.truetype("DejaVuSans.ttf", size)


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


def plate(w, h, pad, phase, focus, active, radius=None):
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
    font = face(sp(15))
    cap = width-sp(32)
    key = (len(flow.parts),cap,sp(15))
    if flow.layout_key != key:
        flow.layout = wrap_lines("".join(flow.parts),font,cap)
        flow.layout_key = key
    length = len(flow.visible())
    rows = [(line[:length-offset],line) for offset,line in flow.layout if offset<=length]
    if flow.preview:
        rows.extend((line,line) for _,line in wrap_lines(flow.preview,font,cap))
    rows = rows[-7:]
    lines = [shown for shown,_ in rows]
    line_h = max(sp(21),sum(font.getmetrics()))
    w = min(width, max(sp(105), math.ceil(max(font.getlength(full) for _,full in rows))+sp(32)))


    h = len(lines)*line_h+sp(18)
    pad = sp(12)
    im = shade(w,h,pad,sp(14)).copy()
    fill = Image.new("RGBA",(w,h),(26,31,43))
    fill.putalpha(mask(w,h,sp(14)).point(lambda a:a*.96))
    im.alpha_composite(fill,(pad,pad))
    draw = ImageDraw.Draw(im)
    for i,line in enumerate(lines):
        draw.text((pad+sp(15),pad+sp(9)+i*line_h),line,font=font,fill="#f5f8ff")
    return im
