import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from skydive_agent.actions.windows_plot import request, marks
from skydive_agent.api.skydive_session import _SkydiveWireExecutor
from skydive_agent.agent.runtime import SkyDiveRuntime
from skydive_agent.config import AppConfig, VADConfig
from skydive_agent.audio.asr import MockASR

GOAL = "(x⁴ - 6x² + 9) + (2x³ - 6x) = 0 vẽ đồ thị cho tôi"


def test_graph():
    cmd = request(GOAL)
    assert cmd.args["coef"] == [9,-6,-6,2,1]
    for goal in ["bạn trực tiếp vẽ đi", "thì vẽ tay ra màn hình cũng được"]:
        assert request(goal,cmd.args["formula"]).args==cmd.args
    assert request("ve do thi y=x^2-1").args["coef"]==[-1,0,1]
    assert request("vẽ đồ thị y=x^4y-6x").args.get("question")
    for text in ["giải thích về đồ thị hàm số", "mở Notepad","tìm kiếm đồ thị", "đừng vẽ đồ thị y=x", "vẽ hình tròn"]:
        assert request(text) is None
    labels=[m["params"]["text"] for m in marks(cmd.args) if m["shape"]=="label"]
    assert {"-3","-1.732","1","1.732"} <= set(labels)


def test_full_route(tmp_path):
    cfg=AppConfig(vad=VADConfig(backend="energy"))
    cfg.context.runs_dir=str(tmp_path)
    cfg.agent.device_target="windows"
    cfg.agent.dry_run=False
    session=SimpleNamespace(emit=AsyncMock(),base_runtime=SimpleNamespace(cfg=cfg))
    rt=SkyDiveRuntime(cfg,llm=SimpleNamespace(),asr=MockASR(),executor=_SkydiveWireExecutor(session))
    session.runtime=rt
    for goal in (GOAL,"bạn trực tiếp vẽ đi","thì vẽ tay ra màn hình cũng được"):
        session.emit.reset_mock()
        result=asyncio.run(rt.submit_text(goal))
        assert result["status"]=="completed",result
        assert len(session.emit.await_args_list)>=10
        assert all(call.args==("ink.draw",) for call in session.emit.await_args_list)
