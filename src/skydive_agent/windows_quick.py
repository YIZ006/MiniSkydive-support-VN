"""Windows quick access, independent of the backend connection."""
import ctypes as ct
from ctypes import wintypes as wt
from datetime import date
import threading

from PIL import Image, ImageDraw, ImageFilter

from .windows_surface import plate, smooth


DEFAULT_KEY = "Ctrl+Alt+Space"
FALLBACK_KEY = "Ctrl+Alt+M"
_MODIFIERS = (("Ctrl", 2), ("Alt", 1), ("Shift", 4))
_KEYS = {ord(c): c for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"}
_KEYS.update({0x70+i: f"F{i+1}" for i in range(11)})
_KEYS.update({32: "Space", 0x2D: "Insert", 0x24: "Home", 0x23: "End",
              0x21: "PageUp", 0x22: "PageDown"})
_KEY_CODES = {name: vk for vk, name in _KEYS.items()}


def shortcut_name(vk, modifiers):
    if vk not in _KEYS or modifiers & ~7:
        raise ValueError("Dùng chữ cái, số, Space, F1–F11, Insert, Home, End hoặc PageUp/PageDown.")
    if not modifiers & 3 and not 0x70 <= vk <= 0x7A:
        raise ValueError("Giữ Ctrl hoặc Alt khi nhấn phím, hoặc chọn F1–F11.")
    name = "+".join([key for key, bit in _MODIFIERS if modifiers & bit] + [_KEYS[vk]])
    if name == "Ctrl+D":
        raise ValueError("Ctrl+D dùng để bật tắt mic. Hãy chọn phím khác.")
    return name


def shortcut_codes(name):
    parts = name.split("+") if isinstance(name, str) else []
    vk = _KEY_CODES.get(parts[-1] if parts else "")
    modifiers = sum(bit for key, bit in _MODIFIERS if key in parts[:-1])
    if shortcut_name(vk, modifiers) != name:
        raise ValueError("Phím tắt không hợp lệ.")
    return modifiers | 0x4000, vk  # MOD_NOREPEAT


class QuickKey:
    """Register on a dedicated message queue. Only Tk may touch the UI."""
    def __init__(self, events, preferred=DEFAULT_KEY, *, pending=False):
        self.events = events
        self.preferred = preferred
        self.active = not pending
        self.ready = threading.Event()
        self.name = ""
        self.thread = threading.Thread(target=self.listen, name="MiniQuickKey", daemon=True)
        self.stopping = threading.Event()
        self.tid = None
        self.thread.start()

    def listen(self):
        user = ct.WinDLL("user32", use_last_error=True)
        msg = wt.MSG()
        user.PeekMessageW(ct.byref(msg), None, 0, 0, 0)
        self.tid = ct.windll.kernel32.GetCurrentThreadId()
        if self.stopping.is_set():
            return
        # Only at startup may we substitute another key. A settings change
        # must reserve exactly the requested key before releasing the old one.
        startup = self.active
        choices = [self.preferred]
        if startup:
            choices.extend(k for k in (DEFAULT_KEY, FALLBACK_KEY) if k != self.preferred)
        for name in choices:
            try:
                flags, vk = shortcut_codes(name)
            except ValueError:
                continue
            if user.RegisterHotKey(None, 1, flags, vk):
                self.name = name
                break
        if startup:
            self.events.put(("quick.ready", self.name))
        self.ready.set()
        if not self.name:
            return
        try:
            while not self.stopping.is_set() and user.GetMessageW(ct.byref(msg), None, 0, 0) > 0:
                if msg.message == 0x312 and msg.wParam == 1 and self.active:
                    self.events.put(("quick.toggle", self))
        finally:
            user.UnregisterHotKey(None, 1)

    @classmethod
    def reserve(cls, events, name):
        shortcut_codes(name)
        candidate = cls(events, name, pending=True)
        if not candidate.ready.wait(1) or not candidate.name:
            candidate.close()
            raise ValueError(f"Không đăng ký được {name}. Phím có thể đang bận. Hãy chọn tổ hợp khác.")
        return candidate

    def close(self):
        self.active = False
        self.stopping.set()
        if self.tid and self.thread.is_alive():
            ct.windll.user32.PostThreadMessageW(self.tid, 0x12, 0, 0)
            self.thread.join(timeout=.3)


class DailyWelcome:
    def __init__(self, marker):
        self.marker = marker
        self.last = None

    def message(self, shortcut):
        today = date.today().isoformat()
        if self.last == today:
            return
        self.last = today
        try:
            if self.marker.exists() and self.marker.read_bytes().strip() == today.encode("ascii"):
                return
            self.marker.parent.mkdir(parents=True, exist_ok=True)
            self.marker.write_text(today, encoding="ascii")
        except OSError:
            # A read-only profile still gets at most one welcome per running session.
            pass
        text = ("Chào bạn! Mình là Mini.\n"
                "Mình có thể mở ứng dụng, tìm thông tin\n"
                "và đánh dấu nội dung trên màn hình.")
        if shortcut:
            text += f"\nNhấn {shortcut} để gọi hoặc ẩn Mini."
        return text


def droplet(w, h, pad, diameter, progress, now):
    """Grow a teardrop at the mic, then stretch only its left edge into the bar."""
    grow = smooth(progress / .37)
    spread = smooth((progress - .29) / .71)
    radius = diameter / 2
    width = round(diameter + (w - diameter) * spread)
    height = round(diameter + (h - diameter) * spread)
    image = Image.new("RGBA", (w + 2*pad, h + 2*pad))
    mix = smooth((progress - .24) / .17)
    if mix:
        body = plate(width, height, pad, now*.58, .35, 0., radius)
        body.putalpha(body.getchannel("A").point(lambda a: a*mix))
        image.alpha_composite(body, (w-width, 0))
    if mix < 1 and grow:
        # Supersample the curved silhouette and specular reflection.
        size = max(2, round(4*diameter*grow))
        drop = Image.new("RGBA", (size, size))
        draw = ImageDraw.Draw(drop)
        r = size*.39
        cx, cy = size*.5, size*.59
        color = (75, 165, 243, 248)
        draw.polygon([(cx, 0), (.21*size, .33*size), (.79*size, .33*size)], fill=color)
        draw.ellipse((cx-r, cy-r, cx+r, cy+r), fill=color)
        draw.arc((size*.20, size*.28, size*.8, size*.88), 120, 185,
                 fill=(226, 249, 255, 235), width=max(1, size//14))
        d = max(1, round(size/4))
        drop = drop.resize((d, d), Image.Resampling.LANCZOS)
        drop.putalpha(drop.getchannel("A").point(lambda a: a*(1-mix)*grow))
        pos = (pad+w-round(radius)-d//2, pad+round(radius)-d//2)
        image.alpha_composite(drop, pos)
        glow = image.filter(ImageFilter.GaussianBlur(max(1, pad*.32)))
        image = Image.alpha_composite(glow, image)
    return image
