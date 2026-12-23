from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from skydive_agent.actions import windows_executor as win
from skydive_agent.windows_provider_dialog import persist_changes


@pytest.mark.parametrize("verb", ["move", "click", "double_click", "right_click", "scroll", "drag"])
def test_separate_pointer_never_injects(monkeypatch, verb):
    executor = win.WindowsExecutor()
    executor.separate_mouse = True
    executor._window_mouse = Mock()
    executor._send_inputs = Mock(side_effect=AssertionError("system input"))
    monkeypatch.setattr(win, "enable_windows_dpi_awareness", lambda: None)
    for name in ("get_windows_primary_bounds", "get_windows_virtual_bounds"):
        monkeypatch.setattr(win, name, lambda: (0, 0, 1920, 1080))
    monkeypatch.setattr(win, "check_windows_uipi_target", lambda *a: (True, ""))
    args = dict(x=50, y=80, x1=50, y1=80, x2=150, y2=160)
    cmd = SimpleNamespace(verb=verb, args=args)
    executor._exec_win32_sync(cmd, None)
    executor._window_mouse.assert_called_once_with(verb, (50, 80), args, (150, 160) if verb=="drag" else None)
    executor._window_mouse.side_effect = OSError("unsupported")
    with pytest.raises(OSError):
        executor._exec_win32_sync(cmd, None)
    executor._send_inputs.assert_not_called()


def test_mode_persisted_independently():
    save = Mock()
    changes = {"separate_mouse": False}
    assert persist_changes(changes, {}, set(), False, save) == changes
    save.assert_called_once_with(changes)
