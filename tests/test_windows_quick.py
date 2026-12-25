"""Quick access without a backend, active desktop or changes to user settings."""
from datetime import date
import threading
from queue import Queue
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from skydive_agent import windows_quick as quick
from skydive_agent.windows_companion import FloatingCompanion


def test_daily_welcome_on_first_show_even_across_restarts(tmp_path, monkeypatch):
    marker = tmp_path / "profile" / "welcome-day.txt"
    clock = Mock()
    monkeypatch.setattr(quick, "date", clock)
    clock.today.return_value = date(2026, 12, 31)
    bar = SimpleNamespace(welcome=quick.DailyWelcome(marker), shown=True,
                          shortcut="Ctrl+Alt+M", notes=Mock())
    FloatingCompanion.welcome_today(bar)
    assert bar.shortcut in bar.notes.add.call_args.args[0]
    FloatingCompanion.welcome_today(bar)
    bar.welcome = quick.DailyWelcome(marker)
    FloatingCompanion.welcome_today(bar)
    assert bar.notes.add.call_count == 1
    clock.today.return_value = date(2027, 1, 1)
    bar.shown = False
    FloatingCompanion.welcome_today(bar)
    assert bar.notes.add.call_count == 1
    bar.shown = True
    FloatingCompanion.welcome_today(bar)
    FloatingCompanion.welcome_today(bar)
    assert bar.notes.add.call_count == 2
    assert quick.DailyWelcome(marker).message(bar.shortcut) is None


def test_hidden_bar_restores_idle_editor_without_replacing_draft():
    bar = Mock(shown=True, client=Mock(task_active=False, live_on=False))
    FloatingCompanion.toggle(bar)
    assert not bar.shown
    bar.editor.withdraw.assert_called_once()
    bar.notes.hide.assert_called_once()
    FloatingCompanion.toggle(bar)
    assert bar.shown
    bar.entry.focus_force.assert_called_once()
    bar.entry.delete.assert_not_called()
    bar.entry.insert.assert_not_called()
    bar.draft.set.assert_not_called()
    bar.client.task_active = True
    FloatingCompanion.toggle(bar)
    FloatingCompanion.toggle(bar)
    bar.entry.focus_force.assert_called_once()


def test_droplet_shrinks_at_right_anchor_and_fully_disappears():
    for scale in (1, 1.25, 1.5, 2):
        width, height, pad, diameter = [round(n*scale) for n in (300, 72, 15, 36)]
        def frame(t):
            return quick.droplet(width, height, pad, diameter, t, 0).getchannel("A")
        assert not frame(0).getbbox()
        drop = frame(.22).point(lambda a: 255 if a > 100 else 0).getbbox()
        assert abs((drop[0]+drop[2])/2 - (pad+width-diameter/2)) <= 2
        assert drop[0] > frame(.65).getbbox()[0] > frame(1).getbbox()[0]


def test_hotkey_fallback_and_release(monkeypatch):
    user = Mock()
    user.RegisterHotKey.side_effect = [False, True]
    user.GetMessageW.return_value = 0
    monkeypatch.setattr(quick.ct, "WinDLL", lambda *a, **k: user, raising=False)
    monkeypatch.setattr(quick.ct, "windll", Mock(), raising=False)
    events = Queue()
    key = quick.QuickKey(events)
    key.thread.join(timeout=2)
    assert events.get_nowait() == ("quick.ready", "Ctrl+Alt+M")
    user.UnregisterHotKey.assert_called_once_with(None, 1)

@pytest.mark.parametrize("name, flags, vk", [
    ("Ctrl+Alt+Space", 3, 32), ("Ctrl+Shift+F9", 6, 120),
    ("Alt+K", 1, 75), ("F8", 0, 119), ("Ctrl+Alt+Shift+0", 7, 48),
])
def test_custom_shortcuts(name, flags, vk):
    assert quick.shortcut_name(vk, flags) == name
    assert quick.shortcut_codes(name) == (flags | 0x4000, vk)


@pytest.mark.parametrize("name", ["K", "Shift+A", "Ctrl+D", "F12", "Alt+Esc", "Ctrl+Ctrl+K", None])
def test_invalid_or_reserved_shortcuts(name):
    with pytest.raises(ValueError):
        quick.shortcut_codes(name)


def test_busy_key_does_not_substitute_default_on_save(monkeypatch):
    user = Mock()
    user.RegisterHotKey.return_value = False
    monkeypatch.setattr(quick.ct, "WinDLL", lambda *a, **k: user, raising=False)
    monkeypatch.setattr(quick.ct, "windll", Mock(), raising=False)
    events = Queue()
    with pytest.raises(ValueError):
        quick.QuickKey.reserve(events, "Ctrl+Shift+F9")
    user.RegisterHotKey.assert_called_once_with(None, 1, 0x4006, 120)
    assert events.empty()


@pytest.mark.parametrize("fail", [True, False])
def test_rebind_only_after_profile_write(monkeypatch, fail):
    from windows import miniskydive_win as win
    c = object.__new__(win.MiniSkydiveWindowsClient)
    c.ui_queue = Queue()
    c.stop_flag = threading.Event()
    c._push_settings_to_backend = Mock()
    c.quick_key = old = Mock()
    old.name = quick.DEFAULT_KEY
    candidate = Mock(active=False)
    monkeypatch.setattr(quick.QuickKey, "reserve", Mock(return_value=candidate))
    save = Mock(side_effect=OSError if fail else None)
    monkeypatch.setattr(win, "_save_win_settings", save)
    monkeypatch.setattr(win, "_STANDALONE", False)
    changes = {"quick_key": "Ctrl+Shift+F9"}
    if fail:
        with pytest.raises(OSError):
            c._save_changes(changes, {}, set())
        assert c.quick_key is old and c.ui_queue.empty()
        old.close.assert_not_called()
        candidate.close.assert_called_once()
    else:
        assert c._save_changes(changes, {}, set())[0]
        assert c.quick_key is candidate and candidate.active
        assert c.ui_queue.get_nowait() == ("quick.changed", changes["quick_key"])
        old.close.assert_called_once()
        candidate.close.assert_not_called()
    save.assert_called_once_with(changes)
    c._push_settings_to_backend.assert_not_called()
