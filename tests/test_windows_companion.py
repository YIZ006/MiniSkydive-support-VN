"""Regression checks for the Windows floating companion and its session."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from skydive_agent.api.skydive_session import SkydiveAppSession
from skydive_agent.windows_companion import FloatingCompanion
from windows.miniskydive_win import MiniSkydiveWindowsClient


def test_launch_result_leaves_action_before_next_model_reply():
    session = SimpleNamespace(_resolved_target=lambda: "windows", set_label=AsyncMock())
    event = SimpleNamespace(type="action.result", data={"verb": "open_app", "ok": True})
    asyncio.run(SkydiveAppSession._on_runtime_event(session, event))
    session.set_label.assert_awaited_once_with("Working", detail="Planning")


def test_duplicate_cursor_target_keeps_first_trajectory(monkeypatch):
    client = MiniSkydiveWindowsClient.__new__(MiniSkydiveWindowsClient)
    client.virtual_cursor_enabled = True
    client.screen_w, client.screen_h = 1920, 1080
    client.dpi_scale = 1
    client.companion = Mock()
    client.overlay_win = Mock()
    client._cursor_item_ids = []
    client._cursor_pos = (960, 540)
    client._cursor_expiry = 0
    ticks = [1.0]
    monkeypatch.setattr("windows.miniskydive_win.time.monotonic", lambda: ticks[0])
    client._move_virtual_cursor(28, 147)
    client._cursor_item_ids = [1, 2]
    ticks[0] += 0.02
    client._move_virtual_cursor(28, 147)
    assert client._cursor_since == 1.0
    ticks[0] += 0.15
    client._render_virtual_cursor_step()
    assert 28 < client._cursor_pos[0] < 960
    ticks[0] += 0.60
    client.canvas = Mock()
    client._render_virtual_cursor_step()
    assert client._cursor_pos == (28, 147)
    client.companion.draw_pointer.assert_called_with(28, 147)


def test_overlay_arrow_clears_native_pointer_and_stays_on_screen():
    cv = Mock()
    client = SimpleNamespace(canvas=cv, screen_w=1920, screen_h=1080, _cursor_item_ids=[1, 2])
    companion = SimpleNamespace(client=client, sp=int, pointer=object())
    for x, y in ((28, 147), (0, 0), (1919, 1079)):
        FloatingCompanion.draw_pointer(companion, x, y)
        _, left, top = cv.coords.call_args.args
        assert 0 <= left <= 1920-28 and 0 <= top <= 1080-28
        assert left >= x+18 or left+28 < x
        assert cv.coords.call_args_list[-2].args == (1, x-9, y-9, x+9, y+9)


def test_stop_interrupts_work_but_only_exits_idle_voice():
    client = Mock(live_on=True, task_active=True)
    control = SimpleNamespace(client=client)
    FloatingCompanion.stop(control)
    client._on_stop_clicked.assert_called_once()
    client._toggle_mic.assert_not_called()
    client.task_active = False
    FloatingCompanion.stop(control)
    client._toggle_mic.assert_called_once()

