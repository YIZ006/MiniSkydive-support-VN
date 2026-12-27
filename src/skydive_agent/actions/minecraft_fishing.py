"""Local fishing and bedtime control for Minecraft Java and Horizon.

The user casts before starting. The optional sleep mode also needs a bed and daylight.
Learn a per-cast baseline. Turn toward the bed only after retrieving the line.
"""
from __future__ import annotations

import asyncio
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import ctypes
from dataclasses import dataclass
import time

import numpy as np

from . import minecraft_tree as game


class Uncertain(RuntimeError):
    pass


@dataclass(frozen=True)
class Float:
    x: float
    y: float
    width: float


def runs(bits):
    edges = np.flatnonzero(np.diff(np.r_[0, bits, 0]))
    return edges.reshape(-1, 2)


def find_float(rgb):
    """Look for a compact red/white object surrounded by water at native scale."""
    # Avoid a full RGB conversion and wide products on every water frame.
    # The strict stripe test below still uses signed values at native scale.
    r8, g8, b8 = rgb.transpose(2, 0, 1)
    red = (r8 > 45) & (r8 > g8) & (r8 > b8)
    ys, xs = np.nonzero(red)
    if len(xs) < 3:
        return None
    r1, g1, b1 = rgb[ys, xs].astype(np.int16).T
    red[ys, xs] = (r1*2 > 3*g1) & (r1*5 > 7*b1)
    # A dark fishing line can split the stripe down the middle.
    rows = runs(red.sum(axis=1) >= 3)
    candidates = []
    h, w = red.shape
    for y0, y1 in rows:
        if not 1 <= y1-y0 <= 32:
            continue
        cols = red[y0:y1].any(axis=0)
        for start, end in runs(~cols):
            if start and end < w and end-start <= 3:
                cols[start:end] = True
        for x0, x1 in runs(cols):
            width = int(x1-x0)
            if not 3 <= width <= min(w*.18, 64) or y1-y0 > width:
                continue
            x, y = (x0+x1)/2, (y0+y1)/2
            if min(x, w-x, y, h-y) < width*1.5:
                continue
            box = np.s_[y0-width:y1+width, x0:x1]
            r, g, b = rgb[box].astype(np.int16).transpose(2, 0, 1)
            white = (g > 65) & (abs(r-g) < 42) & (abs(g-b) < 42)
            area = np.s_[max(0,y0-2*width):y1+2*width, x0-width:x1+width]
            r, g, b = rgb[area].astype(np.int16).transpose(2, 0, 1)
            water = (b > r+12) & (b > g+5) & (b > 32)
            if water.mean() > .42 and white.sum() >= max(2, width**2*.08):
                candidates.append(Float(x, y, width))
                if len(candidates) > 1:
                    raise Uncertain("Thấy nhiều vật giống phao. Chưa bấm.")
    return candidates[0] if candidates else None


@dataclass(frozen=True)
class Bed:
    x: float
    y: float
    color: str
    centered: bool
    water_aim: bool

    def distance(self, other):
        return float(np.hypot(self.x-other.x, self.y-other.y))


def locate_bed(rgb):
    """Find a pillow/blanket seam. Aim just inside the coloured surface."""
    h, w = rgb.shape[:2]
    r, g, b = rgb.astype(np.int16).transpose(2, 0, 1)
    pillow = (g > 40) & (np.ptp(rgb, axis=2) < g*.34)
    water = (b > g+10) & (b > r+14)
    blue = (b > 38) & (b*2 > 3*g) & (b > 2*r) & (g*10 < r*17)
    red = (r > 32) & (r > g*1.55) & (r > b*1.35)
    center = np.s_[h//2-5:h//2+6, w//2-5:w//2+6]
    found = []
    for color, blanket in (("blue",blue), ("red",red)):
        hits = []
        for y in range(h//3, h*4//5):
            if not pillow[y].any():
                continue
            for left, right in runs(pillow[y]):
                if right-left < (4 if left == 0 or right == w else 8):
                    continue
                for edge, direction in ((left,-1),(right,1)):
                    x = int(edge + direction*w*.065)
                    if not 10 <= x < w-10:
                        continue
                    patch = blanket[y-3:y+4,x-9:x+10]
                    # Reject grey stones and rod pixels with no bright pillow.
                    if (patch.mean() >= .65 and
                            g[y, left:right].mean() > 1.48*g[y, x-6:x+7].mean()):
                        hits.append((x,y))
        if len(hits) < 3:
            continue
        x, y = np.median(hits, axis=0)
        cluster = [(u,v) for u,v in hits if abs(u-x)<w*.11 and abs(v-y)<h*.15]
        if len(cluster) < max(3,len(hits)*.7) or len(set(v for _,v in cluster)) < 3:
            continue
        x, y = np.median(cluster, axis=0)
        aimed = (abs(x/w-.5) <= .045 and abs(y/h-.5) <= .05
                 and blanket[center].mean() > .63)
        found.append(Bed(x/w, y/h, color, bool(aimed), bool(water[center].mean() > .6)))
    if len(found) != 1:
        raise Uncertain("Chưa nhận rõ một giường xanh hoặc đỏ có gối trắng. Đã dừng.")
    return found[0]


def scene(rgb):
    h, w = rgb.shape[:2]
    return locate_bed(rgb), rgb[:max(2,h//6), w//8:7*w//8]


def regions(w, h):
    return w*3//8, h//6, w*5//8, h*7//10


def overview(rgb):
    h, w = rgb.shape[:2]
    ys = (np.arange(144)+.5)*h/144
    xs = (np.arange(256)+.5)*w/256
    return rgb[ys.astype(int)[:, None], xs.astype(int)]


class Dusk:
    """Learn visible blue sky at startup, then require sustained gradual dimming."""
    def __init__(self):
        self.mask = self.base = None
        self.levels = deque()
        self.dark_since = None

    def observe(self, sky, now):
        rgb = sky.astype(np.float32)
        r, g, b = rgb.transpose(2, 0, 1)
        if self.mask is None:
            blue = (b > 155) & (b > r+23) & (b > g+10) & (g > 110)
            clouds = (r > 55) & (b > 85) & (b > g+10) & (g > r) & (b < r*1.65)
            grass = (g > 74) & (g > r*1.10) & (g > b*1.22)
            # A downward cast can hide the sky. Track daylight on the far bank.
            self.mask = blue if blue.mean() >= .05 else grass
            if self.mask.mean() < .05:
                self.mask = clouds
            if self.mask.mean() < .05:
                raise Uncertain("Cần thấy trời sáng hoặc bờ cỏ sáng ban ngày ở mép trên để đo hoàng hôn.")
            self.base = np.median(rgb[self.mask], axis=0)
        level = float(np.median(rgb[self.mask], axis=0).mean()/self.base.mean())
        if self.levels and abs(level-self.levels[-1][1]) > .19:
            raise Uncertain("Ánh sáng đổi đột ngột. Không chắc đã tối nên Mini dừng.")
        self.levels.append((now, level))
        while self.levels and now-self.levels[0][0] > 90:
            self.levels.popleft()
        if level > .48:
            self.dark_since = None
        elif self.dark_since is None:
            self.dark_since = now
        return (self.dark_since is not None and now-self.dark_since >= 3
                and any(now-t >= 10 and light >= .70 for t, light in self.levels))


class Tracker:
    """Fit a robust vertical baseline and noise scale to this cast only."""
    def __init__(self):
        self.samples = deque(maxlen=25)
        self.lock = self.dip = self.missing = None
        self.triggered = False
        self.last_seen = None

    def update(self, point, now, underwater=False):
        if self.triggered:
            return False
        if point is None:
            if underwater and self.lock and now-self.last_seen <= .18:
                self.triggered = True
                return True
            self.dip = None
            self.samples.clear()
            if self.missing is None:
                self.missing = now
            if now-self.missing >= (.6 if self.lock else 5):
                raise Uncertain("Không thấy rõ phao đỏ trắng trên nước. Mini chưa thu cần.")
            return False
        self.missing = None
        self.last_seen = now
        if not self.lock:
            self.samples.append((now, point.x, point.y, point.width))
            if len(self.samples) >= 6 and now-self.samples[0][0] >= .35:
                _, xs, ys, widths = np.array(self.samples).T
                x, y, width = np.median([xs,ys,widths], axis=1)
                noise = np.median(abs(ys-y))
                if np.ptp(xs) <= width and np.ptp(ys) <= max(3, width*.55):
                    self.lock = (x, y, width, max(3., width*.67, 5*noise))
            return False
        x, y, width, threshold = self.lock
        if abs(point.x-x) > width or not .5 <= point.width/width <= 1.65 or abs(point.y-y) > width*2:
            raise Uncertain("Phao hoặc góc nhìn thay đổi quá nhiều. Mini đã dừng.")
        if point.y-y < threshold:
            self.dip = None
        elif self.dip is None or now-self.dip[0] > .18:
            self.dip = (now, point.y)
        elif now-self.dip[0] >= .02 and point.y-self.dip[1] >= max(1., width*.10):
            # Polling faster than the game can repeat identical frames.
            # Only further downward motion confirms a still-visible dip.
            self.triggered = True
        return self.triggered


def submerged(rgb, lock):
    """Require the tinted stripe below the last position and loss of the black line."""
    if not lock:
        return False
    x, y, width, threshold = lock
    x, y, w = round(x), round(y), round(width)
    if w < 6:
        return False
    patch = rgb[y:y+4*w, x-w:x+w].astype(np.int16)
    r, g, b = patch.transpose(2, 0, 1)
    purple = (r > g+9) & (b > r+8) & (b > 52)
    for top, bottom in runs(purple.sum(axis=1) >= max(3, w*.35)):
        if top < threshold or not 1 <= bottom-top <= .65*w:
            continue
        xs = np.flatnonzero(purple[top:bottom].any(axis=0))
        if not .55*w <= np.ptp(xs)+1 <= 1.5*w or abs(np.mean(xs)-w) > .35*w:
            continue
        # The white rim is also tinted but brighter than the submerged band.
        rim = g[bottom:bottom+max(2,w//3), w//2:w+w//2]
        if rim.size and rim.mean() > g[top:bottom][purple[top:bottom]].mean()+15:
            line = patch[:top].max(axis=2) < 38
            if line.sum() < w*.4:
                return True
    return False


def on_water(rgb, x, y):
    """Check around the crosshair in this same frame, excluding the HUD."""
    radius = max(8, rgb.shape[1]//14)
    patch = rgb[y-radius:y+radius, x-radius:x+radius].astype(np.int16)
    r, g, b = patch.transpose(2, 0, 1)
    return bool(((b > g+10) & (b > r+14) & (b > 42)).mean() > .65)


class View:
    """Persistent region grabber, used and closed on its owning worker."""
    def __init__(self, native=None):
        self.native = native
        self.scanner = None
        self.camera = self.rect = self.rod_slot = None

    def sample(self, handle, full, lock=None, water_only=False):
        from ..fishing_native import GameCamera
        from .windows_executor import enable_windows_dpi_awareness
        enable_windows_dpi_awareness()
        rect, pos = game.wintypes.RECT(), game.wintypes.POINT()
        user, hwnd = ctypes.windll.user32, game.wintypes.HWND(handle)
        if not user.GetClientRect(hwnd, ctypes.byref(rect)) or not user.ClientToScreen(hwnd, ctypes.byref(pos)):
            raise Uncertain("Không đọc được cửa sổ game.")
        x, y, w, h = pos.x, pos.y, rect.right, rect.bottom
        if min(w,h) < 320 or (self.rect and self.rect != (x,y,w,h)):
            raise Uncertain("Cửa sổ game quá nhỏ hoặc vừa thay đổi.")
        self.rect = x,y,w,h
        if self.camera is None:
            self.camera = GameCamera(self.rect, self.native)
            self.scanner = self.camera.scanner
        # Cover water above and around the crosshair, excluding the hotbar.
        a, b, c, d = regions(w, h)
        region = (x,y,x+w,y+h) if full else (x+a,y+b,x+c,y+d)
        pixels = np.asarray(self.camera.grab(region))
        rgb = pixels[:, :, 2::-1]
        small = None
        if full:
            from .minecraft_loop import rod_slot
            self.rod_slot = rod_slot(rgb)
            small = overview(rgb)
            rgb = rgb[b:d, a:c]
            pixels = pixels[b:d, a:c]
        if water_only and not on_water(rgb, w//2-a, h//2-b):
            raise Uncertain("Hãy giữ tâm ngắm trên mặt nước. Mini không bấm.")
        if self.scanner:
            point, wet = self.scanner.detect(pixels, lock)
            return point, small, wet
        point = find_float(rgb)
        return point, small, point is None and submerged(rgb, lock)

    def close(self):
        if self.camera:
            self.camera.close()


def controls_held(*, sneaking=False):
    return any(ctypes.windll.user32.GetAsyncKeyState(key) & 0x8000
               for key in (1, 2, 16, 17, 18, 32, *map(ord, "WASD"))
               if not (sneaking and key == 16))


def guard(handle, resume, cancel, *, sneaking=False):
    if cancel.is_set() or not resume.is_set():
        raise Uncertain("Đã dừng thao tác Minecraft.")
    if (game.window_status(allow_horizon=True)[0] != handle
            or ctypes.windll.user32.GetAsyncKeyState(0x1B) & 0x8000):
        raise Uncertain("Game mất tiêu điểm, mở menu hoặc nhận Esc. Mini đã dừng.")
    if controls_held(sneaking=sneaking):
        raise Uncertain("Người chơi đang điều khiển. Mini đã dừng.")


async def use(executor, handle, resume, cancel, *, reel):
    from .windows_executor import MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP
    guard(handle, resume, cancel)
    # In Java, sneak-use avoids interacting with the aimed block while reeling.
    if reel:
        executor._send_inputs([executor._vk_input(16)])
    try:
        if reel:
            await asyncio.sleep(.085)
            guard(handle, resume, cancel, sneaking=True)
        try:
            executor._send_inputs([executor._mouse_input(MOUSEEVENTF_RIGHTDOWN)])
            await asyncio.sleep(.055)
        finally:
            executor._send_inputs([executor._mouse_input(MOUSEEVENTF_RIGHTUP)])
    finally:
        if reel:
            executor._send_inputs([executor._vk_input(16, up=True)])



class Watch:
    """Visual policy separated from input. Never re-cast toward a bed."""
    def __init__(self):
        self.tracker = Tracker()
        self.sun = Dusk()
        self.anchor = self.reeled_at = self.absent_since = None
        self.requested_reel = False
        self.aimed = False
        self.dark = False
        self.finished = False
        self.last_check = None

    def step(self, point, overview, now, underwater=False):
        if self.finished:
            return
        if overview is not None:
            anchor, sky = scene(overview)
            if self.anchor is None:
                self.anchor = anchor
            if anchor.color != self.anchor.color or anchor.distance(self.anchor) > .06:
                raise Uncertain("Vị trí giường thay đổi. Mini đã dừng.")
            self.dark = self.sun.observe(sky, now)
            self.last_check = now
        if self.last_check is None or now-self.last_check > 1.8:
            raise Uncertain("Góc nhìn không còn mới. Đã dừng.")
        if self.reeled_at is None:
            bite = self.tracker.update(point, now, underwater)
            if not self.requested_reel and (bite or (self.dark and self.tracker.lock and point is not None)):
                self.requested_reel = True
                return "reel"
            return
        if point is not None:
            self.absent_since = None
            self.aimed = False
            if now-self.reeled_at > 2:
                raise Uncertain("Vẫn thấy phao sau lần thu cần. Không bấm lần nữa.")
            return
        if self.absent_since is None:
            self.absent_since = now
        if not self.dark:
            self.aimed = False
        if self.dark and now-self.absent_since >= .7 and overview is not None:
            if self.aimed:
                self.finished = True
                return "sleep"
            self.aimed = True


async def aim_and_sleep(executor, handle, resume, cancel, view, pool, initial):
    """Bounded visual servo. No translation or click on an unconfirmed target."""
    from .windows_executor import MOUSEEVENTF_MOVE

    previous = initial
    stalled = confirmations = 0
    best = float("inf")
    for _ in range(64):
        guard(handle, resume, cancel)
        stamp = time.perf_counter()
        point, rgb, _ = await asyncio.get_running_loop().run_in_executor(pool, view.sample, handle, True)
        if point is not None:
            raise Uncertain("Lại thấy vật giống phao. Không bấm giường.")
        bed = locate_bed(rgb)
        guard(handle, resume, cancel)
        if time.perf_counter()-stamp > .4 or bed.color != initial.color or bed.distance(previous) > .13:
            raise Uncertain("Góc nhìn hoặc vị trí giường không ổn định. Không bấm.")
        previous = bed
        if bed.centered:
            confirmations += 1
            if confirmations >= 2:
                await use(executor, handle, resume, cancel, reel=False)
                return
        else:
            confirmations = 0
            distance = float(np.hypot(bed.x-.5, bed.y-.5))
            if distance < best-.004:
                stalled, best = 0, distance
            else:
                stalled += 1
            if stalled >= 4:
                raise Uncertain("Góc nhìn không tiến gần giường. Hãy kiểm tra độ nhạy chuột.")
            dx = round(max(-16,min(16,(bed.x-.5)*160)))
            dy = round(max(-10,min(10,(bed.y-.5)*120)))
            executor._send_inputs([executor._mouse_input(MOUSEEVENTF_MOVE, dx, dy)])
        await asyncio.sleep(.105)
    raise Uncertain("Chưa đưa được tâm ngắm lên giường. Mini không bấm.")


async def fish_once(executor, handle, resume, cancel, view, pool, notify=None):
    """Stay in a single Action. One fresh crop per tick, no planner, scene or second grab."""
    loop = asyncio.get_running_loop()
    clock = time.perf_counter
    start = clock()
    next_sample = start
    tracker = Tracker()
    stale = frames = 0
    first = None
    while clock()-start < 120:
        stamp = clock()
        guard(handle, resume, cancel)
        point, _, wet = await loop.run_in_executor(pool, view.sample, handle, False, tracker.lock, True)
        guard(handle, resume, cancel)
        now = clock()
        if now-stamp > .18:
            # Driver/DLL initialization can take a few hundred ms. Discard the
            # old sample rather than acting on it or failing at first launch.
            stale += 1
            if stale >= 4:
                raise Uncertain("Khung hình quá cũ để giật cần. Đã dừng.")
            next_sample = now
            continue
        stale = 0
        if first is None:
            first = now
        frames += 1
        acquiring = tracker.lock is None
        if tracker.update(point, now, wet):
            await use(executor, handle, resume, cancel, reel=False)
            camera = getattr(view, "camera", None)
            print(f"[FISH] {getattr(camera, 'backend', 'test')} frames={frames} "
                  f"fps={(frames-1)/max(.001, now-first):.2f} "
                  f"sample_ms={1000*(now-stamp):.1f} signal={'submerged' if wet else 'dip'}",
                  flush=True)
            return "Đã thấy phao chìm và gửi một lần nhấp phải. Chưa xác nhận bắt được cá."
        if acquiring and tracker.lock and notify:
            await notify("Đã bắt được vị trí phao. Đang canh cá cắn. Esc để dừng.")
        if not tracker.lock and now-start > 7:
            raise Uncertain("Chưa nhận được phao ổn định trên mặt nước.")
        # Anchor to a fixed cadence so Windows timer overshoot does not
        # accumulate. Skip missed deadlines instead of queuing stale frames.
        next_sample = max(next_sample+1/30, clock())
        await asyncio.sleep(max(0, next_sample-clock()))
    raise Uncertain("Hết 2 phút canh phao. Mini chưa giật cần.")


_WAIT_MESSAGES = {
    "focus": "Chuyển về cửa sổ chơi Minecraft Java hoặc Horizon.",
    "world": "Chưa xác minh được thế giới chơi đơn từ tiêu đề Minecraft.",
    "process": "Chưa xác minh được tiến trình Minecraft Java.",
    "cursor": "Windows chưa trả về trạng thái con trỏ.",
    "menu": "Đóng túi đồ bằng E hoặc bấm “Trở lại trò chơi”. Esc sẽ dừng Mini.",
    "controls": "Thả chuột và các phím điều khiển để Mini bắt đầu.",
    "ready": "Đang kiểm tra cửa sổ game.",
}


async def wait_for_game(resume, cancel, notify, *, timeout=30, resume_executor=None):
    """Wait for gameplay. Only an explicit resume request may click a verified menu."""
    clock = time.perf_counter
    start = changed = clock()
    reason = "focus"
    previous = stable = announced = None
    attempted = False
    while clock()-start < timeout:
        if cancel.is_set() or not resume.is_set():
            raise Uncertain("Đã dừng trước khi vào game.")
        handle, state = game.window_status(allow_horizon=True)
        if handle and controls_held():
            handle, state = None, "controls"
        now = clock()
        if state != reason:
            changed, reason = now, state
        if handle:
            if previous != handle:
                stable = now
            elif now-stable >= .25:
                return handle
        elif now-changed >= (2 if state == "focus" else .5):
            if state == "menu" and resume_executor is not None and not attempted:
                from .minecraft_pause import try_resume
                attempted = True
                if await try_resume(resume_executor, resume, cancel, controls_held):
                    # Only a stable transition to gameplay below counts as success.
                    changed = clock()
                    announced = None
                    continue
            if state != announced:
                await notify(f"Đang chờ vào game. {_WAIT_MESSAGES[state]}")
                announced = state
        previous = handle
        await asyncio.sleep(.10)
    raise Uncertain(f"Hết {timeout:g} giây chờ. {_WAIT_MESSAGES[reason]} Chưa bấm. Hãy gọi lại Mini.")


async def play(executor, resume, cancel, notify, *, sleep_after=False, resume_menu=False, continuous=False):
    """The player positions and casts once. No external inference or navigation."""
    handle = await wait_for_game(resume, cancel, notify, resume_executor=executor if resume_menu else None)
    clock = time.perf_counter

    loop = asyncio.get_running_loop()
    view, watch = View(), Watch()
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="MiniFloat")
    start = clock()
    next_scene = start
    locked = False
    try:
        if continuous:
            from .minecraft_loop import fish_until_dark
            return await fish_until_dark(executor, handle, resume, cancel, view, pool, notify, sleep_after)
        if not sleep_after:
            return await fish_once(executor, handle, resume, cancel, view, pool, notify)
        while clock()-start < 900:
            stamp = clock()
            guard(handle, resume, cancel)
            full = stamp >= next_scene
            if full:
                next_scene = stamp + .7
            point, overview, underwater = await loop.run_in_executor(pool, view.sample, handle, full, watch.tracker.lock)
            guard(handle, resume, cancel)
            if clock()-stamp > .40:
                raise Uncertain("Ảnh game cập nhật quá chậm. Mini đã dừng.")
            action = watch.step(point, overview, clock(), underwater)
            if not locked and watch.tracker.lock:
                locked = True
                await notify("Đã nhận phao. Giữ nguyên góc nhìn, nhấn Esc để dừng.")
            elif not locked and clock()-start > 7:
                raise Uncertain("Chưa nhận được phao ổn định trên mặt nước.")
            if action == "reel":
                if not full:
                    # Recheck the bed before issuing input even on a fast bite.
                    current, frame, _ = await loop.run_in_executor(pool, view.sample, handle, True)
                    anchor, _ = scene(frame)
                    if ((current is None and not underwater) or anchor.color != watch.anchor.color
                            or anchor.distance(watch.anchor) > .06
                            or clock()-stamp > .35):
                        raise Uncertain("Mất dấu phao hoặc giường. Không bấm.")
                else:
                    anchor = locate_bed(overview)
                if not (anchor.centered or anchor.water_aim):
                    raise Uncertain("Tâm ngắm không ở trên nước hoặc giường. Không thu cần.")
                await use(executor, handle, resume, cancel, reel=anchor.centered)
                watch.reeled_at = clock()
                await notify("Đã gửi thao tác thu cần. Đang chờ trời tối và kiểm tra giường.")
            elif action == "sleep":
                await aim_and_sleep(executor, handle, resume, cancel, view, pool, watch.anchor)
                return "Đã thử dùng giường một lần. Chưa xác nhận nhân vật đã ngủ hay đã bắt được cá."
            interval = .033 if watch.reeled_at is None else .20
            await asyncio.sleep(max(.001, interval-(clock()-stamp)))
        raise Uncertain("Hết 15 phút theo dõi. Chưa đủ tín hiệu để thử ngủ.")
    finally:
        await loop.run_in_executor(pool, view.close)
        pool.shutdown(wait=False)
