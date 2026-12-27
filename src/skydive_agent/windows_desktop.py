"""Latest-only Windows screen feed. No network calls or image persistence."""
from __future__ import annotations

import ctypes as ct
import io
import os
from pathlib import Path
import sys
import threading
import time

import numpy as np
from PIL import Image

from . import native_image
from .actions.windows_executor import _capture_size, get_windows_primary_bounds
from .types import ScreenFrame


class Duplication:
    """One D3D11 desktop duplication session, owned by one worker."""
    def __init__(self):
        self.size = w, h = get_windows_primary_bounds()[2:]
        if not (0 < w <= 16384 and 0 < h <= 16384 and w*h <= 34_000_000):
            raise OSError("Unsupported desktop size")
        lib = self.lib = ct.CDLL(str(Path(__file__).with_name("mini_desktop.dll")))
        lib.mini_desktop_size.argtypes = []
        lib.mini_desktop_size.restype = ct.c_size_t
        lib.mini_desktop_open.argtypes = [ct.c_void_p, ct.c_uint32, ct.c_uint32]
        lib.mini_desktop_step.argtypes = [ct.c_void_p, ct.c_void_p, ct.c_size_t, ct.c_uint32]
        lib.mini_desktop_close.argtypes = [ct.c_void_p]
        lib.mini_desktop_close.restype = None
        self.state = ct.create_string_buffer(lib.mini_desktop_size())
        hr = lib.mini_desktop_open(self.state, w, h)
        if hr < 0:
            self.close()
            raise OSError(f"DXGI open 0x{hr & 0xffffffff:08x}")

    def poll(self, buffer, readback):
        target = (ct.c_ubyte * len(buffer)).from_buffer(buffer)
        hr = self.lib.mini_desktop_step(self.state, target, len(buffer), readback)
        if hr < 0:
            raise OSError(f"DXGI capture 0x{hr & 0xffffffff:08x}")
        return hr

    def poll_region(self, buffer, region):
        # Legacy desktop DLLs still support whole-screen polling.
        if not hasattr(self, '_region'):
            self._region = getattr(self.lib, "mini_desktop_region", None)
            if self._region:
                self._region.argtypes = [ct.c_void_p, ct.c_void_p, ct.c_size_t, *([ct.c_uint32]*4)]
        if self._region is None:
            return None
        l, t, r, b = region
        if not (0 <= l < r <= self.size[0] and 0 <= t < b <= self.size[1]):
            raise ValueError("Region outside primary display")
        target = (ct.c_ubyte * len(buffer)).from_buffer(buffer)
        hr = self._region(self.state, target, len(buffer), l, t, r, b)
        if hr < 0:
            raise OSError(f"DXGI crop 0x{hr & 0xffffffff:08x}")
        return hr

    def close(self):
        if self.state is not None:
            self.lib.mini_desktop_close(self.state)
            self.state = None


def thumbnail(pixels, size):
    """Sample BGRA before JPEG encoding. Signed arithmetic avoids uint8 wrap."""
    w, h = size
    image = np.frombuffer(pixels, np.uint8).reshape(h, w, 4)
    grid = image[::max(1, h//72), ::max(1, w//128), :3].astype(np.int16)
    return (grid[:, :, 0] + 2*grid[:, :, 1] + grid[:, :, 2]) // 4


def encode(pixels, size, edge, quality):
    target = _capture_size(size, edge)
    rgb = native_image.resize_bgra(pixels, size, target)
    if rgb is None:
        rgb = Image.frombytes("RGB", size, pixels, "raw", "BGRX")
        if target != size:
            rgb = rgb.resize(target, Image.Resampling.BILINEAR)
    out = io.BytesIO()
    # Skip the second Huffman pass on interactive frames. Same JPEG quality.
    rgb.save(out, "JPEG", quality=max(20, min(95, int(quality))))
    return out.getvalue(), target


class DesktopFeed:
    """Double buffer. Only copy a complete frame for a selected or explicit read."""
    def __init__(self, source=Duplication):
        self.source = source
        self.cv = threading.Condition()
        self.stop = threading.Event()
        self.thread = None
        self.error = None
        self.tick = self.revision = self.checked_at = self.acquired = 0
        self.request = False
        self.raw = self.gray = self.cached = None
        self.encode_lock = threading.Lock()

    def start(self):
        self.thread = threading.Thread(target=self._run, name="MiniDXGI", daemon=True)
        self.thread.start()

    def _run(self):
        session = None
        try:
            session = self.source()
            self.size = w, h = session.size
            spare, current = bytearray(w*h*4), bytearray(w*h*4)
            deadline = time.perf_counter()
            first = deadline
            while not self.stop.is_set():
                with self.cv:
                    started = time.perf_counter()
                    readback = self.request or not self.revision or started - self.checked_at >= .090
                    self.request = False
                flags = session.poll(spare, readback)
                if flags & 2:
                    current, spare = spare, current
                    gray = thumbnail(current, self.size)
                    changed = True
                else:
                    changed = False
                    if not self.revision and started-first > .5:
                        raise OSError("No desktop image")
                with self.cv:
                    if self.stop.is_set():
                        break
                    if changed:
                        self.raw, self.gray = current, gray
                        self.revision += 1
                    self.tick += 1
                    self.acquired += flags & 1
                    if readback:
                        self.checked_at = started
                        self.cv.notify_all()
                # Verification can pre-empt the idle timer. Reset the schedule
                # after an early wake rather than accumulating catch-up polls.
                deadline = max(min(started, deadline) + 1/30, time.perf_counter() - .020)
                with self.cv:
                    self.cv.wait_for(lambda: self.request or self.stop.is_set(),
                                     timeout=max(0., deadline - time.perf_counter()))
        except Exception as exc:
            with self.cv:
                self.error = str(exc)
                self.raw = self.gray = None
                self.cv.notify_all()
        finally:
            if session:
                session.close()

    def preview(self):
        with self.cv:
            return self.gray, self.checked_at

    def frame(self, edge, quality, seq, *, after=0.0, use_cache=True):
        # A post-click request must observe a poll that STARTED after the click.
        # Timeout/unavailable => caller uses the existing fresh MSS/GDI path.
        with self.encode_lock:
            with self.cv:
                if after > self.checked_at:
                    self.request = True
                    self.cv.notify_all()
                ok = self.cv.wait_for(
                    lambda: self.stop.is_set() or self.error or
                    (self.raw is not None and self.checked_at >= after), timeout=.16)
                if not ok or self.stop.is_set() or self.error or time.perf_counter()-self.checked_at > .2:
                    return None
                key = (self.revision, edge, quality)
                gray = self.gray
                cached = self.cached
                if use_cache and cached and cached[0] == key:
                    _, jpeg, target = cached
                    pixels = None
                else:
                    pixels = self.raw.copy()
            if pixels is not None:
                jpeg, target = encode(pixels, self.size, edge, quality)
                with self.cv:
                    if not self.stop.is_set():
                        self.cached = key, jpeg, target
            if self.stop.is_set() or self.error:
                return None
            return ScreenFrame(jpeg_bytes=jpeg, width=target[0], height=target[1], seq=seq), gray

    def close(self):
        self.stop.set()
        with self.cv:
            self.cv.notify_all()
        if self.thread:
            self.thread.join(timeout=.15)
        with self.cv:
            self.raw = self.gray = self.cached = None


class ScreenSource:
    """Manage DXGI only during Live or an active task. Retry after access loss."""
    def __init__(self):
        self.feed = None
        self.retry = 0.
        self.enabled = (sys.platform == "win32" and os.getenv("MINISKYDIVE_NATIVE") != "0"
                        and os.getenv("MINISKYDIVE_DXGI") != "0"
                        and Path(__file__).with_name("mini_desktop.dll").is_file())

    def maintain(self, active):
        if self.feed and (not active or self.feed.error):
            if self.feed.error:
                self.retry = time.perf_counter()+10
                print("[SCREEN] Using MSS/GDI:", self.feed.error, flush=True)
            self.close()
        if active and self.enabled and not self.feed and time.perf_counter() >= self.retry:
            self.feed = DesktopFeed()
            self.feed.start()
        return self.feed

    def close(self):
        if self.feed:
            self.feed.close()
            self.feed = None


class FrameGate:
    """Send settled changes, with a bounded refresh for sustained motion."""
    def __init__(self):
        self.reset()

    def reset(self):
        self.sent = self.previous = None
        self.last_send = self.moved = 0.
        self.pending = None

    def select(self, gray, now):
        if self.sent is None or gray.shape != self.sent.shape:
            return 1.
        if now - self.last_send < .75:
            return 0.
        def difference(a, b):
            return float(np.mean(np.abs(a-b) >= 14))
        # Compare against the last transmitted image, not just the previous poll.
        change = difference(gray, self.sent)
        if difference(gray, self.previous) >= .005:
            self.moved = now
        self.previous = gray
        if change < .005:
            self.pending = None
            return 0.
        if self.pending is None:
            self.pending = now
        if now-self.moved < .10 and now-self.pending < .75:
            return 0.
        return change

    def mark(self, gray, now):
        self.sent = self.previous = gray
        self.last_send = now
        self.pending = None

