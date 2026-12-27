from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from skydive_agent import windows_updates as u


def test_stable_newer_only(monkeypatch):
    monkeypatch.setattr(u, "VERSION", "1.3.0")
    for tag in ("v1.2.9", "v1.3.0"):
        assert not u.newer({"tag_name": tag})
    for flag in ("draft", "prerelease"):
        assert not u.newer({"tag_name":"v2.0.0",flag:True})
    assert u.newer({"tag_name":"v1.10.0"}) == "v1.10.0"
    with pytest.raises(ValueError):
        u.newer({"tag_name":"https://invalid.invalid"})


def test_offline_quiet_automatic():
    c = SimpleNamespace(_show_caption=Mock())
    u.report(c, (None, False))
    assert not c._checking_update
    c._show_caption.assert_not_called()
    u.report(c, ("v2.0.0", False))
    assert "v2.0.0" in c._show_caption.call_args.args[0]


def test_packager_version():
    from pathlib import Path
    source = Path(__file__).resolve().parents[1] / "windows" / "build_msi.py"
    assert f'VERSION = "{u.VERSION}"' in source.read_text(encoding="utf8")
