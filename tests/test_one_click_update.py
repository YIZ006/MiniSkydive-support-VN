import hashlib
import io
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from skydive_agent import windows_updates as u


@pytest.mark.parametrize("error", ["", "hash", "size", "url", "redirect", "draft", "changed", "digest"])
def test_verified_asset(tmp_path, monkeypatch, error):
    data = b"sample release data"
    digest = hashlib.sha256(data).hexdigest()
    name = "MiniSkydive.exe"
    link = f"https://github.com/{u.REPO}/releases/download/v8.0.0/{name}"
    asset = dict(name=name, digest="sha256:"+digest, size=len(data), state="uploaded", browser_download_url=link)
    if error == "hash":
        asset["digest"] = "sha256:"+"0"*64
    if error == "size":
        asset["size"] += 1
    if error == "url":
        asset["browser_download_url"] = "https://example.org"
    if error == "digest":
        asset.pop("digest")
    monkeypatch.setattr(u,"latest",lambda:dict(tag_name="v8.0.1" if error=="changed" else "v8.0.0",
                                             draft=error=="draft",assets=[asset]))
    stream = io.BytesIO(data)
    stream.geturl = lambda:"https://example.org" if error=="redirect" else link
    monkeypatch.setattr(u.urllib.request,"urlopen",Mock(return_value=stream))
    folder = tmp_path / "stage"
    folder.mkdir()
    if error:
        with pytest.raises(ValueError):
            u.download("v8.0.0",folder,Mock())
        u.discard(folder,None)
        assert not folder.exists()
    else:
        assert u.download("v8.0.0",folder,Mock()) == digest
        assert (folder/"new.exe").read_bytes() == data


def test_keeps_profile(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA",str(tmp_path))
    profile = tmp_path/"MiniSkydive-VN"/"profile.dpapi"
    profile.parent.mkdir()
    profile.write_bytes(b"sample encrypted profile")
    stage = tmp_path/"MiniUpdate-test1234"
    stage.mkdir()
    (stage/"UpdateMini.exe").touch()
    monkeypatch.setattr(u.sys,"executable",str(tmp_path/"MiniSkydive.exe"))
    monkeypatch.setenv("MINISKYDIVE_UPDATE_DIR",str(stage))
    u.cleanup()
    assert not stage.exists()
    assert profile.read_bytes()==b"sample encrypted profile"


def test_protects_unsaved_work():
    c=Mock(task_active=False,glass=None)
    c.entry.get.return_value=""
    c.companion.ime.pending=""
    c.update_dirty.return_value=False
    assert not u.blocked(c)
    c.update_dirty.return_value=True
    assert u.blocked(c)
    c.update_dirty.return_value=False
    c.entry.get.return_value="nháp"
    assert u.blocked(c)
    c.entry.get.return_value=""
    c.task_active=True
    assert u.blocked(c)
    c.task_active=False
    c.glass=Mock()
    c.glass.book.sheets={"m":SimpleNamespace(items=[1])}
    assert u.blocked(c)
