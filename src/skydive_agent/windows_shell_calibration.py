"""Bounded first-run calibration. No APIs, screen access, mouse or file IO.

Training uses rendered controls at primary-display scale. The independent check
is never used to choose another candidate. Only numeric summaries leave RAM.
"""
from __future__ import annotations

import io
from time import perf_counter

from PIL import Image

from . import windows_shell_vision as shell, windows_shell_samples as samples
from .windows_desktop import encode

GROUPS = ('desktop', 'apps', 'tray')
NAMES = {'balanced': 'Cân bằng', 'sparse': 'Bố cục thưa', 'strict': 'Lọc chặt'}
STATES = {'verified': 'Đạt trên mẫu mới', 'limited': 'Chưa đủ độ phủ',
          'unsupported': 'Ngoài phạm vi đo', 'failed': 'Không đo được',
          'skipped': 'Đã bỏ qua', 'declined': 'Đã giữ cấu hình ban đầu'}


def _check(stop):
    if stop.is_set():
        raise InterruptedError('cancelled')


def _scene(size, dpi, validation, sparse=False):
    # Keep the scale of physical controls. Bound the rendered area, not the
    # simulated reduction ratio of the capture path.
    scale = dpi / 96
    w, h = min(size[0], round(1140*scale)), min(size[1], round(790*scale))
    if w < 615*scale or h < 490*scale or w*h > 9_000_000:
        raise ValueError('unsupported')
    case = dict(size=(w, h), scale=scale, seed=92 if validation else 80,
                edge='top' if validation else 'bottom', theme='light' if validation else 'dark',
                columns=(1 if sparse else 3) if validation else 4, align='left' if validation else 'center',
                count=5 if validation else (3 if sparse else 6), jpeg=0)
    return samples.generate(case, include_clock=True), case['edge']


def _encoded(image, size, edge, quality):
    # Same encoder and long-edge reduction as a desktop capture, using a
    # synthetic tile. Transform predictions back to the original truth boxes.
    limit = round(max(image.size) * min(1., edge / max(size)))
    if min(image.size) * limit / max(image.size) < 240:
        raise ValueError('unsupported')
    jpeg, _ = encode(bytearray(image.tobytes('raw', 'BGRX')), image.size, limit, quality)
    with Image.open(io.BytesIO(jpeg)) as decoded:
        return decoded.convert('RGB')


def _measure(scene, size, edge, quality, mode):
    (image, truth), side = scene
    start = perf_counter()
    frame = _encoded(image, size, edge, quality)
    found = shell.detect(frame, mode=mode)
    row = dict(edge=edge, quality=quality, mode=mode, side_ok=found['edge'] == side,
               elapsed_ms=round((perf_counter()-start)*1000, 1))
    for key in GROUPS:
        points = [(x*image.width/frame.width, y*image.height/frame.height) for x,y in found[key]]
        hits, total, extra = samples.score(points, truth[key])
        row[key] = dict(hits=hits, total=total, extra=extra)
    return row


def _passes(row):
    # No amount of extra wallpaper marks can make up for a missing group.
    return (row['side_ok'] and all(row[k]['total'] > 0 and not row[k]['extra'] and
            row[k]['hits'] >= row[k]['total'] * .90 for k in GROUPS))


def _loss(row):
    return (not _passes(row), not row['side_ok'], sum(row[k]['extra'] for k in GROUPS),
            sum(row[k]['total'] - row[k]['hits'] for k in GROUPS))


def evaluate(size, dpi, image, stop, progress, *, sparse=False):
    """One baseline, at most two adjustments, then one unseen validation.

    Never silently raise a fixed budget or the budget of a constrained machine.
    """
    result = dict(version=1, status='limited', rounds=[], review='not_run', sparse=sparse)
    _check(stop)
    if not 72 <= dpi <= 288 or min(size) < 480 or max(size) > 10000 or size[0]*size[1] > 16_000_000:
        return dict(result, status='unsupported')
    edge, quality = image['edge'], image['quality']
    try:
        training = _scene(size, dpi, False, sparse)
        mode = 'balanced'
        for i in range(3):
            _check(stop)
            progress(i+1, 4)
            _check(stop)
            row = _measure(training, size, edge, quality, mode)
            result['rounds'].append(row)
            if _passes(row):
                break
            if i == 0:
                mode = 'strict' if any(row[k]['extra'] for k in GROUPS) else 'sparse'
            elif i == 1:
                if image['manual'] or image['constrained']:
                    break
                # A larger image is only a proposal until independently verified,
                # explicitly accepted and rechecked by the full calibration grid.
                sharper = min(3840, max(size), round(edge*1.5)), max(quality, 85)
                if sharper[0] < edge or sharper == (edge, quality):
                    break
                edge, quality = sharper
        del training
        _check(stop)
        best = min(result['rounds'], key=_loss)
        if not _passes(best):
            return result
        progress(4, 4)
        _check(stop)
        holdout = _scene(size, dpi, True, sparse)
        _check(stop)
        verification = _measure(holdout, size, best['edge'], best['quality'], best['mode'])
        result['validation'] = verification
        _check(stop)
        if _passes(verification):
            result['status'] = 'verified'
        return result
    except ValueError as exc:
        if str(exc) == 'unsupported':
            return dict(result, status='unsupported')
        raise


def selection(data):
    """Only use the setting that passed BOTH independent checks."""
    if (not isinstance(data, dict) or type(data.get('version')) is not int
            or data.get('version') != 1 or data.get('status') != 'verified'
            or data.get('review') not in ('not_run', 'confirmed')):
        return None
    try:
        rows, check = data['rounds'], data['validation']
        if not isinstance(rows, list) or not 1 <= len(rows) <= 3:
            return None
        for item in [*rows, check]:
            if (type(item['side_ok']) is not bool or item['mode'] not in NAMES
                    or type(item['edge']) is not int or not 640 <= item['edge'] <= 3840
                    or type(item['quality']) is not int or not 30 <= item['quality'] <= 95):
                return None
            for k in GROUPS:
                part = item[k]
                if (any(type(part[c]) is not int or not 0 <= part[c] <= 1000 for c in ('hits','total','extra'))
                        or part['hits'] > part['total']):
                    return None
        best = min(rows, key=_loss)
        if _passes(best) and _passes(check) and all(check[k] == best[k] for k in ('edge','quality','mode')):
            return {k: best[k] for k in ('edge','quality','mode')}
    except (KeyError, TypeError, ValueError):
        pass
    return None


def active(record):
    """A profile from before this feature still works, but adds no shell marks."""
    if not isinstance(record, dict) or record.get('level') not in ('standard', 'advanced'):
        return None
    data = record.get('shell')
    selected = selection(data)
    if not selected or data.get('applied') is not True:
        return None
    spec = record.get('signature')
    if isinstance(spec, dict) and all(selected[k] == spec.get(k) for k in ('edge', 'quality')):
        return selected
    return None


def describe(data):
    lines = ['Nhận diện giao diện · ' + STATES.get(data.get('status'), 'Chưa đo')]
    for i, row in enumerate(data.get('rounds', []) + ([data['validation']] if data.get('validation') else [])):
        label = 'Mẫu mới' if i == len(data.get('rounds', [])) else f'Lượt {i+1}'
        values = ' · '.join(f"{n} {row[k].get('hits','—')}/{row[k].get('total','—')} (+{row[k].get('extra','—')})"
                            for n,k in zip(('Desktop','Ứng dụng','Khay'), GROUPS))
        lines.append(f"{label} · {NAMES.get(row.get('mode'), '—')} · {row.get('edge','—')} px / JPEG {row.get('quality','—')} · {values}")
    lines.append('Dấu + là điểm thừa. Mẫu có đồng hồ. Không đo độ chính xác của AI hoặc cú bấm thật.')
    if data.get('review') in ('confirmed','rejected'):
        lines.append('Ảnh máy thật: ' + ('bạn đã xác nhận' if data['review']=='confirmed' else 'bạn đã từ chối'))
    return lines
