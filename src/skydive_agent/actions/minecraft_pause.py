"""Locate the resume button of a Java pause menu in client pixels.

Accept only a full, split, icon, split, full arrangement. Never guess a point
from the screen resolution or from a previous frame.
"""
from __future__ import annotations

import asyncio
import ctypes
import time
from ctypes import wintypes

import numpy as np

from . import minecraft_tree as game


def resume_target(rgb):
    h, w = rgb.shape[:2]
    if min(w, h) < 240:
        return None
    # Thin horizontal sampling preserves row heights even at GUI scale 1.
    stride = max(1, w // 800)
    sample = rgb[:, ::stride, :3]
    grey = ((np.ptp(sample, axis=2) < 18) & (sample[:, :, 1] > 55)
            & (sample[:, :, 1] < 190))
    white = np.min(sample, axis=2) > 202
    mid = w // (2*stride)
    span = max(1, int(min(w*.12, h*.15) / stride))
    strong = grey[:, mid-span:mid+span].mean(axis=1) > .53
    # A one-pixel text or JPEG gap should not split a row.
    strong[1:-1] |= strong[:-2] & strong[2:]
    edges = np.flatnonzero(np.diff(np.r_[0, strong, 0])).reshape(-1, 2)
    rows = [(int(a), int(b)) for a, b in edges if h*.012 <= b-a <= h*.115]
    candidates = []
    for top, bottom in rows:
        height = bottom-top
        cy = (top+bottom)//2
        # Infer the button width from the two sides of the grey band.
        cols = grey[top:bottom].mean(axis=0) > .48
        xs = np.flatnonzero(cols)
        if not xs.size:
            continue
        # Detect outer edges even when text interrupts the interior.
        half = round(5.55*height/stride)
        if half < 12 or mid-half < 1 or mid+half >= grey.shape[1]:
            continue
        ends = []
        for side in (-1, 1):
            offsets = (xs-mid)*side
            near = offsets[(offsets > .8*half) & (offsets < 1.18*half)]
            if not len(near):
                break
            ends.append(int(near.max()))
        if len(ends) != 2 or abs(ends[0]-ends[1]) > half*.08:
            continue
        half = min(ends)
        step = height*4/3
        group = []
        for k in (0, 1, 3, 4):
            matches = [(a,b) for a,b in rows if abs((a+b)/2-cy-step*k) < height*.32
                       and abs((b-a)-height) < height*.22]
            if len(matches) != 1:
                break
            group.append(matches[0])
        if len(group) != 4:
            continue
        last_y = sum(group[-1])/2
        if abs((cy+last_y)/2-h/2) > height*.75:
            continue
        gap = max(1, half//42)
        for i, (a,b) in enumerate(group):
            band = grey[a:b, mid-half:mid+half]
            ink = white[a:b, mid-half:mid+half]
            if band.mean() < .62 or ink.mean() < .008:
                break
            split = grey[a:b, mid-gap:mid+gap].mean() < .18
            if split != (i in (1,2)):
                break
            if split and (not ink[:, :half].any() or not ink[:, half:].any()):
                break
        else:
            # The narrow controls in the middle leave both outer sides empty.
            y = round((cy+last_y)/2)
            if (grey[y, mid-half:mid-half*2//3].mean() < .25 and
                    grey[y, mid+half*2//3:mid+half].mean() < .25):
                candidates.append((w//2, cy))
    return candidates[0] if len(candidates) == 1 else None


def read_button(handle):
    from .windows_executor import enable_windows_dpi_awareness
    enable_windows_dpi_awareness()
    image = game.capture(handle)
    point = resume_target(np.asarray(image))
    return (image.size, point) if point else None


def send_resume(executor, handle, size, point):
    from .windows_executor import enable_windows_dpi_awareness, check_windows_uipi_target
    enable_windows_dpi_awareness()
    u = ctypes.WinDLL("user32", use_last_error=True)
    hwnd = wintypes.HWND(handle)
    rect = wintypes.RECT()
    pt = wintypes.POINT(*point)
    if (not u.GetClientRect(hwnd, ctypes.byref(rect)) or (rect.right, rect.bottom) != size
            or not u.ClientToScreen(hwnd, ctypes.byref(pt))):
        return False
    allowed, _ = check_windows_uipi_target(pt.x, pt.y)
    if not allowed or game.window_status(include_menu=True, allow_horizon=True) != (handle, "menu"):
        return False
    executor._window_mouse("click", (pt.x, pt.y), {}, expected_hwnd=handle)
    return True


async def try_resume(executor, resume, cancel, held):
    """At most one targeted click. The caller waits for actual gameplay."""
    handle, state = game.window_status(include_menu=True, allow_horizon=True)
    if state != "menu" or not handle:
        return False
    first = None
    for _ in range(2):
        if cancel.is_set() or not resume.is_set() or held():
            return False
        start = time.perf_counter()
        info = await asyncio.to_thread(read_button, handle)
        if (not info or time.perf_counter()-start > .45 or
                game.window_status(include_menu=True, allow_horizon=True) != (handle, "menu")):
            return False
        if first is not None:
            if first != info or cancel.is_set() or not resume.is_set() or held():
                return False
            return send_resume(executor, handle, *info)
        first = info
        await asyncio.sleep(.12)
    return False

