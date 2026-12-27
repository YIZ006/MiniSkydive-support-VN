"""Small local visual controller for a visible, leafy tree in Java single-player.

No navigation graph, game hooks or network input. Uses a default-texture colour
heuristic and short, guarded keyboard pulses. It cannot prove a path is safe.
"""
from __future__ import annotations

import asyncio
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
import time

import numpy as np
from PIL import Image


@dataclass(frozen=True)
class Step:
    key: str  # W/A/D, near or stop
    reason: str
    x: int = 0
    width: int = 0


def observe(frame: Image.Image) -> Step:
    """Prefer the widest connected upright brown run with a green canopy."""
    rgb = np.asarray(frame.convert("RGB").resize((192, 108), Image.Resampling.BOX), dtype=np.int16)
    r, g, b = rgb.transpose(2, 0, 1)
    brown = (r > 37) & (r < 190) & (r > g + 5) & (g > b + 7) & (r < g * 1.7)
    leaves = (g > r * 1.07) & (g > b * 1.16) & (g > 32)
    # Ignore HUD, sky and the player's arm. Allow small gaps in bark texture.
    mask = brown[14:79, 12:180].copy()
    mask[42:, 130:] = False
    mass = mask.sum(axis=0)
    cols = mass >= 13
    cols[1:-1] |= cols[:-2] & cols[2:]
    edges = np.flatnonzero(np.diff(np.r_[0, cols.astype(np.int8), 0]))
    candidates = []
    for left, right in edges.reshape(-1, 2):
        width = int(right - left)
        if width < 4 or width > 65:
            continue
        rows = np.flatnonzero(mask[:, left:right].mean(axis=1) >= .53)
        if len(rows) < max(13, width * .95) or len(rows) < (rows[-1] - rows[0]) * .64:
            continue
        top, bottom = int(rows[0]) + 14, int(rows[-1]) + 14
        x = int((left + right) // 2) + 12
        crown = leaves[max(0, top-22):top+1, max(0, x-width-7):x+width+7]
        if bottom < 46 or top > 56 or crown.mean() < .23:
            continue
        candidates.append((width, len(rows), -abs(x-96), x))
    if not candidates:
        return Step("stop", "Chưa thấy rõ thân cây dưới tán lá. Hãy nhìn thẳng vào cây trên nền cỏ.")
    width, _, _, x = max(candidates)
    if width >= 29 and abs(x-96) <= 16:
        return Step("near", "Thân cây đã ở gần tâm nhìn.", x, width)
    direction = "A" if x < 87 else "D" if x > 105 else "W"
    center = {"W": 96, "A": 61, "D": 128}[direction]
    path = np.s_[76:90, center-17:center+17]
    liquid = ((b > r * 1.4) & (b > g * 1.1)) | ((r > 175) & (g < r * .72) & (b < 72))
    if liquid[path].mean() > .025 or leaves[path].mean() < .36:
        return Step("stop", "Không thấy đủ nền cỏ trống theo hướng đi.")
    return Step(direction, "Dịch ngang" if direction != "W" else "Tiến về cây", x, width)


class _CursorInfo(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("cursor", wintypes.HANDLE), ("pos", wintypes.POINT)]


def game_window() -> int | None:
    """Reject menus, launchers, multiplayer titles and any other foreground process."""
    return window_status()[0]


def window_status(*, include_menu=False, allow_horizon=False) -> tuple[int | None, str]:
    """Expose only a reason code, never the name of an unrelated window."""
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.GetForegroundWindow.restype = wintypes.HWND
    handle = user.GetForegroundWindow()
    if not handle:
        return None, "focus"
    hwnd = wintypes.HWND(handle)
    title = ctypes.create_unicode_buffer(512)
    user.GetWindowTextW(hwnd, title, len(title))
    label = title.value.casefold()
    horizon = allow_horizon and label == "horizon"
    if not horizon and "minecraft" not in label:
        return None, "focus"
    if not horizon and (not any(t in label for t in ("singleplayer", "single player", "chơi đơn"))
                        or any(t in label for t in ("multiplayer", "lan", "realms", "server"))):
        return None, "world"
    pid = wintypes.DWORD()
    user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    proc = kernel.OpenProcess(0x1000, False, pid.value)
    if not proc:
        return None, "process"
    try:
        filename = ctypes.create_unicode_buffer(1024)
        length = wintypes.DWORD(len(filename))
        if not kernel.QueryFullProcessImageNameW(wintypes.HANDLE(proc), 0, filename, ctypes.byref(length)):
            return None, "process"
        exe = Path(filename.value).name.casefold()
        if horizon:
            # The Rust client's console belongs to the same process. Only its
            # game surface, never the launcher or a console, may receive input.
            cls = ctypes.create_unicode_buffer(128)
            user.GetClassNameW(hwnd, cls, len(cls))
            if exe != "horizon-client.exe" or cls.value != "Window Class":
                return None, "process"
        elif exe not in ("javaw.exe", "java.exe"):
            return None, "process"
    finally:
        kernel.CloseHandle(wintypes.HANDLE(proc))
    ci = _CursorInfo()
    ci.cbSize = ctypes.sizeof(ci)
    if not user.GetCursorInfo(ctypes.byref(ci)):
        return None, "cursor"
    if ci.flags & 1:
        return (handle if include_menu else None), "menu"
    return handle, "ready"


def capture(handle: int) -> Image.Image:
    import mss
    rect, pos = wintypes.RECT(), wintypes.POINT()
    hwnd = wintypes.HWND(handle)
    u = ctypes.windll.user32
    if not u.GetClientRect(hwnd, ctypes.byref(rect)) or not u.ClientToScreen(hwnd, ctypes.byref(pos)):
        raise RuntimeError("Không đọc được cửa sổ Minecraft.")
    if rect.right < 320 or rect.bottom < 180:
        raise RuntimeError("Cửa sổ Minecraft quá nhỏ.")
    with mss.mss() as camera:
        shot = camera.grab((pos.x, pos.y, pos.x + rect.right, pos.y + rect.bottom))
        return Image.frombytes("RGB", shot.size, shot.rgb)


def check_focus(handle):
    if game_window() != handle or ctypes.windll.user32.GetAsyncKeyState(0x1B) & 0x8000:
        raise RuntimeError("Đã dừng vì Minecraft mất tiêu điểm, mở menu hoặc nhận Esc.")


async def pulse(executor, handle, key, seconds):
    check_focus(handle)
    vk = ord(key)
    if ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000:
        raise RuntimeError("Đã dừng vì người chơi đang giữ phím điều khiển.")
    try:
        executor._send_inputs([executor._vk_input(vk)])
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            await asyncio.sleep(.025)
            check_focus(handle)
    finally:
        executor._send_inputs([executor._vk_input(vk, up=True)])


async def approach_tree(executor):
    # Let the player return focus to the game after submitting typed input.
    deadline = time.monotonic() + 7
    handle = game_window()
    while not handle and time.monotonic() < deadline:
        await asyncio.sleep(.12)
        handle = game_window()
    if not handle:
        raise RuntimeError("Hãy vào Minecraft Java chơi đơn, đóng menu và chuyển lại cửa sổ game trong 7 giây.")
    previous = None
    stalled = 0
    for _ in range(18):
        check_focus(handle)
        frame = await asyncio.to_thread(capture, handle)
        step = observe(frame)
        check_focus(handle)
        if step.key == "stop":
            raise RuntimeError(step.reason)
        if step.key == "near":
            return
        if previous and abs(previous.x-step.x) > 36:
            raise RuntimeError("Mục tiêu thay đổi quá nhanh. Đã dừng.")
        stalled = stalled + 1 if previous and abs(step.x-previous.x) <= 1 and step.width == previous.width else 0
        if stalled >= 3:
            raise RuntimeError("Không thấy tiến triển. Có thể có vật cản trước mặt.")
        previous = step
        await pulse(executor, handle, step.key, .18 if step.key == "W" else .115)
        await asyncio.sleep(.14)
    raise RuntimeError("Đã dừng sau 18 bước ngắn. Chưa xác nhận đã đến gần cây.")
