"""No external calls or user credentials in these tests."""
import asyncio
import json

import httpx
import pytest

from skydive_agent.config import LLMConfig
from skydive_agent.llm import provider_router as routing
from skydive_agent.llm.client import UnifiedDualModeLLM, RateLimited


def run_case(monkeypatch, handler, exercise, xkiro=True):
    monkeypatch.delenv('SKYDIVE_XKIRO_MODEL', raising=False)
    keys = {"Agnes": "test-agnes", "xKiro": "test-xkiro" if xkiro else ""}
    monkeypatch.setattr(routing, "read_key", lambda name: keys[name])
    cfg = LLMConfig(base_url=routing.GEMINI, model="gemini-test", api_key_value="test-gemini")
    calls = []

    def mock(req):
        data = json.loads(req.content)
        name = {routing.AGNES: "Agnes", routing.GEMINI: "Gemini", routing.XKIRO: "xKiro"}[
            str(req.url).removesuffix("/chat/completions")
        ]
        assert req.headers["Authorization"] == f"Bearer test-{name.lower()}"
        assert "chat_template_kwargs" not in data
        if name == "Gemini":
            assert data["model"] == "gemini-test"
        if name == "xKiro":
            assert str(req.url) == "https://api.xkiro.com/v1/chat/completions"
            assert data["model"] == "qwen/qwen3.8-omni-flash:free"
        calls.append(name)
        return handler(name, data, len(calls))

    async def main():
        async with httpx.AsyncClient(transport=httpx.MockTransport(mock)) as http:
            model = routing.ProviderRouter(UnifiedDualModeLLM(cfg, http_client=http))
            await exercise(model, calls, keys)
            assert cfg.api_key() == "test-gemini"
            assert cfg.base_url == routing.GEMINI
            assert "test-" not in json.dumps(model.status())
    asyncio.run(main())


def blocked():
    return httpx.Response(429, headers={"Retry-After": "35"})


def success(data):
    if data["stream"]:
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"move 12 34"}}]}\n\ndata: [DONE]\n\n')
    return httpx.Response(200, json={"choices": [{"message": {"content": '{"task_completed":true}'}}]})


async def stream(model, messages=None):
    return "".join([s async for s in model.stream_fast_action(messages or [])])


def test_priority_cooldown_shared_and_recovers(monkeypatch):
    def handle(name, data, n):
        return blocked() if n <= 2 else success(data)

    async def exercise(model, calls, keys):
        assert await stream(model) == "move 12 34"
        assert calls == ["Agnes", "Gemini", "xKiro"]
        assert 33 <= model.limits.wait("Agnes") <= 35
        child = model.for_session("other")
        assert (await child.reflect_low_thinking([])).content
        assert calls[-1] == "xKiro" and len(calls) == 4
        model.limits.until["Agnes"] = 0
        assert await stream(child) == "move 12 34"
        assert calls[-1] == "Agnes"
    run_case(monkeypatch, handle, exercise)


def test_planning_failover_and_three_newest_images(monkeypatch):
    messages = [{"role": "user", "content": [{"type": "text", "text": str(i)},
                 {"type": "image_url", "image_url": {"url": str(i)}}]} for i in range(5)]

    def handle(name, data, n):
        if name != "xKiro":
            return blocked()
        images = [part["image_url"]["url"] for msg in data["messages"]
                  for part in msg["content"] if "image_url" in part]
        assert images == ["2", "3", "4"]
        assert data["response_format"]["type"] == "json_object"
        return success(data)

    async def exercise(model, calls, keys):
        await model.reflect_low_thinking(messages)
        assert calls == ["Agnes", "Gemini", "xKiro"]
        assert all(len(msg["content"]) == 2 for msg in messages)
    run_case(monkeypatch, handle, exercise)


def test_missing_key_can_be_added_while_running(monkeypatch):
    def handle(name, data, n):
        return success(data) if name == "xKiro" else blocked()

    async def exercise(model, calls, keys):
        with pytest.raises(RuntimeError, match="Chưa có khóa xKiro"):
            await stream(model)
        assert calls == ["Agnes", "Gemini"]
        keys["xKiro"] = "test-xkiro"
        assert await stream(model) == "move 12 34"
        assert calls == ["Agnes", "Gemini", "xKiro"]
    run_case(monkeypatch, handle, exercise, xkiro=False)


def test_no_replay_of_partial_action(monkeypatch):
    def handle(name, data, n):
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"click 1 2\\n"}}]}\n\ndata: {"error":{"code":429}}\n\n')

    async def exercise(model, calls, keys):
        output = []
        with pytest.raises(RateLimited):
            async for chunk in model.stream_fast_action([]):
                output.append(chunk)
        assert output == ["click 1 2\n"]
        assert calls == ["Agnes"]
        assert model.limits.wait("Agnes") > 0
    run_case(monkeypatch, handle, exercise)


def test_all_limited_no_busy_loop(monkeypatch):
    async def exercise(model, calls, keys):
        for _ in range(2):
            with pytest.raises(RuntimeError, match="429"):
                await model.reflect_low_thinking([])
        assert calls == ["Agnes", "Gemini", "xKiro"]
    run_case(monkeypatch, lambda *_: blocked(), exercise)


def test_no_switch_on_auth_error(monkeypatch):
    async def exercise(model, calls, keys):
        with pytest.raises(RuntimeError, match="401"):
            await stream(model)
        assert calls == ["Agnes"]
    run_case(monkeypatch, lambda *_: httpx.Response(401), exercise)


def test_early_stream_error_falls_back(monkeypatch):
    def handle(name, data, n):
        if n == 1:
            return httpx.Response(200, text='data: {"error":{"status":"RESOURCE_EXHAUSTED"}}\n\n')
        return success(data)

    async def exercise(model, calls, keys):
        assert await stream(model) == "move 12 34"
        assert calls == ["Agnes", "Gemini"]
    run_case(monkeypatch, handle, exercise)


def test_json_rescue_rate_limit(monkeypatch):
    def handle(name, data, n):
        if n == 1:
            return httpx.Response(200, json={"choices": [{"message": {"content": ""}}]})
        return blocked() if n == 2 else success(data)

    async def exercise(model, calls, keys):
        assert (await model.reflect_low_thinking([])).content
        assert calls == ["Agnes", "Agnes", "Gemini"]
    run_case(monkeypatch, handle, exercise)


def test_xkiro_keys_are_separate(monkeypatch, tmp_path):
    from skydive_agent.llm import provider_keys as keys

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("XKIRO_API_KEY", "sk-xt-environment")
    monkeypatch.setattr(keys, "_protect", lambda data, **kwargs: data[::-1])
    monkeypatch.setattr(keys.sys, "platform", "win32")
    assert keys.read_key("xKiro") == "sk-xt-environment"
    with pytest.raises(ValueError):
        keys.save_key("Agnes", "sk-xt-example-value")
    with pytest.raises(ValueError):
        keys.save_key("xKiro", "sk-example-value")
    keys.save_key("xKiro", "sk-xt-example-value")
    keys.save_key("Agnes", "sk-example-value")
    assert keys.read_key("xKiro") == "sk-xt-example-value"
    assert keys.read_key("Agnes") == "sk-example-value"
