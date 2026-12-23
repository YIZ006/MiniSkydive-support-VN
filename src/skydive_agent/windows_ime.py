"""Inline Vietnamese composition for the Windows Tk editor.

The native IME owns conversion and committed text. Only replace its white
composition popup, which uses a different font from the dark Tk text widget.
"""
from __future__ import annotations

import ctypes as ct
from ctypes import wintypes as wt
import sys
import unicodedata


def composition_text(imm, hwnd):
    context = imm.ImmGetContext(hwnd)
    if not context:
        return None
    try:
        flag = 8  # GCS_COMPSTR
        size = imm.ImmGetCompositionStringW(context, flag, None, 0)
        if size < 0 or size > 65536:
            return None
        buf = ct.create_string_buffer(size + 2)
        n = imm.ImmGetCompositionStringW(context, flag, buf, size + 2)
        if n < 0 or n > size or n % 2:
            return None
        return unicodedata.normalize("NFC", buf.raw[:n].decode("utf-16-le", "replace"))
    finally:
        imm.ImmReleaseContext(hwnd, context)


class VietnameseIME:
    def __init__(self, editor):
        self.pending = ""
        self.active = False
        if sys.platform != "win32":
            return
        try:
            self._attach(editor.winfo_id())
        except (AttributeError, OSError):
            pass  # Native composition remains available on older systems.

    def _attach(self, hwnd):
        # Tk routes WM_IME_* to the editor Toplevel's inner HWND.
        user = ct.WinDLL("user32")
        imm = ct.WinDLL("imm32")
        com = ct.WinDLL("comctl32")
        ptr, uint, sint = ct.c_void_p, ct.c_size_t, ct.c_ssize_t
        proc = ct.WINFUNCTYPE(sint, ptr, wt.UINT, uint, sint, uint, uint)
        com.SetWindowSubclass.argtypes = [ptr, proc, uint, uint]
        com.RemoveWindowSubclass.argtypes = [ptr, proc, uint]
        com.DefSubclassProc.argtypes = [ptr, wt.UINT, uint, sint]
        com.DefSubclassProc.restype = sint
        imm.ImmGetContext.argtypes = [ptr]
        imm.ImmGetContext.restype = ptr
        imm.ImmReleaseContext.argtypes = [ptr, ptr]
        imm.ImmGetCompositionStringW.argtypes = [ptr, wt.DWORD, ptr, wt.DWORD]
        imm.ImmNotifyIME.argtypes = [ptr, wt.DWORD, wt.DWORD, wt.DWORD]
        self._imm, self._hwnd = imm, hwnd

        @proc
        def handle(h, msg, wp, lp, ident, ref):
            # Never call Tk from a native window callback. The existing
            # animation timer paints pending text on the UI thread.
            if msg == 0x10D:  # WM_IME_STARTCOMPOSITION
                self.active = user.GetKeyboardLayout(0) & 0xffff == 0x042A
                if self.active:
                    return 0
            elif msg == 0x10F and self.active:  # WM_IME_COMPOSITION
                if lp & 0x800:  # GCS_RESULTSTR: let Tk insert exactly once
                    self.pending = ""
                elif lp & 8:
                    text = composition_text(imm, h)
                    if text is not None:
                        self.pending = text
                        return 0
                elif lp == 0:
                    self.pending = ""
            elif msg in (0x10E, 0x08, 0x82):  # End, kill focus, destroy
                self.pending = ""
                self.active = False
                if msg == 0x82:
                    com.RemoveWindowSubclass(h, handle, ident)
            return com.DefSubclassProc(h, msg, wp, lp)

        self._callback = handle
        com.SetWindowSubclass(hwnd, handle, 1, 0)

    def complete(self):
        """Ask Windows to deliver the final word through its normal commit path."""
        context = self._imm.ImmGetContext(self._hwnd)
        if context:
            try:
                self._imm.ImmNotifyIME(context, 0x15, 1, 0)  # NI_COMPOSITIONSTR, CPS_COMPLETE
            finally:
                self._imm.ImmReleaseContext(self._hwnd, context)
