"""Per-application control profiles for MiniSkydive Windows (Group 07).

Detect application hints read-only. Only the opt-in minimum settle delay is applied.
Method, capture and mouse preferences are advisory; do not switch control paths.
"""
from __future__ import annotations

import ctypes as ct
from ctypes import wintypes as wt
import os
import shutil
import sys
from typing import Any


BUILTIN_PROFILES: tuple[dict[str, Any], ...] = (
    {
        "id": "explorer",
        "name": "File Explorer",
        "executables": ["explorer.exe"],
        "preferred_method": "Windows UI Automation",
        "mode": "uia",
        "capture_strategy": "Full-Frame",
        "settle_ms": 180,
        "prefer_separate_mouse": True,
        "risk": "Cập nhật Windows 11 có thể đổi cây tab/ribbon UIA.",
    },
    {
        "id": "browser",
        "name": "Chrome / Edge",
        "executables": ["chrome.exe", "msedge.exe"],
        "preferred_method": "Accessibility / DOM khi được cấp quyền",
        "mode": "accessibility_dom",
        "capture_strategy": "Adaptive",
        "settle_ms": 260,
        "prefer_separate_mouse": True,
        "risk": "Trang web động và extension thay đổi bố cục/zoom liên tục.",
    },
    {
        "id": "office",
        "name": "Word / Excel",
        "executables": ["winword.exe", "excel.exe"],
        "preferred_method": "API ứng dụng hoặc UI Automation",
        "mode": "office_uia",
        "capture_strategy": "Adaptive",
        "settle_ms": 280,
        "prefer_separate_mouse": False,
        "risk": "Ribbon phức tạp và hộp thoại lưu tệp cần kiểm tra lại khi Office cập nhật.",
    },
    {
        "id": "notepad",
        "name": "Notepad",
        "executables": ["notepad.exe"],
        "preferred_method": "Điều khiển văn bản trực tiếp",
        "mode": "direct_text",
        "capture_strategy": "Full-Frame",
        "settle_ms": 150,
        "prefer_separate_mouse": True,
        "risk": "Notepad mới hỗ trợ nhiều tab nên tiêu đề/vùng soạn thảo có thể thay đổi.",
    },
    {
        "id": "photoshop",
        "name": "Photoshop",
        "executables": ["photoshop.exe"],
        "preferred_method": "Nhận diện hình ảnh và phím tắt",
        "mode": "vision_hotkey",
        "capture_strategy": "Adaptive",
        "settle_ms": 340,
        "prefer_separate_mouse": False,
        "risk": "Công cụ tùy biến canvas nhạy cảm với DPI, con trỏ và chuột Windows thật.",
    },
    {
        "id": "game",
        "name": "Trò chơi (trong phạm vi cho phép)",
        "executables": ["minecraft.windows.exe"],
        "preferred_method": "Nhận diện hình ảnh trong phạm vi cho phép",
        "mode": "vision_scoped",
        "capture_strategy": "Full-Frame",
        "settle_ms": 300,
        "prefer_separate_mouse": False,
        "risk": "Game thay đổi khung hình nhanh; toàn màn hình độc quyền có thể chặn gửi phím/chuột.",
    },
    {
        "id": "unknown",
        "name": "Ứng dụng khác (mặc định)",
        "executables": [],
        "preferred_method": "Kết hợp hình ảnh và kiểm tra cửa sổ",
        "mode": "hybrid",
        "capture_strategy": "Adaptive",
        "settle_ms": 250,
        "prefer_separate_mouse": True,
        "risk": "Chưa có hồ sơ riêng; cần kiểm tra vùng bấm chặt hơn trước khi thao tác.",
    },
)


def _installed_exe(exe_name: str) -> bool:
    if shutil.which(exe_name):
        return True
    if sys.platform != "win32":
        return False
    try:
        import winreg
        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}"):
                    return True
            except OSError:
                continue
    except OSError:
        pass
    return False


def build_profiles(level: str = "standard") -> dict[str, Any]:
    """Return app-profile matrix calibrated for the selected setup depth."""
    if level == "quick":
        return {
            "enabled": False,
            "scope": "none",
            "control_mode": "Hybrid",
            "profiles": [dict(BUILTIN_PROFILES[-1])],
            "note": "Chế độ Nhanh dùng cấu hình chung cho mọi ứng dụng.",
        }
    selected = []
    for item in BUILTIN_PROFILES:
        if level == "standard" and item["id"] in ("photoshop", "game"):
            continue
        copy = dict(item)
        copy["installed"] = True if not copy["executables"] else any(_installed_exe(e) for e in copy["executables"])
        selected.append(copy)
    return {
        "enabled": True,
        "scope": "common" if level == "standard" else "specialized",
        "control_mode": "Hybrid",
        "profiles": selected,
        "note": "Khi ứng dụng cập nhật giao diện, hồ sơ cũ có thể mất hiệu lực và cần hiệu chuẩn lại.",
    }


def resolve_profile(exe_name: str | None, stored: dict[str, Any] | None = None) -> dict[str, Any]:
    """Match normalized executable basename against stored or built-in profiles."""
    norm = (exe_name or '').replace(chr(92), '/').split('/')[-1].strip().lower()
    # Do not trust arbitrary persisted method names, timings or executable matches.
    allowed = {p['id'] for p in BUILTIN_PROFILES}
    if stored is not None:
        if not isinstance(stored, dict) or stored.get('enabled') is not True:
            return dict(BUILTIN_PROFILES[-1])
        pool = stored.get('profiles')
        allowed = {p.get('id') for p in pool if isinstance(p, dict) and isinstance(p.get('id'), str)} if isinstance(pool, list) else set()
    for item in BUILTIN_PROFILES:
        if item['id'] in allowed and norm in item['executables']:
            return dict(item)
    return dict(BUILTIN_PROFILES[-1])


def foreground_executable() -> str:
    """Return only the executable basename of the active foreground window (no title, no args)."""
    if sys.platform != "win32":
        return ""
    try:
        from .actions.windows_executor import _get_uipi_dlls
        k32, _, u32, _, _ = _get_uipi_dlls()
        hwnd = u32.GetForegroundWindow()
        if not hwnd:
            return ""
        pid = wt.DWORD(0)
        u32.GetWindowThreadProcessId(wt.HWND(hwnd), ct.byref(pid))
        if not pid.value:
            return ""
        hproc = k32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not hproc:
            return ""
        try:
            buf = ct.create_unicode_buffer(260)
            sz = wt.DWORD(260)
            if k32.QueryFullProcessImageNameW(hproc, 0, buf, ct.byref(sz)):
                return os.path.basename(buf.value.strip()).lower()
        finally:
            k32.CloseHandle(hproc)
    except (OSError, AttributeError):
        pass
    return ""


def format_profiles(data: dict[str, Any]) -> list[str]:
    if not data or not data.get("enabled"):
        return ["Hồ sơ ứng dụng: Tắt trong chế độ Nhanh (dùng quy tắc mặc định)."]
    lines = ['Hồ sơ chỉ áp dụng thời gian chờ tối thiểu trước ảnh mới. Phương thức bên dưới là gợi ý, không cấp quyền DOM/API.']
    for p in data.get("profiles") or []:
        if p.get("id") == "unknown":
            continue
        status = "Tìm thấy" if p.get("installed") else "Chưa xác nhận"
        lines.append(f"{p['name']} ({status}): {p['preferred_method']} · chờ ≥ {p['settle_ms']} ms")
    lines.append(f"Lưu ý bảo trì: {data.get('note') or 'Hồ sơ có thể cần cập nhật khi ứng dụng đổi phiên bản.'}")
    return lines
