"""Vietnamese IME and caption regressions. No installed keyboard required."""
import ctypes
import re
import unicodedata
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from skydive_agent.windows_companion import FloatingCompanion
from skydive_agent.windows_ime import composition_text
from skydive_agent.windows_surface import CaptionFlow, CaptionFont, bubble, display_text
from windows.miniskydive_win import UIPI_NOTICE


def test_composition_uses_utf16_byte_count_and_releases_context():
    ime = Mock()
    ime.ImmGetContext.return_value = 7
    raw = unicodedata.normalize("NFD", "kiểm thử tiếng Việt").encode("utf-16-le")

    def read(context, flag, buf, size):
        assert (context, flag) == (7, 8)
        if buf is not None:
            assert size >= len(raw)
            ctypes.memmove(buf, raw, len(raw))
        return len(raw)

    ime.ImmGetCompositionStringW.side_effect = read
    assert composition_text(ime, 101) == "kiểm thử tiếng Việt"
    ime.ImmReleaseContext.assert_called_once_with(101, 7)


@pytest.mark.parametrize("size", [-1, 65537, 3])
def test_invalid_composition_is_not_shown(size):
    ime = Mock()
    ime.ImmGetCompositionStringW.return_value = size
    assert composition_text(ime, 101) is None
    ime.ImmReleaseContext.assert_called_once()


def test_paste_keeps_diacritics_and_lines():
    assert display_text("\ufeffKie\u0302\u0309m thử 1\r\nThành công!\x01") == "Kiểm thử 1\nThành công!"


def test_preview_does_not_modify_input_or_leave_placeholders():
    editor = MagicMock()
    editor.tag_ranges.return_value = ()
    ui = SimpleNamespace(ime=SimpleNamespace(pending="kiể"), editing=True,
                         composing="", preedit=None, client=Mock(), font=Mock(),
                         entry=editor, refresh=Mock())
    FloatingCompanion._show_composition(ui)
    ui.ime.pending = "kiểm"
    FloatingCompanion._show_composition(ui)
    editor.window_create.assert_called_once()
    editor.insert.assert_not_called()
    ui.preedit.configure.assert_called_with(text="kiểm")
    preview = str(ui.preedit)
    ui.ime.pending = ""
    FloatingCompanion._show_composition(ui)
    editor.delete.assert_called_once_with(preview)
    assert ui.preedit is None
    editor.configure.assert_called_with(undo=True)


def test_send_waits_for_uncommitted_final_word():
    ui = Mock()
    ui.ime.pending = "thử"
    assert FloatingCompanion.submit(ui) == "break"
    ui.ime.complete.assert_called_once()
    ui.entry.after_idle.assert_called_once_with(ui._submit_committed)
    ui.client._on_submit_text.assert_not_called()
    FloatingCompanion._submit_committed(ui)
    ui.client._on_submit_text.assert_not_called()
    ui.ime.pending = ""
    FloatingCompanion._submit_committed(ui)
    ui.client._on_submit_text.assert_called_once()


def test_uipi_vietnamese_notice_has_glyphs():
    assert not re.search(r"[\u4e00-\u9fff\u25a1\ufffd]", UIPI_NOTICE)
    text = "Tiếng Việt có dấu. Đường đến Huế. " + UIPI_NOTICE
    flow = CaptionFlow()
    flow.push(text, 1.)
    flow.advance(12.)
    assert flow.visible() == text
    assert bubble(flow, 490, round).getbbox()
    for font, run in CaptionFont(15).runs(text):
        missing = bytes(font.getmask("\u0378"))
        for ch in set(run):
            assert bytes(font.getmask(ch)) != missing, ch


@pytest.mark.parametrize("scale", [1, 1.25, 1.5, 1.75, 2])
@pytest.mark.parametrize("lines", [1, 3])
def test_composer_has_no_inner_rectangle(scale, lines):
    from PIL import ImageColor
    from skydive_agent.windows_surface import EDITOR_FILL, plate
    sp = lambda n: round(n * scale)
    w, h, pad = sp(294), sp(36) + sp(17) * (lines - 1), sp(15)
    for phase in (0., 1.4):
        art = plate(w, h, pad, phase, .7, 0., sp(18), editing=True)
        # Include both sides of the native editor edge over any desktop.
        field = art.crop((pad + sp(13), pad + sp(8), pad + w - sp(45), pad + h - sp(8)))
        assert field.getcolors() == [(field.width * field.height, ImageColor.getrgb(EDITOR_FILL) + (255,))]
        assert art.getpixel((0, 0))[3] == 0
        assert art.getpixel((pad + w//2, pad)) != field.getpixel((0, 0))
