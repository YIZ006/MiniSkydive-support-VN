"""Deterministic local image fixtures. Deliberately independent of Mini's solver."""
from dataclasses import dataclass
import hashlib
import io
import random
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

DEV_SEED = 1729
REGRESSION_SEED = 98514373
HOLDOUT_SEED = 712559103
KINDS = ("easy", "medium", "sparse", "duplicate", "unsatisfiable", "multiple", "obscured")
DIGITS = set(range(1, 10))


def allowed(a, i):
    r, c = divmod(i, 9)
    b = r//3*27 + c//3*3
    return DIGITS.difference(a[r*9:r*9+9], a[c::9],
                             (a[b+9*j+k] for j in range(3) for k in range(3)))


def reference(a, rng=None):
    """Enumerate up to two completions with set constraints. No production imports."""
    board = list(a)
    for i, d in enumerate(board):
        if d:
            board[i] = 0
            if d not in allowed(board, i):
                return []
            board[i] = d
    results = []

    def visit():
        best = None
        for i, n in enumerate(board):
            if not n:
                opts = allowed(board, i)
                if not opts:
                    return
                if best is None or len(opts) < len(best[1]):
                    best = i, sorted(opts)
                    if len(opts) == 1:
                        break
        if best is None:
            results.append(tuple(board))
            return
        i, values = best
        if rng is not None:
            rng.shuffle(values)
        for d in values:
            board[i] = d
            visit()
            board[i] = 0
            if len(results) >= (1 if rng is not None else 2):
                return

    visit()
    return results


@dataclass(frozen=True)
class Scene:
    kind: str
    clues: tuple
    answer: tuple
    pitch: int
    origin: tuple
    style: int
    dark: bool
    highlight: int

    def render(self, board=None, selected=None):
        size = self.pitch
        x, y = self.origin
        canvas = Image.new("L", (x+size*9+150, y+size*9+86), 255)
        pen = ImageDraw.Draw(canvas)
        pen.rectangle((0, 2, canvas.width, 22), fill=38)
        if sys.platform == "win32":
            fonts = ("segoeui.ttf", "arial.ttf", "calibri.ttf", "tahoma.ttf",
                     "verdana.ttf", "trebuc.ttf")
        elif sys.platform == "darwin":
            fonts = ("/System/Library/Fonts/Supplemental/Arial.ttf",)
        else:
            fonts = ("DejaVuSans.ttf",)
        font = ImageFont.truetype(fonts[self.style % len(fonts)], round(size*.69))
        active = self.highlight if selected is None else selected
        for i, n in enumerate(self.clues if board is None else board):
            row, col = divmod(i, 9)
            l, t = x+col*size, y+row*size
            if row == active//9 or col == active%9:
                pen.rectangle((l,t,l+size,t+size), fill=213 if i == active else 233)
            if n:
                pen.text((l+size/2,t+size*.47), str(n), font=font, anchor="mm",
                         fill=49 if self.clues[i] else 91)
        for j in range(10):
            major = j % 3 == 0
            color = 42 if major else (238 if self.style % 2 else 188)
            w = 2+(self.style % 2) if major else 1
            pen.line((x+j*size,y,x+j*size,y+9*size), fill=color, width=w)
            pen.line((x,y+j*size,x+9*size,y+j*size), fill=color, width=w)
        if self.kind == "obscured":
            i = next(i for i,n in enumerate(self.clues) if not n)
            l, t = x+i%9*size, y+i//9*size
            pen.rectangle((l+size*.2,t+size*.18,l+size*.33,t+size*.31), fill=48)
        if self.style % 3 == 2:
            buf = io.BytesIO()
            canvas.save(buf, "JPEG", quality=82)
            canvas = Image.open(io.BytesIO(buf.getvalue()))
        a = np.asarray(canvas)
        return 255-a if self.dark else a


def cases(seed, n=12):
    rng = random.Random(seed)
    for kind in KINDS:
        for j in range(n if kind in KINDS[:3] else n//2):
            answer = reference([0]*81, rng)[0]
            clues = list(answer)
            if kind == "multiple":
                remove = rng.sample(range(1,10), 2)
                clues = [0 if v in remove else v for v in clues]
            else:
                target = {"easy": 48, "medium": 34, "sparse": 24}.get(kind, 32)
                for i in rng.sample(range(81), 81):
                    clues[i] = 0
                    if len(reference(clues)) != 1:
                        clues[i] = answer[i]
                    if clues.count(0) == 81-target:
                        break
                if kind == "duplicate":
                    i = clues.index(0)
                    clues[i] = next(v for v in clues[i//9*9:i//9*9+9] if v)
                if kind == "unsatisfiable":
                    i, value = next((i,v) for i,n in enumerate(clues) if not n
                                    for v in sorted(allowed(clues,i)-{answer[i]}))
                    clues[i] = value
            assert len(reference(clues)) == {"duplicate":0,"unsatisfiable":0,"multiple":2}.get(kind,1)
            yield Scene(kind, tuple(clues), answer, rng.choice((34,39,45,52,64,77)),
                        (rng.randrange(22,170), rng.randrange(45,121)), j%6,
                        bool((j//3)%2), rng.randrange(81))


def fingerprint(scenes):
    return hashlib.sha256("\n".join(map(repr, scenes)).encode()).hexdigest()


if __name__ == "__main__":
    print(fingerprint(cases(HOLDOUT_SEED)))
