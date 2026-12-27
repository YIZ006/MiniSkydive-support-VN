"""Multi-monitor enumeration, DPI/HDR/rotation/negative-coord checks, and 9/25/81 grid calibration."""
from __future__ import annotations

import ctypes as ct
from ctypes import wintypes as wt
import io
import math
import sys
from typing import Any

import numpy as np
from PIL import Image

from .actions.windows_executor import (
    enable_windows_dpi_awareness,
    get_windows_primary_bounds,
    map_windows_coords,
    normalize_to_win32_absolute,
)


class _MONITORINFOEXW(ct.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("rcMonitor", wt.RECT),
        ("rcWork", wt.RECT),
        ("dwFlags", wt.DWORD),
        ("szDevice", wt.WCHAR * 32),
    ]


class _DEVMODEW(ct.Structure):
    _fields_ = [
        ("dmDeviceName", wt.WCHAR * 32),
        ("dmSpecVersion", wt.WORD),
        ("dmDriverVersion", wt.WORD),
        ("dmSize", wt.WORD),
        ("dmDriverExtra", wt.WORD),
        ("dmFields", wt.DWORD),
        ("dmPositionX", wt.LONG),
        ("dmPositionY", wt.LONG),
        ("dmDisplayOrientation", wt.DWORD),
        ("dmDisplayFixedOutput", wt.DWORD),
        ("dmColor", ct.c_short),
        ("dmDuplex", ct.c_short),
        ("dmYResolution", ct.c_short),
        ("dmTTOption", ct.c_short),
        ("dmCollate", ct.c_short),
        ("dmFormName", wt.WCHAR * 32),
        ("dmLogPixels", wt.WORD),
        ("dmBitsPerPel", wt.DWORD),
        ("dmPelsWidth", wt.DWORD),
        ("dmPelsHeight", wt.DWORD),
        ("dmDisplayFlags", wt.DWORD),
        ("dmDisplayFrequency", wt.DWORD),
        ("dmICMMethod", wt.DWORD),
        ("dmICMIntent", wt.DWORD),
        ("dmMediaType", wt.DWORD),
        ("dmDitherType", wt.DWORD),
        ("dmReserved1", wt.DWORD),
        ("dmReserved2", wt.DWORD),
        ("dmPanningWidth", wt.DWORD),
        ("dmPanningHeight", wt.DWORD),
    ]


def _query_hdr_map() -> dict[str, bool]:
    """Best-effort read-only check of Windows Advanced Color / HDR per GDI device name."""
    if sys.platform != "win32":
        return {}
    try:
        u32 = ct.windll.user32
        if not all(hasattr(u32, fn) for fn in (
            "GetDisplayConfigBufferSizes", "QueryDisplayConfig", "DisplayConfigGetDeviceInfo",
        )):
            return {}

        class _LUID(ct.Structure):
            _fields_ = [("LowPart", wt.DWORD), ("HighPart", wt.LONG)]

        class _SRC_NAME(ct.Structure):
            _fields_ = [
                ("type", wt.DWORD),
                ("size", wt.UINT),
                ("adapterId", _LUID),
                ("id", wt.UINT),
                ("viewGdiDeviceName", wt.WCHAR * 32),
            ]

        class _ADV_COLOR(ct.Structure):
            _fields_ = [
                ("type", wt.DWORD),
                ("size", wt.UINT),
                ("adapterId", _LUID),
                ("id", wt.UINT),
                ("value", wt.DWORD),
                ("colorEncoding", wt.DWORD),
                ("bitsPerColorChannel", wt.UINT),
            ]

        # Windows SDK ABI for QDC_ONLY_ACTIVE_PATHS (not virtual mode aware):
        # DISPLAYCONFIG_PATH_INFO is 72 bytes: sourceInfo at 0 (LUID 8 + id 4 + modeInfoIdx 4 + status 4 = 20),
        # targetInfo starts at offset 20 (LUID 8 + id 4 ...).
        n_paths = wt.UINT(0)
        n_modes = wt.UINT(0)
        if u32.GetDisplayConfigBufferSizes(2, ct.byref(n_paths), ct.byref(n_modes)) != 0:  # QDC_ONLY_ACTIVE_PATHS=2
            return {}
        if n_paths.value <= 0 or n_paths.value > 64 or n_modes.value > 256:
            return {}
        paths_buf = (ct.c_ubyte * (n_paths.value * 72))()
        modes_buf = (ct.c_ubyte * (max(1, n_modes.value) * 64))()
        if u32.QueryDisplayConfig(2, ct.byref(n_paths), paths_buf, ct.byref(n_modes), modes_buf, None) != 0:
            return {}

        result: dict[str, bool] = {}
        raw = bytes(paths_buf)
        for i in range(n_paths.value):
            off = i * 72
            src_low = int.from_bytes(raw[off : off + 4], "little")
            src_high = int.from_bytes(raw[off + 4 : off + 8], "little", signed=True)
            src_id = int.from_bytes(raw[off + 8 : off + 12], "little")
            tgt_low = int.from_bytes(raw[off + 20 : off + 24], "little")
            tgt_high = int.from_bytes(raw[off + 24 : off + 28], "little", signed=True)
            tgt_id = int.from_bytes(raw[off + 28 : off + 32], "little")

            sname = _SRC_NAME(type=1, size=ct.sizeof(_SRC_NAME), adapterId=_LUID(src_low, src_high), id=src_id)
            if u32.DisplayConfigGetDeviceInfo(ct.byref(sname)) != 0:
                continue
            dev_name = (sname.viewGdiDeviceName or "").strip()
            if not dev_name:
                continue

            adv = _ADV_COLOR(type=9, size=ct.sizeof(_ADV_COLOR), adapterId=_LUID(tgt_low, tgt_high), id=tgt_id)
            if u32.DisplayConfigGetDeviceInfo(ct.byref(adv)) == 0:
                # bit 0 = advancedColorSupported, bit 1 = advancedColorEnabled
                result[dev_name] = bool(adv.value & 0x2)
        return result
    except (OSError, AttributeError, ValueError):
        return {}


def enumerate_monitors(*, details=True) -> list[dict[str, Any]]:
    """Return all active Windows monitors in physical pixels with DPI, orientation, Hz, and HDR flags."""
    if sys.platform != "win32":
        ox, oy, w, h = get_windows_primary_bounds()
        return [{
            "index": 0,
            "name": "DISPLAY1",
            "primary": True,
            "left": ox,
            "top": oy,
            "width": w,
            "height": h,
            "dpi": 96,
            "dpi_pct": 100,
            "refresh_hz": None,
            "orientation": "portrait" if h > w else "landscape",
            "hdr": None,
            "negative_coords": ox < 0 or oy < 0,
        }]

    enable_windows_dpi_awareness()
    u32 = ct.windll.user32
    hdr_map = _query_hdr_map() if details else {}
    found: list[dict[str, Any]] = []

    @ct.WINFUNCTYPE(wt.BOOL, wt.HANDLE, wt.HDC, ct.POINTER(wt.RECT), wt.LPARAM)
    def collect(handle, _hdc, _rect, _data):
        info = _MONITORINFOEXW()
        info.cbSize = ct.sizeof(_MONITORINFOEXW)
        if not u32.GetMonitorInfoW(wt.HANDLE(handle), ct.byref(info)):
            return True
        dx, dy = wt.UINT(96), wt.UINT(96)
        try:
            ct.windll.shcore.GetDpiForMonitor(wt.HANDLE(handle), 0, ct.byref(dx), ct.byref(dy))
        except (OSError, AttributeError):
            pass
        dpi = int(dx.value or 96)
        left, top = int(info.rcMonitor.left), int(info.rcMonitor.top)
        width = max(1, int(info.rcMonitor.right - left))
        height = max(1, int(info.rcMonitor.bottom - top))
        dev_name = (info.szDevice or "").strip() or f"DISPLAY{len(found) + 1}"

        refresh_hz: int | None = None
        orient = "portrait" if height > width else "landscape"
        dm = _DEVMODEW()
        dm.dmSize = ct.sizeof(_DEVMODEW)
        if details and u32.EnumDisplaySettingsW(dev_name, -1, ct.byref(dm)):
            if dm.dmDisplayFrequency and 1 < dm.dmDisplayFrequency < 1000:
                refresh_hz = int(dm.dmDisplayFrequency)
            if dm.dmDisplayOrientation in (1, 3) or height > width:
                orient = "portrait"
            else:
                orient = "landscape"

        found.append({
            "name": dev_name,
            "primary": bool(info.dwFlags & 1),
            "left": left,
            "top": top,
            "width": width,
            "height": height,
            "dpi": dpi,
            "dpi_pct": round(dpi * 100 / 96),
            "refresh_hz": refresh_hz,
            "orientation": orient,
            "hdr": hdr_map.get(dev_name),
            "negative_coords": left < 0 or top < 0,
        })
        return True

    u32.EnumDisplayMonitors(None, None, collect, 0)
    if not found:
        ox, oy, w, h = get_windows_primary_bounds()
        return [{
            "index": 0,
            "name": "DISPLAY1",
            "primary": True,
            "left": ox,
            "top": oy,
            "width": w,
            "height": h,
            "dpi": 96,
            "dpi_pct": 100,
            "refresh_hz": None,
            "orientation": "portrait" if h > w else "landscape",
            "hdr": None,
            "negative_coords": ox < 0 or oy < 0,
        }]
    found.sort(key=lambda m: (not m["primary"], m["left"], m["top"], m["name"]))
    for i, item in enumerate(found):
        item["index"] = i
    return found


def grid_points(width: int, height: int, count: int) -> list[tuple[int, int]]:
    """Generate 9 (3x3), 25 (5x5), or 81 (9x9) calibration coordinates including edges & corners."""
    if count not in (9, 25, 49, 81):
        raise ValueError("Số điểm lưới phải là 9, 25, 49 hoặc 81.")
    side = {9: 3, 25: 5, 49: 7, 81: 9}[count]
    if side == 3:
        xs = (0.10, 0.50, 0.90)
        ys = (0.12, 0.50, 0.88)
    elif side == 5:
        xs = (0.05, 0.275, 0.50, 0.725, 0.95)
        ys = (0.06, 0.28, 0.50, 0.72, 0.94)
    else:
        xs = tuple(0.04 + i * (0.92 / (side-1)) for i in range(side))
        ys = tuple(0.05 + i * (0.90 / (side-1)) for i in range(side))
    return [(round(width * x), round(height * y)) for y in ys for x in xs]


def marker_radius(width: int, height: int, max_edge: int, count: int) -> int:
    """Choose marker half-size so markers survive JPEG downscale without overlapping neighbors."""
    longest = max(1, width, height)
    scale_ratio = longest / float(max(1, min(longest, max_edge)))
    base = 10 if count <= 25 else 7
    side = {9: 3, 25: 5, 49: 7, 81: 9}[count]
    max_safe = max(6, min(width, height) // (side * 3))
    return min(max_safe, max(7 if count == 81 else 10, round(base * scale_ratio)))


class GridMarkerError(ValueError):
    def __init__(self, code, index, expected, message):
        super().__init__(message)
        self.code, self.index, self.expected = code, index, expected


def measure_grid(frame, bounds: tuple[int, int, int, int], count: int = 9) -> dict[str, Any]:
    """Locate all grid markers from encoded frame bytes using fast vectorized NumPy slicing."""
    ox, oy, w, h = bounds
    pts = grid_points(w, h, count)
    with Image.open(io.BytesIO(frame.jpeg_bytes)) as jpg:
        if jpg.size != (frame.width, frame.height):
            raise ValueError("Kích thước ảnh không khớp.")
        arr = np.asarray(jpg.convert("RGB"), dtype=np.uint8)
    img_h, img_w, _ = arr.shape
    sx, sy = img_w / float(w), img_h / float(h)
    side = {9: 3, 25: 5, 49: 7, 81: 9}[count]
    # Half-search window bounded below half cell spacing so neighbors never collide.
    cell_x = max(8, int((img_w * 0.85) / (side * 2)))
    cell_y = max(8, int((img_h * 0.85) / (side * 2)))
    win = max(7, min(24, cell_x, cell_y))

    vectors: list[dict[str, float]] = []
    edge_errors: list[float] = []
    center_errors: list[float] = []
    errors: list[float] = []

    for idx, (x, y) in enumerate(pts):
        cx, cy = round(x * sx), round(y * sy)
        x0, x1 = max(0, cx - win), min(img_w, cx + win + 1)
        y0, y1 = max(0, cy - win), min(img_h, cy + win + 1)
        patch = arr[y0:y1, x0:x1].max(axis=2) < 100
        # Remove isolated dark specks outside the marker; keep compact competing
        # blobs so ambiguous/occluded markers are still rejected below.
        strong = patch & (patch.sum(axis=0) >= 3)[None,:] & (patch.sum(axis=1) >= 3)[:,None]
        ys, xs = np.nonzero(strong)
        min_pixels = 12 if count == 81 else 20
        if len(xs) < min_pixels:
            raise GridMarkerError('missing_marker', idx+1, (ox+x, oy+y),
                                  f"Không tìm đủ {count} điểm đo. Bỏ che màn hình hoặc tăng độ phân giải ảnh.")
        bw = int(xs.max() - xs.min() + 1)
        bh = int(ys.max() - ys.min() + 1)
        if (xs.min() == 0 or ys.min() == 0 or xs.max() == patch.shape[1]-1 or ys.max() == patch.shape[0]-1
                or abs(bw - bh) > 3 or len(xs) < 0.85 * bw * bh):
            raise GridMarkerError('distorted_marker', idx+1, (ox+x, oy+y),
                                  'Điểm đo bị che hoặc biến dạng. Hãy thử lại.')
        u = float(x0) + float(xs.mean()) + 0.5
        v = float(y0) + float(ys.mean()) + 0.5
        px, py = map_windows_coords(u, v, frame=frame, primary_bounds=bounds)
        dx = float(px - (ox + x))
        dy = float(py - (oy + y))
        err = math.hypot(dx, dy)
        errors.append(err)
        row_i, col_i = divmod(idx, side)
        if row_i in (0, side - 1) or col_i in (0, side - 1):
            edge_errors.append(err)
        else:
            center_errors.append(err)
        vectors.append({"x": float(ox + x), "y": float(oy + y), "dx": round(dx, 2), "dy": round(dy, 2), "err": round(err, 2)})

    max_err = max(errors)
    mean_err = sum(errors) / len(errors)
    edge_max = max(edge_errors) if edge_errors else max_err
    center_max = max(center_errors) if center_errors else max_err

    # Systematic bias guard: only flag systematic drift when consistent directional offset exceeds pixel rounding noise.
    dxs = [v["dx"] for v in vectors]
    dys = [v["dy"] for v in vectors]
    mean_dx = sum(dxs) / len(dxs)
    mean_dy = sum(dys) / len(dys)
    mean_mag = math.hypot(mean_dx, mean_dy)
    consistent_x = abs(mean_dx) >= 1.5 and sum(1 for v in dxs if v * mean_dx > 0) >= int(0.75 * len(dxs))
    consistent_y = abs(mean_dy) >= 1.5 and sum(1 for v in dys if v * mean_dy > 0) >= int(0.75 * len(dys))
    systematic = (consistent_x or consistent_y) and mean_mag >= 1.5

    return {
        "count": count,
        "max_error_px": round(max_err, 3),
        "mean_error_px": round(mean_err, 3),
        "edge_corner_max_error_px": round(edge_max, 3),
        "center_max_error_px": round(center_max, 3),
        "mean_bias_px": [round(mean_dx, 2), round(mean_dy, 2)],
        "systematic_drift": systematic,
        "drift_note": (
            f"Phát hiện lệch hệ thống ({mean_dx:+.1f}, {mean_dy:+.1f} px)."
            if systematic
            else "Chưa thấy lệch đồng hướng. Không tự bù tọa độ."
        ),
        "vectors": vectors,
    }


def check_virtual_desktop_mapping(monitors: list[dict[str, Any]], virtual_bounds: tuple[int, int, int, int]) -> dict[str, Any]:
    """Verify 0..65535 Win32 virtual-desktop normalization round-trips including negative coordinates."""
    vx, vy, vw, vh = virtual_bounds
    vw, vh = max(2, vw), max(2, vh)
    worst_px = 0.0
    negative_tested = False
    for mon in monitors:
        pts = [
            (mon["left"] + 4, mon["top"] + 4),
            (mon["left"] + mon["width"] // 2, mon["top"] + mon["height"] // 2),
            (mon["left"] + mon["width"] - 5, mon["top"] + mon["height"] - 5),
        ]
        for px, py in pts:
            if px < 0 or py < 0:
                negative_tested = True
            ax, ay = normalize_to_win32_absolute(px, py, (vx, vy, vw, vh))
            rx = vx + round(ax * float(vw - 1) / 65535.0)
            ry = vy + round(ay * float(vh - 1) / 65535.0)
            worst_px = max(worst_px, math.hypot(rx - px, ry - py))
    return {
        "monitor_count": len(monitors),
        "virtual_bounds": [vx, vy, vw, vh],
        "negative_coords_present": any(m.get("negative_coords") for m in monitors),
        "negative_coords_tested": negative_tested,
        "roundtrip_max_error_px": round(worst_px, 3),
        "ok": worst_px <= 1.5,
    }


def capture_monitor_frame(bounds: tuple[int, int, int, int], edge: int, quality: int, seq: int = 1):
    """Capture a single arbitrary monitor rectangle (including negative multi-monitor offsets)."""
    from .actions.windows_executor import _mss_frame
    import mss
    left, top, width, height = bounds
    if width < 1 or height < 1 or width * height > 34_000_000:
        raise ValueError('Vùng chụp ngoài giới hạn.')
    with (getattr(mss, 'MSS', None) or mss.mss)() as sct:
        raw = sct.grab(dict(left=left, top=top, width=width, height=height))
    return _mss_frame(raw, edge, quality, seq)


def topology(monitors):
    return [[m[k] for k in ('name', 'left', 'top', 'width', 'height', 'dpi')] for m in monitors]


def format_monitors(monitors: list[dict[str, Any]], virtual_check: dict[str, Any] | None = None) -> list[str]:
    lines = []
    for idx, m in enumerate(monitors, 1):
        role = "Chính" if m.get("primary") else f"Phụ {idx-1}"
        hdr = "Màu nâng cao bật" if m.get("hdr") is True else ("Màu nâng cao tắt" if m.get("hdr") is False else "Không rõ chế độ màu")
        hz = f"{m['refresh_hz']} Hz" if m.get("refresh_hz") else "?"
        ori = "Dọc" if m.get("orientation") == "portrait" else "Ngang"
        neg = " · tọa độ âm" if m.get("negative_coords") else ""
        lines.append(
            f"{role}: {m['width']}×{m['height']} tại ({m['left']}, {m['top']}) · "
            f"DPI {m['dpi_pct']}% · {hz} · {ori} · {hdr}{neg}"
        )
    if virtual_check:
        lines.append(
            f"Desktop ảo: {virtual_check['virtual_bounds'][2]}×{virtual_check['virtual_bounds'][3]} "
            f"từ ({virtual_check['virtual_bounds'][0]}, {virtual_check['virtual_bounds'][1]}) · "
            f"sai số ánh xạ tối đa {virtual_check['roundtrip_max_error_px']:.2f} px"
        )
    return lines
