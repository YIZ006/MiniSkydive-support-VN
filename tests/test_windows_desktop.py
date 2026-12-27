"""Deterministic tests. No API keys, screen access or network required."""
import asyncio
import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import numpy as np

from skydive_agent import windows_desktop as desktop
from skydive_agent.api.skydive_session import SkydiveAppSession
from skydive_agent.llm.provider_router import _screen_budget
from skydive_agent.llm.realtime_bridge import RealtimeSessionBridge
from skydive_agent.types import ScreenFrame


def test_gate_rejects_jitter_and_coalesces_motion():
    gate = desktop.FrameGate()
    still = np.zeros((72, 128), np.int16)
    assert gate.select(still, 0) == 1
    gate.mark(still, 0)
    for i in range(1, 120):
        assert not gate.select(still + i % 10, i/30)
    moving = still.copy()
    moving[:10] = 100
    assert gate.select(moving, 4) == 0
    assert gate.select(moving, 4.11) > .005
    gate.mark(moving, 4.11)
    assert not gate.select(still, 4.65)
    gate.reset()
    assert gate.select(still, 4.7)


def test_gate_static_and_motion_through_gemini_bridge(monkeypatch):
    # Compare real bridge send decisions with a fake clock and socket. Same
    # 12-second sequence: 6s static followed by 6s of continuous motion.
    from skydive_agent.llm import realtime_bridge as bridge
    clock = SimpleNamespace(t=100.)
    monkeypatch.setattr(bridge, "time", SimpleNamespace(monotonic=lambda: clock.t))
    async def run(old):
        send = AsyncMock()
        receiver = SimpleNamespace(active_provider=lambda: "gemini_live", _last_video_sent_at=0.,
                                   ensure_connected=AsyncMock(return_value=True), _ws_send=send)
        gate = desktop.FrameGate()
        frames = 0
        last = -100
        for i in range(360):
            t = i/30
            clock.t = 100+t
            gray = np.zeros((72, 128), np.int16)
            if i >= 180:
                x = i % 96
                gray[:, x:x+24] = 160
            ratio = 1. if gate.sent is None else float(np.mean(abs(gray-gate.sent) >= 14))
            if old:
                if i % 8 or (ratio < .005 and t-last < 2):
                    continue
            elif not gate.select(gray, t):
                continue
            gate.mark(gray, t)
            last = t
            frames += 1
            await RealtimeSessionBridge.push_frame(
                receiver, ScreenFrame(jpeg_bytes=b"mock", width=128, height=72, seq=i), ratio)
        return frames, send.await_count
    before, after = asyncio.run(run(True)), asyncio.run(run(False))
    print("Local JPEG / Gemini Live mock sends:", before, "->", after)
    assert after[0] < before[0] and after[1] < before[1]
    assert after[1] > 1


def test_keepalive_has_no_watch_or_inference():
    session = SimpleNamespace(_last_app_frame_at=0., latest_app_frame=object(),
                              _resolved_target=lambda: "windows", _maybe_trigger_screen_watch=AsyncMock())
    asyncio.run(SkydiveAppSession.handle_json(session, json.dumps({"type":"media.frame.keepalive", "data":{}})))
    assert session._last_app_frame_at > 0
    session._maybe_trigger_screen_watch.assert_not_awaited()


def test_http_budget_does_not_edit_history():
    messages = [{"role": "user", "content": [{"type": "text", "text": str(i)},
                 {"type": "image_url", "image_url": {"url": image}}]}
                for i, image in enumerate("ABCDCD")]
    before = json.dumps(messages)
    result = _screen_budget(messages)
    assert json.dumps(messages) == before
    assert [part["image_url"]["url"] for msg in result for part in msg["content"]
            if part["type"] == "image_url"] == ["B","C","D"]
    assert [msg["content"][0]["text"] for msg in result] == list("012345")


class FakeDisplay:
    size = (128, 72)
    def __init__(self):
        self.color = 12
        self.last = None
        self.closed = False

    def poll(self, buffer, readback):
        if self.color is None:
            raise OSError("lost")
        if not readback or self.last == self.color:
            return False
        self.last = self.color
        buffer[:] = bytes([self.color])*len(buffer)
        return 3

    def close(self):
        self.closed = True


def test_fresh_read_cache_and_access_loss(monkeypatch):
    display = FakeDisplay()
    encode = Mock(wraps=desktop.encode)
    monkeypatch.setattr(desktop, "encode", encode)
    feed = desktop.DesktopFeed(lambda: display)
    feed.start()
    try:
        a, _ = feed.frame(1600, 75, 1)
        b, _ = feed.frame(1600, 75, 2, after=time.perf_counter())
        assert a.jpeg_bytes == b.jpeg_bytes and b.seq == 2 and encode.call_count == 1
        display.color = 205
        c, gray = feed.frame(1600, 75, 3, after=time.perf_counter())
        assert gray.min() == 205 and c.jpeg_bytes != b.jpeg_bytes
        resized, _ = feed.frame(64, 60, 4)
        assert (resized.width, resized.height) == (64, 36)
        display.color = None
        assert feed.frame(1600, 75, 5, after=time.perf_counter()) is None
        assert feed.error and feed.preview()[0] is None
    finally:
        feed.close()
    assert display.closed and not feed.thread.is_alive()


def test_disabled_paused_and_fallback(monkeypatch):
    monkeypatch.setenv("MINISKYDIVE_DXGI", "0")
    source = desktop.ScreenSource()
    assert source.maintain(True) is None
    source.enabled = True
    assert source.maintain(False) is None
    stub = Mock(error="lost")
    source.feed = stub
    assert source.maintain(True) is None
    stub.close.assert_called_once()
    assert source.retry > time.perf_counter()


def test_windows_client_stream_then_muted_pull(monkeypatch):
    """Real WS client loop, with an in-memory websocket and no mic/network."""
    from contextlib import asynccontextmanager
    from queue import Queue
    import sys
    import threading
    import websockets
    from windows import miniskydive_win as win

    display = FakeDisplay()
    feed = desktop.DesktopFeed(lambda: display)
    source = desktop.ScreenSource()
    source.enabled = True
    monkeypatch.setattr(desktop, "DesktopFeed", lambda: feed)
    monkeypatch.setattr(win, "ScreenSource", lambda: source)
    monkeypatch.setitem(sys.modules, "sounddevice", None)
    monkeypatch.setattr(win, "_ensure_loopback_no_proxy", lambda: None)
    client = object.__new__(win.MiniSkydiveWindowsClient)
    client.ws_url = "ws://localhost/"
    client.max_edge, client.jpeg_quality = 1600, 75
    client.screen_w, client.screen_h = display.size
    client.stop_flag = threading.Event()
    client.ui_queue = Queue()
    client.live_on, client.task_active = True, False
    client.companion = None
    client._hydrate_saved_settings_to_backend = lambda: None
    client._sync_runtime_config_from_backend = lambda: None
    client._start_escape_monitor = lambda _: None
    packets, events = [], []

    class Socket:
        async def send(self, data):
            if isinstance(data, bytes):
                packets.append(data)
            else:
                events.append(json.loads(data))

        async def __aiter__(self):
            yield json.dumps({"type":"session.created","data":{"session":"test"}})
            await asyncio.sleep(1.65)
            client.live_on, client.task_active = False, True
            display.color = 222
            yield json.dumps({"type":"media.frame.request","data":{"request_id":"test"}})
            await asyncio.sleep(.2)
            client.task_active = False
            await asyncio.sleep(.2)
            client.stop_flag.set()

    @asynccontextmanager
    async def connect(*a, **kw):
        yield Socket()

    monkeypatch.setattr(websockets, "connect", connect)
    asyncio.run(asyncio.wait_for(client._network_main(), 5))
    assert len(packets) == 2
    assert packets[0][win.MEDIA_HEADER.size:] != packets[1][win.MEDIA_HEADER.size:]
    assert len([e for e in events if e["type"] == "media.frame.meta"]) == 1
    assert any(e["type"] == "media.frame.keepalive" for e in events)
    assert any(e["type"] == "media.frame.result" and e["data"]["ok"] for e in events)
    assert display.closed and not feed.thread.is_alive()
