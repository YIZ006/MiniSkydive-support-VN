from itertools import combinations

import pytest
from PIL import Image, ImageChops, ImageDraw

from skydive_agent import windows_vision_candidates as candidates, windows_vision_scenes as scenes


@pytest.mark.parametrize('key', scenes.SCENES)
def test_pixel_buttons_without_ocr_or_truth(key):
    image, truth = scenes.scene(key)
    before = image.copy()
    marked, items = candidates.detect(image, [], [], [])
    found = [item['box'] for item in items if item['source'] == 'button']
    assert all(box in found for box in truth['buttons'].values())
    assert not ImageChops.difference(before, image).getbbox()
    assert ImageChops.difference(marked, image).getbbox()


def test_mixed_proposals_preserve_text_icons_and_masks():
    image = Image.new('RGB', (1280, 720), '#222222')
    draw = ImageDraw.Draw(image)
    draw.rectangle((50, 40, 209, 79), outline='white', width=2)
    draw.rectangle((300, 40, 399, 79), fill='#888888')
    draw.line([(552, 48), (564, 60), (552, 72)], 'white', 3)
    draw.line([(544, 60), (564, 60)], 'white', 3)
    draw.rectangle((515, 40, 539, 79), fill='black')
    controls = [{'box': [50, 40, 210, 80], 'name': 'private'}, {'box': [51, 40, 210, 80]},
                {'box': [510, 40, 540, 80]}]
    words = [{'text': 'private', 'box': box} for box in
             ([85, 45, 151, 70], [320, 49, 378, 69], [702, 50, 770, 72], [522, 50, 533, 70])]
    image.info['private'] = 'private'
    marked, items = candidates.detect(image, words, controls, [[515, 40, 540, 80]])
    assert [item['source'] for item in items] == ['uia', 'button', 'ocr', 'icon']
    assert items[0]['box'] == [50, 40, 210, 80]
    assert items[1]['box'] == [300, 40, 400, 80]
    assert items[2]['box'] == [702, 50, 770, 72]
    x, y, r, b = items[3]['box']
    assert x <= 554 < r and y <= 60 < b
    assert not marked.info and 'private' not in repr(items)
    diff = ImageChops.difference(image, marked)
    for box in [[515, 40, 540, 80], items[3]['box'], *(word['box'] for word in words)]:
        assert not diff.crop(box).getbbox()


def test_dense_marks_are_bounded_disjoint_and_on_canvas(monkeypatch):
    image = Image.new('RGB', (1280, 720), 'white')
    controls = [{'box': [x, y, x+18, y+18]} for y in range(0, 500, 23) for x in range(0, 400, 22)]
    marks = []
    original = ImageDraw.ImageDraw.rounded_rectangle

    def record(self, xy, *args, **kwargs):
        marks.append(xy)
        return original(self, xy, *args, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, 'rounded_rectangle', record)
    _, items = candidates.detect(image, [], controls, [])
    assert [item['id'] for item in items] == list(range(1, 81))
    assert len(marks) == 80
    assert all(0 <= x < r < 1280 and 0 <= y < b < 720 for x, y, r, b in marks)
    for (x, y, r, b), (u, v, s, t) in combinations(marks, 2):
        assert r < u or b < v or s < x or t < y


def test_blank_or_fully_redacted_has_no_default():
    image = Image.new('RGB', (1280, 720), 'black')
    assert candidates.detect(image, [], [], [])[1] == []
    box = [0, 0, 1280, 720]
    marked, items = candidates.detect(image, [], [{'box': [40, 40, 120, 80]}], [box])
    assert not items and not ImageChops.difference(image, marked).getbbox()
