from itertools import combinations

import pytest
from PIL import Image, ImageChops, ImageDraw

from skydive_agent import windows_vision_scenes as scenes


@pytest.mark.parametrize('key', scenes.SCENES)
def test_labels_fit_and_marks_leave_text_untouched(key, monkeypatch):
    drawn = []
    original = ImageDraw.ImageDraw.text

    def record(self, xy, text, fill, font, *args, **kwargs):
        if text:
            drawn.append((text, self.textbbox(xy, text, font=font)))
        return original(self, xy, text, fill, font, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(ImageDraw.ImageDraw, 'text', record)
        image, truth = scenes.scene(key)
    assert image.mode == 'RGB' and image.size == (1280, 720) and not image.info
    assert all(0 <= x < u <= 1280 and 0 <= y < v <= 720 for _, (x, y, u, v) in drawn)
    buttons = truth['buttons']
    assert 4 <= len(buttons) <= 7 and truth['target'] in buttons
    assert truth['target'].casefold() not in truth['goal'].casefold()
    for (a, b, c, d), (x, y, u, v) in combinations(buttons.values(), 2):
        assert c <= x or u <= a or d <= y or v <= b

    before = image.copy()
    result, marks = scenes.mark(image)
    assert not ImageChops.difference(before, image).getbbox()
    assert list(marks) == list(range(1, len(buttons)+1))
    assert list(marks.values()) == sorted(buttons.values(), key=lambda box: (box[1], box[0]))
    diff = ImageChops.difference(before, result)
    for label, (l, t, r, b) in buttons.items():
        assert label.isascii() and 1 <= len(label.split()) <= 2
        (bounds,) = [rect for text, rect in drawn if text == label]
        x, y, u, v = bounds
        assert 0 < l < x < u < r < 1280 and 0 < t < y < v < b < 720
        assert diff.crop((l, t, r, b)).getbbox()
        assert not diff.crop(bounds).getbbox()


def test_target_ids_vary_and_do_not_depend_on_metadata_or_fixture_coordinates(monkeypatch):
    assert scenes.SCENES == ('browser', 'explorer', 'dialog', 'form', 'menu')
    shifted = []
    for key in scenes.SCENES:
        image, truth = scenes.scene(key)
        # Strip metadata by constructing an independent raster and move the UI.
        raster = Image.new('RGB', (1317, 749), 'white')
        raster.paste(image, (37, 29))
        l, t, r, b = truth['buttons'][truth['target']]
        truth['buttons'].clear()
        raster.info['buttons'] = {'decoy': [0, 0, 1, 1]}
        shifted.append((raster, [l+37, t+29, r+37, b+29]))
    monkeypatch.setattr(scenes, 'scene', lambda *_: pytest.fail('mark must not consult truth'))
    target_ids = set()
    for raster, expected in shifted:
        _, marks = scenes.mark(raster)
        (number,) = [number for number, box in marks.items() if box == expected]
        target_ids.add(number)
    assert len(target_ids) > 1


def test_no_default_on_blank_clipped_or_ambiguous_input():
    image, truth = scenes.scene('dialog')
    target = image.crop(truth['buttons'][truth['target']])
    blank = Image.new('RGB', image.size, 'white')
    clipped = blank.copy()
    clipped.paste(target, (-30, 10))
    ambiguous = blank.copy()
    for i in range(10):
        ambiguous.paste(target, (50, 20+68*i))
    for raster in (blank, clipped, ambiguous):
        result, marks = scenes.mark(raster)
        assert marks == {} and not ImageChops.difference(result, raster).getbbox()
    with pytest.raises(ValueError):
        scenes.scene('missing')
