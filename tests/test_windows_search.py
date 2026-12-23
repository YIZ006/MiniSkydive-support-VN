import asyncio
from pathlib import Path
import threading
from unittest.mock import Mock

import pytest

from skydive_agent.actions import windows_search as search
from skydive_agent.actions.windows_launch import match_windows_launch
from skydive_agent.api.skydive_session import SkydiveAppSession


@pytest.mark.parametrize("text,kind,query", [
    ('mở tệp Đồ án 2026.pdf', "file", "Đồ án 2026.pdf"),
    ('Tìm và mở thư mục Báo cáo', "folder", "Báo cáo"),
    ('bat ung dung Foo Bar', "app", "Foo Bar"),
    ('Mở Prism Launcher', "any", "Prism Launcher"),
    ('mở file "Bánh và trà.txt"', "file", "Bánh và trà.txt"),
    ('mở D:\\Game Files\\ABC', "any", 'D:\\Game Files\\ABC'),
    ('open file report.txt', "file", "report.txt"),
])
def test_lookup_grammar(text,kind,query):
    args = match_windows_launch(text).args
    assert (args["lookup"], args["text"], args["select_only"]) == (kind, query, False)


@pytest.fixture
def local(monkeypatch,tmp_path):
    monkeypatch.setattr(search, "drives", lambda: [tmp_path])
    monkeypatch.setattr(search, "favorites", lambda: [])
    opened = []
    monkeypatch.setattr(search.os, "startfile", opened.append, raising=False)
    return opened


def test_deep_names_and_folder(tmp_path,local):
    folder = tmp_path / "new" / "Thư mục riêng"
    folder.mkdir(parents=True)
    file = folder / "Đồ án_2026.txt"
    file.touch()
    asyncio.run(search.open_named("do an 2026", "file", {}))
    asyncio.run(search.open_named("thu muc rieng", "folder", {}))
    assert local == [str(file), str(folder)]
    file.rename(folder / "New.md")
    asyncio.run(search.open_named("new.md", "file", {}))
    assert local[-1].endswith("New.md")


def test_unknown_application_from_start_menu(monkeypatch,tmp_path,local):
    path = tmp_path / "Novel Editor.lnk"
    path.touch()
    monkeypatch.setattr(search.launch, "packaged_target", lambda _: None)
    monkeypatch.setattr(search.launch, "_catalog", {})
    monkeypatch.setattr(search, "_registered", lambda: iter([]))
    monkeypatch.setattr(search, "_shortcuts", lambda: iter([path]))
    monkeypatch.setattr(search.shutil, "which", lambda _: None)
    asyncio.run(search.open_named("Novel editor", "app", {}))
    assert local == [str(path)]


def test_ambiguity_and_select(tmp_path,local):
    for d in ("a","b"):
        (tmp_path / d).mkdir()
        (tmp_path / d / "Info.txt").touch()
    with pytest.raises(RuntimeError):
        asyncio.run(search.open_named("Info", "file", {}))
    assert not local
    session = object.__new__(SkydiveAppSession)
    async def receive(kind, **kw):
        if kind == "local.results" and kw["done"]:
            row = next(x for x in kw["rows"] if Path(x["detail"]).parent.name == "b")
            session._local_choice[1].set_result(row["token"])
    session.emit = receive
    asyncio.run(search.open_named("Info", "file", {}, session.pick_local))
    assert local == [str(tmp_path / "b/Info.txt")]


@pytest.mark.parametrize("name", ["file.bat", "file.exe", "file.lnk", "file", "missing"])
def test_unsafe_or_incomplete_never_auto_opens(tmp_path, local, name):
    (tmp_path / "file.bat").touch()
    (tmp_path / "file.exe").touch()
    (tmp_path / "file.lnk").touch()
    with pytest.raises(RuntimeError):
        asyncio.run(search.open_named(name, "file", {}))
    assert not local


def test_cancellation_cannot_launch_late(monkeypatch,tmp_path,local):
    flag = threading.Event()
    def run(query, aliases):
        flag.set()
        query.stop.wait(2)
        query.record(0,search.Hit("x",str(tmp_path),"folder"))
    monkeypatch.setattr(search.Search,"run",run)
    async def go():
        t = asyncio.create_task(search.open_named("x","folder",{}))
        assert await asyncio.to_thread(flag.wait,1)
        t.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t
    asyncio.run(go())
    assert not local


def test_find_only_does_not_launch(tmp_path,local):
    (tmp_path / "info.txt").touch()
    args = match_windows_launch("Tìm file info.txt").args
    assert args["select_only"]
    with pytest.raises(RuntimeError):
        asyncio.run(search.open_named("info.txt","file",{},select_only=True))
    assert not local
