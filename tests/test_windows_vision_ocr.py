"""Synthetic fixtures only; the fast suite does not launch PowerShell or read a desktop."""
import io
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from skydive_agent import windows_vision_ocr as ocr


@pytest.fixture
def windows(monkeypatch):
    run = Mock(return_value=SimpleNamespace(returncode=0, stdout=b'[]'))
    monkeypatch.setattr(ocr, 'sys', SimpleNamespace(platform='win32'))
    monkeypatch.setenv('SystemRoot', r'C:\Windows')
    monkeypatch.setattr(ocr.subprocess, 'CREATE_NO_WINDOW', 0x08000000, raising=False)
    monkeypatch.setattr(ocr.subprocess, 'run', run)
    return run


def frame():
    return Image.new('RGB', (1280, 720), '#444444')


def word(text, left=10, top=10):
    return {'text': text, 'box': [left, top, left + 50, top + 20]}


def test_in_memory_png_and_native_boxes(windows):
    image = frame()
    image.info['icc_profile'] = b'fixture metadata'
    expected = [word('ＯＰＥＮ', 1100, 690)]
    windows.return_value.stdout = json.dumps(expected, ensure_ascii=False).encode()
    result = ocr.recognize(image)
    assert result == {'status': 'ok', 'words': expected, 'elapsed_ms': result['elapsed_ms']}
    assert isinstance(result['elapsed_ms'], float) and result['elapsed_ms'] >= 0
    argv, = windows.call_args.args
    kwargs = windows.call_args.kwargs
    assert argv[0].endswith('powershell.exe') and {'-NoProfile', '-NonInteractive', '-Mta'} <= set(argv)
    assert '-ExecutionPolicy' not in argv and not kwargs.get('shell')
    assert kwargs['creationflags'] == 0x08000000 and 0 < kwargs['timeout'] <= 5
    assert kwargs['stderr'] == ocr.subprocess.DEVNULL and kwargs['stdout'] == ocr.subprocess.PIPE
    with Image.open(io.BytesIO(kwargs['input'])) as png:
        assert png.format == 'PNG' and png.size == image.size
        assert png.getpixel((0, 0)) == image.getpixel((0, 0))
        assert 'icc_profile' not in png.info and image.info['icc_profile'] == b'fixture metadata'


def test_blank_image_is_not_engine_failure(windows):
    result = ocr.recognize(frame())
    assert result['status'] == 'ok' and result['words'] == []


def test_invalid_size_and_non_windows_do_not_spawn(windows, monkeypatch):
    assert ocr.recognize(Image.new('RGB', (320, 180)))['status'] == 'failed'
    monkeypatch.setattr(ocr, 'sys', SimpleNamespace(platform='linux'))
    assert ocr.recognize(frame())['status'] == 'unavailable'
    windows.assert_not_called()


@pytest.mark.parametrize('failure,status', [
    (FileNotFoundError('private'), 'unavailable'),
    (ocr.subprocess.TimeoutExpired('ps', 5, output=b'private'), 'timeout'),
    (2, 'unavailable'), (1, 'failed'),
])
def test_failure_returns_no_partial_text(windows, failure, status):
    if isinstance(failure, Exception):
        windows.side_effect = failure
    else:
        windows.return_value.returncode = failure
        windows.return_value.stdout = json.dumps([word('private')]).encode()
    result = ocr.recognize(frame())
    assert result == {'status': status, 'words': [], 'elapsed_ms': result['elapsed_ms']}


@pytest.mark.parametrize('output', [b'private', b'{}', b'[null]', b'[{"text":"Open","box":[true,1,9,9]}]',
                                    b'[{"text":"Open","box":[0,0,1281,720]}]',
                                    b'[{"text":"Open","box":[0,0,0,20]}]'])
def test_invalid_native_output_rejected(windows, output):
    windows.return_value.stdout = output
    result = ocr.recognize(frame())
    assert result['status'] == 'failed' and result['words'] == []


def test_exact_normalized_phrase_and_union_center():
    words = [word('Ｓａｖｅ'), word('FILE', 65, 12), word('Now', 125, 9)]
    assert ocr.resolve(words, ' save\t file\u00a0NOW ') == ('ok', [92, 20])
    assert ocr.resolve(words, 'ＦＩＬＥ') == ('ok', [90, 22])
    for label in ('', 'sav', 'save now', 'save file now!', 'save file now here'):
        assert ocr.resolve(words, label) == ('not_found', None)


@pytest.mark.parametrize('second', [word('Menu', 500), word('Menu', 65, 40), word('Menu', 2)])
def test_no_cross_line_reversed_or_distant_matches(second):
    assert ocr.resolve([word('Open'), second], 'open menu') == ('not_found', None)


def test_duplicate_matches_do_not_pick_a_winner():
    words = [word('Open'), word('Menu', 65), word('OPEN', 10, 100), word('MENU', 65, 100)]
    assert ocr.resolve(words, 'Open') == ('ambiguous', None)
    assert ocr.resolve(words, 'open menu') == ('ambiguous', None)


def test_ocr_preprocessing_dark_majority_has_no_effect_on_bright_scenes():
    white = Image.new('RGB',(1280,720),'white')
    assert ocr.prepare(white)==(white,'original')
    dark = Image.new('RGB',(1280,720),'#101010')
    dark.putpixel((550,350),(255,255,255))
    result,mode=ocr.prepare(dark)
    assert mode=='bright_text' and result.size==dark.size
    assert result.getpixel((550,350))<30 and result.getpixel((549,350))==255
    assert dark.getpixel((550,350))==(255,255,255)
