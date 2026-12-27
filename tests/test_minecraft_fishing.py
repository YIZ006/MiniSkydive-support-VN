"""Offline fixtures only. No capture, mouse or keyboard needed."""
import asyncio
from types import SimpleNamespace

import numpy as np
import pytest

from skydive_agent.actions import minecraft_fishing as fish
from skydive_agent.actions.windows_launch import match_windows_launch, pending_launch


def bank(x=172, light=1):
    rgb = np.full((144, 256, 3), [38, 75, 130], np.uint8)
    rgb[:20] = [135, 190, 251]
    rgb[53:90, x-42:x+16] = [69, 87, 187]
    rgb[53:90, x+16:x+35] = [232, 231, 236]
    return (rgb*light).astype(np.uint8)


def water(y=75):
    rgb = np.full((200, 240, 3), [40, 70, 122], np.uint8)
    if y:
        rgb[y-9:y+9, 110:130] = [165, 159, 167]
        rgb[y-3:y+3, 110:130] = [170, 10, 23]
        rgb[y-12:y+13, 120:122] = [10, 15, 22]
    return rgb


def ready():
    watch = fish.Watch()
    for i in range(16):
        assert watch.step(fish.find_float(water(75+i%3)), bank(), i*.04) is None
    assert watch.tracker.lock
    return watch


@pytest.mark.parametrize("command", [
    "Minecraft, câu cá rồi đi ngủ khi trời tối",
    "Câu cá và đi ngủ nếu trời chuẩn bị tối trong Minecraft",
    "Minecraft Java, câu cá khi trời tối thì thu cần rồi đi ngủ",
])
def test_local_route(command):
    assert match_windows_launch(command).verb == "minecraft_fish_sleep"
    assert pending_launch(command)


def test_no_inferred_input():
    for phrase in ("Minecraft, câu cá rồi đi ngủ khi trời tối, đừng bấm",
                   "câu cá là gì?", "không câu cá trong Minecraft", "Minecraft, đi ngủ"):
        assert not match_windows_launch(phrase)


def test_tinted_dip_and_missing_line():
    watch = ready()
    frame = water(None)
    assert not fish.submerged(frame, watch.tracker.lock)
    frame[113:119, 110:130] = [82, 57, 116]
    frame[119:126, 110:130] = [88, 106, 162]
    frame[77:113, 121] = [6, 6, 7]
    assert not fish.submerged(frame, watch.tracker.lock)
    frame[77:113, 121] = [40, 70, 122]
    wet = fish.submerged(frame, watch.tracker.lock)
    assert wet and fish.find_float(frame) is None
    assert watch.step(None, None, .68, wet) == "reel"
    assert watch.step(None, None, .72, wet) is None


def test_dip_and_failed_reel():
    watch = ready()
    point = fish.find_float(water(90))
    assert watch.step(point, None, .66) is None
    assert watch.step(point, None, .70) is None  # repeated frame
    assert watch.step(fish.find_float(water(94)), None, .71) == "reel"
    watch.reeled_at = .71
    with pytest.raises(fish.Uncertain, match="Vẫn thấy phao"):
        watch.step(point, bank(), 3)


def test_missing_is_not_a_bite():
    watch = ready()
    assert watch.step(None, None, .68) is None
    assert watch.step(None, None, .94, True) is None
    with pytest.raises(fish.Uncertain):
        watch.step(None, None, 1.4)


def test_dark_reel_and_sleep_once():
    watch = ready()
    events = []
    for t in range(1, 26):
        frame = bank(light=max(.40, 1-.045*t))
        point = fish.find_float(water()) if watch.reeled_at is None else None
        action = watch.step(point, frame, t)
        if action:
            events.append((action, t))
        if action == "reel":
            watch.reeled_at = t
    assert events == [("reel", 15), ("sleep", 18)]


def test_uncertain_scene_or_moved_camera():
    assert not fish.locate_bed(bank()).centered
    assert fish.locate_bed(bank(128)).centered
    for frame in (bank(128), bank(light=.43), np.zeros_like(bank())):
        with pytest.raises(fish.Uncertain):
            ready().step(None, frame, 1)


def test_grass_reference_and_ambiguous_float():
    sun = fish.Dusk()
    assert not sun.observe(np.full((8, 50, 3), [85, 112, 47], np.uint8), 0)
    with pytest.raises(fish.Uncertain):
        fish.find_float(np.hstack([water(),water()]))


def test_cancel_prevents_input():
    with pytest.raises(fish.Uncertain):
        asyncio.run(fish.use(None, None, None, SimpleNamespace(is_set=lambda: True), reel=True))


def test_camera_confirm_twice(monkeypatch):
    from skydive_agent.actions.windows_executor import MOUSEEVENTF_MOVE, MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP
    frames = iter([bank(172), bank(150), bank(128), bank(128)])
    events = []
    executor = SimpleNamespace(_mouse_input=lambda flag,*args:flag, _send_inputs=events.extend)
    view = SimpleNamespace(sample=lambda *_: (None, next(frames), False))
    monkeypatch.setattr(fish, "guard", lambda *_: None)
    asyncio.run(fish.aim_and_sleep(executor, 0, None, None, view, None, fish.locate_bed(bank())))
    assert events == [MOUSEEVENTF_MOVE, MOUSEEVENTF_MOVE, MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP]


@pytest.mark.parametrize("phrase", [
    "câu cá", "câu cá đi", "cau ca giup minh", "Minecraft, câu cá", "Canh phao trong Minecraft", "Minecraft Java, câu cá giúp tôi nhé"
])
def test_plain_fishing(phrase):
    assert match_windows_launch(phrase).verb == "minecraft_fish"
    assert pending_launch(phrase)
    assert not match_windows_launch(phrase + ", không giật cần")


def test_water_aim():
    assert fish.on_water(water(), 120, 120)
    assert not fish.on_water(np.full_like(water(), [95, 134, 60]), 120, 120)


@pytest.mark.parametrize("phrase", ["Minecraft, câu cá", "câu cá"])
def test_runtime_fishing_no_planner(tmp_path, monkeypatch, phrase):
    from test_windows_launch import runtime
    from skydive_agent.api.skydive_session import _SkydiveWireExecutor, SkydiveAppSession
    from skydive_agent.actions.windows_executor import MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP
    from unittest.mock import AsyncMock, Mock

    events, labels, clicks, samples = [], [], [], []
    local = SimpleNamespace(_mouse_input=lambda flag,*args:flag, _send_inputs=clicks.extend)
    rt = runtime(tmp_path, None)  # no LLM methods, screen provider rejects any model frame
    session = SimpleNamespace(runtime=rt, base_runtime=rt, _resolved_target=lambda: "windows",
                              drive_consent=True, mode="drive", emit=AsyncMock(),
                              set_label=AsyncMock(side_effect=lambda x,detail="":labels.append(detail)),
                              append_task_note=Mock(), intake=SimpleNamespace(progress=[], plan=""))
    bridge = _SkydiveWireExecutor(session)
    monkeypatch.setattr(bridge, "_local_executor", lambda: local)
    rt.executor = bridge

    async def record(event):
        events.append(event.type)
        if event.type in ("task.started", "action.emit", "action.result", "reflection.started"):
            await SkydiveAppSession._on_runtime_event(session, event)

    rt.on_event(record)
    monkeypatch.setattr(fish.game, "window_status", lambda **_: (42, "ready"))
    monkeypatch.setattr(fish, "controls_held", lambda: False)
    monkeypatch.setattr(fish, "guard", lambda *_: None)

    def sample(self, handle, full, lock=None, water_only=False):
        assert handle == 42 and not full and water_only
        assert labels[-1] == "Action" and "reflection.started" not in events
        samples.append(lock)
        if lock:
            assert samples.count(lock) == 1
            return None, None, True
        return fish.Float(100, 75, 20), None, False

    monkeypatch.setattr(fish.View, "sample", sample)
    result = asyncio.run(rt.submit_text(phrase, wait=True))
    assert result["status"] == "completed", result
    assert "[TASK_END] completed" in rt.history.history_path.read_text(encoding="utf8")
    assert any("Đang canh cá cắn" in entry.kwargs["text"] for entry in session.emit.await_args_list)
    assert events.count("action.emit") == events.count("action.result") == 1
    assert "reflection.started" not in events and "Planning" not in labels
    assert len(samples) >= 7 and clicks == [MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP]

def test_oversampling_normal_bobbing_is_not_a_bite():
    for phase in range(3):
        tr = fish.Tracker()
        for i in range(30):
            offset = (0, -5, -5, -5, 3, 4, 3, -3, -4, -7, -7)[(i+phase)//3]
            assert not tr.update(fish.Float(200, 320+offset, 18), i/30)
        assert tr.lock

@pytest.mark.parametrize("mode,consent,target", [
    ("dry-run", True, "windows"), ("drive", False, "windows"), ("drive", True, "macos")
])
def test_fish_requires_local_consent(mode, consent, target):
    from skydive_agent.api.skydive_session import _SkydiveWireExecutor
    cfg = SimpleNamespace(agent=SimpleNamespace(coord_space="pixel"))
    session = SimpleNamespace(base_runtime=SimpleNamespace(cfg=cfg), mode=mode,
                              drive_consent=consent, _resolved_target=lambda: target)
    cmd = match_windows_launch("Minecraft, câu cá")
    result = asyncio.run(_SkydiveWireExecutor(session).execute(cmd, None))
    assert result.simulated


def test_cancel_during_right_down_still_releases(monkeypatch):
    from skydive_agent.actions.windows_executor import MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP
    clicks = []
    executor = SimpleNamespace(_mouse_input=lambda flag: flag, _send_inputs=clicks.extend)
    monkeypatch.setattr(fish, "guard", lambda *_: None)

    async def cancel_mid_click():
        task = asyncio.create_task(fish.use(executor, 42, None, None, reel=False))
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(cancel_mid_click())
    assert clicks == [MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP]


def test_stop_before_next_frame(monkeypatch):
    guard_calls = []
    def check(*args):
        guard_calls.append(1)
        if len(guard_calls) == 2:
            raise fish.Uncertain("Stop")

    monkeypatch.setattr(fish, "guard", check)
    view = SimpleNamespace(sample=lambda *_: (fish.Float(125, 92, 15), None, False))
    with pytest.raises(fish.Uncertain, match="Stop"):
        asyncio.run(fish.fish_once(None, 1, None, None, view, None))

@pytest.mark.parametrize("phrase", [
    "câu cá đi , cứ làm cho tới khi tối thì tự động tìm giường đi ngủ",
    "Minecraft, câu cá liên tục đến tối",
    "câu cá cho tới khi trời tối",
    "tự thả cần lại câu liên tục đến khi trời tối thì thu cần rồi tự tìm giường đi ngủ luôn đi",
    "trở lại trò chơi rồi câu cá liên tục đến tối rồi đi ngủ",
])
def test_no_generic_clicks_on_repeat_request(tmp_path, phrase, monkeypatch):
    from test_windows_launch import runtime
    from skydive_agent.api.skydive_session import _SkydiveWireExecutor
    from unittest.mock import AsyncMock, Mock

    rt = runtime(tmp_path, None)
    session = SimpleNamespace(runtime=rt, base_runtime=rt, _resolved_target=lambda: "windows",
                              drive_consent=True, mode="drive", emit=AsyncMock(), append_task_note=Mock())
    bridge = _SkydiveWireExecutor(session)
    executor = object()
    monkeypatch.setattr(bridge, "_local_executor", lambda: executor)
    play = AsyncMock(return_value="Đã dừng.")
    monkeypatch.setattr(fish, "play", play)
    rt.executor = bridge
    asyncio.run(rt.submit_text(phrase, wait=True))
    play.assert_awaited_once()
    args, kwargs = play.await_args
    assert args[0] is executor
    assert kwargs == dict(continuous=True, sleep_after="ngủ" in phrase,
                          resume_menu="trở lại" in phrase)
    session.append_task_note.assert_any_call("Đã dừng.")



def mock_window(monkeypatch, status):
    ticks = [0]
    async def sleep(_):
        ticks[0] += 1
    monkeypatch.setattr(fish, "time", SimpleNamespace(perf_counter=lambda: ticks[0]/10))
    monkeypatch.setattr(fish.asyncio, "sleep", sleep)
    monkeypatch.setattr(fish.game, "window_status", lambda **_: status(ticks[0]))
    monkeypatch.setattr(fish, "controls_held", lambda: False)
    return ticks


def test_wait_for_inventory_and_release(monkeypatch):
    from unittest.mock import AsyncMock
    def status(t):
        if t < 25:
            return None, "focus"
        if t < 95:
            return None, "menu"
        return 42, "ready"
    ticks = mock_window(monkeypatch, status)
    monkeypatch.setattr(fish, "controls_held", lambda: ticks[0] < 101)
    notes = AsyncMock()
    resume, cancel = asyncio.Event(), asyncio.Event()
    resume.set()
    result = asyncio.run(fish.wait_for_game(resume, cancel, notes))
    assert result == 42 and ticks[0] >= 104
    msgs = [entry.args[0] for entry in notes.await_args_list]
    assert len(msgs) == 3
    assert "cửa sổ" in msgs[0] and "túi đồ" in msgs[1] and "Thả chuột" in msgs[2]


@pytest.mark.parametrize("state", ["focus", "world", "process", "cursor", "menu"])
def test_window_not_ready_remains_passive(monkeypatch, state):
    from unittest.mock import AsyncMock
    mock_window(monkeypatch, lambda _: (None, state))
    resume, cancel = asyncio.Event(), asyncio.Event()
    resume.set()
    notes = AsyncMock()
    with pytest.raises(fish.Uncertain, match="Hết 30 giây") as err:
        asyncio.run(fish.play(None, resume, cancel, notes))
    assert fish._WAIT_MESSAGES[state] in str(err.value)
    notes.assert_awaited_once()


def test_cancel_while_waiting_for_game(monkeypatch):
    from unittest.mock import AsyncMock
    resume, cancel = asyncio.Event(), asyncio.Event()
    resume.set()
    def status(t):
        if t == 8:
            cancel.set()
        return None, "menu"
    ticks = mock_window(monkeypatch, status)
    with pytest.raises(fish.Uncertain, match="Đã dừng"):
        asyncio.run(fish.play(None, resume, cancel, AsyncMock()))
    assert ticks[0] == 9


def test_stop_records_reason_without_clicked_action(tmp_path, monkeypatch):
    from test_windows_launch import runtime
    from skydive_agent.api.skydive_session import _SkydiveWireExecutor
    from unittest.mock import AsyncMock

    async def case():
        rt = runtime(tmp_path, None)
        started = asyncio.Event()
        session = SimpleNamespace(runtime=rt, base_runtime=rt, _resolved_target=lambda: "windows",
                                  drive_consent=True, mode="drive", emit=AsyncMock())
        rt.executor = _SkydiveWireExecutor(session)
        monkeypatch.setattr(rt.executor, "_local_executor", lambda: None)
        def status(**_):
            started.set()
            return None, "menu"
        monkeypatch.setattr(fish.game, "window_status", status)
        await rt.submit_text("câu cá", wait=False)
        await asyncio.wait_for(started.wait(), 2)
        await rt.stop_current("user_esc")
        log = rt.history.history_path.read_text(encoding="utf8")
        assert "[TASK_END] cancelled user_esc" in log and "[FAST_ACTION" not in log

    asyncio.run(case())
