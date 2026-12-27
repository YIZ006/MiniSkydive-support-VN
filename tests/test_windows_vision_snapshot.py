"""No desktop, real subprocess, clipboard or user input required."""
import json
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from skydive_agent import windows_vision_snapshot as snapshot


@pytest.fixture
def windows(monkeypatch):
    user, dwm, camera, run = Mock(), Mock(), MagicMock(), Mock()
    user.GetForegroundWindow.return_value = 10
    user.GetDesktopWindow.return_value = 11
    user.GetShellWindow.return_value = 12
    user.IsWindowVisible.return_value = True
    user.IsIconic.return_value = False
    user.pid = 35
    user.kind = 'Application'

    def owner(handle, pid):
        pid._obj.value = user.pid
        return 1

    def classname(handle, out, length):
        out.value = user.kind
        return len(user.kind)

    def bounds(handle, attribute, rect, size):
        assert attribute == 9
        r = rect._obj
        r.left, r.top, r.right, r.bottom = user.rect
        return 0

    user.GetWindowThreadProcessId.side_effect = owner
    user.GetClassNameW.side_effect = classname
    user.rect = (-120, -5, 20, 120)
    dwm.DwmGetWindowAttribute.side_effect = bounds
    camera.monitors = [dict(left=-100, top=-10, width=200, height=100)]
    camera.__enter__.return_value = camera
    camera.grab.return_value = SimpleNamespace(size=(120, 95), rgb=b'\x01\x02\x03' * 120 * 95)
    run.return_value.stdout = b'[]'
    monkeypatch.setattr(snapshot, 'sys', SimpleNamespace(platform='win32'))
    monkeypatch.setattr(snapshot.ct, 'WinDLL', {'user32': user, 'dwmapi': dwm}.__getitem__, raising=False)
    monkeypatch.setattr(snapshot.os, 'getpid', lambda: 42)
    monkeypatch.setenv('SystemRoot', r'C:\Windows')
    monkeypatch.setattr(snapshot.subprocess, 'CREATE_NO_WINDOW', 0x08000000, raising=False)
    monkeypatch.setattr(snapshot.subprocess, 'run', run)
    monkeypatch.setitem(sys.modules, 'mss', SimpleNamespace(MSS=lambda: camera, ScreenShotError=OSError))
    return user, camera, run


def test_native_crop_and_relative_uia(windows):
    _, camera, run = windows
    run.return_value.stdout = json.dumps([
        dict(box=[-115, -15, -82, 2], name='Mở'),
        dict(box=[0, 0, 31, 95], name=''),
        dict(box=[20, 0, 30, 10], name='outside'),
    ], ensure_ascii=False).encode()
    image, controls, status = snapshot.capture()
    camera.grab.assert_called_once_with(dict(left=-100, top=-5, width=120, height=95))
    assert image.size == (120, 95) and image.mode == 'RGB' and image.getpixel((0, 0)) == (1, 2, 3)
    assert status == 'ok'
    assert controls == [dict(box=[0, 0, 18, 7], name='Mở'), dict(box=[100, 5, 120, 95], name='')]
    argv, = run.call_args.args
    kwargs = run.call_args.kwargs
    assert {'-NonInteractive', '-NoProfile', '-Mta', 'Hidden'} <= set(argv)
    assert kwargs['check'] and 0 < kwargs['timeout'] <= 5 and kwargs['creationflags'] == 0x08000000
    script = argv[-1]
    assert '$hwnd=10; $owner=35;' in script
    assert script.index('::FromHandle') < script.index('.Current.ProcessId') < script.index('$root.FindAll')
    assert all(script.index(p) < script.index('$c.Name') for p in ('IsPassword', 'IsOffscreen', 'IsEnabled'))
    assert not any(p in script for p in ('RootElement', 'ValuePattern', 'TextPattern', '.Value', '.Invoke(', '.SetFocus('))


@pytest.mark.parametrize('case', ['own', 'none', 'desktop', 'shell', 'taskbar', 'hidden', 'minimized', 'offscreen'])
def test_ineligible_target_never_captured(windows, case):
    user, camera, run = windows
    if case == 'own':
        user.pid = 42
    elif case in ('none', 'desktop', 'shell'):
        user.GetForegroundWindow.return_value = {'none': 0, 'desktop': 11, 'shell': 12}[case]
    elif case == 'taskbar':
        user.kind = 'Shell_TrayWnd'
    elif case == 'hidden':
        user.IsWindowVisible.return_value = False
    elif case == 'minimized':
        user.IsIconic.return_value = True
    else:
        user.rect = (-250, 0, -100, 10)
    with pytest.raises(RuntimeError):
        snapshot.capture()
    camera.grab.assert_not_called()
    run.assert_not_called()


def test_foreground_switched_during_grab(windows):
    user, _, run = windows
    user.GetForegroundWindow.side_effect = [10, 10, 15]
    with pytest.raises(RuntimeError):
        snapshot.capture()
    run.assert_not_called()


def test_reject_movement_even_if_clipping_hides_it(windows):
    user, _, run = windows

    def move(*args, **kwargs):
        user.rect = (-121, -5, 20, 120)
        return SimpleNamespace(stdout=b'[]')

    run.side_effect = move
    with pytest.raises(RuntimeError):
        snapshot.capture()


@pytest.mark.parametrize('raw', [b'not json', b'null', b'{}', b'[{"box":[true,2,3,4],"name":""}]',
                                 b'[{"box":[1,1,2,2],"name":3}]', b'[{"box":[1,1,1,2],"name":""}]'])
def test_reject_malformed_uia_without_losing_frame(windows, raw):
    windows[2].return_value.stdout = raw
    assert snapshot.capture()[1:] == ([], 'unavailable')


@pytest.mark.parametrize('exc, status', [(None, 'empty'), (FileNotFoundError(), 'unavailable'),
                                         (snapshot.subprocess.TimeoutExpired('ps', 4), 'timeout')])
def test_optional_uia(windows, exc, status):
    windows[2].side_effect = exc
    assert snapshot.capture()[1:] == ([], status)


def test_capture_failure(windows):
    windows[1].grab.side_effect = OSError('private')
    with pytest.raises(RuntimeError) as exc:
        snapshot.capture()
    assert 'private' not in str(exc.value)
    windows[2].assert_not_called()
