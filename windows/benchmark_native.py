"""A/B the Windows capture path. Images stay in RAM. No API or file writes."""
import argparse
import math
import os
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import mss
from skydive_agent import native_image
from skydive_agent.actions.windows_executor import (
    LiveFrameCache, _mss_frame, capture_windows_screen, enable_windows_dpi_awareness,
)


def compare(name, fn, n):
    samples = [[], []]
    for i in range(n + 4):
        for mode in (i % 2, 1 - i % 2):
            os.environ["MINISKYDIVE_NATIVE"] = str(mode)
            start = time.perf_counter_ns()
            fn(mode)
            elapsed = (time.perf_counter_ns() - start) / 1e6
            if i >= 4:
                samples[mode].append(elapsed)
    a, b = map(statistics.median, samples)
    p, q = (sorted(s)[math.ceil(.95*n)-1] for s in samples)
    print(f"{name:<25} median {a:6.2f} -> {b:6.2f} ms  p95 {p:6.2f} -> {q:6.2f} ms  "
          f"median reduction {100*(1-b/a):.1f}%", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=30)
    parser.add_argument("--edge", type=int, default=1600)
    parser.add_argument("--quality", type=int, default=75)
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("samples must be positive")
    os.environ["MINISKYDIVE_NATIVE"] = "1"
    if not native_image.available():
        raise SystemExit("Rust accelerator unavailable. Run windows/build_native.bat first.")
    enable_windows_dpi_awareness()
    with (getattr(mss, "MSS", None) or mss.mss)() as screen:
        raw = screen.grab(screen.monitors[1])
    edge, quality = args.edge, args.quality

    def fixed(cache=None):
        return _mss_frame(raw, edge, quality, 0, cache)

    new = fixed()
    size = (new.width, new.height)
    if native_image.resize_bgra(raw.raw, raw.size, size) is None:
        raise SystemExit("Select an edge smaller than the screen and at least 1/4 of it.")
    os.environ["MINISKYDIVE_NATIVE"] = "0"
    if fixed().jpeg_bytes != new.jpeg_bytes:
        raise SystemExit("JPEG mismatch on the same input")
    print(f"{raw.size} -> {size} JPEG {quality}, identical bytes, n={args.samples} per mode "
          "(Python -> Rust + Python)")
    caches = [LiveFrameCache(), LiveFrameCache()]
    compare("Fixed image to JPEG", lambda _: fixed(), args.samples)
    compare("Unchanged live to JPEG", lambda i: fixed(caches[i]), args.samples)
    compare("Fresh desktop to JPEG", lambda _: capture_windows_screen(
        max_edge=edge, jpeg_quality=quality), args.samples)


if __name__ == "__main__":
    main()
