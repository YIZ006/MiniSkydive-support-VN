"""Offline routing checks. All HTTP requests terminate in MockTransport."""
import asyncio
import json
from unittest.mock import Mock
import httpx
import pytest
from skydive_agent.llm import provider_router as routing
from skydive_agent.llm.client import UnifiedDualModeLLM
from skydive_agent.config import LLMConfig
from skydive_agent.agent.reflector import PostActionReflector
from skydive_agent.types import ActionCommand, ActionResult


@pytest.mark.parametrize("status", [200,429,404,503])
def test_dual_route(monkeypatch,status):
    for key in ("SKYDIVE_AGNES_MODEL","SKYDIVE_PLANNER_MODEL","SKYDIVE_XKIRO_MODEL"):
        monkeypatch.delenv(key,raising=False)
    monkeypatch.setattr(routing,"read_key",lambda name: "dummy-"+name)
    calls = []
    def handler(req):
        data = json.loads(req.content)
        model = data["model"]
        calls.append(model)
        if model=="gemini-helium":
            assert req.headers["authorization"]=="Bearer dummy-Gemini"
            assert data["response_format"]["type"]=="json_object"
            if status!=200:
                return httpx.Response(status,json={"error":{"message":"test"}})
        else:
            assert model=="agnes-3.0-flash"
            assert req.headers["authorization"]=="Bearer dummy-Agnes"
        if data["stream"]:
            return httpx.Response(200,text='data: {"choices":[{"delta":{"content":"done"}}]}\n\ndata: [DONE]\n\n')
        content = '{"task_completed":true,"should_continue":false,"next_action_plan":""}'
        return httpx.Response(200,json={"choices":[{"message":{"content":content}}]})

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            cfg = LLMConfig(base_url=routing.GEMINI,model="original",api_key_value="dummy-Gemini")
            router = routing.ProviderRouter(UnifiedDualModeLLM(cfg,http_client=http))
            assert [x async for x in router.stream_fast_action([])] == ["done"]
            await router.classify_turn([])
            assert calls==["agnes-3.0-flash"]*2
            reflector = PostActionReflector(router)
            mem=Mock()
            mem.messages.return_value=[{"role":"user","content":"test"}]
            for verbs,loop,deep in [(["say","done"],"",False),(["click","done"],"",False),
                                    (["escalate"],"",True),(["click"],"loop",True),
                                    (["click","type"],"",True),(["press"],"",True)]:
                router.limits.until.clear()
                calls.clear()
                actions=[ActionResult(ActionCommand(v,{},v),ok=v!="press") for v in verbs]
                await reflector.evaluate(goal="test",step=1,action_results=actions,memory=mem,
                                         post_action_frame=None,history_path="",loop_note=loop)
                expected=["gemini-helium"] if deep else ["agnes-3.0-flash"]
                if status!=200 and deep:
                    expected.append("agnes-3.0-flash")
                assert calls==expected
            assert cfg.model=="original"
    asyncio.run(exercise())
