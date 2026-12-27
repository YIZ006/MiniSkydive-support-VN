"""Offline detector replay. Uses optional OpenCV for local video decoding only.

python windows/replay_fishing.py cast.mp4 --segment 0 12 --segment 18 25
Each segment starts with a fresh cast. No UI, game input, network or saved frames.
"""
import argparse
from pathlib import Path
import sys
from time import perf_counter

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from skydive_agent.actions.minecraft_fishing import (
    Tracker, Uncertain, find_float, on_water, regions, submerged,
)


def replay(video, segments, stride, native=False):
    import cv2
    from skydive_agent.fishing_native import Scanner
    scanner = Scanner() if native else None

    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        raise ValueError("Cannot decode the selected file.")
    timings = []
    try:
        for start, end in segments:
            if start < 0 or end <= start:
                raise ValueError("Expected 0 <= start < end in seconds.")
            cap.set(cv2.CAP_PROP_POS_MSEC, start*1000)
            tracker = Tracker()
            frames = 0
            verdict = "no reel"
            while cap.grab():
                now = cap.get(cv2.CAP_PROP_POS_MSEC)/1000
                if now < start:
                    continue
                if now >= end:
                    break
                frames += 1
                if (frames-1) % stride:
                    continue
                ok, raw = cap.retrieve()
                if not ok:
                    raise ValueError("Could not read a video frame.")
                height, width = raw.shape[:2]
                x, y, right, bottom = regions(width, height)
                crop = raw[y:bottom, x:right, ::-1]
                if scanner:
                    bgra = cv2.cvtColor(raw[y:bottom, x:right], cv2.COLOR_BGR2BGRA)
                before = perf_counter()
                try:
                    if not on_water(crop, width//2-x, height//2-y):
                        raise Uncertain("crosshair outside water")
                    if scanner:
                        point, wet = scanner.detect(bgra, tracker.lock)
                    else:
                        point = find_float(crop)
                        wet = point is None and submerged(crop, tracker.lock)
                    reel = tracker.update(point, now, wet)
                except Uncertain as exc:
                    verdict = f"stop {now:.3f}s ({exc})"
                    break
                timings.append((perf_counter()-before)*1000)
                if reel:
                    verdict = f"reel {now:.3f}s ({'submerged' if wet else 'dip'})"
                    break
                if not tracker.lock and now-start > 7:
                    verdict = "no stable float"
                    break
            print(f"{start:g}-{end:g}s {verdict if frames else 'no frames'}")
    finally:
        cap.release()
    if timings:
        median, p95 = np.percentile(timings, [50, 95])
        print(f"Detector only, n={len(timings)}, median={median:.2f} ms, p95={p95:.2f} ms")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("--segment", type=float, nargs=2, action="append", required=True,
                        metavar=("START_SEC", "END_SEC"))
    parser.add_argument("--stride", type=int, default=1, help="Process every Nth frame")
    parser.add_argument("--rust", action="store_true", help="Use the compiled BGRA float scanner")
    args = parser.parse_args()
    if args.stride < 1:
        parser.error("stride must be positive")
    replay(args.video, args.segment, args.stride, args.rust)

