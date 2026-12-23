import sys
from unittest.mock import MagicMock, Mock

import pytest

from skydive_agent import windows_login as login


@pytest.mark.parametrize("packaged", [False, True])
def test_login_opt_in(monkeypatch, packaged):
    reg = MagicMock(REG_SZ=1)
    monkeypatch.setitem(sys.modules, "winreg", reg)
    monkeypatch.setattr(sys, "platform", "win32")
    reg.QueryValueEx.side_effect = FileNotFoundError()
    assert not login.enabled(packaged)
    reg.SetValueEx.assert_not_called()
    login.configure(packaged, True)
    name, command = login.target(packaged)
    assert ("start_windows.bat" in command) == (not packaged)
    assert command.startswith('"')
    assert reg.SetValueEx.call_args.args[1:] == (name, 0, 1, command)
    reg.QueryValueEx.side_effect = None
    reg.QueryValueEx.return_value = (command, 1)
    assert login.enabled(packaged)
    login.configure(packaged, False)
    assert reg.DeleteValue.call_args.args[1] == name
    reg.DeleteValue.reset_mock()
    reg.QueryValueEx.return_value = ("other", 1)
    login.configure(packaged, False)
    reg.DeleteValue.assert_not_called()


def test_offline_local_options(monkeypatch):
    import windows.miniskydive_win as win
    c = object.__new__(win.MiniSkydiveWindowsClient)
    c._push_settings_to_backend = Mock()
    monkeypatch.setattr(win, "_save_win_settings", Mock())
    monkeypatch.setattr(login, "configure", Mock())
    assert c._save_changes({"launch_login":True,"start_compact":True}, {}, set())[0]
    login.configure.assert_called_once_with(False, True)
    win._save_win_settings.assert_called_once_with({"start_compact":True})
    assert c.start_compact
    c._push_settings_to_backend.assert_not_called()
