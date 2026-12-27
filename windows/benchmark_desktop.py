"""Offline A/B against the original MSS + Rust resize path. No disk images or API."""
import argparse
import math
from pathlib import Path
import statistics
import sys
import time
import tkinter as tk

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "src"), str(Path(__file__).resolve().parents[1])]

from skydive_agent.actions.windows_executor import (
    capture_windows_screen, enable_windows_dpi_awareness, get_windows_primary_bounds,
)
from skydive_agent.windows_desktop import DesktopFeed, FrameGate
from windows.miniskydive_win import _capture_live, _compute_masked_screen_diff, LiveFrameCache


def stats(values):
    return f"n={len(values)}, p50={statistics.median(values):.1f} ms, p95={sorted(values)[math.ceil(.95*len(values))-1]:.1f} ms"


def run(root, args):
    now = time.perf_counter
    edge, q = args.edge, args.quality
    print("primary", get_windows_primary_bounds(), "edge", edge, "quality", q, flush=True)
    canvas = tk.Canvas(root, bg="#164176", highlightthickness=0)
    canvas.pack(fill="both", expand=True)
    patch = canvas.create_rectangle(0, 0, 70, 200, fill="#e4e5ee", outline="")

    def paint(x):
        canvas.coords(patch, x, 0, x+70, 200)
        root.update()

    def motion(elapsed):
        paint(round(165 + 165*math.sin(3.4*elapsed)))

    def old():
        return capture_windows_screen(max_edge=edge, jpeg_quality=q)

    def fresh(feed):
        pair = feed.frame(edge, q, 1, after=now())
        if pair is None:
            raise RuntimeError(feed.error or "no current DXGI image")
        return pair[0]

    def measure(fn):
        samples = []
        errors = 0
        for i in range(args.samples+2):
            paint(165 if i%2 else 35)
            time.sleep(.08)
            t = now()
            frame = fn()
            duration = (now()-t)*1000
            from PIL import Image
            from io import BytesIO
            with Image.open(BytesIO(frame.jpeg_bytes)) as im:
                level = im.convert("L").getpixel((im.width//2, im.height//2))
            if (level > 140) != bool(i%2):
                errors += 1
                print("incorrect patch", i, level, "ms",round(duration),flush=True)
            if i >= 2:
                samples.append(duration)
        print("incorrect patches incl. 2 warmup:", errors,flush=True)
        return samples

    before = measure(old)
    print("MSS fresh", stats(before), flush=True)
    feed = DesktopFeed()
    feed.start()
    try:
        time.sleep(.45)
        after = measure(lambda: fresh(feed))
        print("DXGI fresh", stats(after), "median reduction %.1f%%" %
              (100*(1-statistics.median(after)/statistics.median(before))), flush=True)
        t = now()
        ticks, revisions = feed.tick, feed.acquired
        sent = 0
        gate = FrameGate()
        i = 0
        while now()-t < args.seconds:
            motion(now()-t)
            i += 1
            gray, checked = feed.preview()
            if gray is not None and gate.select(gray, now()):
                result = feed.frame(edge, q, i)
                if result:
                    gate.mark(result[1], now())
                    sent += 1
            time.sleep(.016)
        elapsed = now()-t
        print("motion DXGI: %.2fs, %.2f polls/s, %.2f updates/s, %d passive JPEGs" %
              (elapsed, (feed.tick-ticks)/elapsed, (feed.acquired-revisions)/elapsed, sent), flush=True)
    finally:
        feed.close()

    i = sent = 0
    t = now()
    prev = previous = thumb = None
    cache = LiveFrameCache()
    while now()-t < args.seconds:
        end = now()+.24
        while now() < end:
            motion(now()-t)
            time.sleep(.016)
        i += 1
        frame, thumb = _capture_live(cache, edge, q, i, previous, thumb)
        previous = frame.jpeg_bytes
        if _compute_masked_screen_diff(prev, thumb) >= .005:
            sent += 1
            prev = thumb
    elapsed = now()-t
    print("motion MSS: %.2fs, %.2f polls/s, %d passive JPEGs" % (elapsed, i/elapsed, sent))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--samples", type=int, default=24)
    ap.add_argument("--seconds", type=float, default=6)
    ap.add_argument("--edge", type=int, default=1600)
    ap.add_argument("--quality", type=int, default=75)
    args = ap.parse_args()
    enable_windows_dpi_awareness()
    window = tk.Tk()
    window.overrideredirect(True)
    window.attributes("-topmost", True)
    _, _, width, height = get_windows_primary_bounds()
    window.geometry(f"400x200+{width//2-200}+{height//2-100}")
    try:
        run(window, args)
    finally:
        window.destroy()
