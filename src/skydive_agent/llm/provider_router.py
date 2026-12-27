"""Priority routing for the Windows companion's Google-compatible HTTP profile."""
from __future__ import annotations

import math
import os
import time
from dataclasses import dataclass, field, replace
from typing import Any, AsyncIterator

import httpx

from .client import LLMCallResult, ProviderHTTPError, RateLimited, UnifiedDualModeLLM
from .provider_keys import read_key

AGNES = "https://apihub.agnes-ai.com/v1"
GEMINI = "https://generativelanguage.googleapis.com/v1beta/openai"
XKIRO = "https://api.xkiro.com/v1"
ORDER = ("Agnes", "Gemini", "xKiro")
AGNES_ORDER = ("Agnes", "xKiro")
TEMPORARY_HTTP = (408, 429, 500, 502, 503, 504)
_TRANSIENT_ERRORS = (httpx.ConnectError, httpx.TimeoutException, httpx.RemoteProtocolError)
Messages = list[dict[str, Any]]


def _screen_budget(messages: Messages) -> Messages:
    """Keep the three newest distinct images per routed request. Preserve local history."""
    left = 3
    seen = set()
    result = []
    for message in reversed(messages):
        content = message.get("content")
        if isinstance(content, list):
            parts = []
            for part in reversed(content):
                if isinstance(part, dict) and part.get("type") == "image_url":
                    image = part.get("image_url")
                    url = image.get("url") if isinstance(image, dict) else image
                    if not left or (isinstance(url, str) and url in seen):
                        continue
                    if isinstance(url, str):
                        seen.add(url)
                    left -= 1
                parts.append(part)
            if not parts:
                continue
            message = {**message, "content": parts[::-1]}
        result.append(message)
    return result[::-1]


@dataclass
class _Limits:
    # One account quota per provider across WebSocket sessions of this Brain.
    until: dict[str, float] = field(default_factory=dict)
    last: str | None = None

    def wait(self, name: str) -> int:
        return max(0, math.ceil(self.until.get(name, 0) - time.monotonic()))

    def pause(self, name: str, seconds: int) -> None:
        self.until[name] = max(self.until.get(name, 0), time.monotonic() + seconds)
        print(f"[AI] {name} HTTP 429, cooldown {seconds}s", flush=True)


class ProviderRouter:
    def __init__(self, base: UnifiedDualModeLLM, limits: _Limits | None = None):
        self.base = base
        self.limits = limits or _Limits()
        self.last_usage: dict[str, Any] = {}
        self.last_ttft_ms: float | None = None

    def for_session(self, session_id: str) -> ProviderRouter:
        return ProviderRouter(self.base.for_session(session_id), self.limits)

    @property
    def enabled(self) -> bool:
        # An explicitly selected custom server or Realtime session keeps its own behavior.
        cfg = self.base.cfg
        return cfg.base_url.rstrip("/") == GEMINI and cfg.dialect not in ("openai_realtime", "gemini_live")

    def _key(self, name: str) -> str:
        return (self.base.cfg.api_key() or "") if name == "Gemini" else read_key(name)

    def _order(self, deep=False):
        if self.enabled and self.base.cfg.agnes_primary:
            return AGNES_ORDER
        return ("Gemini", "Agnes", "xKiro") if deep else ORDER

    def _can_switch(self, name, exc):
        if name != 'Agnes' or not self.base.cfg.agnes_primary:
            return False
        if isinstance(exc, httpx.HTTPStatusError):
            temporary = exc.response.status_code in TEMPORARY_HTTP
        elif isinstance(exc, ProviderHTTPError):
            temporary = exc.status_code in TEMPORARY_HTTP
        else:
            temporary = isinstance(exc, _TRANSIENT_ERRORS)
        return temporary and not self.limits.wait('xKiro') and bool(self._key('xKiro'))

    def status(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "agnes_primary": self.enabled and self.base.cfg.agnes_primary,
            "last": self.limits.last,
            "providers": [
                {"name": name, "configured": bool(self._key(name)), "retry_in": self.limits.wait(name)}
                for name in self._order()
            ],
        }

    def _routes(self, messages: Messages, *, deep=False):
        if not self.enabled:
            yield "Custom", self.base, messages
            return
        messages = _screen_budget(messages)
        for name in self._order(deep):
            if self.limits.wait(name):
                continue
            key = self._key(name)
            if not key:
                continue
            url, model = {
                "Agnes": (AGNES, os.getenv("SKYDIVE_AGNES_MODEL") or "agnes-3.0-flash"),
                "Gemini": (GEMINI, (os.getenv("SKYDIVE_PLANNER_MODEL") or "gemini-helium")
                           if deep else self.base.cfg.model),
                "xKiro": (XKIRO, os.getenv("SKYDIVE_XKIRO_MODEL") or "qwen/qwen3.8-omni-flash:free"),
            }[name]
            # Snapshot a single provider's credentials. Never mutate the base settings,
            # reuse another key, or send provider-specific image cache references.
            cfg = replace(
                self.base.cfg, base_url=url, model=model, dialect="openai",
                api_key_value=key, api_key_cleared=False, fallback_base_url="",
                fallback_api_key_value="", fallback_model="",
            )
            client = UnifiedDualModeLLM(cfg, http_client=self.base._client, session_id=self.base.session_id)
            client._dedup_checked = True
            if self.limits.last != name:
                print(f"[AI] {name} ({model})", flush=True)
            self.limits.last = name
            yield name, client, messages

    def _unavailable(self) -> RuntimeError:
        waits = [self.limits.wait(n) for n in self._order() if self._key(n)]
        if not waits:
            return RuntimeError("Chưa có khóa AI. Mở Cài đặt → Khóa AI trên thanh nổi.")
        missing = " Chưa có khóa xKiro." if not self._key("xKiro") else ""
        return RuntimeError(f"HTTP 429. Các dịch vụ AI đang giới hạn. Thử lại sau {max(1, min(waits))} giây.{missing}")

    async def stream_fast_action(self, messages: Messages) -> AsyncIterator[str]:
        self.last_usage, self.last_ttft_ms = {}, None
        for name, client, payload in self._routes(messages):
            started = False
            try:
                async for chunk in client.stream_fast_action(payload):
                    started = True
                    self.last_ttft_ms = client.last_ttft_ms
                    yield chunk
                self.last_usage = client.last_usage
                return
            except RateLimited as exc:
                if name == "Custom":
                    raise
                self.limits.pause(name, exc.seconds)
                if started:
                    # The executor may already have clicked or typed. Never replay it.
                    raise
            except (ProviderHTTPError, httpx.HTTPError) as exc:
                if started or not self._can_switch(name, exc):
                    raise
        raise self._unavailable()

    async def _call(self, method: str, messages: Messages, *, deep=False):
        self.last_usage = {}
        for name, client, payload in self._routes(messages, deep=deep):
            try:
                result = await getattr(client, method)(payload)
                self.last_usage = client.last_usage
                return result
            except RateLimited as exc:
                if name == "Custom":
                    raise
                self.limits.pause(name, exc.seconds)
            except (ProviderHTTPError, httpx.HTTPError) as exc:
                legacy_planner = (deep and name == 'Gemini' and isinstance(exc, ProviderHTTPError)
                                  and exc.status_code in (404, 503))
                if not legacy_planner and not self._can_switch(name, exc):
                    raise
        raise self._unavailable()

    async def classify_turn(self, messages: Messages) -> str:
        # Share rate limits and HTTP pool, preserve active stream metrics.
        router = self.for_session(self.base.session_id + "-intent")
        return await router._call("classify_turn", messages)

    async def reflect_deep(self, messages: Messages) -> LLMCallResult:
        return await self._call("reflect_low_thinking", messages, deep=True)

    async def reflect_low_thinking(self, messages: Messages) -> LLMCallResult:
        return await self._call("reflect_low_thinking", messages)

    async def prefill_cache(self, messages: Messages) -> float:
        return await self._call("prefill_cache", messages)

    async def detect_max_model_len(self) -> int | None:
        return None if self.enabled else await self.base.detect_max_model_len()

    async def release_remote_session(self) -> None:
        await self.base.release_remote_session()

    async def aclose(self) -> None:
        await self.base.aclose()
