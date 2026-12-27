"""Geometry tests never use screenshots, shell access, input injection or network."""
import json
from pathlib import Path

import pytest
from PIL import Image, PngImagePlugin

from shell_fixtures import cases, generate, score
from skydive_agent.windows_shell_vision import detect
from skydive_agent.windows_vision_scenes import SCENES, scene


@pytest.mark.parametrize('case', cases(), ids=lambda case: case['name'])
def test_shell_geometry(case):
    image, truth = generate(case)
    result = detect(image)
    assert (result['edge'] or 'hidden') == case['edge']
    assert result['size'] == list(image.size)
    for group in truth:
        points = result[group]
        assert all(0 <= x < image.width and 0 <= y < image.height for x, y in points)
        hits, total, extra = score(points, truth[group])
        if group == 'desktop':
            assert extra == 0
            if case['columns']:
                assert hits >= .8 * total
            else:
                # Sparse, free-positioned icons are not evidence for a grid.
                assert result['pitch'] is None and not points
        elif group == 'apps':
            assert hits == total and not extra
        else:
            # The original graphic-only reference excludes the text clock.
            assert hits == total and extra <= int(bool(total))


@pytest.mark.parametrize('name', SCENES)
def test_no_shell_in_app_mockups(name):
    result = detect(scene(name)[0])
    assert result['edge'] is None and result['pitch'] is None
    assert not any(result[k] for k in ('apps', 'tray', 'desktop'))


def test_score_is_one_to_one_and_half_open():
    assert score([(1, 2), (2, 3), (3, 4)], [(1, 2, 3, 4)]) == (1, 1, 2)
    assert score([(3, 2), (2, 4)], [(1, 2, 3, 4)]) == (0, 1, 2)


def test_blank_and_invalid_size():
    for size in ((239, 500), (10001, 240)):
        with pytest.raises(ValueError):
            detect(Image.new('L', size))
    image = Image.new('RGB', (640, 480), 'white')
    before = image.tobytes()
    assert detect(image) == dict(size=[640, 480], edge=None, thickness=0, pitch=None,
                                 desktop=[], apps=[], tray=[])
    assert image.tobytes() == before


def test_offline_report_and_alpha(tmp_path, monkeypatch):
    pytest.importorskip('tkinter')
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from windows import vision_shell_check as ui

    source = tmp_path / 'private-name.png'
    info = PngImagePlugin.PngInfo()
    info.add_text('Title', 'do not export')
    Image.new('RGBA', (320, 240), (201, 80, 31, 0)).save(source, pnginfo=info)
    picture = ui.load(source)
    assert picture.getpixel((1, 1)) == (255, 255, 255) and not picture.info
    report = ui.measurements(picture)
    assert set(report) == {'schema', 'source', 'elapsed_ms', 'detected', 'rejected', 'missing', 'reviewed'}
    assert not report['reviewed']
    report['missing'].append(['apps', [150, 220]])
    dest = tmp_path / 'report.json'
    ui.save(dest, report)
    text = dest.read_text('utf-8')
    assert json.loads(text) == report and 'private-name' not in text and 'do not export' not in text
    with pytest.raises(ValueError):
        ui.save(source, report)
    with pytest.raises(ValueError):
        ui.save(dest, {'invalid': float('nan')})
    assert dest.read_text('utf-8') == text
    assert set(tmp_path.iterdir()) == {source, dest}
