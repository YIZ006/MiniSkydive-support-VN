"""Offline desktop fixtures. Coordinates are native pixels, right/bottom exclusive.

The annotations are a deliberately narrow baseline, not a desktop OCR engine:
they need lossless, flat, separated button fills and a clear left gutter. Scaling,
compression, occlusion or unrelated panels with similar styling can cause misses
or false positives. A mark is only a candidate, never an action or a prediction.
"""
from __future__ import annotations

from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFont

SCENES = ('browser', 'explorer', 'dialog', 'form', 'menu')
_INK, _MUTED, _LINE = '#18283d', '#51657c', '#d7dfe9'


@lru_cache(maxsize=48)
def _font(size, bold=False):
    for name in (('seguisb.ttf', 'DejaVuSans-Bold.ttf', 'Arial Bold.ttf') if bold else
                 ('segoeui.ttf', 'DejaVuSans.ttf', 'Arial.ttf')):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow 10.0
        return ImageFont.load_default()


class _Canvas:
    def __init__(self):
        self.image = Image.new('RGB', (1280, 720), 'white')
        self.draw = ImageDraw.Draw(self.image)
        self.buttons = {}

    def text(self, x, y, text, size=18, color=_INK, bold=False, center=False):
        font = _font(size, bold)
        a, b, c, d = self.draw.textbbox((0, 0), text, font=font)
        left = x - (c-a)//2 if center else x
        self.draw.text((left-a, y-(b+d)//2), text, color, font)

    def box(self, x, y, w, h, color, radius=0, outline=None):
        self.draw.rounded_rectangle((x, y, x+w-1, y+h-1), radius, color, outline)

    def dot(self, x, y, radius, color):
        self.draw.ellipse((x-radius, y-radius, x+radius, y+radius), color)

    def actions(self, x, y, width, labels, color, *, vertical=False):
        for label in labels:
            self.box(x, y, width, 54, color, 9)
            self.text(x+width//2, y+27, label, 23, 'white', True, True)
            self.buttons[label] = [x, y, x+width, y+54]
            if vertical:
                y += 64
            else:
                x += width+14

    def folder(self, x, y, color='#f5b83e'):
        self.box(x, y, 14, 10, color, 3)
        self.box(x, y+4, 31, 21, color, 3)
        self.box(x, y+8, 31, 3, '#ffe19b')

    def window(self, title, bg='#eef3f9'):
        self.box(0, 0, 1280, 54, bg)
        self.text(24, 27, title, 18, _INK, True)
        self.box(1136, 27, 15, 2, _INK)
        self.box(1190, 20, 14, 14, bg, 1, _INK)
        for dy in (-7, 7):
            self.draw.line((1244, 27-dy, 1258, 27+dy), _INK, 2)


def _landscape(c, x, y, w, h, palette):
    """A miniature original travel print, shared by the creative apps."""
    sky, sun, far, near = palette
    c.box(x, y, w, h, sky)
    c.dot(x+3*w//4, y+h//3, min(w, h)//6, sun)
    for color, ridge in ((far, [(0, 63), (24, 20), (50, 65), (68, 49), (100, 84)]),
                         (near, [(0, 76), (20, 60), (48, 84), (85, 45), (100, 58)])):
        c.draw.polygon([(x+w*u//100, y+h*v//100) for u, v in ridge] +
                       [(x+w, y+h), (x, y+h)], color)


def _browser(c):
    c.window('', '#dce4f3')
    c.box(15, 8, 308, 52, 'white', 12)
    c.dot(40, 30, 10, '#5b48ca')
    c.text(63, 30, 'Folio   /   Team library', 17, _INK, True)
    c.text(293, 30, 'x', 17, _MUTED)
    c.text(346, 29, '+', 25)
    c.draw.line([(38, 70), (29, 79), (38, 88)], _MUTED, 2)
    c.draw.line([(29, 79), (50, 79)], _MUTED, 2)
    c.draw.arc((75, 69, 95, 89), 0, 310, _MUTED, 2)
    c.box(120, 59, 1086, 40, '#f0f3f8', 20)
    c.text(144, 79, 'https://folio.example/team/field-notes', 17, _MUTED)
    for x in (1231, 1240, 1249):
        c.dot(x, 79, 2, _INK)
    c.box(0, 110, 1280, 610, '#f5f6fc')
    c.box(0, 110, 244, 610, '#202344')
    for i in range(3):
        c.box(36+i*10, 149-i*5, 7, 24, '#aa9afe', 3)
    c.text(81, 156, 'Folio', 30, 'white', True)
    c.text(33, 229, 'WORKSPACE', 14, '#b6bfdf', True)
    c.box(16, 258, 212, 47, '#3e4067', 9)
    for i, label in enumerate(('Team library', 'Recent', 'Favorites', 'Trash')):
        c.text(36, 281+i*53, label, 19, 'white' if not i else '#cdd1ed', not i)
    c.dot(52, 662, 22, '#d7d3ff')
    c.text(52, 662, 'JK', 16, _INK, True, True)
    c.text(88, 662, 'Jules Kim', 18, 'white')
    c.text(302, 165, 'Team library    /    Travel desk', 18, _MUTED)
    c.text(302, 225, 'Field notes', 40, _INK, True)
    c.box(302, 276, 920, 246, 'white', 17, _LINE)
    _landscape(c, 327, 301, 288, 195, ('#f5c7aa', '#fff3c4', '#b96c68', '#643d62'))
    c.text(653, 330, 'ISSUE   08     /     PDF', 16, '#6546b7', True)
    c.text(653, 388, 'North Ridge Journal', 32, _INK, True)
    c.text(653, 435, '28 pages    /    8.4 MB    /    Version 3', 19, _MUTED)
    c.text(653, 473, 'Updated by Jules Kim yesterday', 18, _MUTED)
    c.actions(302, 557, 219, ('Read', 'Share', 'Download', 'Archive'), '#503bb1')
    c.text(302, 658, 'Available to all members of Travel desk', 17, _MUTED)
    return 'Tải bản PDF của tạp chí về máy tính.', 'Download'


def _explorer(c):
    c.window('Files    /    Studio')
    c.box(25, 70, 914, 45, '#f8fafc', 7, _LINE)
    c.folder(41, 80)
    c.text(92, 92, 'This PC     >     Documents     >     Studio', 19)
    c.box(955, 70, 298, 45, '#f8fafc', 7, _LINE)
    c.text(977, 92, 'Search Studio', 17, _MUTED)
    c.actions(26, 137, 234, ('New folder', 'Rename', 'Copy', 'Move', 'Delete'), '#155e9c')
    c.box(0, 212, 1280, 1, _LINE)
    c.box(0, 213, 244, 456, '#f4f7fb')
    c.box(12, 397, 220, 48, '#dceafb', 7)
    for i, label in enumerate(('Home', 'Desktop', 'Documents', 'Studio', 'Pictures', 'Music')):
        y = 253+i*56
        c.folder(27, y-13, '#4b94df' if i == 3 else '#e7ad46')
        c.text(75, y, label, 18, _INK, i == 3)
    for x, label in zip((319, 634, 939, 1132), ('Name', 'Date modified', 'Type', 'Size')):
        c.text(x, 243, label, 16, _MUTED, True)
    rows = [('Assets', 'Dec 14, 09:12', 'Folder', ''), ('Invoices', 'Dec 12, 10:44', 'Folder', ''),
            ('Bayside.pdf', 'Dec 10, 15:37', 'PDF', '4.6 MB'), ('Concept.png', 'Dec 09, 11:23', 'PNG', '870 KB'),
            ('Outline.txt', 'Dec 08, 08:26', 'Text', '13 KB'), ('Timeline.csv', 'Dec 04, 12:51', 'CSV', '39 KB')]
    for i, row in enumerate(rows):
        y = 300+i*61
        if i == 2:
            c.box(256, y-28, 1006, 56, '#dceeff', 6, '#92c7f7')
        if i < 2:
            c.folder(276, y-13)
        else:
            c.box(278, y-15, 23, 30, ('#ce4754', '#895ab5', '#64809c', '#28816d')[i-2], 3)
            for offset in (-6, 0, 6):
                c.box(283, y+offset, 13, 2, 'white')
        for x, value in zip((319, 634, 939, 1132), row):
            c.text(x, y, value, 19, _INK, i == 2 and x == 319)
    c.box(0, 669, 1280, 51, '#edf2f7')
    c.text(27, 694, '6 items       |       1 item selected       4.6 MB', 17, _MUTED)
    return 'Đổi tên tệp PDF đang được chọn.', 'Rename'


def _dialog(c):
    c.window('Pulse    /    Preferences')
    c.box(0, 54, 1280, 666, '#dee7f1')
    c.box(0, 54, 279, 666, '#cdd9e9')
    for i, label in enumerate(('Account', 'Appearance', 'Messages', 'Alerts', 'Privacy')):
        c.text(29, 118+61*i, label, 19, '#687b93', i == 3)
    c.box(189, 104, 945, 544, '#bccbdc', 22)
    c.box(182, 94, 945, 544, 'white', 22, '#adbdcf')
    c.text(229, 158, 'Notification settings', 34, _INK, True)
    c.text(229, 210, 'Choose how Pulse lets you know about new activity.', 19, _MUTED)
    for i, (label, value) in enumerate((('Desktop banners', True), ('Message sounds', False),
                                        ('Daily summary', True))):
        y = 285+78*i
        c.box(230, y-39, 850, 1, _LINE)
        c.text(230, y, label, 21, _INK, True)
        c.text(922, y, 'On' if value else 'Off', 18, _MUTED)
        c.box(1009, y-17, 65, 34, '#08756b' if value else '#98a8b8', 17)
        c.dot(1056 if value else 1026, y, 12, 'white')
    c.box(230, 480, 850, 1, _LINE)
    c.text(230, 511, 'You have unsaved changes.', 17, _MUTED)
    c.actions(230, 546, 202, ('Help', 'Reset', 'Cancel', 'Apply'), '#09635f')
    return 'Áp dụng các thay đổi về thông báo vừa thiết lập.', 'Apply'


def _form(c):
    c.window('Beacon    /    Event registration', '#faf7f0')
    c.box(0, 54, 1280, 666, '#fffcf7')
    c.box(0, 54, 354, 666, '#133f44')
    c.text(42, 123, 'BEACON   /   2027', 19, '#a8e4d8', True)
    c.text(42, 228, 'Design', 47, 'white', True)
    c.text(42, 288, 'retreat', 47, 'white', True)
    c.text(42, 365, 'April 18 - 20', 22, 'white')
    c.text(42, 405, 'Silver Bay', 21, '#a8e4d8')
    _landscape(c, 0, 467, 353, 252, ('#133f44', '#ffb16b', '#287973', '#7ac8ad'))
    c.text(407, 119, 'Attendee details', 34, _INK, True)
    c.text(407, 172, 'Step 2 of 3    /    Your contact information', 18, _MUTED)
    for i in range(3):
        c.box(407+i*275, 207, 263, 5, '#c05c3f' if i < 2 else '#e6e1d7', 2)
    fields = [(407, 253, 395, 'First name', 'Riley'), (824, 253, 395, 'Last name', 'Stone'),
              (407, 365, 812, 'Email address', 'riley@studio.example'),
              (407, 477, 812, 'Organization', 'Pebble Studio')]
    for x, y, w, label, value in fields:
        c.text(x, y, label, 18, _INK, True)
        c.box(x, y+22, w, 53, 'white', 7, '#abb7c0')
        c.text(x+17, y+48, value, 20)
    c.actions(407, 609, 193, ('Preview', 'Back', 'Clear', 'Submit'), '#9b412b')
    return 'Xem trước thông tin đăng ký sự kiện mà chưa gửi biểu mẫu.', 'Preview'


def _menu(c):
    c.window('Luma    /    Photo library', '#e7e9f0')
    c.box(0, 54, 1280, 666, '#181b23')
    c.text(53, 121, 'Coastal studies', 34, 'white', True)
    c.text(54, 171, 'Collection 04    /    3 photographs', 18, '#adb8c9')
    for i, palette in enumerate((('#91bcce', '#ffefcf', '#4f8296', '#1e4859'),
                                 ('#f4c99f', '#fff4c7', '#b45d47', '#5d3450'),
                                 ('#bebfec', '#f2f1ff', '#8081b8', '#373d72'))):
        x = 54+i*402
        if i == 1:
            c.box(x-6, 216, 377, 308, '#eeb46a', 9)
        _landscape(c, x, 222, 364, 295, palette)
        c.text(x, 553, ('Morning.png', 'Dusk.png', 'Twilight.png')[i], 20, 'white', True)
    c.text(54, 667, '1 selected     /     2400 x 1600 px     /     3.2 MB', 18, '#adb8c9')
    c.box(769, 187, 340, 419, '#11131a', 18)
    c.box(762, 180, 340, 419, '#fafbff', 18, _LINE)
    c.text(788, 224, 'Dusk.png', 21, _INK, True)
    c.actions(784, 261, 296, ('Open', 'Rotate', 'Print', 'Export', 'Duplicate'), '#414879', vertical=True)
    return 'Tạo một bản sao của ảnh đang chọn ngay trong bộ sưu tập.', 'Duplicate'


def scene(key):
    """Return a fresh synthetic image and separate, local-only scoring truth."""
    render = dict(zip(SCENES, (_browser, _explorer, _dialog, _form, _menu)))
    if key not in render:
        raise ValueError('scene')
    canvas = _Canvas()
    goal, target = render[key](canvas)
    return canvas.image, dict(goal=goal, target=target, buttons=canvas.buttons)


def _regions(rgb):
    # Find uninterrupted horizontal runs of dark chromatic pixels. The text
    # interrupts some rows, but each button has a solid rim above and below it.
    hi, lo = rgb.max(axis=2), rgb.min(axis=2)
    mask = (hi < 220) & (hi-lo > 38)
    edges = np.diff(np.pad(mask.astype(np.int8), ((0, 0), (1, 1))), axis=1)
    ys, starts = np.nonzero(edges == 1)
    _, stops = np.nonzero(edges == -1)
    widths = stops-starts
    boxes = set()
    for i in np.flatnonzero((widths >= 130) & (widths <= 350)):
        y, left, right = int(ys[i]), int(starts[i]), int(stops[i])
        # Measure the height in the left padding, then reject rounded corner
        # fragments, split runs through the label, and clipped or merged shapes.
        rail = mask[:, left+16]
        if not left or right == mask.shape[1] or (y and mask[y-1, left]):
            continue
        above, below = np.flatnonzero(~rail[:y]), np.flatnonzero(~rail[y:])
        if not above.size or not below.size:
            continue
        top, bottom = int(above[-1])+1, int(below[0])+y
        if not 44 <= bottom-top <= 78:
            continue
        mid = (top+bottom)//2
        if mask[mid, left-1] or mask[mid, right]:
            continue
        crop = rgb[top:bottom, left:right]
        same = (crop == rgb[y, left]).all(axis=2)
        if (same.mean() < .82 or not same[10:-10, :40].all() or
                not same[10:-10, -40:].all() or not same[[0, -1], 12:-12].all()):
            continue
        if (crop[8:-8, 40:-40].min(axis=2) > 235).sum() >= 60:
            boxes.add((left, top, right, bottom))
    return sorted(boxes, key=lambda b: (b[1], b[0]))


def mark(image):
    """Number pixel-derived candidates in reading order, without reading truth."""
    result = image.convert('RGB')
    boxes = _regions(np.asarray(result))
    if len(boxes) > 9 or any(max(a, x) < min(b, u) and max(t, y) < min(d, v)
                             for i, (a, t, b, d) in enumerate(boxes)
                             for x, y, u, v in boxes[i+1:]):
        return result, {}
    draw = ImageDraw.Draw(result)
    marks = {}
    for number, box in enumerate(boxes, 1):
        x, y = box[0]+21, (box[1]+box[3])//2
        draw.ellipse((x-16, y-16, x+16, y+16), '#ffdf57', 'white', 2)
        font = _font(22, True)
        a, b, c, d = draw.textbbox((0, 0), str(number), font=font)
        draw.text((x-(a+c)//2, y-(b+d)//2), str(number), '#101820', font)
        marks[number] = list(box)
    return result, marks
