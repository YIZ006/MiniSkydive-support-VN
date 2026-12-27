"""One VAD utterance per Deepgram connection, with a bounded REST fallback."""
from __future__ import annotations

import asyncio
import json
import os
import time
from urllib.parse import urlencode

from .asr import ASREvent, DynamicASR, _DEEPGRAM_DEFAULT_ENDPOINT, _resolve_deepgram_model


def start_live(asr, rate, partial):
    if (not isinstance(asr, DynamicASR) or asr._effective_mode() != "deepgram"
            or os.getenv("MINISKYDIVE_DEEPGRAM_STREAM") == "0"):
        return None
    cfg = asr.cfg
    if cfg.endpoint.strip().rstrip("/") not in ("", _DEEPGRAM_DEFAULT_ENDPOINT,
                                                "http://127.0.0.1:8001/v1/audio/transcriptions"):
        return None
    key = cfg.api_key()
    if not key:
        return None
    return LiveSpeech(key, _resolve_deepgram_model(cfg.model), cfg.language, rate, partial)


class LiveSpeech:
    def __init__(self, key, model, language, rate, partial):
        params = dict(model=model, encoding="linear16", sample_rate=rate, channels=1,
                      interim_results="true", smart_format="true", endpointing="false")
        if language:
            params["language"] = language.strip()
        self.url = "wss://api.deepgram.com/v1/listen?" + urlencode(params)
        self.queue = asyncio.Queue(maxsize=160)
        self.sent = 0
        self.closing = False
        self.task = asyncio.create_task(self._run(key, partial))

    def push(self, pcm):
        if self.task.done() or self.closing or not pcm:
            return
        try:
            self.queue.put_nowait(pcm)
            self.sent += len(pcm)
        except asyncio.QueueFull:
            self.cancel()

    def cancel(self):
        self.task.cancel()

    def end(self, full):
        # VAD includes the last silence window in speech_end only.
        if self.sent > len(full):
            self.cancel()
        self.push(full[self.sent:])
        self.closing = True
        if not self.task.done():
            try:
                self.queue.put_nowait(None)
            except asyncio.QueueFull:
                self.cancel()

    async def result(self):
        t = time.perf_counter()
        try:
            text = await asyncio.wait_for(asyncio.shield(self.task), 1.35)
        except asyncio.TimeoutError:
            self.cancel()
            return None
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                self.cancel()
                raise
            return None
        if text:
            return ASREvent(text=text, elapsed_ms=(time.perf_counter()-t)*1000)
        return None

    async def _send(self, ws):
        while True:
            data = await self.queue.get()
            if data is None:
                await ws.send('{"type":"CloseStream"}')
                return
            await ws.send(data)

    async def _run(self, key, partial):
        try:
            try:
                from websockets.asyncio.client import connect
                header = "additional_headers"
            except ImportError:  # websockets 12
                from websockets.client import connect
                header = "extra_headers"
            async with connect(self.url, **{header: {"Authorization": "Token "+key}},
                               open_timeout=3, close_timeout=.4, compression=None) as ws:
                writer = asyncio.create_task(self._send(ws))
                parts = []
                try:
                    async for raw in ws:
                        msg = json.loads(raw)
                        if msg.get("type") == "Metadata":
                            if self.closing:
                                await writer
                                return " ".join(parts)
                            return None
                        if msg.get("type") != "Results":
                            continue
                        text = msg["channel"]["alternatives"][0]["transcript"].strip()
                        if not text:
                            continue
                        if not self.closing:
                            await partial(" ".join([*parts, text]))
                        if msg.get("is_final"):
                            parts.append(text)
                finally:
                    writer.cancel()
                    await asyncio.gather(writer, return_exceptions=True)
        except Exception:
            # Never log the handshake, credentials or transcript on network errors.
            return None
        return None
