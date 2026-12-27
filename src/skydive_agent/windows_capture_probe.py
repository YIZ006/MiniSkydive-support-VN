"""Three observations per capture path. Never accept DXGI without a verified fallback."""
from __future__ import annotations

from statistics import median, mean
import time

from .actions.windows_executor import capture_windows_screen, _capture_size
from .windows_desktop import ScreenSource
from .windows_calibration_grid import GridMarkerError, capture_monitor_frame


def select_backend(samples):
    stats = {}
    for key, rows in samples.items():
        if len(rows) == 3 and all(0 <= ms < 60000 and 0 <= e <= 2 for ms, e in rows):
            stats[key] = {'median_ms': round(median(ms for ms, _ in rows), 1),
                          'max_ms': round(max(ms for ms, _ in rows), 1),
                          'error': max(e for _, e in rows)}
    if 'mss' not in stats:
        raise ValueError('Chụp dự phòng chưa đạt. Bỏ che màn hình hoặc tăng độ phân giải ảnh rồi đo lại.')
    choice = min(stats, key=lambda name: stats[name]['median_ms'])
    return {'backend': choice, 'stats': stats, 'error': max(row['error'] for row in stats.values())}


def benchmark(spec, measure, cancelled, *, monitor=None, progress=None, diagnostics=None):
    edge, quality = spec['edge'], spec['quality']
    bounds = tuple(monitor or spec['display'][:4])
    primary = bounds == tuple(spec['display'][:4])
    samples = {'mss': [], 'dxgi': []}
    grids = {'mss': [], 'dxgi': []}
    source = ScreenSource()
    try:
        feed = source.maintain(primary)
        for i in range(3):
            for backend in ('mss', 'dxgi'):
                if cancelled.is_set():
                    raise RuntimeError('Đã hủy.')
                if backend == 'dxgi' and (not feed or feed.error):
                    continue
                attempt = dict(backend=backend, index=i+1, status='capture_error')
                if diagnostics is not None:
                    diagnostics.append(attempt)
                try:
                    start = time.perf_counter()
                    if backend == 'dxgi':
                        result = feed.frame(edge, quality, i+1, after=start, use_cache=False)
                        if not result:
                            continue
                        frame = result[0]
                    elif primary:
                        frame = capture_windows_screen(max_edge=edge, jpeg_quality=quality, seq=i+1)
                    else:
                        frame = capture_monitor_frame(bounds, edge, quality, i+1)
                    elapsed = (time.perf_counter()-start)*1000
                    attempt.update(capture_ms=round(elapsed, 2), status='size_mismatch')
                    if (frame.width, frame.height) != _capture_size(bounds[2:], edge):
                        raise ValueError('Sai kích thước ảnh đo.')
                    attempt['status'] = 'measurement_error'
                    observation = measure(frame, bounds)
                    if isinstance(observation, dict):
                        grids[backend].append(observation)
                        error = observation['max_error_px']
                    else:
                        error = observation
                    samples[backend].append((elapsed, error))
                    attempt.update(status='pass' if 0 <= error <= 2 else 'out_of_tolerance', max_error_px=error)
                except (ValueError, OSError, RuntimeError) as exc:
                    if isinstance(exc, GridMarkerError):
                        attempt.update(status=exc.code, marker=exc.index, expected=exc.expected)
                    if backend == 'mss':
                        raise
                finally:
                    attempt['elapsed_ms'] = round((time.perf_counter()-start)*1000, 2)
            if progress:
                progress(i+1, 3)
        report = select_backend(samples)
        for name, stat in report['stats'].items():
            stat['passes'] = [dict(capture_ms=round(ms, 2), max_error_px=err) for ms, err in samples[name]]
        observations = grids[report['backend']]
        if observations:
            # Keep the worst frame's error map, not an averaged vector that hides jitter.
            report['grid'] = dict(max(observations, key=lambda g: g['max_error_px']),
                mean_error_px=round(mean(g['mean_error_px'] for g in observations), 3),
                passes=len(observations))
        return report
    finally:
        source.close()
