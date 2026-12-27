"""Original, offline shell mockups. All boxes are half-open graphic bounds in pixels."""
from io import BytesIO
from random import Random

import numpy as np
from PIL import Image, ImageDraw, ImageFont


def score(points, boxes):
    """Count each expected graphic at most once. A duplicate is an extra."""
    remaining = list(boxes)
    for x, y in points:
        for box in remaining:
            left, top, right, bottom = box
            if left <= x < right and top <= y < bottom:
                remaining.remove(box)
                break
    hits = len(boxes) - len(remaining)
    return hits, len(boxes), len(points) - hits


def _font(size):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow 10.0 does not scale its bitmap font.
        for name in ('DejaVuSans.ttf', 'arial.ttf'):
            try:
                return ImageFont.truetype(name, size)
            except OSError:
                pass
        return ImageFont.load_default()


def _wallpaper(case):
    w, h = case['size']
    seed = case['seed']
    rng = np.random.default_rng(seed)
    light = case['theme'] == 'light'
    a, b = ([(235, 227, 196), (154, 206, 222)] if light else
            [(20, 32, 70), (34, 105, 121)])
    y, x = np.mgrid[:h//4, :w//4]
    blend = (.55*x/x.shape[1] + .45*y/y.shape[0])[..., None]
    base = (1-blend)*np.roll(a, seed % 3) + blend*np.roll(b, seed % 3)
    base += rng.normal(0, 2.5, blend.shape)
    image = Image.fromarray(np.clip(base, 0, 255).astype('uint8'))
    draw = ImageDraw.Draw(image, 'RGBA')
    u, v = image.size
    for i in range(7):
        off = int((.16 + .15*i)*u)
        color = (255, 255, 255, 24) if i % 2 else (18, 33, 63, 23)
        if seed % 2:
            draw.ellipse((off, v//5-i*v//12, off+u, v*2), fill=color)
        else:
            draw.polygon([(off, 0), (off-u//3, v), (off+u//3, v)], fill=color)
    return image.resize((w, h), Image.Resampling.BICUBIC)


_COLORS = ('#267bd1', '#ab4ed0', '#ec7246', '#189c82', '#db436e', '#4264db', '#469847')
_LABELS = ('Field notes', 'Drafts', 'Archives', 'Daylight', 'Calendar', 'Notebook',
           'Studio', 'Sketches', 'Team\nprojects', 'Recorder', 'Slide deck', 'Inbox',
           'Clippings', 'Workshop', 'Local files', 'Snapshots', 'New folder', 'Gallery')


def _icon(index, size):
    tile = Image.new('RGBA', (96, 96))
    d = ImageDraw.Draw(tile)
    ink = _COLORS[index % len(_COLORS)]
    kind = index % 6
    if kind == 0:
        d.rounded_rectangle((2, 10, 49, 80), 7, '#f5ad33')
        d.rounded_rectangle((2, 22, 93, 84), 7, '#ffe596')
        d.rounded_rectangle((2, 35, 93, 85), 7, '#ffca48')
    elif kind == 1:
        d.polygon([(14, 2), (61, 2), (82, 23), (82, 93), (14, 93)], '#f6f8ff', '#8591a5', width=3)
        d.polygon([(59, 3), (59, 25), (81, 25)], '#a6b4c6')
        for y in (38, 53, 68):
            d.rectangle((26, y, 68, y+6), ink)
    elif kind == 2:
        d.ellipse((2, 2, 93, 93), ink)
        d.polygon([(34, 21), (75, 48), (34, 75)], 'white')
    elif kind == 3:
        d.rounded_rectangle((2, 6, 93, 89), 18, ink)
        d.ellipse((19, 17, 39, 37), '#ffda63')
        d.polygon([(10, 72), (34, 43), (47, 56), (65, 32), (86, 72)], 'white')
    elif kind == 4:
        d.polygon([(48, 1), (94, 48), (48, 94), (1, 48)], ink)
        d.ellipse((28, 28, 68, 68), outline='white', width=10)
    else:
        for x, y, color in ((2, 2, ink), (51, 2, '#f3b83a'), (2, 51, '#5dbcef'), (51, 51, ink)):
            d.rounded_rectangle((x, y, x+42, y+42), 10, color)
    return tile.resize((size, size), Image.Resampling.LANCZOS)


def generate(case, *, include_clock=False):
    """Return image and graphic boxes; optionally count the two-line clock as one region."""
    image = _wallpaper(case)
    draw = ImageDraw.Draw(image)
    boxes = {'desktop': [], 'apps': [], 'tray': []}
    seed, edge = case['seed'], case['edge']
    rng = Random(seed)
    w, h = case['size']
    light = case['theme'] == 'light'
    fg, shadow = ('#172434', '#f4f8ff') if light else ('#ffffff', '#121926')

    def px(value):
        return round(value * case['scale'])

    def stamp(group, tile, cx, cy):
        # Ignore the practically invisible ringing from antialiasing at the perimeter.
        x, y = cx - tile.width//2, cy - tile.height//2
        image.paste(tile, (x, y), tile)
        l, t, r, b = tile.getchannel('A').point(lambda a: 255 if a >= 32 else 0).getbbox()
        boxes[group].append((x+l, y+t, x+r, y+b))

    vertical = edge in ('left', 'right')
    thickness = px(62 if vertical else rng.choice((40, 44, 48))) if edge != 'hidden' else 0
    left, top = (thickness if edge == 'left' else 0), (thickness if edge == 'top' else 0)
    right, bottom = w - (thickness if edge == 'right' else 0), h - (thickness if edge == 'bottom' else 0)
    font = _font(px(12))
    size = px(rng.choice((32, 36, 40, 44)))
    dx, dy = px(rng.choice((82, 92, 104))), px(rng.choice((88, 96, 108)))
    x0, y0 = left + dx//2 + px(rng.randint(0, 15)), top + px(rng.randint(8, 23))
    if case['columns']:
        positions = [(x, y) for x in range(x0, x0 + dx*case['columns'], dx)
                     for y in range(y0, bottom-size-px(35), dy) if rng.random() > .18]
    else:
        positions = [(round(w*fx), round(h*fy)) for fx, fy in
                     ((.08, .14), (.67, .28), (.32, .76), (.84, .61))]
    for i, (x, y) in enumerate(positions):
        stamp('desktop', _icon(i+seed, size), x, y+size//2)
        label = _LABELS[(seed+i) % len(_LABELS)]
        for j, line in enumerate(label.splitlines()):
            baseline = y+size+px(4+14*j)
            draw.text((x+1, baseline+1), line, shadow, font, anchor='mt')
            draw.text((x, baseline), line, fg, font, anchor='mt')

    if thickness:
        length = h if vertical else w
        origin = (w if vertical else h)-thickness if edge in ('right', 'bottom') else 0

        def point(along, across=0):
            cross = origin + thickness//2 + across
            return (cross, along) if vertical else (along, cross)

        draw.rectangle([point(0, -thickness//2), point(length-1, thickness-1-thickness//2)],
                       '#e9edf4' if light else '#20232c')
        step = px(rng.choice((44, 48, 52)))
        start = length//2 - (case['count']-1)*step//2 if case['align'] == 'center' else step//2 + px(4)
        for i in range(case['count']):
            pos = start + step*i
            stamp('apps', _icon(seed+13+i, px(24 if seed % 2 else 28)), *point(pos))
            if i % 3 == 1:
                draw.line([point(pos-px(6), thickness//2-px(3)), point(pos+px(6), thickness//2-px(3))],
                          '#38a2fc', px(2))
        clock = _font(px(10 if vertical else 12))
        clock_bounds = []
        for i, text in enumerate(('09:41', '04/16/26')):
            at = point(length-px(28-i*13)) if vertical else point(length-px(41), px(-7+14*i))
            draw.text(at, text, fg, clock, anchor='mm')
            clock_bounds.append(draw.textbbox(at, text, font=clock, anchor='mm'))
        if include_clock:
            boxes['tray'].append(tuple((min if i < 2 else max)(coords)
                                       for i, coords in enumerate(zip(*clock_bounds))))
        for j in range(4):
            tile = Image.new('RGBA', (48, 48))
            d = ImageDraw.Draw(tile)
            if j == 0:
                d.rounded_rectangle((3, 11, 40, 36), 4, outline=fg, width=4)
                d.rectangle((9, 17, 30, 30), fg)
                d.rectangle((41, 19, 45, 28), fg)
            elif j == 1:
                d.polygon([(3, 17), (13, 17), (25, 6), (25, 42), (13, 30), (3, 30)], fg)
                d.arc((11, 6, 43, 42), -57, 57, fg, 5)
            elif j == 2:
                for k in range(4):
                    d.rectangle((4+k*11, 32-k*9, 10+k*11, 41), fg)
            else:
                d.line([(5, 31), (24, 13), (43, 31)], fg, 6)
            stamp('tray', tile.resize((px(17), px(17)), Image.Resampling.LANCZOS),
                  *point(length-px((56 if vertical else 91)+j*25)))
    if case['jpeg']:
        stream = BytesIO()
        image.save(stream, format='JPEG', quality=case['jpeg'])
        image = Image.open(stream).convert('RGB')
    return image, boxes
