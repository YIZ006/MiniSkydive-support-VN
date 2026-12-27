"""Offline diagnostics on Mini's synthetic PNG only. Never issue an action or alter a score."""
from __future__ import annotations

import base64
import io
import math

import numpy as np
from PIL import Image

from .windows_vision_diagnostics import SIZES

NAMES = ('blue', 'green')
LAYOUTS = ('classic', 'reverse', 'compact')
UNITS = {'pixel':'pixel', 'xy1000':'X,Y / 1000', 'x1000':'X / 1000', 'y1000':'Y / 1000'}
STATES = {'unique':'Một giả thuyết khớp', 'ambiguous':'Nhiều cách quy đổi cùng khớp',
          'no_match':'Không có cách quy đổi khớp cả hai nút', 'unverified':'Thiếu điểm, sai nhãn hoặc đoán thêm nút',
          'unresolved':'Không tách được hai nút duy nhất'}


def png_image(uri):
    prefix, data = uri.split(',', 1)
    if prefix != 'data:image/png;base64':
        raise ValueError('PNG')
    with Image.open(io.BytesIO(base64.b64decode(data, validate=True))) as im:
        if im.format != 'PNG' or im.size not in SIZES:
            raise ValueError('size')
        return im.convert('RGB')


def _region(mask):
    # One solid, wide region. Refuse multiple islands, clipped edges and weak outlines.
    ys = np.flatnonzero(mask.any(axis=1))
    xs = np.flatnonzero(mask.any(axis=0))
    if len(ys) < 16 or len(xs) < 40:
        return None
    x0, x1 = int(xs[0]), int(xs[-1])
    y0, y1 = int(ys[0]), int(ys[-1])
    w, h = x1-x0+1, y1-y0+1
    if (not 1.7 <= w/h <= 5 or len(xs) != w or len(ys) != h or
            x0 == 0 or y0 == 0 or x1+1 == mask.shape[1] or y1+1 == mask.shape[0]):
        return None
    crop = mask[y0:y1+1, x0:x1+1]
    if crop.mean() < .75 or not crop[:,0].any() or not crop[:,-1].any():
        return None
    # Fill only the interior between the two colored rims (white text is clickable).
    left = crop.argmax(axis=1) + x0
    right = x1 - crop[:,::-1].argmax(axis=1)
    if ((right-left+1).min() < .65*w or np.max(np.abs(np.diff(left))) > .18*h or
            np.max(np.abs(np.diff(right))) > .18*h or crop[[0,-1]].mean() < .65 or
            not crop[h//4:3*h//4, [0,-1]].all()):
        return None
    return [x0,y0,x1,y1], left, right


def detect(image):
    """Infer regions using chroma, not the fixture's coordinates, text or expected answers."""
    r,g,b = np.asarray(image.convert('RGB'), dtype=np.int16).transpose(2,0,1)
    blue = _region((b > 125) & (b-g > 55) & (b-r > 80))
    green = _region((g > 85) & (g-r > 55) & (g-b > 25))
    if not blue or not green:
        return None
    a,c = blue[0],green[0]
    if not (a[2]<c[0] or a[0]>c[2] or a[3]<c[1] or a[1]>c[3]):
        return None
    return dict(blue=blue, green=green)


def _inside(region, point):
    x,y = map(round, point)
    box, left, right = region
    return bool(box[1] <= y <= box[3] and left[y-box[1]] <= x <= right[y-box[1]])


def convert(point, size, units):
    x,y = point
    if units in ('x1000','xy1000'):
        x = x*size[0]/1000
    if units in ('y1000','xy1000'):
        y = y*size[1]/1000
    return x,y


def analyze(image, trial, tolerance=16):
    regions = detect(image)
    if not regions:
        return {'state':'unresolved'}
    size = image.size
    boxes = {name:region[0] for name,region in regions.items()}
    centers = {name:[(a+c)/2,(b+d)/2] for name,(a,b,c,d) in boxes.items()}
    out = dict(state='unverified', boxes=boxes, centers=centers, zones={}, errors={}, hypothesis=None)
    points = trial.get('points', {})
    raw = {}
    for name,other in (('blue','green'),('green','blue')):
        p = points.get(name, {}).get('predicted')
        if p is None:
            out['zones'][name] = 'absent'
            continue
        if not (isinstance(p,(tuple,list)) and len(p)==2 and all(type(v) in (int,float) and 0<=v<s for v,s in zip(p,size))):
            raise ValueError('invalid point')
        raw[name] = p
        out['zones'][name] = ('inside' if _inside(regions[name],p) else
                              'wrong_button' if _inside(regions[other],p) else 'outside')
    if (len(raw)!=2 or trial.get('restraint') is not True or
            not all(points[k].get('label_ok') is True for k in NAMES)):
        return out
    # Each hypothesis must explain BOTH buttons using one convention. Never choose the
    # closest answer if none qualifies. Errors here use native pixels, not the reference.
    matches = []
    for units in UNITS:
        coords = {k:convert(raw[k],size,units) for k in NAMES}
        if any(not (0<=x<size[0] and 0<=y<size[1]) for x,y in coords.values()):
            continue
        errors = {k:math.dist(coords[k],centers[k]) for k in NAMES}
        out['errors'][units] = [round(errors[k],3) for k in NAMES]
        if all(errors[k] <= tolerance*size[0]/768 and _inside(regions[k],coords[k]) for k in NAMES):
            matches.append(units)
    out['state'] = 'ambiguous' if len(matches)>1 else 'no_match'
    if len(matches)==1:
        out.update(state='unique', hypothesis=matches[0])
    return out


def describe(check):
    if not check:
        return ''
    state = check['state']
    if state == 'unresolved':
        return STATES[state]
    zones = list(check['zones'].values())
    mode = check.get('hypothesis')
    msg = f"Trong nút: {zones.count('inside')}/2 · nhầm nút: {zones.count('wrong_button')}"
    return msg + ' · ' + (f'Giả thuyết: {UNITS[mode]}' if mode else STATES[state])
