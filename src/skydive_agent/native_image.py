"""Optional Rust BGRA downsampler. Explicit package path, no system DLL search."""
from __future__ import annotations

import ctypes as ct
import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

from PIL import Image

_scratch = threading.local()
_workers = min(3, max(1, (os.cpu_count() or 1) // 2))
_pool = ThreadPoolExecutor(max_workers=max(1, _workers - 1), thread_name_prefix="mini-resize")


def _matches_pillow(dll) -> bool:
    """Try a synthetic image before enabling this DLL with the installed Pillow."""
    data = bytes(range(252))  # 9 x 7 BGRA
    source = ct.create_string_buffer(data)
    out = ct.create_string_buffer(7 * 5 * 4)
    scratch = ct.create_string_buffer(1024)
    if not dll.mini_resize(source, len(data), 9, 7, out, len(out), 7, 5,
                           scratch, len(scratch), 0, 5):
        return False
    actual = Image.frombytes("RGBX", (7, 5), out.raw).convert("RGB")
    expected = Image.frombytes("RGB", (9, 7), data, "raw", "BGRX")
    return actual.tobytes() == expected.resize((7, 5), Image.Resampling.BILINEAR).tobytes()


@lru_cache(maxsize=1)
def _load():
    if sys.platform != "win32" or ct.sizeof(ct.c_void_p) != 8:
        return None
    try:
        dll = ct.CDLL(str(Path(__file__).resolve().with_name("miniskydive_native.dll")))
        dll.mini_image_version.argtypes = []
        dll.mini_image_version.restype = ct.c_uint32
        if dll.mini_image_version() != 2:
            return None
        dll.mini_resize.argtypes = [ct.c_void_p, ct.c_size_t, ct.c_size_t, ct.c_size_t] * 2 + [
            ct.c_void_p, ct.c_size_t, ct.c_size_t, ct.c_size_t
        ]
        dll.mini_resize.restype = ct.c_int
        return dll if _matches_pillow(dll) else None
    except (OSError, AttributeError, ValueError, ct.ArgumentError):
        return None


def available() -> bool:
    return os.environ.get("MINISKYDIVE_NATIVE") != "0" and _load() is not None


def _stripe(src, dst, w, h, x, y, begin, end):
    # ABI v2 uses two 48-byte kernel tables and up to 8 rows of overlap.
    rows = ((end - begin) * h + y - 1) // y + 8
    needed = 4*x*rows + 48*(x + y)
    if getattr(_scratch, "size", 0) < needed:
        _scratch.buffer = ct.create_string_buffer(needed)
        _scratch.size = needed
    return _load().mini_resize(src, len(src), w, h, ct.byref(dst, begin*x*4),
                               (end - begin)*x*4, x, y, _scratch.buffer, _scratch.size, begin, end)


def resize_bgra(raw: bytearray, size: tuple[int, int], target: tuple[int, int]) -> Image.Image | None:
    """Borrow the MSS input for the call only. Each returned image owns its pixels."""
    w, h = size
    x, y = target
    # Pillow can switch to vertical-first filtering for tall reductions.
    # Rounding between passes makes those outputs order-dependent.
    if h - y > 2 * (w - x):
        return None
    if (not isinstance(raw, bytearray) or not 0 < x <= w <= min(4*x, 16384)
            or not 0 < y <= h <= min(4*y, 16384) or len(raw) != 4*w*h
            or size == target or not available()):
        return None
    try:
        out = bytearray(4*x*y)
        # CDLL releases the GIL. Hold both buffer exports until the call returns.
        source = (ct.c_ubyte * len(raw)).from_buffer(raw)
        dest = (ct.c_ubyte * len(out)).from_buffer(out)
        count = min(_workers, y) if x*y >= 500_000 else 1
        args = (source, dest, w, h, x, y)
        jobs = [_pool.submit(_stripe, *args, i*y//count, (i+1)*y//count)
                for i in range(1, count)]
        ok = _stripe(*args, 0, y//count)
        for job in jobs:
            ok &= job.result()
        if ok:
            return Image.frombuffer("RGBX", target, out, "raw", "RGBX", 0, 1)
    except (OSError, ValueError, TypeError, BufferError, RuntimeError, ct.ArgumentError):
        pass
    return None
