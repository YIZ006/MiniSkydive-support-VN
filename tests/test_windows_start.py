"""Offline startup regression tests for the checkout launcher."""
from io import BytesIO
import json
import socket
from unittest.mock import Mock

import pytest

from skydive_agent import windows_start as start


def response(data):
    stream = BytesIO(json.dumps(data).encode())
    stream.geturl = lambda: "http://127.0.0.1:12345/v1/config"
    return stream


def prepare(monkeypatch, existing=False):
    monkeypatch.setenv("PORT_BRAIN", "12345" if existing else "")
    monkeypatch.setattr(start, "choose_port", lambda _: (12345, existing))
    child = Mock()
    child.poll.return_value = None
    monkeypatch.setattr(start.subprocess, "Popen", Mock(return_value=child))
    monkeypatch.setattr(start.subprocess, "call", Mock(return_value=0))
    monkeypatch.setattr(start.time, "sleep", lambda _: None)
    return child


def test_delayed_config_only_opens_bar_once(monkeypatch):
    child = prepare(monkeypatch)
    get = Mock(side_effect=[TimeoutError(), ConnectionRefusedError(),
                            response({"asr": {}, "llm": {}, "capture": {}})])
    monkeypatch.setattr(start._DIRECT, "open", get)
    assert start.launch() == 0
    assert get.call_count == 3
    start.subprocess.call.assert_called_once()
    assert "--owns-backend" in start.subprocess.call.call_args.args[0]
    child.terminate.assert_not_called()


def test_backend_exit_does_not_leave_reconnecting_bar(monkeypatch):
    child = prepare(monkeypatch)
    child.poll.return_value = child.returncode = 7
    with pytest.raises(RuntimeError, match="mã 7"):
        start.launch()
    start.subprocess.call.assert_not_called()


def test_timeout_stops_own_process(monkeypatch):
    child = prepare(monkeypatch)
    monkeypatch.setattr(start.time, "monotonic", Mock(side_effect=[0, 61]))
    with pytest.raises(RuntimeError, match="60s"):
        start.launch()
    child.terminate.assert_called_once()
    start.subprocess.call.assert_not_called()


@pytest.mark.parametrize("valid", [False, True])
def test_shared_service_is_checked_before_launch(monkeypatch, valid):
    child = prepare(monkeypatch, existing=True)
    data = {"llm": {}, "asr": {}, "capture": {}} if valid else {"ok": True}
    monkeypatch.setattr(start._DIRECT, "open", lambda *a, **kw: response(data))
    if valid:
        assert start.launch() == 0
        assert "--owns-backend" not in start.subprocess.call.call_args.args[0]
    else:
        with pytest.raises(RuntimeError, match="12345"):
            start.launch()
        start.subprocess.call.assert_not_called()
    start.subprocess.Popen.assert_not_called()
    child.terminate.assert_not_called()


def test_busy_default_port_uses_a_new_one(monkeypatch):
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        busy_port = server.getsockname()[1]
        assert start.choose_port(str(busy_port)) == (busy_port, True)
        with pytest.raises(ValueError):
            start.choose_port("99999")
        fake = Mock()
        fake.bind.side_effect = [OSError(), None]
        fake.getsockname.return_value = ("127.0.0.1", 12345)
        sock = Mock()
        sock.__enter__ = lambda _: fake
        sock.__exit__ = lambda *args: None
        monkeypatch.setattr(start.socket, "socket", lambda: sock)
        assert start.choose_port("") == (12345, False)
