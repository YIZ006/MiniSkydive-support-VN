"""Regression checks for the Windows desktop walkthrough."""
import asyncio
from io import BytesIO
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

from PIL import Image
import pytest

from skydive_agent.actions.parser import parse_action_line, LineActionParser
from skydive_agent.actions.windows_dialogs import align_ellipse
from skydive_agent.actions.windows_launch import match_windows_launch
from skydive_agent.actions.executor import CallbackExecutor
from skydive_agent.actions import windows_search
from skydive_agent.agent.windows_turn import WindowsTurn
from skydive_agent.agent.runtime import SkyDiveRuntime
from skydive_agent.annotations import Display, Notebook
from skydive_agent.api.skydive_session import _ink_payload, translate_command_to_skydive
from skydive_agent.audio.asr import MockASR
from skydive_agent.config import AppConfig, VADConfig
from skydive_agent.llm.client import LLMCallResult
from skydive_agent.types import ActionResult, ScreenFrame
from skydive_agent.windows_annotations import measure


@pytest.mark.parametrize("separator", ["\n", "\r\n", "\\n"])
def test_two_lines_are_one_type_even_at_chunk_boundaries(separator):
    p = LineActionParser()
    assert p.feed('hotkey ctrl+a\ntype "Kiểm thử 1' + separator)[0].verb == "hotkey"
    assert not p.feed("Thành")
    cmds = p.feed(' công!"\ndone "ok"\n') + p.flush()
    assert [c.verb for c in cmds] == ["type", "done"]
    wire, _ = translate_command_to_skydive(cmds[0], None)
    assert parse_action_line(wire).args["text"] == "Kiểm thử 1\nThành công!"


def test_incomplete_or_action_like_text_is_never_dispatched():
    p = LineActionParser()
    assert not p.feed('type "one\nclick 4 5\n')
    assert not p.flush()
    assert p.feed('type "one\nclick 4 5"\n')[0].args["text"] == 'one\nclick 4 5'


def test_path_survives_roundtrip_and_current_folder_correction():
    path = r"C:\new\temp\report.txt"
    cmd = parse_action_line('type "' + path + '"')
    wire, _ = translate_command_to_skydive(cmd, None)
    assert parse_action_line(wire).args["text"] == path
    save = WindowsTurn("Hãy lưu trong thư mục đang mở với tên report.txt. Không ghi đè.")
    corrected = save.route(cmd)
    assert corrected.args["text"] == "report.txt" and save.boundary(corrected)
    assert WindowsTurn("Gõ đường dẫn").route(cmd) is cmd


@pytest.mark.parametrize("w,h,dpi", [(1280, 720, 1), (1920, 1080, 1.25), (2560, 1440, 1.5), (3840, 2160, 2)])
def test_model_frame_vs_desktop_anchor(w, h, dpi):
    cmd = parse_action_line("ellipse 105 398 58 14 0 color=coral width=5")
    payload = _ink_payload(cmd, ScreenFrame(b"", w,h), "pixel", ScreenFrame(b"",1280,720))
    book = Notebook([Display("primary",0,0,w,h,dpi)], measure)
    def center(data):
        book.apply(data, lambda c,d: c or d)
        xs,ys = zip(*book.sheets["primary"].items[-1].points)
        return ((min(xs)+max(xs))/2, (min(ys)+max(ys))/2)
    assert center(payload) == pytest.approx((105*w/1280,398*h/720),abs=1)
    target = (36*w/1280,352*h/720,94*w/1280,362*h/720)
    assert center(align_ellipse(payload,target,w,h)) == pytest.approx((65*w/1280,357*h/720),abs=1)


def test_uninstalled_name_never_starts_deep_search(monkeypatch):
    cmd = match_windows_launch("mở XYZKhongTonTai987")
    assert not cmd.args["deep_search"]
    monkeypatch.setattr(windows_search.Search, "apps", lambda *a: None)
    monkeypatch.setattr(windows_search, "favorites", lambda: [])
    forbidden = Mock(side_effect=AssertionError("Unexpected dialog or deep scan"))
    monkeypatch.setattr(windows_search.Search,"scan",forbidden)
    with pytest.raises(RuntimeError,match="Chưa thấy"):
        asyncio.run(windows_search.open_named(cmd.args["text"],cmd.args["lookup"],{},forbidden,
                                             deep_search=cmd.args["deep_search"]))
    forbidden.assert_not_called()


def test_wikipedia_search_not_guessed_path():
    cmd = parse_action_line('open_url "https://vi.wikipedia.org/wiki/Ng%C3%A0y_qu%E1%BB%91c_t%E1%BA%BF"')
    turn = WindowsTurn("Tìm trên web ngày lễ")
    url = urlsplit(turn.route(cmd).args["text"])
    assert url.hostname=="vi.wikipedia.org" and parse_qs(url.query)=={"search":["Ngày quốc tế"]}
    assert WindowsTurn("Mở "+cmd.args["text"]).route(cmd) is cmd
    assert turn.boundary(parse_action_line('done "đã mở"'))
    assert not WindowsTurn("Gõ hai dòng. Không lưu.").saving
    goal = "Tìm trên web ngày Quốc tế Phụ nữ là ngày nào và mở một trang nguồn đáng tin cậy."
    wrong = parse_action_line('open_url "https://vi.wikipedia.org/wiki/Ng%C3%A0y_qu%E1%BA%AFc_t%E1%BA%BF_ph%E1%BB%A5_n%E1%BB%AF"')
    search = urlsplit(WindowsTurn(goal).route(wrong).args["text"])
    assert parse_qs(search.query) == {"search": ["ngày Quốc tế Phụ nữ"]}


def test_stale_search_click_dropped_and_wait_pulls_new_frame(tmp_path):
    cfg = AppConfig(vad=VADConfig(backend="energy"))
    cfg.context.runs_dir = str(tmp_path)
    cfg.agent.device_target = "windows"
    cfg.agent.post_action_settle_ms = 0
    cfg.agent.fast_burst_max_steps = 6
    cfg.agent.dry_run = False
    sent, pulls = [], []
    steps = iter(['type "Từ khóa"\npress Enter\nclick 90 12\n', 'click 90 12\ndone "bad"\n', 'done "ok"\n'])
    class Model:
        last_usage = {}
        last_ttft_ms = 0
        async def stream_fast_action(self,messages):
            yield next(steps)
        async def reflect_low_thinking(self,messages):
            return LLMCallResult(content='{"task_completed":true,"should_continue":false}',elapsed_ms=1)
    async def execute(cmd,frame):
        sent.append(cmd.raw)
        return ActionResult(command=cmd,ok=True)
    async def fresh(seq):
        pulls.append(seq)
        buf=BytesIO()
        Image.new("RGB",(480,320),"black" if len(pulls)<=2 else "white").save(buf,"JPEG")
        # Consecutive desktop captures can share the same clock tick.
        return ScreenFrame(buf.getvalue(),480,320,seq,ts=123456.0)
    rt=SkyDiveRuntime(cfg,llm=Model(),asr=MockASR(),executor=CallbackExecutor(execute),
                      fresh_frame_provider=fresh)
    rt.initial_frame_pull=True
    result=asyncio.run(rt.submit_text("Dùng ô tìm kiếm của Wikipedia để tìm bài"))
    assert sent==['type "Từ khóa"', 'press Enter','done "ok"']
    assert result["status"]=="completed" and len(pulls)>=5


def test_invalid_save_directory_stops_before_input(monkeypatch):
    from skydive_agent.actions import windows_dialogs as dialogs
    from types import SimpleNamespace
    monkeypatch.setattr(dialogs,"sys",SimpleNamespace(platform="win32"))
    monkeypatch.setattr(dialogs,"_user",lambda:SimpleNamespace(GetForegroundWindow=lambda: 10))
    monkeypatch.setattr(dialogs,"_class",lambda h:"#32770")
    monkeypatch.setattr(dialogs,"_save_field",lambda h:11)
    monkeypatch.setattr(dialogs.os.path,"isdir",lambda p:False)
    send=Mock()
    with pytest.raises(RuntimeError,match="không tồn tại"):
        dialogs.save_filename(r"C:\missing\sample.txt",send)
    send.assert_not_called()


@pytest.mark.parametrize("previous", ["sample.txt", "different.txt"])
def test_save_replaces_selected_path_and_verifies_readback(monkeypatch, previous):
    from skydive_agent.actions import windows_dialogs as dialogs
    from types import SimpleNamespace
    monkeypatch.setattr(dialogs,"sys",SimpleNamespace(platform="win32"))
    def focus(_, info):
        info._obj.active,info._obj.focus=10,11
        return 1
    monkeypatch.setattr(dialogs,"_user",lambda:SimpleNamespace(GetForegroundWindow=lambda:10,GetGUIThreadInfo=focus))
    monkeypatch.setattr(dialogs,"_class",lambda h:"#32770")
    monkeypatch.setattr(dialogs,"_save_field",lambda h:11)
    msg=Mock()
    monkeypatch.setattr(dialogs,"_msg",msg)
    monkeypatch.setattr(dialogs.time,"sleep",lambda s:None)
    old="C:\\missing\\" + previous
    monkeypatch.setattr(dialogs.os.path,"isdir",lambda p:False)
    get=Mock(side_effect=[old,"sample.txt"])
    monkeypatch.setattr(dialogs,"_text",get)
    send=Mock()
    assert dialogs.save_filename("sample.txt",send)
    assert [call.args[1] for call in msg.call_args_list]==[0x28,0xb1]
    send.assert_called_once_with("sample.txt")
    monkeypatch.setattr(dialogs,"_text",lambda h:old)
    with pytest.raises(RuntimeError,match="File name"):
        dialogs.save_filename("sample.txt",send)


def test_settings_is_visible_while_fetch_is_blocked():
    import threading
    from windows.miniskydive_win import MiniSkydiveWindowsClient
    client=object.__new__(MiniSkydiveWindowsClient)
    client.tk=Mock()
    client.root=Mock()
    blocked=threading.Event()
    started=threading.Event()
    def read():
        started.set()
        assert blocked.wait(3)
        return {}, {}, True
    client._read_settings=read
    client._populate_settings=Mock()
    try:
        client._open_settings_dialog()
        assert started.wait(1)
        client.tk.Label.return_value.pack.assert_called_once()
        client._populate_settings.assert_not_called()
        client._open_settings_dialog()
        client.tk.Toplevel.assert_called_once()
    finally:
        blocked.set()
