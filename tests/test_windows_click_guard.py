import io
from unittest.mock import Mock

import pytest
from PIL import Image, ImageDraw

from skydive_agent import windows_click_guard as guard, windows_calibration as calibration
from skydive_agent.types import ScreenFrame
from skydive_agent.windows_capture_probe import select_backend


def picture(x=0):
    image = Image.new('RGB', (160, 120), 'white')
    ImageDraw.Draw(image).rectangle((x, 50, x+10, 70), fill='red')
    buf = io.BytesIO()
    image.save(buf, 'JPEG', quality=75)
    return ScreenFrame(buf.getvalue(), *image.size)


def test_patch_checks_both_ends_of_drag():
    bounds = (0, 0, 320, 240)
    a, b = picture(), picture(80)
    assert guard.changed(a, b, [(25, 30), (170, 120)], bounds)
    assert not guard.changed(a, b, [(290, 200)], bounds)
    assert not guard.changed(a, a, [(170, 120)], bounds)


def test_stale_reference_focus_and_missing_image(monkeypatch):
    monkeypatch.setattr(calibration, '_verified', None)
    monkeypatch.setattr(guard, 'foreground', lambda: 123)
    monkeypatch.setattr(guard, 'target_at', lambda point: 321)
    monkeypatch.setattr(guard, 'input_tick', lambda: 57)
    capture = Mock(return_value=picture())
    store = guard.ClickGuard(capture)
    args = ([(80,60)], (0,0,160,120))
    store.remember(4, picture(), 123)
    store.remember(5, picture(80), 123)
    assert store.verify(store.lookup(4), *args) == 321
    with pytest.raises(RuntimeError, match='thay đổi'):
        store.verify(store.lookup(5), *args)
    with pytest.raises(RuntimeError):
        store.verify(store.lookup(6), *args)
    monkeypatch.setattr(guard, 'foreground', lambda: 124)
    with pytest.raises(RuntimeError, match='chuyển'):
        store.verify(store.lookup(4), *args)
    assert capture.call_count == 2
    monkeypatch.setattr(guard, 'foreground', lambda: 123)
    monkeypatch.setattr(guard, 'input_tick', Mock(side_effect=[57,58]))
    with pytest.raises(RuntimeError):
        store.verify(store.lookup(4), *args)
    store.last_stop = lambda: float('inf')
    with pytest.raises(RuntimeError):
        store.verify(store.lookup(4), *args)
    assert capture.call_count == 3


def test_capture_median_and_invalid_samples():
    mss = [(20,1),(21,1),(200,1)]
    dxgi = [(15,1)]*3
    assert select_backend(dict(mss=mss, dxgi=dxgi))['backend'] == 'dxgi'
    assert select_backend(dict(mss=mss, dxgi=dxgi[:2]))['backend'] == 'mss'
    assert select_backend(dict(mss=mss, dxgi=[(9,5)]*3))['backend'] == 'mss'
    with pytest.raises(ValueError):
        select_backend(dict(mss=[], dxgi=dxgi))


def test_modes_preserve_explicit_settings():
    spec = dict(display=[0,0,2560,1440], edge=1600, quality=75)
    assert calibration.preset(spec,'standard') == spec
    assert calibration.preset(spec,'precision')['edge'] == 2560
    assert calibration.preset(spec,'performance')['quality'] == 60
    assert spec['quality'] == 75


@pytest.mark.parametrize('separate', [True, False])
@pytest.mark.parametrize('action', ['click 80 60', 'right_click 80 60', 'double_click 80 60', 'drag 80 60 110 80'])
def test_stale_target_never_reaches_either_mouse_path(monkeypatch, separate, action):
    from skydive_agent.actions import windows_executor as win
    from skydive_agent.actions.parser import parse_action_line
    monkeypatch.setattr(guard, 'foreground', lambda: 1)
    monkeypatch.setattr(guard, 'target_at', lambda pt: 23)
    monkeypatch.setattr(guard, 'input_tick', lambda: 100)
    monkeypatch.setattr(win, 'check_windows_uipi_target', lambda *a: (True, ''))
    monkeypatch.setattr(win, 'get_windows_primary_bounds', lambda: (0, 0, 160, 120))
    executor = win.WindowsExecutor()
    executor.separate_mouse = separate
    executor._send_inputs = Mock()
    executor._window_mouse = Mock()
    executor._move_abs = Mock()
    store = executor.click_guard = guard.ClickGuard(lambda: picture(80))
    store.remember(10, picture(), 1)
    with pytest.raises(RuntimeError, match='thay đổi'):
        executor._exec_win32_sync(parse_action_line(action), store.lookup(10))
    executor._send_inputs.assert_not_called()
    executor._window_mouse.assert_not_called()
    executor._move_abs.assert_not_called()
