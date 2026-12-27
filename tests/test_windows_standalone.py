"""Offline regression tests for packaged settings and typed commands with mic muted."""
import asyncio
import base64
import io
import json
from types import SimpleNamespace

import pytest
from PIL import Image

from skydive_agent import windows_setup as setup
from skydive_agent.agent.runtime import SkyDiveRuntime
from skydive_agent.api.skydive_session import SkydiveAppSession, MEDIA_HEADER
from skydive_agent.audio.asr import MockASR
from skydive_agent.config import AppConfig, VADConfig


def test_named_keys_are_isolated_and_optional(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA",str(tmp_path))
    monkeypatch.setenv("OPENAI_API_KEY","unrelated")
    with pytest.raises(ValueError):
        setup.updated({}, {"Deepgram":"d"*32})
    with pytest.raises(ValueError):
        setup.updated({}, {"Agnes":"sk-xt-"+"a"*24})
    profile = setup.updated({}, {"Agnes":"sk-"+"a"*21})
    cfg = setup.configuration(profile, 9876)
    assert not cfg.llm.api_key() and not cfg.asr.api_key()
    assert cfg.server.port==9876 and cfg.llm.base_url==setup.GEMINI
    assert cfg.asr.language=="vi" and cfg.asr.mode=="deepgram"
    named = setup.updated(profile,{"Gemini":"g"*24,"Deepgram":"d"*24},["Agnes"])
    assert "Agnes" not in named and setup.configuration(named,9876).llm.api_key()=="g"*24
    custom = setup.update_settings(named,{"url":"http://localhost:1111/v1"})
    assert not setup.configuration(custom,9876).llm.api_key()
    assert setup.settings(custom)["asr_api_key"]=="d"*24
    with pytest.raises(ValueError):
        setup.updated(named, {}, ["Gemini"])


def jpeg(color):
    buf = io.BytesIO()
    Image.new("RGB", (480,320),color).save(buf,"JPEG")
    return buf.getvalue()


async def run_arrow(folder, llm, fresh, goal):
    cfg = AppConfig(vad=VADConfig(backend="energy"))
    cfg.agent.device_target = "windows"
    cfg.context.runs_dir = str(folder)
    cfg.context.restore_recent_memory = cfg.context.persistent_desktop_memory = False
    base = SkyDiveRuntime(cfg,llm=llm,asr=MockASR())
    events = []
    async def send(msg):
        event = json.loads(msg)
        events.append(event)
        if event["type"]=="computer.commands":
            for cmd in event["data"]["cmds"]:
                assert cmd["line"].startswith("done ")
                session._resolve(cmd["cmd_id"], {"ok":True})
        if event["type"]=="media.frame.request":
            if fresh:
                await session.handle_binary(MEDIA_HEADER.pack(1,2.,2)+fresh)
            await session.handle_json(json.dumps({"type":"media.frame.result","data":{
                "request_id":event["data"]["request_id"],"seq":2,"ok":bool(fresh)}}))
    session = SkydiveAppSession(SimpleNamespace(send_text=send),base)
    await session.handle_json(json.dumps({"type":"session.create","data":{
        "mode":"drive","capabilities":["fresh_frame"],"live":False}}))
    await session.handle_binary(MEDIA_HEADER.pack(1,1.,1)+jpeg("black"))
    await session.handle_json(json.dumps({"type":"input.text.append","data":{"text":goal}}))
    result = await asyncio.wait_for(session.runtime._active_task,40)
    assert session.runtime.is_idle
    assert all(cmd["line"].startswith("done ") for e in events if e["type"]=="computer.commands"
               for cmd in e["data"]["cmds"])
    return result,events


@pytest.mark.parametrize("case",["ok","absent","failed"])
def test_muted_text_never_uses_stale_startup_frame(case,tmp_path):
    fresh=jpeg("white") if case!="failed" else None
    class Model:
        last_ttft_ms=1
        last_usage={}
        calls=0

        async def stream_fast_action(self,messages):
            self.calls+=1
            assert base64.b64encode(fresh).decode() in json.dumps(messages)
            if case=="absent":
                yield 'say "Không thấy mục này"\nescalate "recall"\n'
            else:
                yield 'pen 10 10 75 20 color=red\nlabel 100 50 "Tiêu đề"\ndone "ok"\n'

        async def reflect_low_thinking(self,messages):
            pytest.fail("A missing target must not trigger repeated planning")

    model=Model()
    answer,events=asyncio.run(run_arrow(tmp_path,model,fresh,"Vẽ mũi tên đỏ chỉ vào tiêu đề"))
    assert model.calls == int(case!="failed")
    assert answer["status"]=={"ok":"completed","absent":"paused","failed":"error"}[case]
    assert len([e for e in events if e["type"]=="media.frame.request"])==1
    assert [e["data"]["shape"] for e in events if e["type"]=="ink.draw"]==(["pen","label"] if case=="ok" else [])
