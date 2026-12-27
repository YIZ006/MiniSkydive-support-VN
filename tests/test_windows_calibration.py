import io
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw
from skydive_agent import windows_calibration as c


def frame(offset=0, count=9):
    image = Image.new('RGB', (1920, 1080), c.BG)
    draw = ImageDraw.Draw(image)
    for x,y in c.targets(*image.size)[:count]:
        draw.rectangle((x-15+offset,y-15,x+15+offset,y+15), fill=c.INK)
    out = io.BytesIO()
    image.resize((1280, 720), Image.Resampling.BILINEAR).save(out, 'JPEG', quality=60)
    return SimpleNamespace(jpeg_bytes=out.getvalue(), width=1280, height=720)


def test_encoded_grid():
    bounds = (0, 0, 1920, 1080)
    assert c.measure(frame(), bounds) <= 2
    assert c.measure(frame(9), bounds) > 5
    with pytest.raises(ValueError):
        c.measure(frame(count=8), bounds)


def test_profile_and_display_guard(monkeypatch):
    monkeypatch.setattr(c, '_verified', None)
    monkeypatch.setattr(c, 'display', lambda: [0, 0, 1920, 1080])
    spec = c.signature({})
    record = dict(signature=spec, error=2)
    old = dict(spec, version=3)
    assert not c.can_use(dict(record, signature=old, keyboard=True), old)
    assert not hasattr(c.Wizard, 'keyboard')
    assert c.can_use(record, spec)
    for error in (True, -1, None, 2.1, float('nan')):
        assert not c.can_use(dict(record,error=error), spec)
    assert not c.can_use(record, c.signature({'capture_max_edge':1600}))
    c.arm({'display': []})
    with pytest.raises(RuntimeError):
        c.verify_display()
    c.arm(spec)
    c.verify_display()
    monkeypatch.setattr(c, 'display', lambda: [0, 0, 1280, 720])
    assert not c.can_use(record, c.signature({}))
    with pytest.raises(RuntimeError):
        c.verify_display()
