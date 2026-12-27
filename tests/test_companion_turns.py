"""Non-networked tests for mid-task turns, UI edges, timing, and controlled cancellation."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from skydive_agent.actions.executor import DryRunExecutor
from skydive_agent.agent.runtime import SkyDiveRuntime
from skydive_agent.api.skydive_session import SkydiveAppSession
from skydive_agent.api.task_intake import control
from skydive_agent.audio.asr import MockASR
from skydive_agent.config import AppConfig, VADConfig
from skydive_agent.llm.client import LLMCallResult
from skydive_agent.windows_companion import FloatingCompanion
from skydive_agent.windows_surface import CaptionFlow, plate, smooth, wrap_lines


class FakeModel:
    last_ttft_ms = 3
    last_usage = {}

    def __init__(self, planning=False):
        self.requests = []
        self.planning = planning
        self.gate = asyncio.Event()
        self.entered = asyncio.Event()
        self.active = self.peak = 0

    async def classify_turn(self, messages):
        return "A"

    async def stream_fast_action(self, messages):
        self.active += 1
        self.peak = max(self.peak,self.active)
        self.requests.append(json.dumps(messages,ensure_ascii=False))
        try:
            if len(self.requests) == 1:
                yield 'type "first"\n'
                if not self.planning:
                    self.entered.set()
                    await self.gate.wait()
            if "Thêm cột ngày tháng" in self.requests[-1]:
                yield 'type "date column"\n'
            yield 'done "ok"\n'
        finally:
            self.active -= 1

    async def reflect_low_thinking(self,messages):
        if self.planning and len(self.requests)==1:
            self.entered.set()
            await self.gate.wait()
        return LLMCallResult(content='{"task_completed":true,"should_continue":false,"next_action_plan":""}')


async def start(folder, planning=False):
    cfg = AppConfig(vad=VADConfig(backend="energy"))
    cfg.context.runs_dir = str(folder)
    cfg.context.restore_recent_memory = cfg.context.persistent_desktop_memory = False
    cfg.agent.dry_run = True
    cfg.agent.device_target = "windows"
    cfg.agent.auto_capture_screen = False
    cfg.agent.reflect_mode = "always"
    cfg.agent.post_action_fresh_timeout_ms = 0
    llm = FakeModel(planning)
    base = SkyDiveRuntime(cfg,llm=llm,asr=MockASR())
    ws = SimpleNamespace(send_text=AsyncMock())
    session = SkydiveAppSession(ws,base)
    session._frame_ready.set()
    rt = session.runtime
    rt.executor = DryRunExecutor()
    rt._frame_provider = rt._fresh_frame_provider = None
    await session._start_task("Viết báo cáo",source="text")
    await asyncio.wait_for(llm.entered.wait(),2)
    for _ in range(10):
        if rt.executor.executed:
            break
        await asyncio.sleep(0)
    assert rt.executor.executed[0].verb=="type"
    return session,llm


async def finish(session):
    for _ in range(300):
        if session.runtime.is_idle and not session.intake.waiting and not session.intake.jobs:
            return
        await asyncio.sleep(.01)
    raise AssertionError("session did not become idle")


@pytest.mark.parametrize("planning",[False,True])
def test_addition_keeps_work_and_invalidates_stale_completion(tmp_path,planning):
    async def run():
        s,llm=await start(tmp_path,planning)
        original=s.runtime._active_task
        s.runtime.set_soft_pause(True)
        await s._start_task("Thêm cột ngày tháng", source="voice")
        assert original is s.runtime._active_task
        assert any("ghi nh" in json.loads(c.args[0])["data"].get("text","")
                   for c in s.ws.send_text.await_args_list)
        llm.gate.set()
        await finish(s)
        assert len(llm.requests)==2
        assert all(x in llm.requests[-1] for x in ["Viết báo cáo","Thêm cột ngày tháng","first"])
        assert [c.args["text"] for c in s.runtime.executor.executed if c.verb=="type"]==["first","date column"]
        assert len([c for c in s.ws.send_text.await_args_list if json.loads(c.args[0])["type"]=="task.outcome"])==1
        assert len(s._tasks)==1 and s._tasks["1"]["state"]=="done"
    asyncio.run(run())


def test_fifo_and_no_replay(tmp_path):
    async def run():
        s,llm=await start(tmp_path)
        for text in ["Việc mới: dịch bài", "Việc mới: dịch bài","Việc mới: soạn thư"]:
            await s._start_task(text, source="voice")
        assert len(s.intake.waiting)==2
        llm.gate.set()
        await finish(s)
        assert [x["title"] for x in s._tasks.values()]==["Viết báo cáo","dịch bài","soạn thư"]
        assert llm.peak==1
    asyncio.run(run())


@pytest.mark.parametrize("text",["Dừng lại","button","Đổi hướng: soạn email"])
def test_stop_redirect_discards_backlog(tmp_path,text):
    async def run():
        s,llm=await start(tmp_path)
        await s._start_task("Việc mới: dịch bài",source="text")
        original=s.runtime._active_task
        if text=="button":
            await s.handle_json('{"type":"computer.input.nack","data":{"scope":"user"}}')
        else:
            await s._start_task(text,source="voice")
        await finish(s)
        assert original.done() and not s.intake.waiting
        assert s._tasks["1"]["state"]=="stopped"
        titles=[x["title"] for x in s._tasks.values()]
        assert titles==(["Viết báo cáo","soạn email"] if text.startswith("Đổi") else ["Viết báo cáo"])
    asyncio.run(run())


def test_actual_asr_path_orders_finals(tmp_path):
    async def run():
        s,llm=await start(tmp_path,True)
        async def recognize(data,rate):
            if data==b"a":
                await asyncio.sleep(.03)
            return SimpleNamespace(text="Thêm tiêu đề" if data==b"a" else "Thêm màu đỏ",elapsed_ms=1.)
        s.runtime.asr.transcribe=recognize
        s._spawn_asr_job(b"a")
        s._spawn_asr_job(b"b")
        await asyncio.gather(*s._asr_tasks)
        llm.gate.set()
        await finish(s)
        prompt=llm.requests[-1]
        assert prompt.index("Thêm tiêu đề") < prompt.index("Thêm màu đỏ")
    asyncio.run(run())


def test_captions_accumulate_without_cutting_combining_marks():
    flow=CaptionFlow()
    a="Xin cha\u0300o, Chiến!"
    b="Mở tệp\nrồi đọc."
    flow.push(a,1.)
    flow.advance(1.06)
    flow.push("nghe",1.07,partial=True)
    flow.push("nghe tiếp",1.08,partial=True)
    flow.push(b,1.09,transcript=True)
    assert not flow.preview
    first=""
    for tick in range(100):
        flow.advance(1.1+.02*tick)
        assert flow.visible().startswith(first)
        assert not flow.visible().endswith("cha")
        first=flow.visible()
    assert first==a+"\n"+b
    flow.advance(45.)
    assert not flow.visible()


@pytest.mark.parametrize("scale,w,h",[(1,1024,576),(1.25,1366,768),(1.5,1920,1080),
                                      (1.75,2560,1440),(2,3840,2160)])
def test_anchor_and_antialias(scale,w,h):
    sp=lambda v:max(1,round(v*scale))
    ui=SimpleNamespace(sp=sp,client=SimpleNamespace(screen_w=w,screen_h=h),w=sp(240)+2*sp(30),
                       h=2*sp(18),anchor=w//2,top=16,root=Mock(),surface=Mock(visible=False),
                       popup=Mock(visible=False),editor_rect=None, dock=sp(18), width=sp(240), header=0, extra=0)
    FloatingCompanion.position(ui)
    for i in range(11):
        width=round(sp(240)-sp(110)*smooth(i*.1))
        ui.width = width
        FloatingCompanion.position(ui)
        im=plate(width,ui.h,sp(15),i*.02,0.,0.)
        assert ui.x+ui.w-sp(30)-ui.h//2==ui.anchor
        edge=im.getchannel("A").crop((sp(15),sp(15),sp(15)+ui.h//2,sp(15)+ui.h//2))
        assert len({a for a in edge.tobytes() if 65<a<225})>=6
    assert smooth(0)==0 and smooth(1)==1


@pytest.mark.parametrize("text,category",[
    ("Dùng chữ đậm", None), ("Đừng nhập nữa", None), ("Dừng lại đi", "S"),
    ("Đổi hướng: mở Notepad", "R"), ("Việc mới: soạn email", "N"), ("Mở Excel", None),
])
def test_explicit_controls(text,category):
    assert control(text)[0]==category


def test_long_caption_layout_is_lossless_and_stable():
    font=SimpleNamespace(getlength=len)
    text="Một   câu dài, tiếng Việt\n0123456789012345"
    rows=wrap_lines(text,font,10)
    for offset,line in rows:
        assert text[offset:offset+len(line)]==line and len(line)<=10
    assert "".join(line for _,line in rows)==text.replace("\n","")


def test_pause_stop_while_waiting_for_final_transcript(tmp_path):
    async def run():
        s,llm=await start(tmp_path)
        s.runtime.set_soft_pause(True)
        llm.gate.set()
        await asyncio.sleep(.02)
        await s._start_task("Dừng lại",source="voice")
        await finish(s)
        assert [c.verb for c in s.runtime.executor.executed]==["type"]
        assert s._tasks["1"]["state"]=="stopped"
    asyncio.run(run())


@pytest.mark.parametrize("decision",["A","N","R","S","U","unexpected"])
def test_turn_uses_only_the_label(tmp_path,decision):
    async def run():
        s,llm=await start(tmp_path)
        utterance="Mở Excel lấy số liệu"
        llm.classify_turn=AsyncMock(return_value=decision)
        await s._start_task(utterance,source="voice")
        payload=json.loads(llm.classify_turn.await_args.args[0][1]["content"])
        assert payload["current"]=="Viết báo cáo" and payload["utterance"]==utterance
        assert ("type" in payload["progress"]) and "first" not in str(payload)
        llm.gate.set()
        await finish(s)
        assert s._tasks["1"]["state"]==("stopped" if decision in ("S","R") else "done")
        assert len(s._tasks)==(2 if decision in ("N","R") else 1)
        if decision=="A":
            assert utterance in llm.requests[-1] and len(llm.requests)==2
        if decision in ("U","unexpected"):
            assert len(llm.requests)==1
    asyncio.run(run())


def test_stop_while_ai_is_pending(tmp_path):
    async def run():
        s,llm=await start(tmp_path)
        ready=asyncio.Event()
        async def slow(context):
            ready.set()
            await asyncio.sleep(30)
            return "A"
        llm.classify_turn=slow
        await asyncio.wait_for(s.handle_json('{"type":"input.text.append","data":{"text":"lấy số liệu"}}'),.5)
        await asyncio.wait_for(ready.wait(),.5)
        assert not s.runtime._resume_event.is_set()
        await s.handle_json('{"type":"computer.input.nack","data":{"scope":"user"}}')
        await finish(s)
        assert not s.intake.jobs and s._tasks["1"]["state"]=="stopped"
        assert len(llm.requests)==1 and not s.intake.waiting
    asyncio.run(run())


def test_timeout_resumes_without_guessing(tmp_path,monkeypatch):
    async def run():
        s,llm=await start(tmp_path)
        async def slow(context):
            await asyncio.sleep(2)
        llm.classify_turn=slow
        monkeypatch.setattr("skydive_agent.api.task_intake.TIMEOUT",.01)
        await s._start_task("làm cái kia",source="text")
        assert s.runtime._resume_event.is_set() and not s.intake.waiting
        llm.gate.set()
        await finish(s)
        assert len(llm.requests)==1
    asyncio.run(run())
