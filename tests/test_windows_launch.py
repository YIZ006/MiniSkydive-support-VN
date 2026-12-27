"""Local launch intent and Store resolution. Never open a real window here."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from skydive_agent.actions import windows_executor as win, windows_launch as launch
from skydive_agent.actions.executor import CallbackExecutor, DryRunExecutor
from skydive_agent.agent.runtime import SkyDiveRuntime
from skydive_agent.audio.asr import MockASR
from skydive_agent.config import AppConfig, VADConfig
from skydive_agent.types import ActionResult


@pytest.mark.parametrize("text", [
    "Bật app ChatGPT", "bat app chatgpt", "Mở Chat GPT.", "Mở ứng dụng Chat G P T lên giúp mình nhé!",
    "Mở giúp tôi ChatGPT trên máy tính", "Open ChatGPT desktop", "Khởi động phần mềm ChatGPT",
])
def test_desktop_intent(text):
    assert launch.match_windows_launch(text).raw == 'open_app "ChatGPT"'


@pytest.mark.parametrize("text", ["mở web ChatGPT", "bat trang web ChatGPT", "Mở chatgpt.com", "Mở ChatGPT trên trình duyệt"])
def test_web_intent(text):
    assert launch.match_windows_launch(text).raw == 'open_url "https://chatgpt.com/"'


@pytest.mark.parametrize("text", [
    "đừng mở app ChatGPT", "Mở ChatGPT rồi gõ xin chào", "làm sao mở app ChatGPT?",
    "mở ChatGPT.exe & calc.exe", "bật app ChatGPT và Notepad", "mở app ChatGPT rồi mở file report.txt",
])
def test_not_a_standalone_launch(text):
    assert launch.match_windows_launch(text) is None


@pytest.mark.parametrize("text", [
    "mo youtube bật xem piano", "Mở YouTube xem piano", "bật chrome mở youtube xem piano",
    "Bật YouTube và xem nhạc", "Mở app Chrome tìm video", "Mở Spotify nghe nhạc",
    "Open YouTube play piano", "Mở YouTube piano", "mở trình duyệt xem youtube",
])
def test_media_goal_reaches_planner_without_disk_lookup(text):
    assert launch.match_windows_launch(text) is None


def test_youtube_site_vs_explicit_local_targets():
    assert launch.match_windows_launch("Mở YouTube").verb == "open_url"
    for text, kind in [("mở app YouTube", "app"), ("mở file YouTube xem sau.mp4", "file"),
                       ("mở thư mục YouTube xem sau", "folder"), ('mở "YouTube xem sau"', "any")]:
        assert launch.match_windows_launch(text).args["lookup"] == kind


def runtime(tmp_path, executor):
    cfg = AppConfig(vad=VADConfig(backend="energy"))
    cfg.agent.device_target = "windows"
    cfg.agent.early_action_on_partial = True
    cfg.context.runs_dir = str(tmp_path)
    cfg.context.restore_recent_memory = False
    return SkyDiveRuntime(cfg, llm=object(), asr=MockASR(), executor=executor,
                          frame_provider=Mock(side_effect=AssertionError("no screen capture expected")))


def test_voice_partial_waits_for_final_and_dispatches_once(tmp_path):
    executor = DryRunExecutor()
    rt = runtime(tmp_path, executor)

    async def run():
        for text in ("Bật app", "Bật app Chat", "Bật app Chat GPT"):
            result = await rt.submit_partial_speech(text, wait=True)
            assert result["reason"] == "await_final_launch_target"
        return await rt.submit_text("Bật app Chat GPT.", source="voice")

    assert asyncio.run(run())["status"] == "completed"
    assert [cmd.raw for cmd in executor.executed] == ['open_app "ChatGPT"']
    assert rt.is_idle


def test_no_site_after_dispatch_error(tmp_path):
    seen = []

    async def execute(cmd, frame):
        seen.append(cmd.verb)
        return ActionResult(command=cmd, ok=False, error="not installed")

    rt = runtime(tmp_path, CallbackExecutor(execute))
    result = asyncio.run(rt.submit_text("Bật app ChatGPT"))
    assert result["status"] == "error" and result["error"] == "not installed"
    assert seen == ["open_app"] and rt.is_idle


def test_store_app_beats_browser_shortcut(monkeypatch):
    ident = "OpenAI.Codex_2p2nqsd0c76g0!App"
    entries = [{"Name": "ChatGPT", "AppID": appid} for appid in ("Chrome.UserData.Default", ident)]
    entries.append({"Name": "Another", "AppID": "Local.Test_1234567890abc!Main"})
    probe = Mock(return_value=SimpleNamespace(stdout=json.dumps(entries).encode()))
    monkeypatch.setattr(launch.subprocess, "run", probe)
    monkeypatch.setattr(launch.subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    monkeypatch.setattr(launch, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(launch, "_refresh_at", 0.0)
    monkeypatch.setattr(launch, "_catalog", {})
    monkeypatch.setattr(win.shutil, "which", lambda _: None)
    monkeypatch.setattr(win, "_find_windows_shortcut", lambda _: "web.lnk")
    opened = []
    monkeypatch.setattr(win.os, "startfile", opened.append, raising=False)
    ex = win.WindowsExecutor(app_open_wait_ms=0)
    asyncio.run(ex._open_app("Chat GPT"))
    asyncio.run(ex._open_app("Another"))
    assert opened == ["shell:AppsFolder\\" + ident, "shell:AppsFolder\\Local.Test_1234567890abc!Main"]
    probe.assert_called_once()


def test_missing_chatgpt_does_not_open_web_shortcut(monkeypatch):
    monkeypatch.setattr(win, "packaged_target", lambda _: None)
    monkeypatch.setattr(win.shutil, "which", lambda _: None)
    monkeypatch.setattr(win, "_find_windows_shortcut", lambda _: "web.lnk")
    start = Mock()
    monkeypatch.setattr(win.os, "startfile", start, raising=False)
    with pytest.raises(RuntimeError, match="ChatGPT"):
        asyncio.run(win.WindowsExecutor()._open_app("ChatGPT"))
    start.assert_not_called()
