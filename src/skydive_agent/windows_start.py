"""Source Windows launcher and shared startup checks for the packaged app."""
from __future__ import annotations

import http.client
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

_HOST = "127.0.0.1"


class _LocalOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}), _LocalOnly())


def choose_port(requested: str) -> tuple[int, bool]:
    """Return the port and whether an explicit, existing service needs checking."""
    if requested and (not requested.isdecimal() or not 1 <= int(requested) <= 65535):
        raise ValueError("PORT_BRAIN phai la so tu 1 den 65535.")
    with socket.socket() as sock:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            sock.bind((_HOST, int(requested or 8790)))
        except OSError:
            if requested:
                return int(requested), True
            sock.bind((_HOST, 0))
        return sock.getsockname()[1], False


def wait_ready(port, proc, timeout=60.0):
    """Verify the route that timed out, without posting settings or using a proxy."""
    deadline = time.monotonic() + timeout
    url = f"http://{_HOST}:{port}/v1/config"
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            raise RuntimeError(f"Dịch vụ đã thoát khi khởi động (mã {proc.returncode}).")
        try:
            with _DIRECT.open(url, timeout=1.0) as response:
                cfg = json.loads(response.read(65536))
                if (response.geturl() == url and isinstance(cfg, dict)
                        and all(isinstance(cfg.get(k), dict) for k in ("llm", "capture", "asr"))):
                    return
                raise ValueError
        except (ValueError, urllib.error.HTTPError) as exc:
            raise RuntimeError(f"Cổng {port} không trả về cấu hình MiniSkydive.") from exc
        except (OSError, http.client.HTTPException):
            time.sleep(.25)
    raise RuntimeError(f"Sau {timeout:g}s vẫn chưa đọc được cấu hình tại {url}.")


def _guard_console():
    # Drag-select in classic cmd can block synchronous writes from both children.
    if sys.platform != "win32":
        return
    import atexit
    import ctypes
    kernel = ctypes.WinDLL("kernel32")
    kernel.GetStdHandle.restype = ctypes.c_void_p
    handle = ctypes.c_void_p(kernel.GetStdHandle(-10))
    mode = ctypes.c_uint()
    if kernel.GetConsoleMode(handle, ctypes.byref(mode)) and mode.value & 0x40:
        if kernel.SetConsoleMode(handle, (mode.value | 0x80) & ~0x40):
            atexit.register(kernel.SetConsoleMode, handle, mode.value | 0x80)


def _watch_brain(stop, proc, port, command):
    attempts = 0
    while not stop.wait(1):
        if proc.poll() is None:
            continue
        if attempts >= 3 or stop.wait(2 ** attempts):
            return
        attempts += 1
        try:
            if choose_port(str(port))[1] or stop.is_set():
                return
            print(f"[MiniSkydive] Restarting Brain ({attempts}/3)", flush=True)
            proc = subprocess.Popen(command)
        except OSError as exc:
            print(f"[MiniSkydive] Restart failed: {exc}", file=sys.stderr)
            continue
        if stop.is_set() and proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=5)
            return


def launch():
    requested = os.getenv("PORT_BRAIN", "").strip()
    port, existing = choose_port(requested)
    proc = None
    print(f"[MiniSkydive] Dang cho Brain tai http://{_HOST}:{port} ...", flush=True)
    if not existing:
        command = [sys.executable, "-m", "skydive_agent.cli", "serve", "--config", "config.toml",
                   "--target", "windows", "--live", "--port", str(port)]
        brain_command = command
        proc = subprocess.Popen(command)
    try:
        wait_ready(port, proc)
    except BaseException:
        # Only clean up a process created by this attempt, never a shared server.
        if proc is not None and proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=5)
        raise
    print("[MiniSkydive] Brain san sang. Dang mo thanh dieu khien.", flush=True)
    command = [sys.executable, "windows/miniskydive_win.py", "--url", f"ws://{_HOST}:{port}/v1/session"]
    if not requested:
        command.append("--owns-backend")
    if requested or proc is None:
        return subprocess.call(command)
    stop = threading.Event()
    watcher = threading.Thread(target=_watch_brain, args=(stop, proc, port, brain_command))
    watcher.start()
    try:
        return subprocess.call(command)
    finally:
        stop.set()
        watcher.join()


if __name__ == "__main__":
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    try:
        _guard_console()
        sys.exit(launch())
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"[ERR] {exc}", file=sys.stderr)
        sys.exit(1)
