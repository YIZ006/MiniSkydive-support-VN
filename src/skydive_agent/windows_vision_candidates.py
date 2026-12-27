"""Offline, goal-independent proposals on an already redacted RGB canvas.

Edges locate shapes, not semantics: decoration may be proposed, while faint or
crowded controls may merge or disappear. No proposal authorizes a desktop action.
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw

from .windows_vision_scenes import _font

_LIMIT = 80


def _edges(image):
    # Record the coordinate *after* each transition. Opposite sides of a flat
    # rectangle then give its half-open bounds directly, even for dark themes.
    edges = np.zeros((image.height, image.width), dtype=bool)
    for channel in image.split():
        values = np.asarray(channel, dtype=np.int16)
        edges[:, 1:] |= np.abs(np.diff(values, axis=1)) >= 26
        edges[1:] |= np.abs(np.diff(values, axis=0)) >= 26
    return edges


def _components(edges):
    # Flood only occupied 3px cells, connecting nearby strokes without walking
    # every source pixel in Python. Refine each component on the original grid.
    h, w = edges.shape
    cells = np.pad(edges, ((0, -h % 3), (0, -w % 3)))
    cells = cells.reshape(cells.shape[0] // 3, 3, -1, 3).any(axis=(1, 3))
    if cells.mean() > .75:  # Mostly texture; still keep UIA and OCR.
        return
    cells = np.pad(cells, 1)
    stride = cells.shape[1]
    neighbors = [i * stride + j for i in (-1, 0, 1) for j in (-1, 0, 1) if i or j]
    occupied = set(np.flatnonzero(cells).tolist())
    while occupied:
        stack = [occupied.pop()]
        top = left = h + w
        bottom = right = 0
        while stack:
            cell = stack.pop()
            y, x = divmod(cell, stride)
            top, left = min(top, y), min(left, x)
            bottom, right = max(bottom, y), max(right, x)
            for offset in neighbors:
                other = cell + offset
                if other in occupied:
                    occupied.remove(other)
                    stack.append(other)
        if right - left > 150 or bottom - top > 36 or max(right-left, bottom-top) < 2:
            continue
        x, y = (left - 1) * 3, (top - 1) * 3
        rows, cols = np.nonzero(edges[y:bottom*3, x:right*3])
        if rows.size >= 12:
            yield (x + int(cols.min()), y + int(rows.min()),
                   x + int(cols.max()), y + int(rows.max()))


def _shapes(edges):
    buttons, icons = [], []
    for box in _components(edges):
        x, y, r, b = box
        w, h = r - x, b - y
        if 16 <= h <= 106 and 40 <= w <= 440 and w >= 1.35 * h:
            patch = edges[y:b+1, x:r+1]
            # Four substantially straight sides; tolerate rounded corners.
            if (patch[:3].any(axis=0).mean() >= .55 and patch[-3:].any(axis=0).mean() >= .55
                    and patch[:, :3].any(axis=1).mean() >= .40
                    and patch[:, -3:].any(axis=1).mean() >= .40):
                buttons.append(box)
                continue
        if (8 <= max(w, h) <= 68 and min(w, h) >= 5 and max(w, h) <= 2.6 * min(w, h)):
            icons.append(box)
    return (sorted(group, key=lambda box: (box[1], box[0])) for group in (buttons, icons))


def _boxes(records, width, height):
    for record in records:
        box = record.get('box') if isinstance(record, dict) else None
        if (isinstance(box, (tuple, list)) and len(box) == 4
                and all(type(n) is int for n in box)):
            x, y, r, b = box
            if 0 <= x < r <= width and 0 <= y < b <= height:
                yield tuple(box)


def _duplicate(box, previous):
    x, y, r, b = box
    for left, top, right, bottom in previous:
        dx, dy = min(r, right) - max(x, left), min(b, bottom) - max(y, top)
        if dx <= 0 or dy <= 0:
            continue
        if abs(x+r-left-right) <= 8 and abs(y+b-top-bottom) <= 8:
            return True
        # Suppress a caption/icon inside an accepted control, not an entire
        # enclosing panel just because it contains a small UIA element.
        if dx * dy >= .75 * (r-x) * (b-y):
            return True
    return False


def _place(box, width, height, blocked, ink):
    x, y, r, b = box
    cx, cy = (x+r-width)//2, (y+b-height)//2
    positions = []
    if r-x >= width * 2 and b-y >= height + 4:
        positions.extend(((x+4, cy), (r-width-4, cy)))
    positions.extend(((x-width-2, cy), (r+2, cy), (cx, y-height-2), (cx, b+2),
                      (x, y-height-2), (r-width, y-height-2), (x, b+2), (r-width, b+2)))
    best, least = None, width * height + 1
    for u, v in positions:
        if u < 0 or v < 0 or u+width > blocked.shape[1] or v+height > blocked.shape[0]:
            continue
        if blocked[v:v+height, u:u+width].any():
            continue
        score = np.count_nonzero(ink[v:v+height, u:u+width])
        if score < least:
            best, least = (u, v), score
            if not score:
                break
    return best


def detect(image: Image.Image, words, controls, masks, *, shell_boxes=None) -> tuple[Image.Image, list[dict]]:
    """Mark local proposals in priority order; coordinates exclude right/bottom."""
    marked = image.convert('RGB')
    marked.info.clear()
    width, height = marked.size
    blocked = np.zeros((height, width), dtype=bool)
    edges = _edges(marked)
    for x, y, r, b in masks:
        blocked[max(y, 0):max(b, 0), max(x, 0):max(r, 0)] = True
        # The far edge of a redaction is just outside its half-open bounds.
        edges[max(y, 0):max(b+1, 0), max(x, 0):max(r+1, 0)] = False
    redacted = blocked.copy()
    shell_boxes = shell_boxes or {}
    # A verified grid replaces texture-only candidates, not named UI controls.
    buttons, icons = ([], []) if shell_boxes.get('desktop') else _shapes(edges)
    labels = list(_boxes(words, width, height))
    for x, y, r, b in labels + icons + [box for group in shell_boxes.values() for box in group]:
        edges[y:b, x:r] = True  # Prefer empty space over text and icon interiors.
    draw = ImageDraw.Draw(marked)
    font = _font(15, True)
    accepted, candidates = [], []
    for source, boxes in (('uia', _boxes(controls, width, height)), *shell_boxes.items(),
                          ('button', buttons), ('ocr', labels), ('icon', icons)):
        for box in boxes:
            x, y, r, b = box
            if redacted[(y+b)//2, (x+r)//2] or _duplicate(box, accepted):
                continue
            number = len(candidates) + 1
            text = str(number)
            l, t, right, bottom = draw.textbbox((0, 0), text, font=font)
            w, h = max(20, right-l+8), max(20, bottom-t+6)
            position = _place(box, w, h, blocked, edges)
            if position is None:
                continue
            u, v = position
            blocked[v:v+h, u:u+w] = True
            draw.rounded_rectangle((u, v, u+w-1, v+h-1), 4, '#ffdf57', '#101820')
            draw.text((u+(w-l-right)//2, v+(h-t-bottom)//2), text, '#101820', font)
            accepted.append(box)
            candidates.append({'id': number, 'box': list(box), 'source': source})
            if number == _LIMIT:
                return marked, candidates
    return marked, candidates
