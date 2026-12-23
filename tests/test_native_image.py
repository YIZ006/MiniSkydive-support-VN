"""Exercise native ABI boundaries, image fidelity, fallback and live reuse."""
from concurrent.futures import ThreadPoolExecutor
from random import Random

import pytest
from PIL import Image

from skydive_agent import native_image as native
from skydive_agent.actions import windows_executor as win


class Shot:
    def __init__(self, w, h):
        self.size = (w, h)
        self.raw = bytearray(Random(307).randbytes(4*w*h))

    @property
    def bgra(self):
        return bytes(self.raw)


def reference(shot, edge, q):
    img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    factor = edge/max(shot.size)
    if 0 < factor < 1:
        img = img.resize(tuple(max(2, round(a*factor)) for a in shot.size),
                         Image.Resampling.BILINEAR)
    return img, win._encode_frame(img, 0, q)


def test_disabled(monkeypatch):
    monkeypatch.setenv("MINISKYDIVE_NATIVE", "0")
    shot = Shot(191, 107)
    cache = win.LiveFrameCache()
    frame = win._mss_frame(shot, 153, 75, 8, cache)
    assert frame.jpeg_bytes == reference(shot, 153, 75)[1]
    assert frame.seq == 8 and cache.snapshot is None


def test_missing_library(monkeypatch):
    monkeypatch.setattr(native, "_load", lambda: None)
    shot = Shot(83, 120)
    assert win._mss_frame(shot, 80, 70, 0).jpeg_bytes == reference(shot, 80, 70)[1]


def test_invalid_and_unsupported():
    for dims in [(0, 7), (1, 1), (20, 20), (8, 8)]:
        assert native.resize_bgra(bytearray(256), (8, 8), dims) is None
    assert native.resize_bgra(bytearray(255), (8, 8), (5, 5)) is None


def test_incorrect_pixels_fail_startup_check():
    class Wrong:
        def mini_resize(self, *args):
            return 1  # Claims success but leaves the destination black.

    assert not native._matches_pillow(Wrong())


def test_cache_freshness(monkeypatch):
    monkeypatch.setattr(native, "available", lambda: True)
    monkeypatch.setattr(native, "resize_bgra", lambda *_: None)
    shot = Shot(180, 111)
    cache = win.LiveFrameCache()
    first = win._mss_frame(shot, 145, 75, 1, cache)
    second = win._mss_frame(shot, 145, 75, 2, cache)
    assert second.jpeg_bytes is first.jpeg_bytes and second.seq == 2
    assert second.ts >= first.ts
    assert win._mss_frame(shot, 145, 75, 3).jpeg_bytes is not first.jpeg_bytes
    shot.raw[0] ^= 255
    assert win._mss_frame(shot, 145, 75, 4, cache).jpeg_bytes is not first.jpeg_bytes
    for edge, q in [(145, 90), (90, 90), (0, 50), (20, 75)]:
        got = win._mss_frame(shot, edge, q, 5, cache)
        img, jpeg = reference(shot, edge, q)
        assert (got.width, got.height) == img.size and got.jpeg_bytes == jpeg


requires_dll = pytest.mark.skipif(not native.available(), reason="optional Windows Rust DLL")


@requires_dll
@pytest.mark.parametrize("w,h,edge", [(1920, 1080, 1600), (1366, 768, 1280), (2560, 1440, 1600),
                                      (1080, 1920, 1599), (401, 299, 116), (512, 256, 128),
                                      (5, 5, 2), (177, 97, 176)])
def test_exact_pixels_and_jpeg(w, h, edge):
    shot = Shot(w, h)
    rgb, jpeg = reference(shot, edge, 75)
    out = native.resize_bgra(shot.raw, shot.size, rgb.size)
    assert out is not None
    assert out.convert("RGB").tobytes() == rgb.tobytes()
    assert win._encode_frame(out, edge, 75) == jpeg


@requires_dll
def test_short_scratch_and_destination():
    import ctypes as ct
    dll = native._load()
    src, out = ct.create_string_buffer(256), ct.create_string_buffer(64)
    scratch = ct.create_string_buffer(2048)
    assert dll.mini_resize(src, 256, 8, 8, out, 64, 4, 4, scratch, 1, 0, 4) == 0
    assert dll.mini_resize(src, 256, 8, 8, out, 63, 4, 4, scratch, 2048, 0, 4) == 0
    assert dll.mini_resize(src, 256, 8, 8, out, 64, 4, 4, scratch, 2048, 0, 5) == 0


@requires_dll
def test_concurrent_captures():
    shot = Shot(1280, 720)
    rgb, jpeg = reference(shot, 1023, 75)

    def capture(_):
        img = native.resize_bgra(shot.raw, shot.size, rgb.size)
        return win._encode_frame(img, 1023, 75)

    with ThreadPoolExecutor(max_workers=3) as pool:
        assert all(data == jpeg for data in pool.map(capture, range(8)))


@requires_dll
def test_seeded_parity_and_rollback(monkeypatch):
    rng = Random(187)
    for i in range(160):
        w, h = rng.randint(9, 321), rng.randint(9, 321)
        edge = rng.randint((max(w, h)+3)//4, max(w, h)-1)
        quality = rng.choice([20, 58, 65, 75, 90, 95])
        shot = Shot(w, h)
        img, expected = reference(shot, edge, quality)
        scaled = native.resize_bgra(shot.raw, shot.size, img.size)
        if h - img.height > 2 * (w - img.width):
            assert scaled is None
        elif min(img.width/w, img.height/h) >= 0.25:
            assert scaled is not None and scaled.convert("RGB").tobytes() == img.tobytes()
        for mode in ("1", "0", "1"):
            monkeypatch.setenv("MINISKYDIVE_NATIVE", mode)
            assert win._mss_frame(shot, edge, quality, i).jpeg_bytes == expected
