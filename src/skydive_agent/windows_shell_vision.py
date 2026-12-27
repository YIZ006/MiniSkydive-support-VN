"""Local, read-only shell geometry experiment. One unscaled monitor per input.

No image names, expected points, configured DPI, shell APIs or network inputs.
Coordinates are image pixels, NOT ready-to-execute desktop commands.
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageFilter


MODES = ('balanced', 'sparse', 'strict')


def _strip(bar, *, vertical, mode):
    """Input is oriented along the bar, outside edge first."""
    depth, length = bar.shape[:2]
    gray = bar.astype(np.int16)
    changes = (np.abs(np.diff(gray, axis=0)).max(2) >= 12).mean(1)
    for idx in np.flatnonzero(changes > .38):
        h = int(idx + 1)
        if h < 24 or h > 160:
            continue
        body = gray[round(.20*h):round(.80*h)]
        bg = np.median(body, axis=1, keepdims=True)
        ink = np.max(np.abs(body-bg), axis=2) > 52
        if ink.mean() > .34:
            continue
        xs = np.flatnonzero(ink.any(0))
        parts = np.split(xs, np.flatnonzero(np.diff(xs) > max(2, round(.075*h)))+1)
        parts = [seg for seg in parts if len(seg) >= .11*h and seg[-1]-seg[0] < 2*h]
        runs = [(int(seg[0])+int(seg[-1])+1)/2 for seg in parts]
        gaps = np.diff(runs)
        regular = np.flatnonzero((gaps >= .69*h) & (gaps <= 1.30*h))
        min_gaps = 2 if mode == 'sparse' else 3
        if len(regular) < min_gaps:
            continue
        chain = max(np.split(regular, np.flatnonzero(np.diff(regular)>1)+1), key=len)
        if len(chain) < min_gaps or np.std(gaps[chain]) > h*.095:
            continue
        start, end = int(chain[0]), int(chain[-1]+1)
        if runs[end]-runs[start] > length*.85:
            continue
        # Repeated short menu labels can resemble a row of app buttons.
        heights = [ink[:, seg].any(axis=1).sum() for seg in parts[start:end+1]]
        if np.median(heights) < .32*h:
            continue
        apps = runs[start:end+1]
        tray = [x for x in runs[end+1:] if x >= length*.72]
        # On vertical bars two short, closely stacked lines at the far end
        # usually belong to a single clock. Keep one candidate, not two.
        if (vertical and len(tray) >= 2 and length-tray[-1] < .4*h
                and tray[-1]-tray[-2] < .26*h and all(len(s) < .2*h for s in parts[-2:])):
            tray[-2:] = [sum(tray[-2:]) / 2]
        if len(apps) == 3 or mode == 'strict':
            # A short run by itself could be window controls. Look for a
            # separate cluster of more closely spaced marks at the far end.
            if (len(tray) < 3 or length-tray[-1] > 2*h or tray[0]-apps[-1] < h
                    or np.count_nonzero(np.diff(tray) < .75*h) < 2):
                continue
            # Compact, filled graphics rather than a sequence of menu words.
            tiles = parts[start:end+1]
            if (any(not .23*h <= len(seg) <= .82*h for seg in tiles)
                    or min(heights) < .27*h
                    or np.median([ink[:, seg].mean() for seg in tiles]) < .36):
                continue
        yield len(apps), h, apps, tray


def _bar(rgb, mode):
    height, width = rgb.shape[:2]
    # Rotate the coordinates logically, not the entire input bitmap.
    best = None
    for edge, data in [('bottom', rgb[::-1]), ('top', rgb),
                       ('left', rgb.transpose(1,0,2)), ('right', rgb.transpose(1,0,2)[::-1])]:
        strip = data[:min(162, round(len(data)*.18))]
        for score, h, apps, tray in _strip(strip, vertical=edge in ('left', 'right'), mode=mode):
            if best is None or score > best[0]:
                best = score, edge, h, apps, tray
    rect = [0, 0, width, height]
    result = {'edge': None, 'thickness': 0, 'apps': [], 'tray': []}
    if not best:
        return result, rect
    _, edge, h, apps, tray = best
    result.update(edge=edge, thickness=h)
    axis = 1 if edge in ('bottom','top') else 0
    near = edge in ('top','left')
    full = (width,height)[axis]
    rect[axis if near else axis+2] = h if near else full-h
    cross = h//2 if near else full-h//2
    for key, values in [('apps',apps), ('tray',tray)]:
        result[key] = [[round(x),cross] if axis else [cross,round(x)] for x in values]
    return result, rect


def _pitch(v):
    # Autocorrelation measures repetition, independent of absolute coordinates.
    smooth = lambda k: np.convolve(v, np.ones(k)/k, 'same')
    hp = smooth(5)-smooth(61)
    ac = np.correlate(hp, hp, 'full')[len(v)-1:]
    end = min(256, len(v)//3)
    if end <= 46 or ac[0] < 1:
        return 0, 0.
    p = 46 + int(ac[46:end].argmax())
    # Alternating gaps or shapes can make a harmonic stronger than the grid.
    # Prefer a genuine peak at a divisor only if it is nearly as strong.
    for divisor in (3, 2):
        center = round(p / divisor)
        if center >= 46:
            q = center - 2 + int(ac[center-2:center+3].argmax())
            if q >= 46 and ac[q] >= .90*ac[p] and ac[q] >= max(ac[q-3:q+4]):
                p = q
                break
    return p, float(ac[p]/ac[0])


def _phase(v, pitch, window):
    bins = np.bincount(np.arange(len(v)) % pitch, weights=v)
    smooth = np.convolve(np.tile(bins,3), np.ones(window), 'same')[pitch:2*pitch]
    return int(smooth.argmax())


def _icon_shape(colors, core, x, y, scale):
    """A compact graphic against a relatively quiet local background."""
    offset = round(.34*scale)
    if x < offset or x+offset >= colors.shape[1]:
        return False
    half = round(.15*scale)
    sides = colors[y-half:y+half+1, [x-offset, x+offset]]
    bg = np.median(sides, axis=(0, 1))
    if (np.abs(sides-bg).max(2) > 40).mean() > .2:
        return False
    # Ordinary text strokes and thin wallpaper stripes do not fill a
    # substantial fraction of the patch in both directions.
    mask = np.abs(core-bg).max(2) > 42
    return all((mask.mean(axis) >= .35).mean() >= .45 for axis in (0, 1))


def _grid(gray, ink, neutral, colors, mode):
    height,width = gray.shape
    sx,cx = _pitch(ink.sum(0))
    sy,cy = _pitch(ink.sum(1))
    if cy < .32:
        return [], None
    single = cx < .32 or not .55 < sx/sy < 1.7
    if single and mode != 'sparse':
        return [], None
    shift = max(2,round(sy*.025))
    ridge = np.zeros_like(ink)
    for axis in (0,1):
        ridge |= ((gray-np.roll(gray,shift,axis=axis)>65) & (gray-np.roll(gray,-shift,axis=axis)>65))
    glyph = neutral & ink & ridge
    # Look for a periodic row of fine strokes (labels) rather than flat icon fills.
    if single:
        # No horizontal period: require most label evidence to concentrate
        # in one column. Use vertical pitch only to size the search window.
        sx = sy
        mass = glyph.sum(0)
        total = mass.sum()
        x0 = int(mass.cumsum().searchsorted(total/2))
        if not total or mass[max(0,x0-sx//2):x0+sx//2+1].sum() < .75*total:
            return [], None
        columns = (x0,)
    else:
        x0 = _phase(ink.sum(0),sx,round(sx*.45))
        columns = range(x0,width,sx)
    y0 = _phase(glyph.sum(1),sy,round(sy*.13))
    pad, half, rad = round(sx*.445), round(sy*.075), round(min(sx,sy)*.22)
    points = []
    for y in range(y0,height,sy):
        ic = y-round(.31*sy)
        if ic<rad or y+half>=height:
            continue
        for x in columns:
            if x<rad or x+rad>=width:
                continue
            text = glyph[y-half:y+half+1,max(0,x-pad):x+pad+1]
            if text.sum()<max(18,sy*.23) or text.any(axis=1).sum()<max(4,sy*.052):
                continue
            # A saturated folder and pale wallpaper may have equal luminance.
            core = colors[ic-rad:ic+rad+1,x-rad:x+rad+1]
            if core.std(axis=(0, 1)).max() < 22:
                continue
            if (single or mode == 'strict') and not _icon_shape(colors, core, x, ic, min(sx,sy)):
                continue
            points.append([x,ic])
    if single:
        return (points, [None,sy]) if len(points) >= 4 else ([], None)
    if len(points)<5 or len({x for x,y in points})<2 or len({y for x,y in points})<2:
        return [], None
    return points, [sx,sy]


def detect(image: Image.Image, *, mode: str = 'balanced') -> dict:
    """Estimate geometry only. Empty lists indicate no reliable evidence.

    Sparse admits three apps backed by tray evidence, or one repeated
    column (pitch [None, dy]). Strict requires tray and local icon shape
    evidence, so cluttered backgrounds and sparse trays may hide true icons.
    """
    if mode not in MODES:
        raise ValueError('unknown shell detection mode')
    w,h = image.size
    if min(w,h)<240 or max(w,h)>10000 or w*h>16_000_000:
        raise ValueError('unsupported image dimensions')
    rgb = np.asarray(image.convert('RGB'))
    result, (l,t,r,b) = _bar(rgb,mode)
    result.update(size=[w,h],desktop=[],pitch=None)
    area = image.crop((l,t,r,b)).convert('L')
    gray = np.asarray(area,dtype=np.int16)
    colors = rgb[t:b,l:r]
    neutral = np.ptp(colors,axis=2)<44
    for dark in (False,True):
        light = 255-gray if dark else gray
        low = np.asarray(Image.fromarray(light.astype('uint8')).filter(ImageFilter.MinFilter(5)),dtype=np.int16)
        points,pitch = _grid(light,(light>=162)&(light-low>=90),neutral,colors,mode)
        if len(points)>len(result['desktop']):
            result.update(desktop=[[x+l,y+t] for x,y in points],pitch=pitch)
    return result
