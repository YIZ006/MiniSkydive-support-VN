"""Local fishing fast path. All GPU resources stay on the capture worker."""
from __future__ import annotations

import ctypes as ct
import math
import os
from pathlib import Path
import sys
import time

import numpy as np


class Scanner:
    def __init__(self):
        self.lib = ct.CDLL(str(Path(__file__).with_name("mini_fishing.dll")))
        self.scan = self.lib.mini_float_scan
        self.scan.argtypes = [ct.c_void_p, *([ct.c_size_t]*4),
                              ct.POINTER(ct.c_int32), ct.POINTER(ct.c_int32)]
        self.scan.restype = ct.c_int32
        self.output = (ct.c_int32*3)()

    def detect(self, bgra, lock=None):
        from .actions.minecraft_fishing import Float, Uncertain

        if (bgra.ndim != 3 or bgra.dtype != np.uint8 or bgra.shape[2] != 4
                or bgra.strides[1:] != (4, 1) or bgra.strides[0] < 4*bgra.shape[1]):
            raise ValueError("Expected BGRA8 rows with positive pitch")
        h, w, _ = bgra.shape
        pitch = bgra.strides[0]
        prior = None
        if lock is not None:
            x, y, width, dip = lock
            prior = (ct.c_int32*4)(round(x), round(y), round(width), math.ceil(dip))
        result = self.scan(bgra.ctypes.data, pitch*(h-1)+4*w, pitch, w, h, prior, self.output)
        if result < 0:
            raise Uncertain("Vùng ảnh phao không hợp lệ.")
        if result == 2:
            raise Uncertain("Thấy nhiều vật giống phao. Chưa bấm.")
        if result == 1:
            x, y, width = self.output
            return Float(x/2, y/2, width), False
        return None, result == 3


class GameCamera:
    """Acquire a fresh frame only. Never substitute the last image for a new one."""
    def __init__(self, rect, native=None):
        self.source = self.fallback = self.scanner = None
        self.backend = "MSS/Python"
        self.reason = ""
        self.acquisitions = 0
        if native is None:
            native = os.getenv("MINISKYDIVE_FISHING") != "0"
        if not native or sys.platform != "win32" or os.getenv("MINISKYDIVE_NATIVE") == "0":
            return
        try:
            self.scanner = Scanner()
            self.backend = "MSS/Rust"
            if os.getenv("MINISKYDIVE_DXGI") == "0":
                return
            from .windows_desktop import Duplication
            from .actions.windows_executor import get_windows_primary_bounds
            x, y, w, h = rect
            _, _, sw, sh = get_windows_primary_bounds()
            if x < 0 or y < 0 or x+w > sw or y+h > sh:
                return
            self.source = Duplication()
            self.raw = bytearray(sw*sh*4)
            self.pixels = np.frombuffer(self.raw, np.uint8).reshape(sh, sw, 4)
            self.backend = "DXGI/Rust"
        except (AttributeError, OSError) as exc:
            self.reason = str(exc)

    def grab(self, region):
        if self.source:
            start = time.perf_counter()
            try:
                while True:
                    flags = self.source.poll_region(self.raw, region)
                    packed = flags is not None
                    if not packed:
                        flags = self.source.poll(self.raw, True)
                    if flags & 2:
                        self.acquisitions += 1
                        l, t, r, b = region
                        if packed:
                            return np.frombuffer(self.raw, np.uint8, count=(b-t)*(r-l)*4).reshape(b-t, r-l, 4)
                        return self.pixels[t:b, l:r]
                    if time.perf_counter()-start > .105:
                        raise OSError("DXGI timed out")
                    # DXGI itself waits up to 1 ms for the compositor.
            except OSError as exc:
                self.reason = str(exc)
                self.source.close()
                self.source = None
                self.backend = "MSS/Rust"
        if self.fallback is None:
            import mss
            self.fallback = (getattr(mss, "MSS", None) or mss.mss)()
        return self.fallback.grab(region)

    def close(self):
        if self.source:
            self.source.close()
            self.source = None
        if self.fallback:
            self.fallback.close()
            self.fallback = None

