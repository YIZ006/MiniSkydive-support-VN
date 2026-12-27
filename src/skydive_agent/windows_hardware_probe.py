"""Read-only Windows hardware & environment diagnostics for MiniSkydive Calibration Engine.

Never modifies Windows settings, never inspects unrelated user process inventories or
window titles, and never launches elevated helpers. Safe to import on non-Windows hosts.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import ctypes as ct
from ctypes import wintypes as wt
import io
import os
from pathlib import Path
import platform
import sys
import time
from typing import Any

from PIL import Image


class _FILETIME(ct.Structure):
    _fields_ = [("dwLowDateTime", wt.DWORD), ("dwHighDateTime", wt.DWORD)]


class _MEMORYSTATUSEX(ct.Structure):
    _fields_ = [
        ("dwLength", wt.DWORD),
        ("dwMemoryLoad", wt.DWORD),
        ("ullTotalPhys", ct.c_uint64),
        ("ullAvailPhys", ct.c_uint64),
        ("ullTotalPageFile", ct.c_uint64),
        ("ullAvailPageFile", ct.c_uint64),
        ("ullTotalVirtual", ct.c_uint64),
        ("ullAvailVirtual", ct.c_uint64),
        ("ullAvailExtendedVirtual", ct.c_uint64),
    ]


class _SYSTEM_POWER_STATUS(ct.Structure):
    _fields_ = [
        ("ACLineStatus", ct.c_ubyte),
        ("BatteryFlag", ct.c_ubyte),
        ("BatteryLifePercent", ct.c_ubyte),
        ("SystemStatusFlag", ct.c_ubyte),
        ("BatteryLifeTime", ct.c_uint32),
        ("BatteryFullLifeTime", ct.c_uint32),
    ]


class _DISPLAY_DEVICEW(ct.Structure):
    _fields_ = [
        ("cb", wt.DWORD),
        ("DeviceName", wt.WCHAR * 32),
        ("DeviceString", wt.WCHAR * 128),
        ("StateFlags", wt.DWORD),
        ("DeviceID", wt.WCHAR * 128),
        ("DeviceKey", wt.WCHAR * 128),
    ]


def _filetime_int(ft: _FILETIME) -> int:
    return (int(ft.dwHighDateTime) << 32) | int(ft.dwLowDateTime)


def _read_cpu_name() -> str:
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            ) as key:
                val, _ = winreg.QueryValueEx(key, "ProcessorNameString")
                if isinstance(val, str) and val.strip():
                    return " ".join(val.split())
        except OSError:
            pass
    proc = platform.processor() or platform.machine() or "CPU"
    return " ".join(str(proc).split())


def _read_physical_cores() -> int | None:
    if sys.platform != "win32":
        return None
    try:
        k32 = ct.windll.kernel32
        fn = getattr(k32, "GetLogicalProcessorInformationEx", None)
        if fn is None:
            return None
        size = wt.DWORD(0)
        fn(0, None, ct.byref(size))  # RelationProcessorCore = 0
        if size.value <= 0:
            return None
        buf = (ct.c_ubyte * size.value)()
        if not fn(0, buf, ct.byref(size)):
            return None
        offset = 0
        cores = 0
        raw = bytes(buf)
        while offset + 8 <= size.value:
            rel = int.from_bytes(raw[offset : offset + 4], "little")
            rec_size = int.from_bytes(raw[offset + 4 : offset + 8], "little")
            if rec_size < 8 or offset + rec_size > size.value:
                break
            if rel == 0:
                cores += 1
            offset += rec_size
        return cores if cores > 0 else None
    except (OSError, AttributeError, ValueError):
        return None


def _sample_cpu_load(samples: int = 3, interval_s: float = 0.08, cancelled=None) -> tuple[float | None, list[float]]:
    if sys.platform != "win32":
        return None, []
    try:
        k32 = ct.windll.kernel32
        fn = getattr(k32, "GetSystemTimes", None)
        if fn is None:
            return None, []
        readings: list[float] = []
        idle0, kern0, user0 = _FILETIME(), _FILETIME(), _FILETIME()
        if not fn(ct.byref(idle0), ct.byref(kern0), ct.byref(user0)):
            return None, []
        prev = (_filetime_int(idle0), _filetime_int(kern0), _filetime_int(user0))
        for _ in range(max(1, samples)):
            if cancelled is not None and cancelled.is_set():
                break
            time.sleep(interval_s)
            idle1, kern1, user1 = _FILETIME(), _FILETIME(), _FILETIME()
            if not fn(ct.byref(idle1), ct.byref(kern1), ct.byref(user1)):
                break
            cur = (_filetime_int(idle1), _filetime_int(kern1), _filetime_int(user1))
            d_idle = max(0, cur[0] - prev[0])
            d_total = max(0, (cur[1] - prev[1]) + (cur[2] - prev[2]))
            prev = cur
            if d_total > 0:
                busy = max(0.0, min(100.0, (1.0 - d_idle / float(d_total)) * 100.0))
                readings.append(round(busy, 1))
        if not readings:
            return None, []
        return round(sum(readings) / len(readings), 1), readings
    except (OSError, AttributeError):
        return None, []


def _read_ram() -> tuple[int | None, int | None]:
    if sys.platform != "win32":
        return None, None
    try:
        mem = _MEMORYSTATUSEX()
        mem.dwLength = ct.sizeof(_MEMORYSTATUSEX)
        if not ct.windll.kernel32.GlobalMemoryStatusEx(ct.byref(mem)):
            return None, None
        total_mb = int(mem.ullTotalPhys // (1024 * 1024))
        free_mb = int(mem.ullAvailPhys // (1024 * 1024))
        return total_mb, free_mb
    except (OSError, AttributeError):
        return None, None


def _read_gpu_and_vram() -> tuple[str | None, int | None]:
    if sys.platform != "win32":
        return None, None
    gpu_name: str | None = None
    vram_mb: int | None = None
    try:
        u32 = ct.windll.user32
        idx = 0
        fallback_name = None
        while idx < 16:
            dev = _DISPLAY_DEVICEW()
            dev.cb = ct.sizeof(_DISPLAY_DEVICEW)
            if not u32.EnumDisplayDevicesW(None, idx, ct.byref(dev), 0):
                break
            idx += 1
            desc = (dev.DeviceString or "").strip()
            if not desc:
                continue
            if dev.StateFlags & 0x4:  # DISPLAY_DEVICE_PRIMARY_DEVICE
                gpu_name = desc
                break
            if (dev.StateFlags & 0x1) and fallback_name is None:  # DISPLAY_DEVICE_ACTIVE
                fallback_name = desc
        if gpu_name is None:
            gpu_name = fallback_name
    except (OSError, AttributeError):
        pass

    try:
        import winreg
        class_key = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, class_key) as root:
            best_match = 0
            for sub_idx in range(32):
                try:
                    sub_name = winreg.EnumKey(root, sub_idx)
                except OSError:
                    break
                if not sub_name.isdigit():
                    continue
                try:
                    with winreg.OpenKey(root, sub_name) as sub:
                        desc = ""
                        for field in ("DriverDesc", "HardwareInformation.AdapterString"):
                            try:
                                val, _ = winreg.QueryValueEx(sub, field)
                                if isinstance(val, str) and val.strip():
                                    desc = val.strip()
                                    break
                                if isinstance(val, bytes) and val:
                                    desc = val.decode("utf-16le", errors="ignore").rstrip("\x00").strip()
                                    if desc:
                                        break
                            except OSError:
                                continue
                        mem_bytes = 0
                        for mkey in ("HardwareInformation.qwMemorySize", "HardwareInformation.MemorySize"):
                            try:
                                raw_val, _ = winreg.QueryValueEx(sub, mkey)
                                if isinstance(raw_val, int) and raw_val > 0:
                                    mem_bytes = raw_val
                                    break
                                if isinstance(raw_val, bytes) and len(raw_val) in (4, 8):
                                    mem_bytes = int.from_bytes(raw_val, "little")
                                    if mem_bytes > 0:
                                        break
                            except OSError:
                                continue
                        if mem_bytes > 0:
                            if gpu_name and desc and gpu_name.casefold() == desc.casefold():
                                best_match = max(best_match, mem_bytes)
                except OSError:
                    continue
            chosen = best_match
            if chosen > 0:
                vram_mb = int(chosen // (1024 * 1024))
    except OSError:
        pass
    return gpu_name, vram_mb


def _read_power() -> dict[str, Any]:
    info: dict[str, Any] = {
        "on_battery": None,
        "battery_pct": None,
        "has_battery": None,
        "battery_saver": None,
        "form_factor": "unknown",
        "power_scheme": None,
    }
    if sys.platform != "win32":
        return info
    try:
        sps = _SYSTEM_POWER_STATUS()
        if ct.windll.kernel32.GetSystemPowerStatus(ct.byref(sps)):
            if sps.ACLineStatus in (0, 1):
                info["on_battery"] = sps.ACLineStatus == 0
            if sps.BatteryFlag != 255:
                has_bat = (sps.BatteryFlag & 128) == 0
                info["has_battery"] = has_bat
                info["form_factor"] = "laptop" if has_bat else "desktop"
            if 0 <= sps.BatteryLifePercent <= 100:
                info["battery_pct"] = int(sps.BatteryLifePercent)
            info["battery_saver"] = bool(sps.SystemStatusFlag & 1)
    except (OSError, AttributeError):
        pass

    try:
        powr = ct.WinDLL("powrprof")
        guid_ptr = ct.c_void_p()
        if powr.PowerGetActiveScheme(None, ct.byref(guid_ptr)) == 0 and guid_ptr.value:
            try:
                raw = ct.string_at(guid_ptr.value, 16)
                d1 = int.from_bytes(raw[0:4], "little")
                d2 = int.from_bytes(raw[4:6], "little")
                d3 = int.from_bytes(raw[6:8], "little")
                d4 = raw[8:10].hex()
                d5 = raw[10:16].hex()
                guid = f"{d1:08x}-{d2:04x}-{d3:04x}-{d4}-{d5}"
                known = {
                    "381b4222-f694-41f0-9685-ff5bb260df2e": "Balanced",
                    "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c": "High performance",
                    "a1841308-3541-4fab-bc81-f71556f20b4a": "Power saver",
                    "e9a42b02-d5df-448d-aa00-03f14749eb61": "Ultimate Performance",
                }
                info["power_scheme"] = known.get(guid, f"Custom ({guid[:8]})")
            finally:
                ct.windll.kernel32.LocalFree(guid_ptr)
    except (OSError, AttributeError):
        pass
    return info


def _benchmark_image_and_parallel(deep: bool, threads: int, cancelled=None) -> dict[str, Any]:
    """Measure bounded synthetic JPEG encode/decode latency and multi-thread scaling in RAM."""
    if cancelled is not None and cancelled.is_set():
        return {"encode_ms": None, "parallel_speedup": None, "io_note": "Đã hủy trước khi đo ảnh."}
    size = (1280, 720) if not deep else (1920, 1080)
    sample = Image.effect_noise(size, 28).convert("RGB")
    repeats = 2 if not deep else 3
    times_ms: list[float] = []
    last_bytes = b""
    for _ in range(repeats):
        if cancelled is not None and cancelled.is_set():
            break
        t0 = time.perf_counter()
        buf = io.BytesIO()
        sample.save(buf, format="JPEG", quality=75)
        last_bytes = buf.getvalue()
        with Image.open(io.BytesIO(last_bytes)) as dec:
            dec.load()
        times_ms.append((time.perf_counter() - t0) * 1000.0)
    encode_ms = round(sorted(times_ms)[len(times_ms) // 2], 1) if times_ms else None

    speedup: float | None = None
    if deep and threads >= 2 and not (cancelled is not None and cancelled.is_set()):
        workers = min(4, threads)
        tile = sample.resize((640, 360))

        def work(_idx: int) -> int:
            b = io.BytesIO()
            tile.save(b, format="JPEG", quality=75)
            return len(b.getvalue())

        t_seq0 = time.perf_counter()
        for idx in range(workers * 2):
            if cancelled is not None and cancelled.is_set():
                return {"encode_ms": encode_ms, "parallel_speedup": None, "sample_kb": round(len(last_bytes) / 1024, 1)}
            work(idx)
        seq_dt = max(1e-6, time.perf_counter() - t_seq0)

        t_par0 = time.perf_counter()
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(work, range(workers * 2)))
        par_dt = max(1e-6, time.perf_counter() - t_par0)
        speedup = round(seq_dt / par_dt, 2)

    return {
        "encode_ms": encode_ms,
        "parallel_speedup": speedup,
        "sample_kb": round(len(last_bytes) / 1024, 1) if last_bytes else None,
    }


def _primary_refresh_hz() -> int | None:
    if sys.platform != "win32":
        return None
    try:
        from .windows_calibration_grid import enumerate_monitors
        mons = enumerate_monitors()
        primary = next((m for m in mons if m.get("primary")), mons[0] if mons else None)
        return primary.get("refresh_hz") if primary else None
    except Exception:
        return None


def hardware(deep: bool = False, cancelled=None) -> dict[str, Any]:
    """Collect read-only hardware metrics and bounded image-processing benchmarks."""
    cpu_name = _read_cpu_name()
    threads = max(1, int(os.cpu_count() or 1))
    cores = _read_physical_cores()
    load_pct, load_samples = _sample_cpu_load(samples=3 if deep else 2, interval_s=0.07 if deep else 0.05, cancelled=cancelled)
    ram_mb, ram_free_mb = _read_ram()
    gpu, vram_mb = _read_gpu_and_vram()
    power = _read_power()
    refresh_hz = _primary_refresh_hz()
    dxgi_dll = Path(__file__).with_name("mini_desktop.dll").is_file()
    bench = _benchmark_image_and_parallel(deep, threads, cancelled=cancelled)

    noisy_load = load_pct is not None and load_pct >= 65.0
    if not deep:
        mode_note = "Đo nhanh (cơ bản). Dùng Tiêu chuẩn hoặc Chuyên sâu để đo đa luồng đầy đủ."
    elif noisy_load:
        mode_note = f"CPU đang tải cao ({load_pct:.0f}%), kết quả benchmark có thể dao động."
    else:
        mode_note = "Đo lặp nhiều mẫu; không thay đổi chế độ nguồn Windows."

    return {
        "cpu_name": cpu_name,
        "threads": threads,
        "cores": cores,
        "load_pct": load_pct,
        "load_samples_pct": load_samples,
        "ram_mb": ram_mb,
        "ram_free_mb": ram_free_mb,
        "gpu": gpu,
        "vram_mb": vram_mb,
        "refresh_hz": refresh_hz,
        "dxgi_dll_present": dxgi_dll,
        "on_battery": power["on_battery"],
        "battery_pct": power["battery_pct"],
        "has_battery": power["has_battery"],
        "battery_saver": power["battery_saver"],
        "form_factor": power["form_factor"],
        "power_scheme": power["power_scheme"],
        "encode_ms": bench["encode_ms"],
        "parallel_speedup": bench["parallel_speedup"],
        "sample_kb": bench.get("sample_kb"),
        "deep": bool(deep),
        "noisy_load": noisy_load,
        "note": mode_note,
    }


def _reg_dword(root, path: str, value_name: str) -> int | None:
    if sys.platform != "win32":
        return None
    try:
        import winreg
        with winreg.OpenKey(root, path) as key:
            val, _ = winreg.QueryValueEx(key, value_name)
            return int(val) if isinstance(val, int) else None
    except OSError:
        return None


def _detect_ime_hints() -> dict[str, Any]:
    if sys.platform != "win32":
        return {"detected": [], "layouts": []}
    import winreg
    detected: list[str] = []
    u32 = ct.windll.user32
    for name, wclass, reg_path in (
        ("UniKey", "UniKeyWnd", r"Software\UniKey"),
        ("EVKey", "EVKeyWnd", r"Software\EVKey"),
    ):
        found = False
        try:
            if wclass and u32.FindWindowW(wclass, None):
                found = True
        except (OSError, AttributeError):
            pass
        if not found:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_path):
                    found = True
            except OSError:
                pass
        if found:
            detected.append(name)

    layouts: list[str] = []
    try:
        n = u32.GetKeyboardLayoutList(0, None)
        if 0 < n <= 32:
            arr = (ct.c_void_p * n)()
            got = u32.GetKeyboardLayoutList(n, arr)
            for i in range(got):
                hkl = int(arr[i] or 0) & 0xFFFF
                if hkl == 0x042A:
                    layouts.append("Vietnamese")
                elif hkl == 0x0409:
                    layouts.append("English-US")
                elif hkl:
                    layouts.append(f"0x{hkl:04x}")
    except (OSError, AttributeError):
        pass
    return {"detected": detected, "layouts": list(dict.fromkeys(layouts))}


def _detect_topmost_overlay() -> dict[str, Any]:
    """Check whether non-Mini topmost layered windows cover a notable primary screen area (no titles)."""
    if sys.platform != "win32":
        return {"count": 0, "max_coverage_pct": 0.0}
    try:
        u32 = ct.windll.user32
        sw = max(1, int(u32.GetSystemMetrics(0)))
        sh = max(1, int(u32.GetSystemMetrics(1)))
        own_pid = os.getpid()
        found = 0
        max_cov = 0.0

        @ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        def enum_proc(hwnd, _lp):
            nonlocal found, max_cov
            if not u32.IsWindowVisible(wt.HWND(hwnd)):
                return True
            pid = wt.DWORD(0)
            u32.GetWindowThreadProcessId(wt.HWND(hwnd), ct.byref(pid))
            if pid.value == own_pid:
                return True
            ex = u32.GetWindowLongW(wt.HWND(hwnd), -20)  # GWL_EXSTYLE
            # WS_EX_TOPMOST (0x8) & WS_EX_LAYERED (0x80000)
            if (ex & 0x8) and (ex & 0x80000):
                rc = wt.RECT()
                if u32.GetWindowRect(wt.HWND(hwnd), ct.byref(rc)):
                    w = max(0, min(sw, rc.right) - max(0, rc.left))
                    h = max(0, min(sh, rc.bottom) - max(0, rc.top))
                    cov = (w * h) / float(sw * sh) * 100.0
                    if cov >= 12.0:
                        found += 1
                        max_cov = max(max_cov, cov)
            return True

        u32.EnumWindows(enum_proc, 0)
        return {"count": found, "max_coverage_pct": round(max_cov, 1)}
    except (OSError, AttributeError):
        return {"count": 0, "max_coverage_pct": 0.0}


def environment() -> dict[str, Any]:
    """Inspect Windows environment settings read-only and build evidence-based suggestions."""
    if sys.platform != "win32":
        return {
            "platform": sys.platform,
            "animations": None,
            "transparency": None,
            "mouse_acceleration": None,
            "mouse_params": None,
            "dpi_pct": None,
            "notifications_quiet": None,
            "ime": {"detected": [], "layouts": []},
            "overlay": {"count": 0, "max_coverage_pct": 0.0},
            "suggestions": [],
        }

    import winreg
    u32 = ct.windll.user32

    animations: bool | None = None
    try:
        flag = ct.c_int()
        if u32.SystemParametersInfoW(0x1042, 0, ct.byref(flag), 0):  # SPI_GETCLIENTAREAANIMATION
            animations = bool(flag.value)
    except (OSError, AttributeError):
        pass

    trans_raw = _reg_dword(
        winreg.HKEY_CURRENT_USER,
        r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        "EnableTransparency",
    )
    transparency = bool(trans_raw) if trans_raw is not None else None

    mouse_accel: bool | None = None
    mouse_params: list[int] | None = None
    try:
        arr = (ct.c_int * 3)()
        if u32.SystemParametersInfoW(0x0003, 0, arr, 0):  # SPI_GETMOUSE
            mouse_params = [int(arr[0]), int(arr[1]), int(arr[2])]
            mouse_accel = bool(arr[2])
    except (OSError, AttributeError):
        pass

    dpi_pct: int | None = None
    try:
        dpi = getattr(u32, "GetDpiForSystem", lambda: 96)()
        dpi_pct = round(int(dpi) * 100 / 96)
    except (OSError, AttributeError):
        pass

    quiet_state: bool | None = None
    try:
        state = ct.c_int(0)
        if ct.windll.shell32.SHQueryUserNotificationState(ct.byref(state)) == 0:
            # This is readiness to receive notifications, not the Do Not Disturb switch.
            quiet_state = state.value != 5
    except (OSError, AttributeError):
        pass

    ime = _detect_ime_hints()
    overlay = _detect_topmost_overlay()
    power = _read_power()

    suggestions: list[dict[str, Any]] = []
    if power.get("on_battery") is True and power.get("battery_saver"):
        suggestions.append({
            "id": "power_management",
            "title": "Chế độ tiết kiệm pin",
            "current": "Đang bật Battery Saver",
            "actionable": False,
            "recommendation": "Giảm tần suất chụp nền của Mini khi chạy pin; cắm sạc nếu cần tốc độ cao.",
            "risk": "Tăng nhịp chụp khi dùng pin sẽ làm nóng máy và hao pin nhanh hơn.",
        })
    if overlay["count"] > 0:
        suggestions.append({
            "id": "screen_overlay",
            "title": "Lớp phủ nổi trên màn hình",
            "current": f"{overlay['count']} cửa sổ nổi (tối đa {overlay['max_coverage_pct']}%)",
            "actionable": False,
            "recommendation": "Kiểm tra xem có overlay (Game Bar, tiện ích nổi) che khuất vùng làm việc không.",
            "risk": "Có thể nhận diện nhầm lớp phủ hợp lệ như công cụ quay màn hình.",
        })

    return {
        "platform": sys.platform,
        "animations": animations,
        "transparency": transparency,
        "mouse_acceleration": mouse_accel,
        "mouse_params": mouse_params,
        "dpi_pct": dpi_pct,
        "notifications_quiet": quiet_state,
        "ime": ime,
        "overlay": overlay,
        "power_scheme": power.get("power_scheme"),
        "on_battery": power.get("on_battery"),
        "suggestions": suggestions,
    }


def format_hardware(data: dict[str, Any]) -> list[str]:
    """Return compact Vietnamese summary lines with measurements, unknowns, and limitations."""
    cores = data.get("cores")
    threads = data.get("threads", "?")
    core_txt = f"{cores} nhân / {threads} luồng" if cores else f"{threads} luồng (không rõ số nhân vật lý)"
    load = data.get("load_pct")
    load_txt = f"{load:.1f}%" if isinstance(load, (int, float)) else "Không đo được"
    ram_free = data.get("ram_free_mb")
    ram_tot = data.get("ram_mb")
    ram_txt = (
        f"Trống {ram_free:,} / {ram_tot:,} MB"
        if isinstance(ram_free, int) and isinstance(ram_tot, int)
        else "Không rõ"
    )
    gpu = data.get("gpu") or "Không đọc được GPU"
    vram = data.get("vram_mb")
    gpu_txt = f"{gpu} ({vram:,} MB do trình điều khiển báo, có thể là bộ nhớ chia sẻ)" if isinstance(vram, int) else gpu
    hz = data.get("refresh_hz")
    hz_txt = f"{hz} Hz" if isinstance(hz, int) else "Không rõ"
    enc = data.get("encode_ms")
    par = data.get("parallel_speedup")
    img_txt = f"{enc} ms" if isinstance(enc, (int, float)) else "Chưa đo"
    if isinstance(par, (int, float)):
        img_txt += f" · tỉ số tuần tự/song song {par}x"
    form = {"laptop": "Có pin", "desktop": "Không thấy pin"}.get(str(data.get("form_factor")), "Không rõ loại máy")
    bat = data.get("battery_pct")
    pwr = data.get("power_scheme") or "Không rõ gói nguồn"
    pwr_src = "Pin" if data.get("on_battery") is True else ("Nguồn điện" if data.get("on_battery") is False else "Không rõ nguồn")
    pwr_txt = f"{form} · {pwr_src}" + (f" ({bat}%)" if isinstance(bat, int) else "") + f" · {pwr}"
    lines = [
        f"CPU: {data.get('cpu_name') or 'Không rõ'} ({core_txt}) · tải {load_txt}",
        f"GPU: {gpu_txt} · Thư viện DXGI {'có trên máy' if data.get('dxgi_dll_present') else 'chưa có'}",
        f"RAM: {ram_txt} · Tần số quét chính: {hz_txt}",
        f"Nén/đọc ảnh mẫu: {img_txt}",
        f"Nguồn điện: {pwr_txt}",
        f"Giới hạn đo: {data.get('note') or 'Không tự đổi gói nguồn Windows.'}",
    ]
    return lines


def format_environment(data: dict[str, Any]) -> list[str]:
    """Return compact Vietnamese environment diagnostics and explicit risk notices."""
    def state(val: bool | None, on_lbl="Bật", off_lbl="Tắt") -> str:
        return "Không rõ" if val is None else (on_lbl if val else off_lbl)

    ime = data.get("ime") or {}
    imes = ", ".join(ime.get("detected") or []) or "Không thấy UniKey/EVKey"
    layouts = ", ".join(ime.get("layouts") or []) or "Không rõ"
    ov = data.get("overlay") or {}
    ov_txt = f"{ov.get('count', 0)} lớp phủ" + (f" ({ov.get('max_coverage_pct')}%)" if ov.get("count") else "")
    lines = [
        f"Hiệu ứng cửa sổ: {state(data.get('animations'))} · Trong suốt: {state(data.get('transparency'))}",
        f"Gia tốc chuột: {state(data.get('mouse_acceleration'))} · DPI chính: {data.get('dpi_pct') or '?'}%",
        f"Dấu hiệu bộ gõ (không xác nhận đang chạy): {imes} · Bố cục: {layouts}",
        f"Thông báo: {state(data.get('notifications_quiet'), 'Yên tĩnh/Khác', 'Bình thường')} · Lớp phủ nổi: {ov_txt}",
    ]
    for item in data.get("suggestions") or []:
        lines.append(f"Đề xuất ({item['title']}): {item['recommendation']} (Rủi ro: {item['risk']})")
    return lines
