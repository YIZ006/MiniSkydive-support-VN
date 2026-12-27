"""Offline shell mode regression and false-positive checks."""
import pytest
from PIL import Image, ImageDraw

from shell_fixtures import cases, challenges, generate, score
from skydive_agent.windows_shell_vision import MODES, detect
from skydive_agent.windows_vision_scenes import SCENES, scene


def test_modes_are_explicit_and_keyword_only():
    image = Image.new('RGB', (320, 240))
    with pytest.raises(ValueError, match='mode'):
        detect(image, mode='guessed')
    with pytest.raises(TypeError):
        detect(image, 'sparse')
    for mode in MODES:
        with pytest.raises(ValueError, match='dimensions'):
            detect(Image.new('L', (240, 10001)), mode=mode)


@pytest.mark.parametrize('name,group', [('one_column', 'desktop'), ('few_apps', 'apps')])
def test_sparse_recovers_short_runs_without_changing_default(name, group):
    case = next(c for c in challenges() if c['name'] == name)
    image, truth = generate(case)
    default = detect(image)
    assert default == detect(image, mode='balanced')
    assert not default[group]
    result = detect(image, mode='sparse')
    assert result['edge'] == case['edge']
    for key in ('desktop', 'apps'):
        total = len(truth[key])
        assert score(result[key], truth[key]) == (total, total, 0)
    if group == 'desktop':
        assert result['pitch'][0] is None and result['pitch'][1] > 0


@pytest.mark.parametrize('content', ['graphic', 'text', 'both'])
def test_sparse_column_needs_both_labels_and_shapes(content):
    image = Image.new('RGB', (520, 620), '#223345')
    draw = ImageDraw.Draw(image)
    x = image.width // 2
    for y in range(42, 550, 92):
        if content == 'text':
            draw.text((x, y), 'Text', fill='white', anchor='mm')
        else:
            draw.ellipse((x-19, y-19, x+19, y+19), fill='#d45f23')
            draw.rectangle((x-4, y-4, x+4, y+4), fill='#eeeef1')
        if content != 'graphic':
            draw.text((x, y+28), 'Caption', fill='white', anchor='mm')
    result = detect(image, mode='sparse')
    assert len(result['desktop']) == (6 if content == 'both' else 0)


def test_strict_keeps_clear_graphics():
    image, truth = generate(cases()[0])
    result = detect(image, mode='strict')
    assert result['edge'] == 'bottom'
    for group in ('desktop', 'apps'):
        hits, total, extra = score(result[group], truth[group])
        assert hits >= .8 * total and not extra


def test_three_window_controls_need_separate_tray_evidence():
    image = Image.new('RGB', (800, 450), '#223345')
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 799, 39), fill='#0d1724')
    for x in (35, 81, 127):
        draw.rectangle((x-11, 8, x+11, 31), fill='#9bc1e2')
    assert detect(image, mode='sparse')['edge'] is None
    draw.rectangle((162, 8, 184, 31), fill='#9bc1e2')
    assert detect(image)['edge'] == 'top'
    assert detect(image, mode='strict')['edge'] is None


@pytest.mark.parametrize('style', ['text', 'stripe'])
def test_strict_rejects_repeated_text_and_wallpaper(style):
    image = Image.new('RGB', (720, 480), '#223345')
    draw = ImageDraw.Draw(image)
    for y in range(42, 450, 92):
        for x in range(48, 700, 92):
            if style == 'text':
                draw.text((x, y), 'Text', fill='white', anchor='mm')
            else:
                draw.rectangle((x-35, y-7, x+35, y+7), fill='white')
            draw.text((x, y+28), 'Caption', fill='white', anchor='mm')
    assert detect(image)['desktop']
    assert not detect(image, mode='strict')['desktop']


@pytest.mark.parametrize('name', SCENES)
def test_nondefault_modes_reject_app_mockups(name):
    image, _ = scene(name)
    for mode in ('sparse', 'strict'):
        result = detect(image, mode=mode)
        assert result['edge'] is None and result['pitch'] is None
        assert not any(result[k] for k in ('apps', 'tray', 'desktop'))
