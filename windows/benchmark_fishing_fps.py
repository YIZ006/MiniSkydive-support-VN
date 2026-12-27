"""Read-only FPS probe. Run with the game in front, no input or screenshots saved."""
import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime
from pathlib import Path
import sys
import time

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from skydive_agent.actions import minecraft_fishing as fish
from skydive_agent.actions.windows_executor import enable_windows_dpi_awareness
from skydive_agent.windows_desktop import DesktopFeed

clock = time.perf_counter


def foreground():
    return fish.game.window_status(allow_horizon=True)[0]


def desktop(hwnd, seconds):
    feed = DesktopFeed()
    def counts():
        with feed.cv:
            if feed.error:
                raise RuntimeError(feed.error)
            return clock(), feed.tick, feed.acquired, feed.revision
    feed.start()
    try:
        time.sleep(1)
        first = prev = counts()
        print("DXGI", feed.size, "poll/acquired/readback", flush=True)
        rows = []
        for second in range(1, seconds+1):
            time.sleep(max(0, first[0]+second-clock()))
            current = counts()
            if foreground() != hwnd:
                raise RuntimeError("Game lost focus. Discarding interrupted sample.")
            row = [second, round(current[0]-prev[0], 5),
                   *(a-b for a,b in zip(current[1:], prev[1:]))]
            rows.append(row)
            print(*row, flush=True)
            prev = current
        print("rates", *[round((prev[i]-first[i])/(prev[0]-first[0]), 2)
                         for i in (1, 2, 3)], flush=True)
        return ['second','elapsed_s','polls','acquired','readbacks'], rows
    finally:
        feed.close()


class MeasuredGrab:
    """Observe identical positions on both the native crop and full capture."""
    def __init__(self, camera, rect):
        self.camera = camera
        self.width = rect[2]
        self.crop = fish.regions(*rect[2:])
        self.last = None

    def grab(self, region):
        frame = self.camera.grab(region)
        pixels = np.asarray(frame)
        if pixels.shape[1] == self.width:
            x, y, r, b = self.crop
            pixels = pixels[y:b, x:r]
        probe = pixels[::8, ::8, :3].copy()
        self.changed = self.last is not None and not np.array_equal(probe, self.last)
        self.last = probe
        return frame

    def close(self):
        self.camera.close()


async def fishing(hwnd, seconds, backend):
    # Use the actual View and Tracker, including worker handoff & two focus checks.
    # No input executor. Keep sampling even if a player moves or the float disappears.
    view, tracker = fish.View(native=backend == "rust"), fish.Tracker()
    loop = asyncio.get_running_loop()
    with ThreadPoolExecutor(max_workers=1) as pool:
        def warmup():
            try:
                view.sample(hwnd, True)
            except fish.Uncertain:
                if not view.rect:
                    raise
            view.camera = MeasuredGrab(view.camera, view.rect)
            try:
                view.sample(hwnd, False)
            except fish.Uncertain:
                pass

        try:
            await loop.run_in_executor(pool, warmup)
            camera = view.camera.camera
            print(camera.backend, view.rect[2:], 'crop', view.camera.crop, camera.reason, flush=True)
            initial = camera.acquisitions
            timings, rows = [], []
            start = deadline = next_full = previous = clock()
            counts = [0]*5
            while clock()-start < seconds:
                stamp = clock()
                if foreground() != hwnd:
                    raise RuntimeError("Game lost focus. Discarding interrupted sample.")
                full = stamp >= next_full
                if full:
                    next_full = stamp+.50
                ambiguous = False
                try:
                    point, _, wet = await loop.run_in_executor(
                        pool, view.sample, hwnd, full, tracker.lock, False)
                except fish.Uncertain as exc:
                    if "nhiều vật" not in str(exc):
                        raise
                    point, wet, ambiguous = None, False, True
                if foreground() != hwnd:
                    raise RuntimeError("Game lost focus. Discarding interrupted sample.")
                now = clock()
                stale = now-stamp > .18
                if not ambiguous and not stale:
                    try:
                        if tracker.update(point, now, wet):
                            tracker = fish.Tracker()
                    except fish.Uncertain:
                        tracker = fish.Tracker()
                end = clock()
                timings.append(1000*(end-stamp))
                flags = [1, int(view.camera.changed), int(point is not None),
                         int(ambiguous), int(stale)]
                counts = [a+b for a,b in zip(counts, flags)]
                if end-start >= len(rows)+1 or end-start >= seconds:
                    row = [len(rows)+1, round(end-previous, 5), *counts]
                    print(*row, flush=True)
                    rows.append(row)
                    counts = [0]*5
                    previous = end
                deadline = max(deadline+1/30, clock())
                await asyncio.sleep(max(0, deadline-clock()))
            if counts[0]:
                rows.append([len(rows)+1, round(end-previous,5), *counts])
            elapsed = end-start
            print("final backend", camera.backend, "DXGI frames", camera.acquisitions-initial, camera.reason, flush=True)
            print("seconds",round(elapsed,4),"frames",len(timings),
                  "rate",round(len(timings)/elapsed,2),"changed/s",
                  round(sum(row[3] for row in rows)/elapsed,2),
                  "p50/p95 ms", *np.round(np.percentile(timings, [50,95]),2), flush=True)
            return ['second','elapsed_s','processed','changed_samples','float_seen',
                    'ambiguous','stale'], rows
        finally:
            await loop.run_in_executor(pool, view.close)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=20, choices=range(5,121), metavar="5..120")
    parser.add_argument("--mode", choices=("desktop","fishing","both"), default="both")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--backend", choices=("rust", "python"), default="rust")
    args = parser.parse_args()
    enable_windows_dpi_awareness()
    until = clock()+30
    print("Switch to Horizon or Minecraft single player within 30 s.", flush=True)
    while not (hwnd := foreground()):
        if clock() > until:
            sys.exit("No game in foreground.")
        time.sleep(.15)
    for mode in ("desktop", "fishing"):
        if args.mode not in (mode, "both"):
            continue
        print(mode, datetime.now().isoformat(timespec="seconds"), flush=True)
        header, data = (desktop(hwnd, args.seconds) if mode == "desktop"
                        else asyncio.run(fishing(hwnd, args.seconds, args.backend)))
        if args.out:
            tag = mode + "-" + args.backend if mode == "fishing" else mode
            path = args.out / f"{tag}-{datetime.now():%Y%m%d-%H%M%S}.csv"
            with path.open('x', newline='', encoding='utf-8') as file:
                writer = csv.writer(file)
                writer.writerow(header)
                writer.writerows(data)
            print(path, flush=True)

