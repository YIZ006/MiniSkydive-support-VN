"""Screen-local ink. No desktop input, Tk objects or application windows in this model."""
from __future__ import annotations

from dataclasses import dataclass, replace
from math import hypot, isfinite, sqrt
from typing import Callable

Point = tuple[float, float]


@dataclass(frozen=True)
class Display:
    name: str
    left: int
    top: int
    width: int
    height: int
    scale: float = 1.0

    def local(self, x, y):
        return x - self.left, y - self.top

    def contains(self, x, y):
        return self.left <= x < self.left+self.width and self.top <= y < self.top+self.height


@dataclass(frozen=True)
class Mark:
    kind: str
    points: tuple[Point, ...]
    color: str
    size: float
    text: str = ""
    background: bool = True
    alpha: float = 1.0

    def bounds(self, scale, measure):
        if self.kind == "label":
            x, y = self.points[0]
            w, h = measure(self, scale)
            return x, y, x+w, y+h
        xs, ys = zip(*self.points)
        r = self.size*scale/2
        return min(xs)-r, min(ys)-r, max(xs)+r, max(ys)+r

    def transform(self, origin, shift=(0, 0), factor=1.):
        x, y = origin
        dx, dy = shift
        size = self.size
        if self.kind == "label":
            size = max(8, min(144, size*factor))
        return replace(self, size=size, points=tuple(
            (x+dx+(px-x)*factor, y+dy+(py-y)*factor) for px, py in self.points))

    def hit(self, p, scale, measure, tolerance=4):
        x, y = p
        if self.kind == "label":
            l, t, r, b = self.bounds(scale, measure)
            return hypot(x-min(r, max(l, x)), y-min(b, max(t, y))) <= tolerance
        for (a, b), (c, d) in zip(self.points, self.points[1:]):
            dx, dy = c-a, d-b
            u = max(0., min(1., ((x-a)*dx+(y-b)*dy)/(dx*dx+dy*dy or 1)))
            if hypot(x-a-u*dx, y-b-u*dy) <= tolerance+self.size*scale/2:
                return True
        return False

    def cut(self, center, radius):
        """Clip the polyline against a circular eraser, including sparse long segments."""
        x, y = center
        run = []
        for p, q in zip(self.points, self.points[1:]):
            dx, dy = q[0]-p[0], q[1]-p[1]
            a = dx*dx+dy*dy
            b = (p[0]-x)*dx+(p[1]-y)*dy
            c = (p[0]-x)**2+(p[1]-y)**2-radius**2
            disc = b*b-a*c
            if a and disc > 0:
                lo, hi = (-b-sqrt(disc))/a, (-b+sqrt(disc))/a
                if hi > 0 and lo < 1:
                    if lo > 0:
                        if not run:
                            run.append(p)
                        run.append((p[0]+lo*dx, p[1]+lo*dy))
                    if len(run) > 1:
                        yield replace(self, points=tuple(run))
                    run = [(p[0]+hi*dx, p[1]+hi*dy), q] if hi < 1 else []
                    continue
            if not a and c <= 0:
                continue
            if not run:
                run.append(p)
            run.append(q)
        if len(run) > 1:
            yield replace(self, points=tuple(run))


class Sheet:
    def __init__(self, display: Display, measure: Callable):
        self.display = display
        self.measure = measure
        self.items: list[Mark] = []

    def pick(self, p):
        s = self.display.scale
        return next((i for i in reversed(range(len(self.items)))
                     if self.items[i].hit(p, s, self.measure, 5*s)), None)

    def erase(self, p, radius):
        result = []
        changed = False
        for mark in self.items:
            if not mark.hit(p, self.display.scale, self.measure, radius):
                result.append(mark)
                continue
            changed = True
            if mark.kind != "label":
                result.extend(mark.cut(p, radius+mark.size*self.display.scale/2))
        if changed:
            self.items[:] = result
        return changed


class Notebook:
    """Use device names for retained sheets, primary-first indices for wire commands."""
    def __init__(self, displays, measure):
        self.sheets = {}
        self.measure = measure
        self.sync(displays)

    def sync(self, displays):
        self.displays = list(displays)
        for d in self.displays:
            sheet = self.sheets.setdefault(d.name, Sheet(d, self.measure))
            sheet.display = d

    def apply(self, data, resolve_color):
        kind = data["shape"].lower()
        params = data.get("params") or {}
        if kind not in ("clear", "pen", "path", "marker", "label"):
            return set()
        desktop = params.get("space") == "desktop"
        index = int(data.get("display", params.get("display", 0)))
        if not desktop and not 0 <= index < len(self.displays):
            return set()
        if kind == "clear":
            if not 0 <= index < len(self.displays):
                return set()
            name = self.displays[index].name
            self.sheets[name].items.clear()
            return {name}
        label = kind == "label"
        text = str(params.get("text") or "").strip()[:2048]
        if label and not text:
            return set()
        norm = not desktop and (params.get("nx") is not None if label else bool(params.get("norm_points")))
        if label:
            points = [(params["nx"], params["ny"])] if norm else [(params["x"], params["y"])]
        else:
            points = params.get("norm_points" if norm else "points") or []
            if len(points) < 2 or len(points) > 50000:
                return set()
        points = [(float(x), float(y)) for x, y in points]
        if not all(isfinite(v) and abs(v) < 1e7 for pair in points for v in pair):
            return set()
        size = float(params.get("size", 21) if label else params.get("width", 22 if kind == "marker" else 5))
        if not isfinite(size) or size <= 0:
            return set()
        size = min(144, max(8 if label else 1, size))
        default = "#FFFFFF" if label else "#FFB547" if kind == "marker" else "#FF685C"
        color = resolve_color(data.get("color"), default)
        changed = set()
        for d in self.displays if desktop else [self.displays[index]]:
            if desktop:
                if label and not d.contains(*points[0]):
                    continue
                local = tuple(d.local(x, y) for x, y in points)
            else:
                fw = 1 if norm else float(params.get("frame_w") or d.width)
                fh = 1 if norm else float(params.get("frame_h") or d.height)
                if not (fw > 0 and fh > 0 and isfinite(fw) and isfinite(fh)):
                    return set()
                local = tuple((min(d.width-1, max(0, round(x*d.width/fw))),
                               min(d.height-1, max(0, round(y*d.height/fh)))) for x, y in points)
            mark = Mark(kind, local, color, size, text, bool(params.get("bg", True)))
            l, t, r, b = mark.bounds(d.scale, self.measure)
            if r < 0 or b < 0 or l >= d.width or t >= d.height:
                continue
            self.sheets[d.name].items.append(mark)
            changed.add(d.name)
        return changed

