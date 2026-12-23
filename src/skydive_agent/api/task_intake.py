"""Keep the Windows HTTP companion's voice and text turns in one ordered session."""
from __future__ import annotations

import asyncio
from collections import deque
import re

from ..actions.windows_launch import _plain


def intent(text: str, goal: str = "") -> tuple[str, str]:
    """Conservative local routing. Independent tasks are queued unless explicitly redirected."""
    raw = text.strip()
    s = _plain(raw).strip(" .!?,…")
    if re.fullmatch(r"(?:(?:hay|ban|cho toi|please) )?(?:dung(?: lai| viec nay| het| tat ca)?|huy(?: bo| tac vu| viec nay| het)?|thoi dung|thoi bo di|thoi dung lam nua|dung lam nua|stop|cancel|never mind)(?: ngay| nhe| di| giup minh)*", s):
        return "stop", ""
    # "dùng" (use), "đừng" (avoid) and "dừng" (stop) have the same ASCII spelling.
    if re.match(r"^(?:dùng|đừng)\b", raw, re.I):
        return "detail", raw
    for route, prefix in (
        ("redirect", r"(?:thoi bo qua(?: viec (?:cu|nay|do))?|thoi|dung(?: lai| viec nay| viec cu)|huy(?: viec nay| viec cu)?|bo qua(?: viec nay| viec cu)?|doi huong|doi sang|chuyen sang|thay vao do|lam lai tu dau|instead|cancel that|stop)"),
        ("new", r"(?:xong roi|sau do|sau khi xong|viec moi|tiep theo|mot viec khac|new task|next|after that)"),
    ):
        m = re.match(prefix+r"[\s,:.!\-]+(?:va |roi )?(?:hay |chuyen sang |thay vao do )?",s)
        if m:
            # Slice the original UTF-8 text by word count, preserving accents and punctuation.
            count = len(re.findall(r"\w+",m.group()))
            words = list(re.finditer(r"\w+",raw))
            if len(words) > count:
                return route,raw[words[count].start():]
    if re.match(r"^(?:them|bo sung|nho|dung quen|con nua|dong thoi|ca |voi lai|sua|doi |giu |van |dung |khong |chi |va |tiep tuc|o do|phan nay|cho no|cho minh them|also|include|add |keep |make it|actually|don't |use )",s):
        return "detail", raw
    if re.match(r"^(?:mo|bat|tim|khoi dong|open|launch|start|viet|tao|soan|gui|doc|dich|chay|play|write|create|find|send)\b",s):
        return "new",raw
    # Pronouns, short answers and references to the active object usually refine it.
    words = set(re.findall(r"\w+",s))
    prior = set(re.findall(r"\w+",_plain(goal)))
    if len(words)<=5 or (words & prior)-{"cua","cho","minh","toi","ban","hay","mot","the","de","tren"}:
        return "detail",raw
    return "new",raw


class TaskIntake:
    def __init__(self, session):
        self.session = session
        self.lock = asyncio.Lock()
        self.speech = asyncio.Lock()
        self.waiting = deque()
        self.generation = 0
        self.pump = None
        self.last_detail = None

    def reset(self):
        self.generation += 1
        self.waiting.clear()
        self.last_detail = None
        if self.pump and self.pump is not asyncio.current_task():
            self.pump.cancel()
        self.pump = None

    def finished(self):
        if self.waiting and (not self.pump or self.pump.done()):
            self.pump = asyncio.create_task(self._advance(self.generation))

    async def _advance(self, generation):
        rt = self.session.runtime
        previous = rt._active_task
        if previous and not previous.done():
            await asyncio.shield(previous)
        async with self.lock:
            if self.waiting and generation == self.generation and rt.is_idle:
                text, source = self.waiting.popleft()
                self.last_detail = None
                await self.session._launch_task(text, source=source)

    async def accept(self, text, source):
        s = self.session
        rt = s.runtime
        arrived = self.generation
        async with self.lock:
            if arrived != self.generation:
                return
            current = rt._current_goal or ""
            kind, message = intent(text, current)
            if kind in ("stop", "redirect"):
                self.reset()
                s._discard_speech()
                s._watch_paused_by_escape = True
                await rt.stop_current(reason="user_stop")
                if kind == "stop":
                    await s.emit("say",text="Đã dừng và xóa việc đang chờ.")
                    return
                await s.emit("say",text="Đã dừng việc trước. Mình chuyển sang yêu cầu mới.")
            elif (rt._state == "running" and not rt.is_idle) or self.waiting:
                identity = (s._active_task_id, _plain(message))
                duplicate = (_plain(message) == _plain(current) or self.last_detail == identity
                             or any(_plain(message) == _plain(t) for t,_ in self.waiting))
                if duplicate:
                    if not s.runtime.vad.in_speech and s._asr_in_flight < 2:
                        rt.set_soft_pause(False)
                    return
                if kind == "detail" and rt.amend(message,source):
                    self.last_detail = identity
                    s.append_task_note("Bổ sung: "+message)
                    notice = "Đã ghi nhận ý bổ sung. Mình tiếp tục việc đang làm."
                else:
                    if kind == "detail" and current:
                        message = (f"Follow-up to: {current}\nDo not repeat completed actions. "
                                   f"Check current state and do only this addition: {message}")
                    self.waiting.append((message,source))
                    notice = f"Đã xếp việc thứ {len(self.waiting)} vào hàng chờ."
                    self.finished()
                if not s.runtime.vad.in_speech and s._asr_in_flight < 2:
                    rt.set_soft_pause(False)
                await s.emit("say",text=notice)
                if rt._state == "running":
                    await s.set_label("Working", detail="Action")
                return
            self.last_detail = None
            await s._launch_task(message,source=source)
