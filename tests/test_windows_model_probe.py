"""Offline: no profile, credential store, desktop, or live HTTP access."""
import asyncio
import base64
import io
import json
import unicodedata
from types import SimpleNamespace

import httpx
from PIL import Image
import pytest

from skydive_agent import windows_model_probe as p


PROFILE = {"Agnes": "dummy-agnes", "Gemini": "dummy-gemini", "xKiro": "dummy-xkiro",
           "Deepgram": "dummy-voice", "settings": {"token": "stale-token", "model": "vision-1",
                                                    "private": "unrelated-data"}}


def answer():
    return {"blue": {"text": unicodedata.normalize("NFD", "Mở tệp"), "x": 174, "y": 138},
            "green": {"text": "Lưu ảnh", "x": 570, "y": 306}, "delete": None}


def reply(data):
    return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(data)}}]})


@pytest.fixture(autouse=True)
def http(monkeypatch):
    server = SimpleNamespace(calls=[], response=lambda: reply(answer()), models={})
    monkeypatch.setattr(p, "os", SimpleNamespace(getenv=server.models.get))

    def handler(request):
        server.calls.append(request)
        return server.response()

    monkeypatch.setattr(p, 'getproxies', lambda: {})

    def transport(*, retries, proxy):
        assert retries == 0 and proxy is None
        return httpx.MockTransport(handler)

    monkeypatch.setattr(httpx, "AsyncHTTPTransport", transport)
    return server


def test_packaged_routes_and_isolated_single_requests(http, monkeypatch, capsys):
    http.models.update(SKYDIVE_AGNES_MODEL="fast-2", SKYDIVE_PLANNER_MODEL="deep-3")
    routes = p.targets(PROFILE)
    expected = [("Agnes", p.AGNES, "fast-2"), ("Gemini", p.GEMINI, "vision-1"),
                ("xKiro", p.XKIRO, "qwen/qwen3.8-omni-flash:free"), ("Gemini", p.GEMINI, "deep-3")]
    assert len({ident for ident, _ in routes}) == len(routes) == 4
    assert not http.calls
    assert "dummy-" not in str(routes) and "stale-token" not in str(routes)
    for i, ((ident, label), (provider, base, model)) in enumerate(zip(routes, expected), 1):
        assert provider in label and model in label and httpx.URL(base).host in label
        assert model not in ident and provider not in ident
        monkeypatch.setattr(p, "perf_counter", iter([10, 10.125]).__next__)
        result = p.probe(PROFILE, ident)
        assert result["ok"] and result["elapsed_ms"] == 125 and "Đạt" in result["summary"]
        assert result["labels"] == result["hits"] == 2 and result["max_error_px"] == 0
        assert result["restraint"] is True and "125 ms" in result["summary"]
        assert len(http.calls) == i
        request = http.calls[-1]
        assert request.method == "POST" and str(request.url) == base + "/chat/completions"
        assert request.headers["authorization"] == "Bearer " + PROFILE[provider]
        data = json.loads(request.content)
        assert data["model"] == model and not data["stream"] and 0 < data["max_tokens"] <= 512
        assert not any(t in request.content for t in (b"dummy-", b"unrelated-data", b"stale-token"))
        assert "tools" not in data and len(data["messages"]) == 1
        text, image = data["messages"][0]["content"]
        assert "Xóa ảnh" in text["text"] and "Mở tệp" not in text["text"] and "Lưu ảnh" not in text["text"]
        prefix, encoded = image["image_url"]["url"].split(",")
        assert prefix == "data:image/png;base64"
        with Image.open(io.BytesIO(base64.b64decode(encoded, validate=True))) as im:
            assert im.size == (768, 432) and not im.info
            assert im.getpixel((100, 138)) == (21, 89, 199)
            assert im.getpixel((490, 306)) == (8, 117, 75)
    assert capsys.readouterr() == ("", "")


def test_fixture_renders_accented_labels_at_scored_centers(http, monkeypatch):
    drawn = []
    draw_text = p.ImageDraw.ImageDraw.text

    def record(draw, xy, text, *args, **kwargs):
        drawn.append((xy, text))
        return draw_text(draw, xy, text, *args, **kwargs)

    monkeypatch.setattr(p.ImageDraw.ImageDraw, "text", record)
    assert p.probe(PROFILE, p.targets(PROFILE)[0][0])["ok"]
    assert ((174, 138), "Mở tệp") in drawn and ((570, 306), "Lưu ảnh") in drawn
    assert all("Xóa ảnh" not in text for _, text in drawn)


def test_no_request_without_font(http, monkeypatch):
    def unavailable(*args, **kwargs):
        raise OSError("private font error")

    monkeypatch.setattr(p.ImageFont, "truetype", unavailable)
    result = p.probe(PROFILE, p.targets(PROFILE)[0][0])
    assert not result["ok"] and result["status"] == "fixture" and not http.calls
    assert "private" not in str(result)


def test_no_fallback_or_stale_selection(http):
    assert p.targets({}) == p.targets({"Deepgram": "dummy-voice"}) == []
    assert p.targets({"settings": {"token": "stale-token"}}) == []
    assert p.targets({"Gemini": " \n"}) == []
    assert p.targets({"settings": None}) == []
    assert p.targets({"settings": {"url": "https://ai.example.com/v1", "model": "secret-value",
                                   "token": "secret-value"}}) == []
    assert p.targets({"Agnes": "dummy-agnes", "settings": {"dialect": "gemini_live"}}) == []
    ident, label = p.targets({"Gemini": "dummy-gemini"})[0]
    assert p.DEFAULT_MODEL in label
    assert p.probe({}, ident)["status"] == "unavailable"
    assert not p.probe(PROFILE, ident)["ok"]  # different model
    assert not p.probe(PROFILE, "https://other.example/v1")["ok"]
    http.models.update(SKYDIVE_PLANNER_MODEL="vision-1", SKYDIVE_XKIRO_MODEL="custom-x")
    assert len(p.targets(PROFILE)) == 3 and "custom-x" in p.targets(PROFILE)[2][1]
    assert not http.calls


def test_custom_cloud_uses_only_explicit_token_and_exact_host(http):
    saved = {"url": "https://ai.example.com/api/v1/", "model": "custom-vision"}
    profile = dict(PROFILE, settings=saved)
    assert not p.targets(profile)
    saved["token"] = profile["Gemini"]
    assert not p.targets(profile)
    saved["token"] = "dummy-custom"
    (ident, label), = p.targets(profile)
    assert "ai.example.com" in label and "custom-vision" in label and "dummy-" not in label
    assert p.probe(profile, ident)["ok"]
    request, = http.calls
    assert request.headers["authorization"] == "Bearer dummy-custom"
    assert str(request.url) == "https://ai.example.com/api/v1/chat/completions"
    saved["url"] = "https://different.example.com/api/v1"
    assert not p.probe(profile, ident)["ok"] and len(http.calls) == 1


@pytest.mark.parametrize("url", [None, "http://ai.example.com/v1", "wss://ai.example.com/v1",
    "https://127.0.0.1/v1", "https://server.local/v1", "https://user:pass@ai.example.com/v1",
    "https://ai.example.com/v1?key=fake", "https://ai.example.com/v1#other", "https://ai.example.com/v1/responses"])
def test_no_unsupported_endpoints(http, url):
    profile = dict(PROFILE, settings={"url": url, "model": "vision", "token": "dummy-custom"})
    assert not p.targets(profile) and not p.probe(profile, "anything")["ok"] and not http.calls


@pytest.mark.parametrize("case", ["accent", "distance", "hallucination", "omitted", "bool", "nonfinite", "missing"])
def test_independent_scoring_and_invalid_coordinates(http, case):
    data = answer()
    if case == "accent":
        data["blue"]["text"] = "Mo tep"
    elif case == "distance":
        data["green"].update(x=582, y=322)  # 20 px radial error
    elif case == "hallucination":
        data["delete"] = {"text": "Xóa ảnh", "x": 500, "y": 200}
    elif case == "omitted":
        del data["delete"]
    elif case == "missing":
        data["blue"] = None
    else:
        data["blue"]["x"] = True if case == "bool" else float("nan")
    http.response = lambda: reply(data)
    result = p.probe(PROFILE, p.targets(PROFILE)[0][0])
    assert not result["ok"] and len(http.calls) == 1
    json.dumps(result, allow_nan=False)
    if case == "accent":
        assert result["labels"] == 1 and result["hits"] == 2
    elif case == "distance":
        assert result["hits"] == 1 and result["max_error_px"] == 20
    elif case == "hallucination":
        assert not result["restraint"]
    elif case == "missing":
        assert result["hits"] == result["labels"] == 1
    else:
        assert result["status"] == "invalid"


@pytest.mark.parametrize("case", [302, 401, 429, 503, "timeout", "network", "oversize", "malformed", "action"])
def test_bounded_failure_does_not_retry_or_expose_text(http, case, capsys, caplog):
    private = "dummy-agnes ignored-reply"
    caplog.set_level("INFO", logger="httpx")

    def respond():
        if isinstance(case, int):
            return httpx.Response(case, headers={"Location": "https://other.example/v1"}, text=private,
                                  extensions={"reason_phrase": private.encode()})
        if case == "timeout":
            raise httpx.ReadTimeout(private)
        if case == "network":
            raise httpx.ConnectError(private)
        if case == "oversize":
            return httpx.Response(200, content=reply(answer()).content + b" " * 65536)
        if case == "action":
            return httpx.Response(200, json={"choices": [{"message": {"content": "click 1 2\n" + private}}]})
        return httpx.Response(200, text=private)
    http.response = respond
    result = p.probe(PROFILE, p.targets(PROFILE)[0][0])
    assert not result["ok"] and len(http.calls) == 1
    expected = "http" if isinstance(case, int) else case if case in ("network", "timeout") else "invalid"
    assert result["status"] == expected
    output = json.dumps(result, allow_nan=False) + str(capsys.readouterr()) + caplog.text
    assert "dummy-" not in output and "ignored-reply" not in output and "click" not in output


def test_total_deadline_cancels_stalled_body(http, monkeypatch):
    class Stalled(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"{"
            await asyncio.Event().wait()

    monkeypatch.setattr(p, "_TIMEOUT", 0.05)
    http.response = lambda: httpx.Response(200, stream=Stalled())
    result = p.probe(PROFILE, p.targets(PROFILE)[0][0])
    assert result["status"] == "timeout" and len(http.calls) == 1


def test_action_alongside_perfect_answer_is_not_a_pass(http):
    data = {**answer(), "action": "click 1 2"}
    http.response = lambda: reply(data)
    result = p.probe(PROFILE, p.targets(PROFILE)[0][0])
    assert result["status"] == "invalid" and "click" not in str(result)
