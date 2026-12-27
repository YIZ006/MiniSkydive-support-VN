"""Windows preferences: isolated capture updates and masked provider credentials."""
from unittest.mock import Mock
import json

import pytest
from skydive_agent import windows_provider_dialog as ui
from skydive_agent.windows_setup import settings
from windows import miniskydive_win as win


@pytest.mark.parametrize("width,height,edge", [
    (1920, 1080, 1920), (1080, 1920, 1920), (1366, 768, 1366),
    (3840, 2160, 3840), (5120, 2880, 3840), (480, 320, 640),
])
def test_fit_screen_uses_physical_edge(width, height, edge):
    assert ui.screen_preset(width, height) == {"capture_max_edge": edge, "capture_jpeg_quality": 75}
    result = ui.output_size(width, height, edge)
    assert max(result) == min(edge, max(width, height))
    assert ui.output_size(1920, 1080, 1600) == (1600, 900)


@pytest.mark.parametrize("edge,jpeg", [(639,75), (3841,75), (1600,29), (1600,96), ("x",""), ("",75)])
def test_invalid_capture_values(edge, jpeg):
    with pytest.raises(ValueError):
        ui.capture_values(edge, jpeg)


def test_source_capture_only_preserves_saved_fields_and_secrets(tmp_path, monkeypatch):
    p = tmp_path / "settings.json"
    old = dict(token="old-token", asr_api_key="old-speech", model="example", asr_mode="deepgram",
               custom={"name":"giữ nguyên"}, virtual_cursor=False)
    p.write_text(json.dumps(old), encoding="utf8")
    monkeypatch.setattr(win, "_win_settings_path", lambda: p)
    monkeypatch.setattr(win, "_STANDALONE", False)
    key = Mock()
    monkeypatch.setattr(ui, "save_key", key)
    client = object.__new__(win.MiniSkydiveWindowsClient)
    client._push_settings_to_backend = Mock(return_value=(True, ""))
    client._sync_runtime_config_from_backend = Mock()
    change = ui.capture_values("1600", "75")
    client._save_changes(change, {}, set())
    client._push_settings_to_backend.assert_called_once_with(
        {"capture": {"max_edge": 1600, "jpeg_quality": 75}}, None)
    assert win._load_saved_win_settings() == {**old, **change}
    key.assert_not_called()


def test_invalid_profile_is_not_overwritten(tmp_path, monkeypatch):
    p = tmp_path / "settings.json"
    p.write_text("{broken", encoding="utf8")
    monkeypatch.setattr(win, "_win_settings_path", lambda: p)
    monkeypatch.setattr(win, "_STANDALONE", False)
    with pytest.raises(ValueError):
        win._save_win_settings(ui.screen_preset(1920,1080))
    assert p.read_text(encoding="utf8") == "{broken"


def test_packaged_settings_preserve_named_keys_and_removals(monkeypatch):
    old = {"Agnes":"sk-"+"a"*24, "Gemini":"g"*32, "xKiro":"sk-xt-"+"x"*24, "Deepgram":"d"*24,
           "settings":{"device_target":"windows","virtual_cursor":True}}
    monkeypatch.setattr(ui, "load_profile", lambda: old)
    save = Mock()
    monkeypatch.setattr(ui, "save_profile", save)
    local = Mock()
    payload = ui.persist_changes(ui.capture_values(1600,75), {}, set(), True, local)
    assert payload == {"capture":{"max_edge":1600, "jpeg_quality":75}}
    profile = save.call_args.args[0]
    assert settings(profile) == {**settings(old), **ui.capture_values(1600,75)}
    assert all(profile[k] == old[k] for k in ("Agnes","Gemini","xKiro","Deepgram"))
    updated = ui.persist_changes({}, {"Deepgram":"b"*24}, {"Gemini"}, True, local)
    assert updated == {"token":"", "asr":{"api_key":"b"*24}}
    local.assert_not_called()


def test_invalid_second_key_does_not_replace_first(monkeypatch):
    save = Mock()
    monkeypatch.setattr(ui, "save_key", save)
    with pytest.raises(ValueError):
        ui.persist_changes({}, {"Agnes":"sk-"+"a"*24, "xKiro":"bad"}, set(), False, Mock())
    save.assert_not_called()
