"""The controller, its alpha pixels and Esc belong to the same Windows client."""
import asyncio
import json
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from skydive_agent.api import skydive_session as api
from skydive_agent.windows_surface import restore_stack
from windows import miniskydive_win as win


def desktop(order, topmost, own=False):
    user = Mock()
    user.GetForegroundWindow.return_value = 42
    def pid(hwnd, result):
        result._obj.value = os.getpid() if own else os.getpid()+1
    user.GetWindowThreadProcessId.side_effect = pid
    user.IsWindowVisible.side_effect = lambda hwnd: hwnd.value in order
    user.GetWindowLongW.side_effect = lambda hwnd, field: 8 if hwnd.value in topmost else 0
    def previous(hwnd, flag):
        assert flag == 3
        index = order.index(hwnd.value)
        return order[index-1] if index else None
    user.GetWindow.side_effect = previous
    return user


@pytest.mark.parametrize("order,topmost", [
    ([42, 1, 2], {42, 1, 2}),  # borderless topmost app
    ([1, 42, 2], {42, 1, 2}),  # hit window in front, picture behind
    ([1, 42, 2], {1}),         # picture lost TOPMOST
])
def test_recover_visible_layers_without_focus_or_movement(order, topmost):
    user = desktop(order, topmost)
    restore_stack(user, [1, 2, 3])
    calls = user.SetWindowPos.call_args_list
    assert [c.args[0].value for c in calls] == [1, 2]
    assert calls[1].args[1].value == 1
    assert all(c.args[-1] == 0x213 for c in calls)
    user.SetForegroundWindow.assert_not_called()


@pytest.mark.parametrize("topmost,own", [({1,2}, False), ({1,2,42}, False), ({42}, True)])
def test_no_raise_loop_or_stealing_mini_dialog(topmost, own):
    user = desktop([1, 2, 42], topmost, own)
    restore_stack(user, [1, 2])
    user.SetWindowPos.assert_not_called()


def test_no_restack_during_focus_change():
    user = desktop([42, 1, 2], {42, 1, 2})
    user.GetForegroundWindow.side_effect = [42, 77]
    restore_stack(user, [1, 2])
    user.SetWindowPos.assert_not_called()


@pytest.mark.parametrize("supported", [True, False])
def test_esc_monitor_handoff_and_stop(monkeypatch, supported):
    from skydive_agent.actions import esc_monitor

    async def check():
        monkeypatch.setattr(api, "sys", SimpleNamespace(platform="win32"))
        monkeypatch.setattr(win, "sys", SimpleNamespace(platform="win32"))
        monitor = Mock()
        monitor.start.return_value = supported
        factory = Mock(return_value=monitor)
        monkeypatch.setattr(esc_monitor, "GlobalEscMonitor", factory)
        queue = asyncio.Queue()
        client = object.__new__(win.MiniSkydiveWindowsClient)
        client.stop_flag = asyncio.Event()
        client.out_queue = queue
        local = client._start_escape_monitor(queue)
        assert bool(local) is supported
        session = object.__new__(api.SkydiveAppSession)
        session.session_id = "test"
        session.status_label = "Paused"
        session.runtime = Mock()
        session.runtime.is_idle = False
        session._resolved_target = lambda: "windows"
        session.emit = AsyncMock()
        session._handle_global_esc = AsyncMock()
        session._esc_monitor = old = Mock()
        caps = ["physical_esc"] if local else []
        await session.handle_json(json.dumps({"type":"session.create","data":{"mode":"drive","capabilities":caps}}))
        if not supported:
            old.stop.assert_not_called()
            await session.handle_json('{"type":"input.physical_esc","data":{"double":true}}')
            await asyncio.sleep(0)
            session._handle_global_esc.assert_not_called()
            return
        old.stop.assert_called_once_with()
        assert session._esc_monitor is None
        callback = factory.call_args.args[1]
        for double in (False, True):
            callback(double)
            kind, data = queue.get_nowait()
            assert kind == "json"
            await session.handle_json(json.dumps(data))
            await asyncio.sleep(0)
            session._handle_global_esc.assert_awaited_with(double)
        client.out_queue = asyncio.Queue()
        callback(False)
        assert queue.empty() and client.out_queue.empty()
    asyncio.run(check())
