import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from skydive_agent.audio.asr import DynamicASR
from skydive_agent.audio.deepgram_live import start_live
from skydive_agent.config import ASRConfig

client = pytest.importorskip("websockets.asyncio.client")


class MockSocket:
    def __init__(self):
        self.chunks = []
        self.end = asyncio.Event()
        self.closed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        self.closed = True

    async def send(self, chunk):
        if isinstance(chunk, str):
            assert json.loads(chunk)["type"] == "CloseStream"
            self.end.set()
        else:
            self.chunks.append(chunk)

    async def __aiter__(self):
        def result(text, final):
            return json.dumps(dict(type="Results", is_final=final,
                                   channel=dict(alternatives=[dict(transcript=text)])))
        yield result("giải", False)
        yield result("Giải", True)
        await self.end.wait()
        yield result("Sudoku.", True)
        yield '{"type":"Metadata"}'


def asr():
    return DynamicASR(ASRConfig(mode="deepgram", endpoint="https://api.deepgram.com/v1/listen",
                                model="nova-3", language="vi", api_key_value="demo-for-offline-tests"))


def test_incremental_audio_and_final(monkeypatch):
    async def run():
        socket = MockSocket()
        monkeypatch.setattr(client,"connect",lambda *a,**kw:socket)
        partial = AsyncMock()
        live = start_live(asr(),16000,partial)
        assert "language=vi" in live.url and "nova-3" in live.url
        live.push(b"ab")
        await asyncio.sleep(0)
        live.push(b"cd")
        live.end(b"abcdef")
        event = await live.result()
        assert event.text == "Giải Sudoku." and event.is_final
        assert partial.await_count == 2
        assert b"".join(socket.chunks) == b"abcdef" and socket.closed
    asyncio.run(run())


def test_cancel_and_failure(monkeypatch):
    async def run():
        def offline(*args, **kw):
            raise ConnectionError()
        monkeypatch.setattr(client,"connect",offline)
        live = start_live(asr(),16000,AsyncMock())
        live.end(b"ab")
        assert await live.result() is None
        socket = MockSocket()
        monkeypatch.setattr(client,"connect",lambda *a,**kw:socket)
        live = start_live(asr(),16000,AsyncMock())
        live.push(b"ab")
        await asyncio.sleep(0)
        live.cancel()
        assert await live.result() is None
        assert socket.closed
    asyncio.run(run())


def test_custom_endpoint_and_disable(monkeypatch):
    backend = asr()
    backend.cfg.endpoint = "https://custom.invalid/v1/listen"
    assert start_live(backend,16000,AsyncMock()) is None
    monkeypatch.setenv("MINISKYDIVE_DEEPGRAM_STREAM","0")
    assert start_live(asr(),16000,AsyncMock()) is None


@pytest.mark.parametrize("offline",[False,True])
def test_live_session_vad_sends_one_final(tmp_path,monkeypatch,offline):
    from types import SimpleNamespace
    from skydive_agent.api.skydive_session import SkydiveAppSession, MEDIA_HEADER
    from skydive_agent.agent.runtime import SkyDiveRuntime
    from skydive_agent.config import AppConfig, VADConfig
    from skydive_agent.audio.asr import ASREvent

    async def run():
        socket = MockSocket()
        def connect(*args,**kwargs):
            if offline:
                raise OSError("offline")
            return socket
        monkeypatch.setattr(client,"connect",connect)
        cfg = AppConfig(vad=VADConfig(backend="energy",start_ms=60,hangover_ms=120))
        cfg.context.runs_dir = str(tmp_path)
        cfg.agent.device_target="windows"
        cfg.agent.auto_capture_screen=False
        backend=asr()
        backend.transcribe=AsyncMock(return_value=ASREvent("Giải Sudoku."))
        base=SkyDiveRuntime(cfg,llm=SimpleNamespace(),asr=backend)
        session=SkydiveAppSession(SimpleNamespace(send_text=AsyncMock()),base)
        session._start_task=AsyncMock()
        for i in range(24):
            data=(b"\x00\x20" if i<20 else b"\x00\x00")*720
            await session.handle_binary(MEDIA_HEADER.pack(2,i*.03,i)+data)
            await asyncio.sleep(0)
            if i<23:
                session._start_task.assert_not_called()
        await asyncio.gather(*session._asr_tasks)
        session._start_task.assert_awaited_once_with("Giải Sudoku.",source="voice",background=True)
        assert backend.transcribe.await_count==int(offline)
        if not offline:
            assert sum(map(len,socket.chunks))==24*480*2
    asyncio.run(run())
