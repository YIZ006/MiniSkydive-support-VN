"""MiniSkydive Native Windows 10/11 Floating Companion & Click-Through Ink Overlay.

Zero Electron / zero heavy Qt dependency — runs directly on standard Python (`tkinter` + Win32 `ctypes` + `websockets` + `sounddevice`):
  - Full-screen click-through topmost overlay (`WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST`)
    for on-screen ink (`pen`, `marker`, `label`, `caption`, `clear`) with persistent annotations and transient captions
  - Draggable top-center floating companion (`Listening` / `Working` / `Paused`, Live Mic, Text bar, `Stop`)
  - Full `/v1/session` protocol client: 24 kHz live microphone streaming, change-gated screen streaming,
    on-demand `media.frame.request` (`fresh_frame`), and Win32 `SendInput` command execution
"""
from __future__ import annotations

import argparse
import asyncio
import ctypes
import io
import json
import os
import queue
import re
import struct
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from skydive_agent.actions.parser import parse_action_line
from skydive_agent.actions.windows_executor import (
    LiveFrameCache,
    WindowsExecutor,
    capture_windows_screen,
    enable_windows_dpi_awareness,
    get_windows_primary_bounds,
    is_windows_admin_or_high_integrity,
    map_windows_coords,
    relaunch_windows_as_admin,
)
from skydive_agent.api.skydive_session import resample_pcm16
from skydive_agent.types import ScreenFrame
from skydive_agent.windows_desktop import FrameGate, ScreenSource
from skydive_agent.windows_distribution import DIAGNOSTICS, compact as compact_calibration

MEDIA_HEADER = struct.Struct(">BdI")
_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_TRACE_UI = DIAGNOSTICS and os.getenv("MINISKYDIVE_UI_TRACE") == "1"
UIPI_NOTICE = (
    "Windows đã chặn thao tác vì cửa sổ này có quyền cao hơn Mini (UIPI). "
    "Bạn có thể tự thao tác trong cửa sổ đó."
)


def _trace_ui(event: str) -> None:
    if _TRACE_UI:
        print(f"[WIN-UI {time.monotonic():.3f}] {event}", flush=True)


_UNICODE_DASH_RE = re.compile(r"[\u2010-\u2015\u2212\ufe58\ufe63\uff0d]")
_NON_VISIBLE_ASCII_RE = re.compile(r"[^\x21-\x7e]+")


def _clean_ascii_field(raw: str) -> str:
    s = _UNICODE_DASH_RE.sub("-", raw or "").replace("：", ":").replace("／", "/").strip()
    return _NON_VISIBLE_ASCII_RE.sub("", s)


def _detect_dpi_scale(root: Any) -> float:
    """Detect active Windows monitor DPI scale factor (e.g. 1.0, 1.25, 1.5, 1.75, 2.0)."""
    if sys.platform == "win32" and hasattr(root, "tk"):
        user = ctypes.windll.user32
        if hasattr(user,"GetDpiForWindow"):
            dpi = user.GetDpiForWindow(ctypes.c_void_p(root.winfo_id()))
            if dpi:
                return dpi / 96.
    try:
        fpix = getattr(root, "winfo_fpixels", None)
        if callable(fpix):
            dpi = float(fpix("1i"))
            if dpi > 40.0:
                return max(1.0, min(3.0, dpi / 96.0))
    except Exception:
        pass
    if sys.platform == "win32":
        try:
            get_dpi = getattr(ctypes.windll.user32, "GetDpiForSystem", None)  # type: ignore[attr-defined]
            if callable(get_dpi):
                dpi = float(get_dpi())
                if dpi > 40.0:
                    return max(1.0, min(3.0, dpi / 96.0))
        except Exception:
            pass
    return 1.0


def _ensure_loopback_no_proxy() -> None:
    for key in ("NO_PROXY", "no_proxy"):
        cur = os.environ.get(key, "")
        items = [x.strip() for x in cur.split(",") if x.strip()]
        changed = False
        for host in ("127.0.0.1", "localhost", "::1"):
            if host not in items:
                items.append(host)
                changed = True
        if changed:
            os.environ[key] = ",".join(items)


_STANDALONE = False
_ACTIVE_CALIBRATION = None


def _win_settings_path() -> Path:
    if trial_settings := os.environ.get("MINISKYDIVE_TRIAL_SETTINGS"):
        return Path(trial_settings)
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / "MiniSkydive"
    else:
        base = Path.home() / ".config" / "miniskydive"
    return base / "settings.json"


def _load_saved_win_settings() -> dict[str, Any]:
    if _STANDALONE:
        from skydive_agent.windows_setup import load_profile, settings
        return settings(load_profile())
    p = _win_settings_path()
    try:
        if p.is_file():
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def _save_win_settings(data: dict[str, Any]) -> None:
    if _STANDALONE:
        from skydive_agent.windows_setup import load_profile, save_profile, update_settings
        profile = load_profile()
        if not profile:
            raise ValueError('Không đọc được hồ sơ Mini. Chưa lưu thay đổi.')
        save_profile(update_settings(profile, data))
        return
    # Refuse to overwrite an unreadable profile. Merge only changed fields.
    import tempfile
    p = _win_settings_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    existing = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    if not isinstance(existing, dict):
        raise ValueError("Tệp cài đặt không hợp lệ. Chưa ghi thay đổi.")
    existing.update({k: v for k, v in data.items() if v is not None})
    with tempfile.NamedTemporaryFile(dir=p.parent, delete=False) as tmp:
        temp = Path(tmp.name)
    try:
        temp.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, p)
    finally:
        temp.unlink(missing_ok=True)


def _capture_live(cache: LiveFrameCache, max_edge: int, quality: int, seq: int,
                  previous: bytes | None, gray: np.ndarray | None) -> tuple[ScreenFrame, np.ndarray]:
    """Keep JPEG decoding and thumbnail work off the websocket event loop."""
    frame = capture_windows_screen(max_edge=max_edge, jpeg_quality=quality, seq=seq,
                                   live_cache=cache)
    if gray is None or previous is not frame.jpeg_bytes:
        with Image.open(io.BytesIO(frame.jpeg_bytes)) as im:
            gray = np.asarray(im.convert("L").resize((64, 36)), dtype=np.int16)
    return frame, gray


def _compute_masked_screen_diff(prev_gray: np.ndarray | None, gray: np.ndarray) -> float:
    """Compute screen-change ratio while masking out the bottom taskbar & floating bar zone."""
    if prev_gray is None or prev_gray.shape != gray.shape:
        return 1.0
    h, w = gray.shape
    mask = np.ones((h, w), dtype=bool)
    # Mask bottom taskbar strip (bottom ~8%) and bottom-center MiniSkydive floating bar zone
    taskbar_y = max(1, int(h * 0.92))
    bar_y = max(1, int(h * 0.76))
    bar_x0 = int(w * 0.20)
    bar_x1 = int(w * 0.80)
    mask[taskbar_y:, :] = False
    mask[bar_y:, bar_x0:bar_x1] = False
    changed = (np.abs(gray - prev_gray) >= 14) & mask
    valid = int(np.sum(mask))
    return float(np.sum(changed)) / float(max(1, valid))

INK_PALETTE: dict[str, str] = {
    "coral": "#FF685C",
    "amber": "#FFB547",
    "gold": "#F5C451",
    "sky": "#38BDF8",
    "cyan": "#22D3EE",
    "mint": "#34D399",
    "emerald": "#10B981",
    "green": "#22C55E",
    "rose": "#F472B6",
    "pink": "#EC4899",
    "red": "#EF4444",
    "violet": "#A78BFA",
    "purple": "#9333EA",
    "blue": "#3B82F6",
    "orange": "#FB923C",
    "yellow": "#FACC15",
    "white": "#FFFFFF",
    "ink": "#162235",
    "black": "#111827",
    "gray": "#94A3B8",
    "grey": "#94A3B8",
    "brown": "#92400E",
}

TRANSPARENT_KEY = "#010203"


def _resolve_hex_color(name: str | None, default: str = "#FF685C") -> str:
    if not name:
        return default
    s = name.strip()
    if re.fullmatch(r"#[0-9a-fA-F]{6}", s):
        return s
    if s.lower() in INK_PALETTE:
        return INK_PALETTE[s.lower()]
    from PIL import ImageColor
    try:
        return "#%02x%02x%02x" % ImageColor.getrgb(s)
    except (ValueError, TypeError):
        return default


def _make_win32_click_through(hwnd: int) -> None:
    """Apply `WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE` + colorkey + capture exclusion."""
    if sys.platform != "win32" or not hwnd:
        return
    GWL_EXSTYLE = -20
    WS_EX_LAYERED = 0x00080000
    WS_EX_TRANSPARENT = 0x00000020
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_NOACTIVATE = 0x08000000
    LWA_COLORKEY = 0x00000001
    WDA_EXCLUDEFROMCAPTURE = 0x00000011
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    user32.SetWindowLongW(
        hwnd,
        GWL_EXSTYLE,
        style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
    )
    # Reinforce BGR colorkey for TRANSPARENT_KEY="#010203" -> 0x00030201
    if hasattr(user32, "SetLayeredWindowAttributes"):
        try:
            user32.SetLayeredWindowAttributes(hwnd, 0x00030201, 255, LWA_COLORKEY)
        except Exception:
            pass
    # Exclude HUD ink & Virtual AI Cursor from screen capture on Win10 2004+ / Win11 so VLM never sees its own cursor badge
    if hasattr(user32, "SetWindowDisplayAffinity"):
        try:
            user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)
        except Exception:
            pass


class _XRectangle(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_short),
        ("y", ctypes.c_short),
        ("width", ctypes.c_ushort),
        ("height", ctypes.c_ushort),
    ]


def _collect_x11_window_chain(x11: Any, dpy: int, win_id: int) -> list[int]:
    x11.XQueryTree.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.POINTER(ctypes.c_ulong),
        ctypes.POINTER(ctypes.c_ulong),
        ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)),
        ctypes.POINTER(ctypes.c_uint),
    ]
    x11.XQueryTree.restype = ctypes.c_int
    x11.XFree.argtypes = [ctypes.c_void_p]
    chain = [int(win_id)]
    cur = int(win_id)
    for _ in range(6):
        root_w = ctypes.c_ulong(0)
        parent_w = ctypes.c_ulong(0)
        children_p = ctypes.POINTER(ctypes.c_ulong)()
        nchildren = ctypes.c_uint(0)
        if not x11.XQueryTree(dpy, cur, ctypes.byref(root_w), ctypes.byref(parent_w), ctypes.byref(children_p), ctypes.byref(nchildren)):
            break
        if children_p:
            x11.XFree(children_p)
        pw = int(parent_w.value)
        rw = int(root_w.value)
        if not pw or pw == rw or pw in chain:
            break
        chain.append(pw)
        cur = pw
    return chain


_X11_ERR_HANDLER_TYPE = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
_NOOP_X11_ERR_HANDLER = _X11_ERR_HANDLER_TYPE(lambda _dpy, _ev: 0)


def _sync_x11_overlay_shape(win_id: int, bboxes: list[tuple[int, int, int, int]]) -> None:
    """On X11 desktop simulations (Xvfb / WSLg), cut out `TRANSPARENT_KEY` and make input click-through via XShape."""
    if sys.platform == "win32" or not win_id:
        return
    try:
        x11 = ctypes.cdll.LoadLibrary("libX11.so.6")
        xext = ctypes.cdll.LoadLibrary("libXext.so.6")
        x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        x11.XFlush.argtypes = [ctypes.c_void_p]
        xext.XShapeCombineRectangles.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.POINTER(_XRectangle),
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
        ]
        x11.XSetErrorHandler.argtypes = [ctypes.c_void_p]
        x11.XSetErrorHandler.restype = ctypes.c_void_p
        x11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        dpy = x11.XOpenDisplay(None)
        if not dpy:
            return
        prev_h = x11.XSetErrorHandler(ctypes.cast(_NOOP_X11_ERR_HANDLER, ctypes.c_void_p))
        try:
            targets = _collect_x11_window_chain(x11, dpy, int(win_id))
            rects: list[_XRectangle] = []
            for x0, y0, x1, y1 in bboxes:
                rx = max(0, int(x0) - 3)
                ry = max(0, int(y0) - 3)
                rw = max(1, int(x1 - x0) + 6)
                rh = max(1, int(y1 - y0) + 6)
                rects.append(_XRectangle(rx, ry, rw, rh))
            arr = (_XRectangle * len(rects))(*rects) if rects else None
            for target_xid in targets:
                # ShapeInput (2) = empty -> 100% click-through on X11 (matches Win32 WS_EX_TRANSPARENT)
                xext.XShapeCombineRectangles(dpy, target_xid, 2, 0, 0, None, 0, 0, 0)
                # ShapeBounding (0) = union of active canvas item bounding boxes
                if arr is not None:
                    xext.XShapeCombineRectangles(dpy, target_xid, 0, 0, 0, arr, len(rects), 0, 0)
                else:
                    xext.XShapeCombineRectangles(dpy, target_xid, 0, 0, 0, None, 0, 0, 0)
            x11.XSync(dpy, 0)
        finally:
            x11.XSetErrorHandler(prev_h)
            x11.XCloseDisplay(dpy)
    except Exception:
        pass


class MiniSkydiveWindowsClient:
    def __init__(
        self,
        ws_url: str,
        *,
        max_edge: int = 1280,
        tk_module: Any = None,
        owns_backend: bool = False,
        virtual_cursor: bool = True,
    ) -> None:
        enable_windows_dpi_awareness()
        if tk_module is None:
            import tkinter as tk_mod

            self.tk = tk_mod
        else:
            self.tk = tk_module
        self.ws_url = ws_url
        self.ai_route = None
        self.max_edge = max_edge
        self.jpeg_quality = 58
        self.calibration = _ACTIVE_CALIBRATION
        from skydive_agent.windows_adaptive import from_record
        self.timing = from_record(self.calibration)
        self.last_stop = 0.
        self.owns_backend = bool(owns_backend)
        saved_init = _load_saved_win_settings()
        self.start_compact = bool(saved_init.get("start_compact", False))
        self.quick_key = None
        self.preferred_key = saved_init.get("quick_key") or "Ctrl+Alt+Space"
        self.virtual_cursor_enabled = bool(saved_init.get("virtual_cursor", virtual_cursor))
        self.session_id: str = ""
        self.ui_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._last_request = ""
        self._pending_request = ""
        self._restore_after_drop = False
        self.out_queue: asyncio.Queue[tuple[str, Any]] | None = None
        self.net_loop: asyncio.AbstractEventLoop | None = None
        self._live_state_event: asyncio.Event | None = None
        self.stop_flag = threading.Event()

        self.live_on = True
        self.task_active = False
        self.status_label = "Connecting"
        self.executor = WindowsExecutor(coord_space="pixel")
        self.executor.separate_mouse = bool(saved_init.get("separate_mouse", True))

        _, _, self.screen_w, self.screen_h = get_windows_primary_bounds()
        self.root = self.tk.Tk()
        self.root.title("MiniSkydive")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.configure(bg="#111622")
        self.dpi_scale = _detect_dpi_scale(self.root)

        self._drag_origin = (0, 0)
        self.companion = None
        if sys.platform == "win32" and hasattr(self.root, "tk"):
            from skydive_agent.windows_companion import FloatingCompanion
            from skydive_agent.windows_login import brand

            brand(self.root)
            self.companion = FloatingCompanion(self, TRANSPARENT_KEY)
            self.entry = self.companion.entry
            if self.start_compact:
                self.companion.collapse()
            self.root.protocol("WM_DELETE_WINDOW", self._quit_app)
            if _TRACE_UI:
                # Make a borderless diagnostic session discoverable in Alt+Tab.
                self.root.title("MiniSkydive (UI trace)")
                self.root.update_idletasks()
                user = ctypes.windll.user32
                hwnd = user.GetParent(self.root.winfo_id())
                style = user.GetWindowLongW(hwnd, -20)
                user.SetWindowLongW(hwnd, -20, (style & ~0x80) | 0x40000)
        else:
            # Basic widgets remain available to X11 and headless console clients.
            self._build_floating_bar()
            self._layout_floating_bar()
        self._build_overlay_window()
        self.glass = None
        if self.companion:
            from skydive_agent.windows_annotations import Glass
            self.glass = Glass(self, _resolve_hex_color)

        self._ink_items: list[tuple[list[int], float]] = []
        self._caption_expiry: float = 0.0
        self._caption_ids: list[int] = []
        self._cursor_item_ids: list[int] = []
        self._cursor_pos: tuple[float, float] = (self.screen_w * 0.5, self.screen_h * 0.5)
        self._cursor_target: tuple[float, float] = self._cursor_pos
        self._cursor_verb: str = "move"
        self._cursor_expiry: float = 0.0

    def _sp(self, px: int) -> int:
        return max(1, int(round(px * self.dpi_scale)))

    def _layout_floating_bar(self) -> None:
        self.root.update_idletasks()
        req_w = int(getattr(self.bar_frame, "winfo_reqwidth", lambda: 0)() or 0)
        req_h = int(getattr(self.bar_frame, "winfo_reqheight", lambda: 0)() or 0)
        max_w = max(360, self.screen_w - self._sp(32))
        bar_w = min(max_w, max(self._sp(660), req_w + self._sp(180)))
        bar_h = max(self._sp(54), req_h + self._sp(8))
        bx = max(16, (self.screen_w - bar_w) // 2)
        by = max(32, self.screen_h - bar_h - self._sp(64))
        self.root.geometry(f"{bar_w}x{bar_h}+{bx}+{by}")

    def _build_floating_bar(self) -> None:
        tk = self.tk
        sp = self._sp
        bar = tk.Frame(self.root, bg="#111622", highlightthickness=1, highlightbackground="#2A3548")
        bar.pack(fill="both", expand=True)
        bar.bind("<ButtonPress-1>", self._on_drag_start)
        bar.bind("<B1-Motion>", self._on_drag_move)
        self.bar_frame = bar

        self.dot_lbl = tk.Label(bar, text="●", fg="#34D399", bg="#111622", font=("Segoe UI", 12, "bold"))
        self.dot_lbl.pack(side="left", padx=(sp(12), sp(4)))
        self.dot_lbl.bind("<ButtonPress-1>", self._on_drag_start)
        self.dot_lbl.bind("<B1-Motion>", self._on_drag_move)

        self.state_lbl = tk.Label(bar, text="LISTENING", fg="#E2E8F0", bg="#111622", font=("Segoe UI", 9, "bold"), width=11, anchor="w")
        self.state_lbl.pack(side="left", padx=(0, sp(6)))
        self.state_lbl.bind("<ButtonPress-1>", self._on_drag_start)
        self.state_lbl.bind("<B1-Motion>", self._on_drag_move)

        # Pack right-side controls outside-in so left-to-right visual order is:
        #   [● LISTENING] [entry] [■ Stop] [🎙 Mic ON] [⚙] [✕]
        self.clear_btn = tk.Button(
            bar,
            text="✕",
            command=self._quit_app,
            bg="#1E293B",
            fg="#FDA4AF",
            activebackground="#334155",
            relief="flat",
            font=("Segoe UI", 9, "bold"),
            padx=sp(8),
        )
        self.clear_btn.pack(side="right", padx=(sp(4), sp(12)), pady=sp(9))

        self.settings_btn = tk.Button(
            bar,
            text="⚙",
            command=self._open_settings_dialog,
            bg="#1E293B",
            fg="#E2E8F0",
            activebackground="#334155",
            relief="flat",
            font=("Segoe UI", 10),
            padx=sp(8),
        )
        self.settings_btn.pack(side="right", padx=(sp(4), sp(2)), pady=sp(9))

        self.mic_btn = tk.Button(
            bar,
            text="🎙 Mic ON",
            command=self._toggle_mic,
            bg="#1D4ED8",
            fg="#FFFFFF",
            activebackground="#2563EB",
            relief="flat",
            font=("Segoe UI", 9, "bold"),
            padx=sp(9),
        )
        self.mic_btn.pack(side="right", padx=(sp(6), sp(2)), pady=sp(9))

        self.stop_btn = tk.Button(
            bar,
            text="■ Stop",
            command=self._on_stop_clicked,
            bg="#EF4444",
            fg="#FFFFFF",
            activebackground="#DC2626",
            relief="flat",
            font=("Segoe UI", 9, "bold"),
            padx=sp(8),
        )

        self.entry = tk.Entry(
            bar,
            bg="#1B2335",
            fg="#F8FAFC",
            insertbackground="#38BDF8",
            relief="flat",
            font=("Segoe UI", 10),
        )
        self.entry.pack(side="left", fill="x", expand=True, padx=sp(6), pady=sp(10), ipady=sp(4))
        self.entry.insert(0, "")
        self.entry.bind("<Return>", self._on_submit_text)
        self.entry.bind("<Escape>", lambda _e: self._on_stop_clicked())

    def _refresh_overlay_platform_mask(self) -> None:
        ov = getattr(self, "overlay_win", None)
        if ov is None:
            return
        if sys.platform == "win32":
            hwnd = ctypes.windll.user32.GetParent(ov.winfo_id()) or ov.winfo_id()  # type: ignore[attr-defined]
            _make_win32_click_through(hwnd)
        elif ov.winfo_id():
            find_all = getattr(self.canvas, "find_all", None)
            bboxes: list[tuple[int, int, int, int]] = []
            if callable(find_all):
                for cid in find_all():
                    bb = self.canvas.bbox(cid)
                    if bb and len(bb) == 4:
                        bboxes.append((int(bb[0]), int(bb[1]), int(bb[2]), int(bb[3])))
            _sync_x11_overlay_shape(int(ov.winfo_id()), bboxes)

    def _build_overlay_window(self) -> None:
        tk = self.tk
        ov = tk.Toplevel(self.root)
        ov.overrideredirect(True)
        ov.attributes("-topmost", True)
        ov.geometry(f"{self.screen_w}x{self.screen_h}+0+0")
        ov.configure(bg=TRANSPARENT_KEY)
        if sys.platform == "win32":
            ov.wm_attributes("-transparentcolor", TRANSPARENT_KEY)
        self.canvas = tk.Canvas(ov, width=self.screen_w, height=self.screen_h, bg=TRANSPARENT_KEY, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        ov.update_idletasks()
        self.overlay_win = ov
        self._refresh_overlay_platform_mask()
        if callable(getattr(self.root, "after", None)):
            self.root.after(80, self._refresh_overlay_platform_mask)

    def _on_drag_start(self, event: Any) -> None:
        self._drag_origin = (event.x_root - self.root.winfo_x(), event.y_root - self.root.winfo_y())

    def _on_drag_move(self, event: Any) -> None:
        nx = event.x_root - self._drag_origin[0]
        ny = event.y_root - self._drag_origin[1]
        self.root.geometry(f"+{nx}+{ny}")

    def _post_net(self, kind: str, payload: Any) -> bool:
        loop, out_queue = self.net_loop, self.out_queue
        if loop is None or out_queue is None or loop.is_closed():
            return False
        try:
            # Bind to this connection's queue, never to a future connection.
            loop.call_soon_threadsafe(out_queue.put_nowait, (kind, payload))
        except RuntimeError:
            return False
        return True

    def _remember_request(self, text):
        self._pending_request = self._last_request = text

    def _recall_request(self, automatic=False):
        text = self._pending_request if automatic else self._last_request
        if not text:
            return
        ui = self.companion
        if self.entry.get() or (ui and ui.ime.pending):
            self._show_caption("Đã giữ bản nháp. Xóa nội dung trước khi gọi lại yêu cầu.")
            return
        self.entry.insert(0, text)
        if ui:
            ui._modified()
            if not automatic:
                ui.edit()
        if automatic:
            self._show_caption("Đã kết nối lại. Kiểm tra yêu cầu và tiến độ trước khi nhấn Enter.")

    def _connection_ready(self):
        if self._restore_after_drop:
            self._restore_after_drop = False
            if self._pending_request:
                self._recall_request(automatic=True)
                self._pending_request = ""
            else:
                self._show_caption("Đã kết nối lại. Nhấn Enter để gửi nếu còn bản nháp.")

    def _on_submit_text(self, _event: Any = None) -> bool:
        txt = self.entry.get().strip()
        if not txt:
            return False
        if self._post_net("json", {"type": "input.text.append", "data": {"text": txt}}):
            self._remember_request(txt)
            self.entry.delete(0, "end")
            return True
        self._show_caption("Chưa gửi. Mini đang kết nối lại và giữ nguyên nội dung.")
        return False

    def _on_stop_clicked(self) -> None:
        self.last_stop = time.monotonic()
        self._pending_request = ""
        self.clear_ink(transient_only=True)
        if getattr(self,"glass",None):
            self.glass.expire_transient()
        if self._post_net("json", {"type": "computer.input.nack", "data": {"scope": "user"}}):
            _trace_ui("stop requested")
        else:
            self._show_caption("Disconnected. Stop could not be confirmed.")

    def _wake_live_event(self) -> None:
        ev = self._live_state_event
        loop = self.net_loop
        if ev is not None and loop is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(ev.set)
            except Exception:
                pass

    def _apply_status_badge(self, lbl: str) -> None:
        if self.status_label != lbl:
            _trace_ui(f"status={lbl} live={self.live_on}")
        self.status_label = lbl
        low = lbl.lower()
        is_work = low in ("working", "action", "thinking", "planning", "search", "tool", "understanding")
        if self.companion:
            if is_work and getattr(self, "glass", None) and self.glass.plane:
                self.glass.switch("view")
            self.task_active = is_work or (self.task_active and low in ("hearing","listening"))
            self.companion.refresh()
            return
        self.state_lbl.configure(text=lbl.upper()[:12])
        if is_work:
            dot_col = "#38BDF8"
        elif low in ("offline", "reconnecting"):
            dot_col = "#EF4444"
        elif low in ("paused", "idle"):
            dot_col = "#94A3B8"
        else:
            dot_col = "#34D399"
        self.dot_lbl.configure(fg=dot_col)
        if is_work and not self.task_active:
            self.task_active = True
            self.stop_btn.pack(side="right", before=self.entry, padx=(self._sp(4), self._sp(2)), pady=self._sp(9))
        elif not is_work and self.task_active:
            self.task_active = False
            self.stop_btn.pack_forget()

    def _apply_live_state(self, on: bool, *, status_hint: str | None = None) -> None:
        self.live_on = bool(on)
        if self.companion:
            if self.status_label.lower() in ("offline", "connecting", "reconnecting"):
                status_hint = None
            self.companion.refresh()
        else:
            self.mic_btn.configure(
                text="🎙 Mic ON" if self.live_on else "🔇 Mic OFF",
                bg="#1D4ED8" if self.live_on else "#334155",
            )
        if status_hint and not self.task_active:
            self._apply_status_badge(status_hint)
        self._wake_live_event()

    def _toggle_mic(self) -> None:
        if _STANDALONE and not self.live_on:
            profile = _load_saved_win_settings()
            if profile.get("asr_mode", "deepgram") == "deepgram" and not profile.get("asr_api_key"):
                self._open_settings_dialog("voice")
                if not _load_saved_win_settings().get("asr_api_key"):
                    self._show_caption("Cần khóa Deepgram để bật mic. Bạn vẫn có thể gõ lệnh.")
                    return
        new_on = not self.live_on
        self._apply_live_state(new_on, status_hint="Listening" if new_on else "Paused")
        self._post_net("json", {"type": "live.start" if new_on else "live.stop", "data": {}})

    def _request_owned_backend_shutdown(self) -> bool:
        if not self.owns_backend:
            return False
        http_base = self._http_base()
        body = json.dumps({"exclude_session": self.session_id}).encode("utf-8")
        req = urllib.request.Request(
            f"{http_base}/v1/shutdown",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with _NO_PROXY_OPENER.open(req, timeout=1.2) as resp:
                return int(getattr(resp, "status", 200)) == 200
        except Exception as exc:
            print(f"[WIN-QUIT] Backend shutdown notice: {exc}", flush=True)
            return False

    def _quit_app(self) -> None:
        self.stop_flag.set()
        self._wake_live_event()
        self._request_owned_backend_shutdown()
        self.root.destroy()

    def _http_base(self) -> str:
        base = self.ws_url.replace("wss://", "https://").replace("ws://", "http://")
        return base.split("/v1/")[0].rstrip("/")

    def _push_settings_to_backend(self, payload: dict[str, Any], device_target: str | None) -> tuple[bool, str]:
        http_base = self._http_base()
        try:
            req1 = urllib.request.Request(
                f"{http_base}/v1/config",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            _NO_PROXY_OPENER.open(req1, timeout=3.0).read()
            if not device_target:
                return True, ""
            req2 = urllib.request.Request(
                f"{http_base}/v1/device",
                data=json.dumps({"device_target": device_target}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            _NO_PROXY_OPENER.open(req2, timeout=3.0).read()
            return True, ""
        except Exception as exc:
            err_msg = f"Saved locally, but local runtime is offline ({http_base}): {exc}"
            print(f"[WIN-SETTINGS] {err_msg}", flush=True)
            self.ui_queue.put(("status", "Offline"))
            self.ui_queue.put(("say", "Đã lưu trên máy. Mở lại MiniSkydive để áp dụng khi dịch vụ kết nối lại."))
            return False, "Đã lưu trên máy. Chưa kết nối được dịch vụ cục bộ (offline)."

    def _read_settings(self):
        http_base = self._http_base()
        cfg_data: dict[str, Any] = {}
        dev_data: dict[str, Any] = {}
        backend_reachable = False
        try:
            with _NO_PROXY_OPENER.open(f"{http_base}/v1/config", timeout=2.0) as r:
                cfg_data = json.loads(r.read())
            with _NO_PROXY_OPENER.open(f"{http_base}/v1/device", timeout=2.0) as r:
                dev_data = json.loads(r.read())
            backend_reachable = True
        except Exception:
            saved_fallback = _load_saved_win_settings()
            cfg_data = {
                "capture": {"max_edge": saved_fallback.get("capture_max_edge", self.max_edge),
                            "jpeg_quality": saved_fallback.get("capture_jpeg_quality", self.jpeg_quality)},
                "ai_route": getattr(self, "ai_route", None),
                "url": saved_fallback.get("url", ""),
                "model": saved_fallback.get("model", ""),
                "llm": {"dialect": saved_fallback.get("dialect", "deepseek")},
                "asr": {"mode": saved_fallback.get("asr_mode", "local")},
            }
            dev_data = {"configured_target": saved_fallback.get("device_target", "windows")}

        if _STANDALONE:
            from skydive_agent.windows_setup import load_profile, PROVIDERS
            profile = load_profile()
            cfg_data["saved_names"] = [name for name in PROVIDERS if profile.get(name)]
        return cfg_data, dev_data, backend_reachable

    def _open_settings_dialog(self, page=None) -> None:
        tk = self.tk
        if not hasattr(self.root, "tk"):
            self._populate_settings(tk.Toplevel(self.root), *self._read_settings())
            return
        prior = getattr(self, "_settings_window", None)
        if prior is not None and prior.winfo_exists():
            if page and hasattr(prior, "show_page"):
                prior.show_page(page)
            prior.deiconify()
            prior.lift()
            return
        self._settings_window = win = tk.Toplevel(self.root)
        from skydive_agent.windows_login import brand
        brand(win)
        win.title("MiniSkydive · Cài đặt")
        win.configure(bg="#FFFFFF")
        win.attributes("-topmost", True)
        loading = tk.Label(win, text="Đang tải cài đặt…", fg="#111111", bg="#FFFFFF",
                           font=("Segoe UI", -round(14 * getattr(self, "dpi_scale", 1.0))), padx=48, pady=24)
        loading.pack()
        result = queue.SimpleQueue()

        def load():
            try:
                result.put(self._read_settings())
            except Exception:
                result.put(({}, {}, False))

        def poll():
            if not win.winfo_exists():
                return
            try:
                data = result.get_nowait()
            except queue.Empty:
                win.after(30, poll)
                return
            loading.destroy()
            self._populate_settings(win, *data)
            if page:
                win.show_page(page)

        threading.Thread(target=load, daemon=True, name="load-settings").start()
        win.after(20, poll)

    def _populate_settings(self, win, cfg_data, dev_data, backend_reachable) -> None:
        from skydive_agent.windows_provider_dialog import show_settings
        show_settings(self, win, cfg_data, dev_data, backend_reachable, _STANDALONE)

    def _save_changes(self, changes, keys, remove):
        from skydive_agent.windows_provider_dialog import persist_changes
        changes = dict(changes)
        login = changes.pop("launch_login", None)
        requested = changes.get("quick_key")
        candidate = None
        if requested is not None:
            from skydive_agent.windows_quick import QuickKey
            if not self.quick_key or self.quick_key.name != requested:
                candidate = QuickKey.reserve(self.ui_queue, requested)
        try:
            payload = (persist_changes(changes, keys, remove, _STANDALONE, _save_win_settings)
                       if changes or keys or remove else {})
            if requested is not None:
                if candidate:
                    if self.stop_flag.is_set():
                        return True, ""
                    previous = self.quick_key
                    self.quick_key = candidate
                    candidate.active = True
                    candidate = None
                    if previous:
                        previous.close()
                self.preferred_key = requested
                self.ui_queue.put(("quick.changed", requested))
        finally:
            if candidate:
                candidate.close()
        if "start_compact" in changes:
            self.start_compact = changes["start_compact"]
        if login is not None:
            from skydive_agent.windows_login import configure
            configure(_STANDALONE, login)
        if not payload and not changes.get("device_target") and not keys and not remove:
            return True, ""
        ok, message = self._push_settings_to_backend(payload, changes.get("device_target"))
        if ok:
            self._sync_runtime_config_from_backend()
        return ok, message

    def _open_calibration(self, win):
        from skydive_agent.windows_compatibility import show
        show(win, self.calibration, _load_saved_win_settings, _save_win_settings,
             timing=getattr(self, 'timing', None), restore=_restore_calibration)

    def _restart_admin(self, win):
        if relaunch_windows_as_admin():
            win.destroy()
            self._quit_app()
            return True
        return False

    def clear_ink(self, *, transient_only=False) -> None:
        if not transient_only and getattr(self, "glass", None):
            self.glass.command({"shape": "clear"})
        self.canvas.delete("all")
        self._ink_items.clear()
        if self.companion:
            self.companion.clear_caption()
        self._caption_ids.clear()
        self._caption_expiry = 0.0
        self._cursor_item_ids.clear()
        if self.companion:
            self.companion.pointer_surface.hide()
        self._cursor_expiry = 0.0

    def _clear_virtual_cursor(self) -> None:
        if self._cursor_item_ids:
            old_set = set(self._cursor_item_ids)
            for cid in self._cursor_item_ids:
                self.canvas.delete(cid)
            self._ink_items = [(ids, exp) for ids, exp in self._ink_items if not old_set.intersection(ids)]
            self._cursor_item_ids.clear()
        if self.companion:
            self.companion.pointer_surface.hide()
        self._cursor_expiry = 0.0

    def _move_virtual_cursor(self, px: int, py: int, verb: str = "move") -> None:
        if not self.virtual_cursor_enabled:
            return
        tx = float(max(0, min(self.screen_w - 1, int(px))))
        ty = float(max(0, min(self.screen_h - 1, int(py))))
        if self.companion:
            # cursor.move and computer.commands describe the same action.
            # Keep the original trajectory when their pixel rounding differs.
            if (self._cursor_expiry > time.monotonic() and self._cursor_verb == verb
                    and abs(tx-self._cursor_target[0]) <= 1 and abs(ty-self._cursor_target[1]) <= 1):
                self._cursor_expiry = time.monotonic() + 5.0
                return
            self._cursor_start = self._cursor_pos
            self._cursor_since = time.monotonic()
            self._cursor_frames = 0
            self.overlay_win.lift()
            _trace_ui(f"pointer start verb={verb} target={tx:.0f},{ty:.0f}")
            dx, dy = tx - self._cursor_pos[0], ty - self._cursor_pos[1]
            self._cursor_duration = min(.60, .16 + (dx*dx + dy*dy)**.5 / self._sp(3300))
        self._cursor_target = (tx, ty)
        self._cursor_verb = verb
        self._cursor_expiry = time.monotonic() + 5.0
        self._render_virtual_cursor_step()

    def _render_virtual_cursor_step(self) -> None:
        if not self.virtual_cursor_enabled or self._cursor_expiry <= 0.0:
            return
        cx, cy = self._cursor_pos
        tx, ty = self._cursor_target
        if self.companion:
            # Move only the image on the click-through overlay. No system cursor calls.
            t = min(1., (time.monotonic() - self._cursor_since) / self._cursor_duration)
            ease = t*t*(3.0-2.0*t)
            sx, sy = self._cursor_start
            x, y = (tx, ty) if t >= 1 else (sx + (tx - sx)*ease, sy + (ty - sy)*ease)
            self._cursor_pos = (x, y)
            self.companion.draw_pointer(round(x), round(y))
            self._cursor_frames += 1
            if _TRACE_UI and (x, y) == (tx, ty):
                _trace_ui(f"pointer arrived frames={self._cursor_frames} "
                          f"at={x:.0f},{y:.0f}")
            return
        nx = cx + (tx - cx) * 0.45
        ny = cy + (ty - cy) * 0.45
        if abs(tx - nx) < 1.0 and abs(ty - ny) < 1.0:
            nx, ny = tx, ty
        self._cursor_pos = (nx, ny)
        ix, iy = int(round(nx)), int(round(ny))

        if self._cursor_item_ids:
            old_set = set(self._cursor_item_ids)
            for cid in self._cursor_item_ids:
                self.canvas.delete(cid)
            self._ink_items = [(ids, exp) for ids, exp in self._ink_items if not old_set.intersection(ids)]
            self._cursor_item_ids.clear()

        is_click = self._cursor_verb in ("click", "double_click", "right_click", "drag")
        col = "#22D3EE" if is_click else "#38BDF8"
        # Vector pointer chevron + shaft using `create_line` + `"AI"` callout badge
        l1 = self.canvas.create_line(ix, iy, ix + 5, iy + 16, fill=col, width=3)
        l2 = self.canvas.create_line(ix, iy, ix + 15, iy + 6, fill=col, width=3)
        l3 = self.canvas.create_line(ix, iy, ix + 13, iy + 13, fill=col, width=2)
        tid = self.canvas.create_text(ix + 16, iy + 14, text="AI", fill="#FFFFFF", font=("Segoe UI", 8, "bold"), anchor="nw")
        bbox = self.canvas.bbox(tid) or (ix + 16, iy + 14, ix + 34, iy + 28)
        rid = self.canvas.create_rectangle(
            bbox[0] - 5, bbox[1] - 2, bbox[2] + 5, bbox[3] + 2,
            fill="#0284C7" if not is_click else "#0EA5E9",
            outline=col,
            width=1,
        )
        self.canvas.tag_lower(rid, tid)
        ids = [l1, l2, l3, rid, tid]
        self._cursor_item_ids = ids
        self._ink_items.append((ids, self._cursor_expiry))

    def _show_caption(self, text: str, ttl_ms: int = 6500) -> None:
        for cid in self._caption_ids:
            self.canvas.delete(cid)
        self._caption_ids.clear()
        if not text.strip():
            return
        if self.companion:
            self.companion.caption(text,ttl_ms/1000.)
            return
        cx = self.screen_w // 2
        cy = self.screen_h - 148
        tid = self.canvas.create_text(
            cx,
            cy,
            text=text.strip(),
            fill="#F8FAFC",
            font=("Segoe UI", 13, "bold"),
            width=min(760, self.screen_w - 120),
            justify="center",
        )
        bbox = self.canvas.bbox(tid) or (cx - 160, cy - 20, cx + 160, cy + 20)
        pad_x, pad_y = 20, 11
        rid = self.canvas.create_rectangle(
            bbox[0] - pad_x,
            bbox[1] - pad_y,
            bbox[2] + pad_x,
            bbox[3] + pad_y,
            fill="#0F172A",
            outline="#38BDF8",
            width=1,
        )
        self.canvas.tag_lower(rid, tid)
        self._caption_ids = [rid, tid]
        self._caption_expiry = time.monotonic() + max(2.0, min(20.0, ttl_ms / 1000.0))

    def _apply_ink(self, data: dict[str, Any]) -> bool | None:
        shape = str(data.get("shape", "")).lower()
        if getattr(self, "glass", None) and shape != "caption":
            if shape == "pen" and data.get("outline_goal"):
                from skydive_agent.actions.windows_dialogs import align_notepad
                data = align_notepad(data, self.screen_w, self.screen_h)
            applied = self.glass.command(data)
            if shape == "clear" and not data.get("display") and not (data.get("params") or {}).get("display"):
                self.clear_ink(transient_only=True)
            return applied
        if shape == "clear":
            self.clear_ink()
            return
        params = data.get("params") or {}
        raw_ttl = int(data.get("ttl_ms") or 10_000)
        eff_ttl_s = min(20.0, max(2.0, (raw_ttl if raw_ttl > 0 else 10_000) / 1000.0))
        expiry = time.monotonic() + eff_ttl_s

        if shape == "caption":
            self._show_caption(str(params.get("text", "")), int(eff_ttl_s * 1000))
            return

        color = _resolve_hex_color(data.get("color"), "#FFB547" if shape == "marker" else "#FF685C")
        fw = float(params.get("frame_w") or self.screen_w)
        fh = float(params.get("frame_h") or self.screen_h)

        if shape == "label":
            txt = str(params.get("text", "")).strip()
            if not txt:
                return
            nx = params.get("nx")
            ny = params.get("ny")
            if nx is not None and ny is not None:
                lx, ly = int(float(nx) * self.screen_w), int(float(ny) * self.screen_h)
            else:
                lx = int(float(params.get("x", 0)) / max(1.0, fw) * self.screen_w)
                ly = int(float(params.get("y", 0)) / max(1.0, fh) * self.screen_h)
            tid = self.canvas.create_text(lx, ly, text=txt, fill="#FFFFFF", font=("Segoe UI", 12, "bold"), anchor="nw")
            bbox = self.canvas.bbox(tid) or (lx, ly, lx + 80, ly + 24)
            rid = self.canvas.create_rectangle(
                bbox[0] - 10, bbox[1] - 5, bbox[2] + 10, bbox[3] + 5, fill="#111827", outline=color, width=2
            )
            self.canvas.tag_lower(rid, tid)
            self._extend_and_record([rid, tid], expiry)
            return

        npts = params.get("norm_points") or []
        pts: list[int] = []
        if npts:
            for pair in npts:
                if len(pair) >= 2:
                    pts.extend((int(float(pair[0]) * self.screen_w), int(float(pair[1]) * self.screen_h)))
        else:
            for pair in params.get("points") or []:
                if len(pair) >= 2:
                    pts.extend((
                        int(float(pair[0]) / max(1.0, fw) * self.screen_w),
                        int(float(pair[1]) / max(1.0, fh) * self.screen_h),
                    ))
        if len(pts) >= 4:
            width = max(2, int(round(float(params.get("width") or (22 if shape == "marker" else 5)))))
            lid = self.canvas.create_line(*pts, fill=color, width=width, capstyle="round", joinstyle="round", smooth=True)
            self._extend_and_record([lid], expiry)

    def _extend_and_record(self, ids: list[int], expiry: float) -> None:
        self._ink_items = [(old_ids, max(old_exp, expiry)) for old_ids, old_exp in self._ink_items]
        self._ink_items.append((ids, expiry))

    def _ui_tick(self) -> None:
        now = time.monotonic()
        if getattr(self, "glass", None) and self.glass.plane:
            if ctypes.windll.user32.GetAsyncKeyState(27) & 0x8000:
                self.glass.switch("view")
        # Drain incoming events from network thread
        while True:
            try:
                kind, payload = self.ui_queue.get_nowait()
            except queue.Empty:
                break
            if kind == "quick.ready":
                self.companion.shortcut = payload
                self.companion.welcome_today()
                if not payload:
                    self._show_caption("Chưa có phím gọi Mini. Chọn phím khác trong Cài đặt → Giao diện.")
                elif payload != self.preferred_key:
                    self._show_caption(f"Phím đã chọn không khả dụng. Tạm dùng {payload} để gọi Mini.")
            elif kind == "tray.toggle":
                self.companion.toggle()
            elif kind == "tray.settings":
                self._open_settings_dialog()
            elif kind == "quick.changed":
                self.companion.shortcut = payload
            elif kind == "quick.toggle":
                if payload is not self.quick_key:
                    continue
                dialog = getattr(self, "_settings_window", None)
                record = getattr(dialog, "record_shortcut", None)
                if record and dialog.winfo_exists() and record(self.companion.shortcut):
                    continue
                self.companion.toggle()
            elif kind == "disconnected":
                if not self._restore_after_drop and self.companion:
                    self._show_caption("Mất kết nối với dịch vụ Mini. Đang kết nối lại…")
                self._restore_after_drop = True
            elif kind == "connected":
                self._connection_ready()
            elif kind == "physical_stop":
                self._pending_request = ""
            elif kind == "finished":
                if self.companion and payload in ("paused", "max_steps"):
                    reason = ("Mini đã tạm dừng." if payload == "paused" else "Đã đến giới hạn số bước.")
                    self.companion.notes.add(reason + " Kiểm tra tiến độ trước khi yêu cầu tiếp tục.", False)
                self._pending_request = ""
                self.task_active = False
                if self.companion:
                    self.companion.refresh()
            elif kind == "status":
                self._apply_status_badge(str(payload))
            elif kind == "live_state":
                if isinstance(payload, dict):
                    self._apply_live_state(bool(payload.get("on", False)), status_hint=payload.get("status_hint"))
                else:
                    self._apply_live_state(bool(payload), status_hint="Listening" if payload else "Paused")
            elif kind.startswith("local."):
                from skydive_agent.windows_picker import update_picker
                update_picker(self, kind, payload)
            elif kind == "ink":
                applied = self._apply_ink(payload)
                if payload.get("ink_id"):
                    self._post_net("json",{"type":"computer.command.results","data":{"results":[
                        {"cmd_id":payload["ink_id"],"ok":bool(applied)}]}})
            elif kind == "transcript":
                text, final = payload
                if final:
                    self._remember_request(text)
                if self.companion:
                    self.companion.caption(text,partial=not final,transcript=True)
                else:
                    self._show_caption(text)
            elif kind == "release":
                from skydive_agent.windows_updates import report
                report(self, payload)
            elif kind == "say":
                text, density, near = payload if isinstance(payload, tuple) else (payload, None, None)
                if self.companion:
                    self.companion.notes.add(str(text), density=density, near=near)
                else:
                    self._show_caption(str(text), 7000)
            elif kind == "cursor":
                self._move_virtual_cursor(int(payload[0]), int(payload[1]), str(payload[2]))

        # Auto-expire on-screen drawings, virtual cursor & captions
        if self._ink_items:
            keep: list[tuple[list[int], float]] = []
            cursor_set = set(self._cursor_item_ids)
            for ids, exp in self._ink_items:
                if now >= exp:
                    for cid in ids:
                        self.canvas.delete(cid)
                    if cursor_set and cursor_set.intersection(ids):
                        self._cursor_item_ids.clear()
                        self._cursor_expiry = 0.0
                else:
                    keep.append((ids, exp))
            self._ink_items = keep

        if self._cursor_expiry and now < self._cursor_expiry:
            cx, cy = self._cursor_pos
            tx, ty = self._cursor_target
            if (cx, cy) != (tx, ty):
                self._render_virtual_cursor_step()
        elif self._cursor_expiry and now >= self._cursor_expiry:
            self._clear_virtual_cursor()

        if self._caption_ids and now >= self._caption_expiry:
            for cid in self._caption_ids:
                self.canvas.delete(cid)
            self._caption_ids.clear()

        if sys.platform != "win32":
            self._refresh_overlay_platform_mask()

        if not self.stop_flag.is_set():
            moving = self._cursor_expiry and self._cursor_pos != self._cursor_target
            self.root.after(15 if moving else 40, self._ui_tick)

    def _hydrate_saved_settings_to_backend(self) -> None:
        saved = _load_saved_win_settings()
        if not saved:
            return
        http_base = self._http_base()
        cfg_payload: dict[str, Any] = {}
        if saved.get("dialect"):
            cfg_payload["dialect"] = str(saved["dialect"])
        if saved.get("url"):
            cfg_payload["url"] = _clean_ascii_field(str(saved["url"]))
        if saved.get("model"):
            cfg_payload["model"] = _clean_ascii_field(str(saved["model"]))
        if saved.get("token") or (_STANDALONE and "token" in saved):
            cfg_payload["token"] = _clean_ascii_field(str(saved["token"]))
        if "separate_mouse" in saved:
            cfg_payload["separate_mouse"] = bool(saved["separate_mouse"])
        if "virtual_cursor" in saved:
            cfg_payload["virtual_cursor"] = bool(saved["virtual_cursor"])
        asr_sec: dict[str, Any] = {}
        if saved.get("asr_mode"):
            asr_sec["mode"] = str(saved["asr_mode"])
        if saved.get("asr_api_key") or (_STANDALONE and "asr_api_key" in saved):
            asr_sec["api_key"] = _clean_ascii_field(str(saved["asr_api_key"]))
        if asr_sec:
            cfg_payload["asr"] = asr_sec
        cap_sec: dict[str, Any] = {}
        if saved.get("capture_max_edge") is not None:
            cap_sec["max_edge"] = saved["capture_max_edge"]
        if saved.get("capture_jpeg_quality") is not None:
            cap_sec["jpeg_quality"] = saved["capture_jpeg_quality"]
        if cap_sec:
            cfg_payload["capture"] = cap_sec
        try:
            if cfg_payload:
                req1 = urllib.request.Request(
                    f"{http_base}/v1/config",
                    data=json.dumps(cfg_payload).encode(),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                _NO_PROXY_OPENER.open(req1, timeout=3.0).read()
            if saved.get("device_target"):
                req2 = urllib.request.Request(
                    f"{http_base}/v1/device",
                    data=json.dumps({"device_target": str(saved["device_target"])}).encode(),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                _NO_PROXY_OPENER.open(req2, timeout=3.0).read()
        except Exception as exc:
            print(f"[WIN-SETTINGS] Startup hydrate warning: {exc}", flush=True)

    def _sync_runtime_config_from_backend(self) -> None:
        """Apply `/v1/config` runtime settings (`virtual_cursor`, `capture.max_edge` / `capture.jpeg_quality`)."""
        http_base = self._http_base()
        try:
            with _NO_PROXY_OPENER.open(f"{http_base}/v1/config", timeout=2.0) as r:
                cfg = json.loads(r.read())
        except Exception as exc:
            print(f"[WIN-CONFIG] config sync skipped: {exc}", flush=True)
            return
        if not isinstance(cfg, dict):
            return
        self.ai_route = cfg.get("ai_route")
        if isinstance(cfg.get("separate_mouse"), bool):
            self.executor.separate_mouse = cfg["separate_mouse"]
        if isinstance(cfg.get("virtual_cursor"), bool):
            self.virtual_cursor_enabled = bool(cfg["virtual_cursor"])
        cap = cfg.get("capture")
        if not isinstance(cap, dict):
            return
        try:
            if cap.get("max_edge") is not None:
                self.max_edge = max(640, min(3840, int(cap["max_edge"])))
        except (TypeError, ValueError):
            pass
        try:
            if cap.get("jpeg_quality") is not None:
                self.jpeg_quality = max(30, min(95, int(cap["jpeg_quality"])))
        except (TypeError, ValueError):
            pass

    def _start_escape_monitor(self, outgoing):
        # The synthetic Esc timestamp belongs to WindowsExecutor in THIS
        # process. A separate server polling VK_ESCAPE cannot see it.
        if sys.platform != "win32":
            return None
        from skydive_agent.actions.esc_monitor import GlobalEscMonitor

        def pressed(double):
            if outgoing is self.out_queue and not self.stop_flag.is_set():
                self.last_stop = time.monotonic()
                if hasattr(self, "ui_queue"):
                    self.ui_queue.put(("physical_stop", None))
                outgoing.put_nowait(("json", {"type": "input.physical_esc", "data": {"double": double}}))

        monitor = GlobalEscMonitor(asyncio.get_running_loop(), pressed)
        return monitor if monitor.start() else None

    async def _network_main(self) -> None:
        import websockets

        _ensure_loopback_no_proxy()
        self.net_loop = asyncio.get_running_loop()
        delay = 1.5
        self._live_state_event = asyncio.Event()
        seq = 0
        t0 = time.monotonic()

        while not self.stop_flag.is_set():
            escape_monitor = None
            try:
                await asyncio.to_thread(self._hydrate_saved_settings_to_backend)
                await asyncio.to_thread(self._sync_runtime_config_from_backend)
                async with websockets.connect(self.ws_url, max_size=24 * 1024 * 1024,
                                              open_timeout=5, close_timeout=2,
                                              ping_interval=8, ping_timeout=8) as ws:
                    out_queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
                    escape_monitor = self._start_escape_monitor(out_queue)
                    capabilities = ["fresh_frame", "virtual_cursor", "local_picker"]
                    from skydive_agent import windows_calibration as calibration
                    from skydive_agent.windows_click_guard import ClickGuard, GUARDED, foreground
                    if getattr(self, 'calibration', None) is not None:
                        capabilities.append('verified_pointer')
                        if calibration.locked():
                            capabilities.append('pointer_locked')
                    if self.companion is not None:
                        capabilities.append("windows_feedback")
                    if escape_monitor is not None:
                        capabilities.append("physical_esc")
                    await ws.send(json.dumps({
                        "type": "session.create",
                        "id": "win_init",
                        "ts": 0.0,
                        "data": {
                            "client": "MiniSkydive-Windows/0.1",
                            "mode": "drive",
                            "modes": ["drive", "dry-run"],
                            "drive_consent": True,
                            "live": bool(self.live_on),
                            "capabilities": capabilities,
                            "displays": [
                                {"id": i+1, "width_pt": round(d.width/d.scale), "height_pt": round(d.height/d.scale),
                                 "scale": d.scale, "origin": [d.left, d.top]}
                                for i, d in enumerate(self.glass.book.displays)
                            ] if getattr(self, "glass", None) else [{
                                "id": 1,
                                "width_pt": self.screen_w,
                                "height_pt": self.screen_h,
                                "scale": 1.0,
                                "origin": [0, 0],
                            }],
                        },
                    }))
                    if self.live_on:
                        await ws.send(json.dumps({"type": "live.start", "id": "win_live", "ts": 0.0, "data": {}}))
                    else:
                        await ws.send(json.dumps({"type": "live.stop", "id": "win_live_stop", "ts": 0.0, "data": {}}))
                    # Don't accept commands until the backend confirms a new session.
                    ready = asyncio.Event()

                    async def watch_session():
                        try:
                            await asyncio.wait_for(ready.wait(), 8)
                        except asyncio.TimeoutError:
                            await ws.close(code=1011, reason="session handshake timeout")

                    latest_sent_frame: dict[str, ScreenFrame | None] = {"frame": None}

                    async def sender_loop() -> None:
                        while not self.stop_flag.is_set():
                            kind, payload = await out_queue.get()
                            if kind == "json":
                                await ws.send(json.dumps(payload))
                            elif kind == "bytes":
                                await ws.send(payload)

                    desktop = ScreenSource()
                    timing = getattr(self, 'timing', None)
                    gate = FrameGate()
                    guard = None
                    if getattr(self, 'calibration', None) is not None:
                        if self.calibration.get('backend') != 'dxgi':
                            desktop.enabled = False

                        def check_frame():
                            # Local-only verification: no packet, no history entry, no AI call.
                            feed = desktop.feed
                            if feed:
                                fresh = feed.frame(self.max_edge, self.jpeg_quality, 0, after=time.perf_counter())
                                if fresh:
                                    return fresh[0]
                            return capture_windows_screen(max_edge=self.max_edge, jpeg_quality=self.jpeg_quality)

                        guard = ClickGuard(check_frame, self.calibration.get('mode', 'standard'),
                                           self.stop_flag.is_set, lambda: self.last_stop)
                        self.executor.click_guard = guard

                    async def screen_loop() -> None:
                        nonlocal seq
                        cache = LiveFrameCache()
                        previous = thumb = None
                        last_contact = 0.
                        while not self.stop_flag.is_set():
                            feed = desktop.maintain(self.live_on or self.task_active)
                            if not self.live_on and latest_sent_frame["frame"] is not None:
                                # Typed tasks can pull fresh frames without passive uploads.
                                cache.snapshot = previous = thumb = None
                                gate.reset()
                                await asyncio.sleep(.1)
                                continue
                            await asyncio.sleep(.04 if feed else .24)
                            live = self.live_on
                            if not live and latest_sent_frame["frame"] is not None:
                                continue
                            before = seq
                            window = foreground() if guard else None
                            now = time.monotonic()
                            try:
                                if feed:
                                    gray, checked = feed.preview()
                                    if gray is None or time.perf_counter()-checked > .2:
                                        continue
                                    if not gate.select(gray, now):
                                        if now-last_contact >= 1.4:
                                            # Keep the backend's fallback capture asleep without
                                            # sending a duplicate JPEG or triggering inference.
                                            await ws.send(json.dumps({"type": "media.frame.keepalive", "data": {}}))
                                            last_contact = now
                                        continue
                                    result = await asyncio.to_thread(
                                        feed.frame, self.max_edge, self.jpeg_quality, seq+1)
                                    if result is None:
                                        continue
                                    frame, gray = result
                                else:
                                    frame, thumb = await asyncio.to_thread(
                                        _capture_live, cache, self.max_edge, self.jpeg_quality,
                                        seq + 1, previous, thumb,
                                    )
                                    previous, gray = frame.jpeg_bytes, thumb
                            except (OSError, RuntimeError, ValueError):
                                continue
                            # Never let an older passive encode replace a post-action request.
                            if seq != before or live != self.live_on:
                                continue
                            now = time.monotonic()
                            ratio = _compute_masked_screen_diff(gate.sent, gray) if live else 0.
                            if not feed and gate.sent is not None and ratio < .005 and now-last_contact < 2.:
                                continue
                            gate.mark(gray, now)
                            last_contact = now
                            seq += 1
                            latest_sent_frame["frame"] = frame
                            if guard:
                                guard.remember(seq, frame, window)
                            pkt = MEDIA_HEADER.pack(1, now - t0, seq) + frame.jpeg_bytes
                            await ws.send(pkt)
                            await ws.send(json.dumps({
                                "type": "media.frame.meta",
                                "data": {
                                    "seq": seq,
                                    "display": 1,
                                    "width": frame.width,
                                    "height": frame.height,
                                    "change_ratio": round(ratio, 4),
                                },
                            }))

                    async def mic_loop() -> None:
                        try:
                            import sounddevice as sd
                        except ImportError:
                            return
                        loop = asyncio.get_running_loop()
                        aud_seq = 0
                        # Probe compatible Windows WASAPI / DirectSound sample rates cleanly (24kHz -> device default -> 48k -> 44.1k -> 16k)
                        candidate_rates: list[int] = [24000]
                        try:
                            dev_info = sd.query_devices(kind="input")
                            if isinstance(dev_info, dict) and dev_info.get("default_samplerate"):
                                dr = int(round(float(dev_info["default_samplerate"])))
                                if dr > 0 and dr not in candidate_rates:
                                    candidate_rates.append(dr)
                        except Exception:
                            pass
                        for r_fallback in (48000, 44100, 16000):
                            if r_fallback not in candidate_rates:
                                candidate_rates.append(r_fallback)

                        warned_unavailable = False
                        while not self.stop_flag.is_set():
                            # Release OS microphone stream completely whenever Live is OFF / paused
                            if not self.live_on:
                                assert self._live_state_event is not None
                                self._live_state_event.clear()
                                if not self.live_on and not self.stop_flag.is_set():
                                    try:
                                        await asyncio.wait_for(self._live_state_event.wait(), timeout=0.5)
                                    except TimeoutError:
                                        pass
                                continue

                            audio_q: asyncio.Queue[bytes] = asyncio.Queue(maxsize=48)

                            def enqueue(data, target=audio_q):
                                if not self.live_on or target is not audio_q or self.stop_flag.is_set():
                                    return
                                if target.full():
                                    target.get_nowait()
                                target.put_nowait(data)

                            def cb(indata: Any, _frames: int, _time_info: Any, _status: Any,
                                   deliver=enqueue) -> None:
                                if self.live_on and not self.stop_flag.is_set():
                                    data = bytes(indata)
                                    try:
                                        loop.call_soon_threadsafe(deliver, data)
                                    except Exception:
                                        pass

                            opened_rate: int | None = None
                            last_exc: Exception | None = None
                            for rate_try in candidate_rates:
                                if not self.live_on or self.stop_flag.is_set():
                                    break
                                try:
                                    blk = max(256, int(round(rate_try * 0.02)))
                                    with sd.RawInputStream(samplerate=rate_try, blocksize=blk, channels=1, dtype="int16", callback=cb):
                                        opened_rate = rate_try
                                        warned_unavailable = False
                                        while self.live_on and not self.stop_flag.is_set():
                                            try:
                                                pcm = await asyncio.wait_for(audio_q.get(), timeout=0.12)
                                            except TimeoutError:
                                                continue
                                            if not self.live_on:
                                                break
                                            if opened_rate != 24000:
                                                pcm = resample_pcm16(pcm, opened_rate, 24000)
                                            aud_seq += 1
                                            pkt = MEDIA_HEADER.pack(2, time.monotonic() - t0, aud_seq) + pcm
                                            await ws.send(pkt)
                                    break
                                except asyncio.CancelledError:
                                    raise
                                except Exception as exc:
                                    last_exc = exc
                            if opened_rate is None and self.live_on and not self.stop_flag.is_set():
                                if not warned_unavailable:
                                    warned_unavailable = True
                                    print(f"[WIN-AUDIO] Microphone stream unavailable: {last_exc}", flush=True)
                                    self.ui_queue.put(("say", "Microphone unavailable — check Windows Privacy → Microphone settings."))
                                await asyncio.sleep(2.0)

                    tasks = [
                        asyncio.create_task(sender_loop()),
                        asyncio.create_task(watch_session()),
                        asyncio.create_task(screen_loop()),
                        asyncio.create_task(mic_loop()),
                    ]
                    try:
                        async for raw in ws:
                            if not isinstance(raw, str):
                                continue
                            msg = json.loads(raw)
                            etype = msg.get("type", "")
                            d = msg.get("data") or {}
                            if etype == "session.created":
                                self.session_id = str(d.get("session") or "")
                                ready.set()
                                delay = 1.5
                                self.out_queue = out_queue
                                self.ui_queue.put(("status", "Listening" if self.live_on else "Paused"))
                                self.ui_queue.put(("connected", None))
                            elif etype in ("local.results", "local.progress", "local.dismiss"):
                                self.ui_queue.put((etype, d))
                            elif etype == "task.outcome":
                                self.ui_queue.put(("finished", d.get("outcome")))
                                _trace_ui(f"backend outcome={d.get('outcome')} reason={d.get('reason')}")
                            elif etype == "live.state":
                                on_val = bool(d.get("on", False))
                                _trace_ui(f"backend live={on_val}")
                                self.live_on = on_val
                                if self._live_state_event is not None:
                                    self._live_state_event.set()
                                self.ui_queue.put(("live_state", {"on": on_val, "status_hint": "Listening" if on_val else "Paused"}))
                            elif etype == "computer.label.updated":
                                lbl = d.get("detail") or d.get("label") or ("Listening" if self.live_on else "Paused")
                                if not self.live_on and str(lbl).lower() in ("idle", "listening"):
                                    lbl = "Paused"
                                self.ui_queue.put(("status", lbl))
                            elif etype == "live.activity":
                                if d.get("active"):
                                    self.ui_queue.put(("status", "Hearing"))
                            elif etype == "live.transcript":
                                t_txt = str(d.get("text") or "").strip()
                                if t_txt:
                                    self.ui_queue.put(("transcript", (t_txt, bool(d.get("final", True)))))
                            elif etype == "ink.draw":
                                self.ui_queue.put(("ink", d))
                            elif etype == "say":
                                from skydive_agent.note_position import occupancy
                                density = await asyncio.to_thread(occupancy, latest_sent_frame["frame"])
                                self.ui_queue.put(("say", (d.get("text", ""), density, d.get("near"))))
                            elif etype == "cursor.move":
                                nx_val = d.get("nx")
                                ny_val = d.get("ny")
                                if isinstance(nx_val, (int, float)) and isinstance(ny_val, (int, float)):
                                    cx = round(float(nx_val) * (self.screen_w - 1))
                                    cy = round(float(ny_val) * (self.screen_h - 1))
                                    self.ui_queue.put(("cursor", (cx, cy, str(d.get("verb") or "move"))))
                            elif etype == "error":
                                err_msg = str(d.get("message") or "").strip()
                                if err_msg:
                                    self.ui_queue.put(("say", err_msg[:180]))
                            elif etype == "media.frame.request":
                                req_id = d.get("request_id", "")
                                try:
                                    if timing and (remaining := timing.remaining()):
                                        await asyncio.sleep(remaining)
                                    window = foreground() if guard else None
                                    requested = time.perf_counter()
                                    feed = desktop.maintain(self.live_on or self.task_active)
                                    result = None
                                    if feed:
                                        try:
                                            result = await asyncio.to_thread(
                                                feed.frame, self.max_edge, self.jpeg_quality,
                                                seq+1, after=requested)
                                        except (OSError, RuntimeError, ValueError):
                                            pass
                                    if result is None:
                                        fresh = await asyncio.to_thread(
                                            capture_windows_screen, max_edge=self.max_edge,
                                            jpeg_quality=self.jpeg_quality, seq=seq+1)
                                    else:
                                        fresh, gray = result
                                        if self.live_on:
                                            gate.mark(gray, time.monotonic())
                                    if timing:
                                        timing.capture((time.perf_counter()-requested)*1000)
                                    # The passive capture loop can also publish during the await.
                                    seq += 1
                                    latest_sent_frame["frame"] = fresh
                                    if guard:
                                        guard.remember(seq, fresh, window)
                                    await ws.send(MEDIA_HEADER.pack(1, time.monotonic() - t0, seq) + fresh.jpeg_bytes)
                                    await ws.send(json.dumps({
                                        "type": "media.frame.result",
                                        "data": {"request_id": req_id, "ok": True, "seq": seq},
                                    }))
                                except Exception:
                                    await ws.send(json.dumps({
                                        "type": "media.frame.result",
                                        "data": {"request_id": req_id, "ok": False},
                                    }))
                            elif etype == "computer.commands":
                                results = []
                                for item in d.get("cmds") or []:
                                    cid = item.get("cmd_id", "")
                                    line = str(item.get("line", ""))
                                    # Wire lines from SkydiveAppSession are translated into frame pixels
                                    wire_norm = line.strip()
                                    if wire_norm.startswith("double "):
                                        wire_norm = "double_click " + wire_norm[7:]
                                    elif wire_norm.startswith("click ") and wire_norm.endswith(" right"):
                                        wire_norm = "right_click " + wire_norm[6:-6].strip()
                                    parsed = parse_action_line(wire_norm)
                                    ok, err = True, None
                                    t_exec0 = time.perf_counter()
                                    if parsed is not None:
                                        tgt = item.get("target")
                                        f_ref = (guard.lookup(item.get('frame_seq')) if guard and parsed.verb in GUARDED
                                                 else latest_sent_frame['frame'])
                                        if tgt and f_ref and f_ref.width > 0:
                                            rx, ry = map_windows_coords(
                                                tgt.get("x", 0), tgt.get("y", 0), frame=f_ref,
                                                primary_bounds=(0, 0, self.screen_w, self.screen_h),
                                                coord_space="pixel",
                                            )
                                            self.ui_queue.put(("cursor", (rx, ry, parsed.verb)))
                                        timed = timing and timing.enabled and guard and parsed.verb in GUARDED
                                        if timed:
                                            from skydive_agent.windows_app_profiles import foreground_executable
                                            app_name = foreground_executable()
                                            guard.region_changed = False
                                        res = await self.executor.execute(parsed, f_ref)
                                        ok, err = res.ok, res.error
                                        if timed:
                                            timing.observe(app_name, sent=ok, changed=guard.region_changed)
                                        if not ok and err and "Windows UIPI" in str(err):
                                            self.ui_queue.put(("say", UIPI_NOTICE))
                                        elif not ok and guard and parsed.verb in GUARDED:
                                            self.ui_queue.put(('say', 'Mini đã dừng bấm. Kiểm tra cửa sổ và hiệu chuẩn màn hình.'))
                                    exec_ms = round((time.perf_counter() - t_exec0) * 1000.0, 1)
                                    results.append({"cmd_id": cid, "ok": ok, "error": err, "exec_ms": exec_ms, "at": time.time()})
                                await ws.send(json.dumps({"type": "computer.command.results", "data": {"results": results}}))
                    finally:
                        self.out_queue = None
                        for t in tasks:
                            t.cancel()
                        await asyncio.gather(*tasks, return_exceptions=True)
                        if guard:
                            self.executor.click_guard = None
                        await asyncio.to_thread(desktop.close)
            except Exception as exc:
                # Never log request bodies, URLs, or exception messages with credentials.
                print(f"[WIN-WS] reconnect: {type(exc).__name__}, code={getattr(exc, 'code', None)}", flush=True)
            finally:
                self.out_queue = None
                if escape_monitor is not None:
                    escape_monitor.stop()
            if not self.stop_flag.is_set():
                self.ui_queue.put(("local.dismiss", {}))
                self.ui_queue.put(("disconnected", None))
                self.ui_queue.put(("status", "Reconnecting"))
                await asyncio.sleep(delay)
                delay = min(8.0, delay * 2)

    def run(self) -> None:
        net_thread = threading.Thread(target=lambda: asyncio.run(self._network_main()), daemon=True)
        net_thread.start()
        self.root.after(40, self._ui_tick)
        tray = None
        if self.companion:
            from skydive_agent.windows_tray import TrayIcon
            tray = TrayIcon(self.companion.surface.owner, self.ui_queue)
            from skydive_agent.windows_updates import background
            from skydive_agent.windows_quick import DailyWelcome, QuickKey
            if _STANDALONE:
                from skydive_agent.windows_setup import data_dir
                marker = data_dir() / "welcome-day.txt"
            else:
                marker = _win_settings_path().with_suffix(".welcome-day.txt")
            self.companion.welcome = DailyWelcome(marker)
            self.quick_key = QuickKey(self.ui_queue, self.preferred_key)
            self.root.after(4500, lambda: background(self))
        try:
            self.root.mainloop()
        finally:
            self.stop_flag.set()
            if tray:
                tray.close()
            if self.quick_key:
                self.quick_key.close()


class _HeadlessTkStub:
    """Minimal UI stub used when a minimal Python distribution lacks `_tkinter` (falls back to Edge/Browser `--app` UI)."""

    class _Widget:
        def __init__(self, *_a: Any, **_kw: Any) -> None:
            self._text = str(_kw.get("text", ""))
            self.config_kwargs: dict[str, Any] = dict(_kw)

        def pack(self, *_a: Any, **_kw: Any) -> None: pass
        def pack_forget(self) -> None: pass
        def bind(self, *_a: Any, **_kw: Any) -> None: pass
        def configure(self, **_kw: Any) -> None:
            self.config_kwargs.update(_kw)
            if "text" in _kw:
                self._text = str(_kw["text"])
        def title(self, *_a: Any) -> None: pass
        def overrideredirect(self, *_a: Any) -> None: pass
        def attributes(self, *_a: Any) -> None: pass
        def wm_attributes(self, *_a: Any) -> None: pass
        def geometry(self, *_a: Any) -> None: pass
        def update_idletasks(self) -> None: pass
        def winfo_id(self) -> int: return 0
        def winfo_x(self) -> int: return 0
        def winfo_y(self) -> int: return 0
        def insert(self, *_a: Any) -> None: pass
        def get(self) -> str: return self._text
        def delete(self, *_a: Any) -> None: self._text = ""
        def create_text(self, *_a: Any, **_kw: Any) -> int: return 1
        def create_rectangle(self, *_a: Any, **_kw: Any) -> int: return 2
        def create_line(self, *_a: Any, **_kw: Any) -> int: return 3
        def create_oval(self, *_a: Any, **_kw: Any) -> int: return 4
        def bbox(self, *_a: Any) -> tuple[int, int, int, int]: return (0, 0, 100, 24)
        def tag_lower(self, *_a: Any) -> None: pass

    class StringVar:
        def __init__(self, value: str = "") -> None: self._v = value
        def get(self) -> str: return self._v
        def set(self, v: str) -> None: self._v = v

    class Tk(_Widget):
        def __init__(self) -> None:
            super().__init__()
            self._stopped = False

        def after(self, ms: int, fn: Any) -> None:
            if not self._stopped:
                t = threading.Timer(ms / 1000.0, fn)
                t.daemon = True
                t.start()

        def mainloop(self) -> None:
            while not self._stopped:
                time.sleep(0.2)

        def destroy(self) -> None:
            self._stopped = True

    Toplevel = Frame = Label = Entry = Button = Radiobutton = Canvas = _Widget


def _load_tk_or_fallback(http_console_url: str) -> Any:
    try:
        import tkinter as tk

        return tk, False
    except Exception as exc:
        print(f"[WIN-UI] tkinter unavailable ({exc}); opening Web Console at {http_console_url}", flush=True)
        try:
            webbrowser.open(http_console_url)
        except Exception:
            pass
        return _HeadlessTkStub, True


def _restore_calibration():
    """Restore one prior verified record only on the same physical display layout."""
    from skydive_agent import windows_calibration as calibration
    from skydive_agent.windows_setup import load_profile, save_profile, update_settings
    current = load_profile() if _STANDALONE else _load_saved_win_settings()
    previous = current.get('previous_calibration')
    if not isinstance(previous, dict) or not isinstance(previous.get('signature'), dict):
        return False
    spec = previous['signature']
    if not all(k in spec for k in ('edge','quality')):
        return False
    changes = dict(calibration.capture_settings(previous), recalibrate=False)
    if not calibration.valid_profile(previous, calibration.signature(changes)):
        return False
    if not DIAGNOSTICS:
        previous = compact_calibration(previous)
    if _STANDALONE:
        save_profile(dict(update_settings(current, changes), calibration=previous, previous_calibration={}))
    else:
        _save_win_settings(dict(changes, calibration=previous, previous_calibration={}))
    return True


def _prepare_calibration(force=False):
    global _ACTIVE_CALIBRATION
    from skydive_agent import windows_calibration as calibration
    from skydive_agent.windows_setup import load_profile, save_profile, update_settings
    enable_windows_dpi_awareness()
    profile = load_profile() if _STANDALONE else {}
    settings = profile.get('settings', {}) if _STANDALONE else _load_saved_win_settings()
    spec = calibration.signature(settings)
    record = profile.get('calibration') if _STANDALONE else settings.get('calibration')

    def store(result):
        nonlocal record
        changes = dict(calibration.capture_settings(result), recalibrate=False)
        previous = record if calibration.valid_profile(record, spec) else {}
        if not DIAGNOSTICS:
            result = compact_calibration(result)
            previous = compact_calibration(previous)
            if not calibration.valid_profile(result, result['signature']):
                raise ValueError('Không xác minh được hồ sơ đã rút gọn.')
        if _STANDALONE:
            current = load_profile()
            if not current or current != profile:
                raise ValueError('Hồ sơ đã thay đổi. Hãy mở lại Mini.')
            save_profile(dict(update_settings(current, changes), calibration=result, previous_calibration=previous))
        else:
            _save_win_settings(dict(changes, calibration=result, previous_calibration=previous))
        record = result

    if force or settings.get('recalibrate') or not calibration.valid_profile(record, spec):
        if not calibration.run(spec, store, profile):
            raise SystemExit
        if calibration.locked():
            _ACTIVE_CALIBRATION = {'backend': 'mss'}
            return
    calibration.arm(record['signature'])
    _ACTIVE_CALIBRATION = record


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
    ap = argparse.ArgumentParser(description="MiniSkydive Native Windows Companion")
    ap.add_argument("--url", default="ws://127.0.0.1:8790/v1/session")
    ap.add_argument("--max-edge", type=int, default=1280)
    ap.add_argument("--owns-backend", action="store_true", help="Shut down launcher-spawned local backend on Quit if no other sessions are active")
    ap.add_argument('--calibrate', action='store_true')
    ap.set_defaults(calibration_demo=False, vision_real=False, vision_abc=False, vision_preview=False, vision_test=False)
    if DIAGNOSTICS:
        modes = ap.add_mutually_exclusive_group()
        modes.add_argument('--calibration-demo', action='store_true')
        modes.add_argument('--vision-real', action='store_true', help='Review a still image or an opt-in window snapshot without executing actions')
        modes.add_argument('--vision-abc', action='store_true', help='Compare coordinates, marked identifiers and offline OCR on synthetic PNGs')
        modes.add_argument('--vision-preview', action='store_true', help='Offline PNG samples and local JSON replay')
        modes.add_argument('--vision-test', action='store_true', help='Opt-in sample-only AI diagnostics; no desktop session')
    args = ap.parse_args()
    if args.vision_real:
        from skydive_agent import windows_vision_review
        from skydive_agent.windows_setup import load_profile
        enable_windows_dpi_awareness()
        windows_vision_review.show(load_profile())
        return
    if args.vision_abc:
        from skydive_agent import windows_vision_lab
        from skydive_agent.windows_setup import load_profile
        enable_windows_dpi_awareness()
        windows_vision_lab.show(load_profile())
        return
    if args.vision_preview:
        from skydive_agent import windows_vision_preview
        enable_windows_dpi_awareness()
        windows_vision_preview.show()
        return
    if args.vision_test:
        from skydive_agent import windows_calibration as calibration
        from skydive_agent.windows_setup import load_profile
        enable_windows_dpi_awareness()
        calibration.run_vision_test(load_profile())
        return
    if args.calibration_demo:
        from skydive_agent import windows_calibration as calibration
        enable_windows_dpi_awareness()
        calibration.run(calibration.signature({}))
        return
    if sys.platform == 'win32' and not _STANDALONE:
        _prepare_calibration(args.calibrate)
    http_console = args.url.replace("wss://", "https://").replace("ws://", "http://").split("/v1/")[0] + "/console"
    tk_mod, _ = _load_tk_or_fallback(http_console)
    client = MiniSkydiveWindowsClient(
        args.url,
        max_edge=args.max_edge,
        tk_module=tk_mod,
        owns_backend=bool(args.owns_backend),
    )
    client.brain_pid = globals().get("_brain_pid")
    if os.getenv("MINISKYDIVE_START_MUTED") == "1":
        client._apply_live_state(False)
    client.run()


def _frozen_startup() -> None:
    """A double-click starts an owned local brain. Explicit --url stays client-only."""
    import multiprocessing
    import socket
    import subprocess

    multiprocessing.freeze_support()
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = sys.stdout
    global _STANDALONE, _brain_pid
    from skydive_agent.windows_setup import ORDER, data_dir, load_profile, serve, setup_dialog
    from skydive_agent.windows_start import wait_ready
    if len(sys.argv) == 3 and sys.argv[1] == "--local-brain":
        os.chdir(data_dir())
        serve(int(sys.argv[2]))
        raise SystemExit
    if len(sys.argv) > 1 and sys.argv[1:] not in (["--setup"], ["--calibrate"]):
        return
    _STANDALONE = True
    from skydive_agent.windows_updates import cleanup
    cleanup()
    profile = load_profile()
    force_calibration = sys.argv[1:] == ["--calibrate"]
    if force_calibration:
        sys.argv[:] = sys.argv[:1]
    if sys.argv[1:] == ["--setup"] or not any(profile.get(name) for name in ORDER):
        if not setup_dialog():
            raise SystemExit
        sys.argv[:] = sys.argv[:1]
    _prepare_calibration(force_calibration)
    os.chdir(data_dir())
    os.environ["MINISKYDIVE_START_MUTED"] = "1"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    brain = None
    try:
        brain = subprocess.Popen([sys.executable, "--local-brain", port], creationflags=subprocess.CREATE_NO_WINDOW)
        wait_ready(int(port), brain)
        _brain_pid = brain.pid
    except (OSError, RuntimeError) as exc:
        if brain is not None and brain.poll() is None:
            brain.terminate()
        message = f"Không thể kết nối dịch vụ cục bộ.\n{exc}\n\nHãy mở lại MiniSkydive VN từ menu Start."
        ctypes.windll.user32.MessageBoxW(None, message, "MiniSkydive VN", 16)
        raise SystemExit(1)
    sys.argv.extend(["--url", f"ws://127.0.0.1:{port}/v1/session", "--owns-backend"])


if __name__ == "__main__":
    if sys.platform == "win32" and "--local-brain" not in sys.argv:
        from skydive_agent.windows_login import identify_app
        identify_app()
    if getattr(sys, "frozen", False):
        _frozen_startup()
    main()
