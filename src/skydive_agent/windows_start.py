"""Source Windows launcher and shared startup checks for the packaged app."""
from __future__ import annotations

import http.client
import json
import os
import socket
import subprocess
import sys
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


def launch():
    requested = os.getenv("PORT_BRAIN", "").strip()
    port, existing = choose_port(requested)
    proc = None
    print(f"[MiniSkydive] Dang cho Brain tai http://{_HOST}:{port} ...", flush=True)
    if not existing:
        command = [sys.executable, "-m", "skydive_agent.cli", "serve", "--config", "config.toml",
                   "--target", "windows", "--live", "--port", str(port)]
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
    return subprocess.call(command)


if __name__ == "__main__":
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    try:
        sys.exit(launch())
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"[ERR] {exc}", file=sys.stderr)
        sys.exit(1)
