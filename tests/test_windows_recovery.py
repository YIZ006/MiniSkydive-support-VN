import asyncio
import queue
import threading
from unittest.mock import Mock

import pytest
import websockets

from skydive_agent import windows_start as start
from test_windows_and_android import _client_module


def client_stub():
    cls = _client_module().MiniSkydiveWindowsClient
    client = cls.__new__(cls)
    client.entry = Mock()
    client.entry.get.return_value = ""
    client.companion = None
    client._show_caption = Mock()
    client._post_net = Mock()
    client._remember_request("old")
    client._remember_request("Giải Sudoku này")
    client._restore_after_drop = True
    return client


@pytest.mark.parametrize("draft,ime", [("", ""), ("typing", ""), ("", "đ")])
def test_restore_once_without_replay(draft, ime):
    client = client_stub()
    client.entry.get.return_value = draft
    client.companion = Mock()
    client.companion.ime.pending = ime
    client._connection_ready()
    client._connection_ready()
    if draft or ime:
        client.entry.insert.assert_not_called()
    else:
        client.entry.insert.assert_called_once_with(0, "Giải Sudoku này")
    client.companion.edit.assert_not_called()
    client._post_net.assert_not_called()


def test_finished_not_replayed_but_recallable():
    client = client_stub()
    client._pending_request = ""
    client._connection_ready()
    client.entry.insert.assert_not_called()
    client._recall_request()
    client.entry.insert.assert_called_once_with(0, "Giải Sudoku này")
    client._post_net.assert_not_called()


@pytest.mark.parametrize("busy", [False, True])
def test_restart_only_on_free_port(monkeypatch, busy):
    stop = Mock()
    stop.wait.side_effect = [False, False, True]
    stop.is_set.return_value = False
    child = Mock()
    child.poll.return_value = 1
    monkeypatch.setattr(start, "choose_port", lambda p: (8790, busy))
    monkeypatch.setattr(start.subprocess, "Popen", Mock())
    start._watch_brain(stop, child, 8790, ["brain"])
    assert start.subprocess.Popen.call_count == int(not busy)


def test_reconnect_gates_input_until_session_created(monkeypatch):
    client = client_stub()
    client.ui_queue = queue.Queue()
    client.stop_flag = threading.Event()
    client.live_on = False
    client.out_queue = None
    client.screen_w = client.screen_h = 100
    client.ws_url = "ws://127.0.0.1:8790/v1/session"
    client._start_escape_monitor = lambda q: None
    client._hydrate_saved_settings_to_backend = lambda: None
    client._sync_runtime_config_from_backend = lambda: None
    states = []

    class Socket:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def send(self, data):
            pass

        async def __aiter__(self):
            states.append(client.out_queue is not None)
            if len(states) == 1:
                return
            yield '{"type":"session.created","data":{"session":"new"}}'
            states.append(client.out_queue is not None)
            client.stop_flag.set()

    monkeypatch.setattr(websockets, "connect", lambda *a, **kw: Socket())
    asyncio.run(asyncio.wait_for(client._network_main(), 5))
    assert states == [False, False, True]
    assert client.out_queue is None
    assert client.session_id == "new"
