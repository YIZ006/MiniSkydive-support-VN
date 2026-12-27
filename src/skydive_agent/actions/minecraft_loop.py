"""Continuous, local, closed-loop fishing. No planner between casts."""
from __future__ import annotations

import asyncio
import time

import numpy as np

from . import minecraft_fishing as fish


def rod_slot(rgb):
    """Match a selected slot AND the diagonal shaft of a vanilla fishing rod."""
    h, w = rgb.shape[:2]
    for scale in range(1, min(w//182, h//90)+1):
        for slot in range(9):
            x = w//2 + (slot-4)*20*scale
            top = h-22*scale
            edge = rgb[top, x-9*scale:x+9*scale:scale]
            if (edge.min(axis=1) >= 165).mean() < .8:
                continue
            a = np.arange(-5, 6)*scale
            shaft = rgb[h-11*scale-a, x+a].astype(np.int16)
            r, g, b = shaft.T
            wood = (r > 65) & (r > 1.07*g) & (r < 1.65*g) & (g > 1.55*b)
            shadow = rgb[h-10*scale-a, x+a]
            if wood.sum() >= 8 and np.median(r-shadow[:, 0]) > 28:
                return slot
    return None


class Cycle:
    def __init__(self, start):
        self.sun = fish.Dusk()
        self.dark = False
        self.slot = self.last_check = None
        self.tracker = fish.Tracker()
        self.since = start
        self.phase = "watch"
        self.clear = None
        self.reels = 0

    def step(self, point, image, wet, slot, now):
        if image is not None:
            if self.slot is None:
                if slot is None:
                    raise fish.Uncertain("Chưa thấy cần câu đang chọn trên thanh vật phẩm.")
                self.slot = slot
            if self.slot != slot:
                raise fish.Uncertain("Cần câu đã đổi hoặc bị hỏng. Đã dừng.")
            self.dark = self.dark or self.sun.observe(image[:24, 32:-32], now)
            self.last_check = now
        if self.last_check is None or now-self.last_check > 1.6:
            raise fish.Uncertain("Không có ảnh mới để kiểm tra cần câu và ánh sáng.")
        if self.phase == "finish":
            return
        if self.phase == "retrieve":
            if point is not None or wet:
                self.clear = None
                if now-self.since > 2:
                    raise fish.Uncertain("Sau khi thu vẫn thấy phao. Không bấm thêm.")
                return
            if self.clear is None:
                self.clear = now
            # Allow loot to fly back before casting. Always decide on a fresh full frame.
            if now-self.clear < .9 or image is None:
                return
            if self.dark:
                self.phase = "finish"
                return "finish"
            if self.sun.dark_since is not None:
                return
            self.phase, self.since = "cast", now
            self.tracker = fish.Tracker()
            return "cast"
        if self.phase == "cast":
            if now-self.since < .8:
                return
            self.phase = "watch"
        if not self.tracker.lock and now-self.since > 7:
            raise fish.Uncertain("Không xác minh được phao sau khi thả. Đã dừng.")
        if now-self.since > 120:
            raise fish.Uncertain("Hơn 2 phút chưa thấy cá cắn. Kiểm tra lại cần và vị trí phao.")
        bite = self.tracker.update(point, now, wet)
        if bite or (self.dark and self.tracker.lock and point is not None):
            self.phase, self.since, self.clear = "retrieve", now, None
            self.reels += 1
            return "reel"


async def search_bed(executor, handle, resume, cancel, view, pool):
    """Scan from the bank, following a coloured blanket hint. Never walk."""
    from .windows_executor import MOUSEEVENTF_MOVE
    loop = asyncio.get_running_loop()
    direction = None
    for step in range(42):
        fish.guard(handle, resume, cancel)
        stamp = time.perf_counter()
        point, rgb, _ = await loop.run_in_executor(pool, view.sample, handle, True)
        fish.guard(handle, resume, cancel)
        if point is not None or time.perf_counter()-stamp > .4:
            raise fish.Uncertain("Ảnh cũ hoặc vẫn thấy phao. Đã dừng tìm giường.")
        try:
            bed = fish.locate_bed(rgb)
        except fish.Uncertain:
            bed = None
        if bed is not None:
            await fish.aim_and_sleep(executor, handle, resume, cancel, view, pool, bed)
            return "Đã thu cần và bấm giường một lần. Chưa xác minh đã ngủ."
        if direction is None:
            r, g, b = rgb[70:124].astype(np.int16).transpose(2, 0, 1)
            hint = ((b > 38) & (b > 1.6*g) & (b > 2*r) & (g < r*1.55)) | (
                (r > 45) & (r > 2*g) & (r > 1.6*b))
            direction = 1 if hint[:, 128:].sum() >= hint[:, :128].sum() else -1
        # A short sweep to one side, then past the starting direction.
        dx, dy = direction*(23 if step < 14 else -23), 14 if step < 9 else 0
        executor._send_inputs([executor._mouse_input(MOUSEEVENTF_MOVE, dx, dy)])
        await asyncio.sleep(.105)
    raise fish.Uncertain("Đã thu cần. Không thấy giường xanh/đỏ có gối trắng trong tầm nhìn.")


async def fish_until_dark(executor, handle, resume, cancel, view, pool, notify, sleep_after):
    loop = asyncio.get_running_loop()
    clock = time.perf_counter
    start = next_frame = next_full = clock()
    cycle = Cycle(start)
    stale = 0
    while clock()-start < 900:
        fish.guard(handle, resume, cancel)
        stamp = clock()
        full = stamp >= next_full
        if full:
            next_full = stamp + .5
        point, image, wet = await loop.run_in_executor(
            pool, view.sample, handle, full, cycle.tracker.lock, True)
        fish.guard(handle, resume, cancel)
        now = clock()
        if now-stamp > .18:
            stale += 1
            if stale >= 4:
                raise fish.Uncertain("Khung hình liên tiếp quá cũ. Không bấm.")
            next_full = 0
            continue
        stale = 0
        locked = cycle.tracker.lock is not None
        action = cycle.step(point, image, wet, view.rod_slot, now)
        if action == "finish":
            await notify("Trời đã tối, đã thu cần." + (" Đang tìm giường." if sleep_after else ""))
            if sleep_after:
                return await search_bed(executor, handle, resume, cancel, view, pool)
            return f"Trời đã tối. Đã thu cần và dừng sau {cycle.reels} lượt."
        if action in ("reel", "cast"):
            await fish.use(executor, handle, resume, cancel, reel=False)
            cycle.since = clock()
            await notify("Đã thả lại, đang kiểm tra phao." if action == "cast"
                         else f"Đã bấm thu lần {cycle.reels}. Đang kiểm tra phao.")
        elif not locked and cycle.tracker.lock:
            await notify("Đã nhận phao. Đang canh cá cắn. Esc để dừng.")
        next_frame = max(next_frame+1/30, clock())
        await asyncio.sleep(max(0, next_frame-clock()))
    raise fish.Uncertain("Hết 15 phút theo dõi. Mini dừng vì chưa xác nhận trời tối.")

