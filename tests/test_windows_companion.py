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


def test_overlay_arrow_has_a_single_tip_no_ring_and_no_offset_jump():
    from skydive_agent.windows_companion import pointer_image
    for scale in (1, 1.25, 1.5, 2):
        sp = lambda v: round(v*scale)
        surface = Mock()
        companion = SimpleNamespace(pointer_surface=surface, sp=sp, pointer=None, shown=False)
        FloatingCompanion.draw_pointer(companion, 28, 147)
        surface.paint.assert_not_called()
        companion.shown = True
        FloatingCompanion.draw_pointer(companion, 28, 147)
        image = pointer_image(sp(24))
        surface.paint.assert_called_once_with(image, 28-sp(3), 147-sp(3))
        assert 0 < image.getpixel((sp(3), sp(3)))[3]
        assert image.getpixel((sp(9), sp(9)))[0] < 60
        FloatingCompanion.draw_pointer(companion, 1919, 1079)
        surface.move.assert_called_once_with(1919-sp(3), 1079-sp(3))


def test_stop_interrupts_work_but_only_exits_idle_voice():
    client = Mock(live_on=True, task_active=True)
    control = SimpleNamespace(client=client)
    FloatingCompanion.stop(control)
    client._on_stop_clicked.assert_called_once()
    client._toggle_mic.assert_not_called()
    client.task_active = False
    FloatingCompanion.stop(control)
    client._toggle_mic.assert_called_once()
