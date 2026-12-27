"""Stable GitHub releases and opt-in updates for packaged Windows clients."""
import ctypes
import hashlib
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import json
import re
import threading
import urllib.request

VERSION = "1.3.3"
REPO = "YIZ006/MiniSkydive-support-VN"
PAGE = f"https://github.com/{REPO}/releases/latest"
API = f"https://api.github.com/repos/{REPO}/releases/latest"


def newer(data):
    if not isinstance(data, dict) or data.get("draft") or data.get("prerelease"):
        return ""
    tag = data.get("tag_name")
    if not isinstance(tag, str) or not re.fullmatch(r"v[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", tag):
        raise ValueError("Unexpected release")
    return tag if tuple(map(int, tag[1:].split("."))) > tuple(map(int, VERSION.split("."))) else ""


def latest():
    req = urllib.request.Request(API, headers={"User-Agent": "MiniSkydive-VN/"+VERSION,
                                             "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=6) as reply:
        return json.loads(reply.read(262144))


def check():
    return newer(latest())


def background(client, manual=False):
    if getattr(client, "_checking_update", False) or getattr(client, "_updating", False):
        return
    client._checking_update = True

    def run():
        try:
            tag = check()
        except Exception:
            tag = None
        client.ui_queue.put(("release", (tag, manual)))

    threading.Thread(target=run, name="release-check", daemon=True).start()


def report(client, payload):
    tag, manual = payload
    client._checking_update = False
    client.available_tag = tag or ""
    button = getattr(client, "update_button", None)
    if button is not None and button.winfo_exists() and not getattr(client, "_updating", False):
        button.configure(state="normal" if tag else "disabled")
    if tag:
        msg = f"Có MiniSkydive {tag}. Mở Cài đặt → Khởi động để cập nhật."
    elif tag is None:
        msg = "Chưa kết nối được GitHub. Thử lại sau."
    else:
        msg = f"Đang dùng bản mới nhất v{VERSION}."
    client.update_text = msg
    note = getattr(client, "update_label", None)
    if note is not None and note.winfo_exists():
        note.configure(text=msg)
    elif tag or manual:
        client._show_caption(msg, 8500)


def download(tag, folder, progress):
    # Never accept an executable URL from a model, an asset label or a user prompt.
    data = latest()
    if newer(data) != tag or not tag:
        raise ValueError("Bản phát hành đã đổi. Hãy kiểm tra lại.")
    name = "MiniSkydive.exe"
    url = f"https://github.com/{REPO}/releases/download/{tag}/{name}"
    asset = next((a for a in data.get("assets", []) if a.get("name") == name), {})
    digest = asset.get("digest") or ""
    size = asset.get("size", 0)
    if (asset.get("browser_download_url") != url or asset.get("state") != "uploaded"
            or not re.fullmatch("sha256:[0-9a-f]{64}", digest)
            or not isinstance(size, int) or not 0 < size <= 512 * 1024**2):
        raise ValueError("Gói chưa sẵn sàng hoặc thiếu mã SHA-256.")
    sha = hashlib.sha256()
    output = folder / "new.exe"
    total = 0
    with urllib.request.urlopen(url, timeout=30) as response, output.open("xb") as file:
        parsed = urllib.parse.urlsplit(response.geturl())
        if parsed.scheme != "https" or parsed.hostname not in ("github.com", "release-assets.githubusercontent.com",
                                                                "objects.githubusercontent.com"):
            raise ValueError("Địa chỉ tải không hợp lệ.")
        while block := response.read(512 * 1024):
            total += len(block)
            if total > size:
                raise ValueError("Sai kích thước gói.")
            file.write(block)
            sha.update(block)
            progress(f"Đang tải {tag} · {total * 100 // size}%")
    if total != size or sha.hexdigest() != digest[7:]:
        raise ValueError("Gói tải về không khớp SHA-256. Đã hủy cập nhật.")
    return sha.hexdigest()


def cleanup():
    value = os.environ.pop("MINISKYDIVE_UPDATE_DIR", "")
    if not value:
        return
    folder = Path(value)
    if (folder.parent != Path(sys.executable).parent or
            not re.fullmatch(r"MiniUpdate-[a-z0-9_]{8}", folder.name) or folder.resolve() != folder):
        return
    try:
        for name in ("ready", "apply", "cancel", "UpdateMini.exe"):
            (folder / name).unlink(missing_ok=True)
        folder.rmdir()
    except OSError:
        pass


def notice(client, text):
    label = getattr(client, "update_label", None)
    client.update_text = text
    if label is not None and label.winfo_exists():
        label.configure(text=text)
    else:
        client._show_caption(text)


def blocked(client):
    if client.task_active or client.entry.get() or client.companion.ime.pending:
        return "Hãy hoàn tất tác vụ và xử lý bản nháp trước khi cập nhật."
    if client.glass and any(s.items for s in client.glass.book.sheets.values()):
        return "Còn chú thích trên màn hình. Hãy lưu hoặc xóa trước khi cập nhật."
    if client.update_dirty():
        return "Hãy lưu thay đổi trong Cài đặt trước khi cập nhật."
    return ""


def install(client):
    if getattr(client, "_updating", False):
        return
    tag = getattr(client, "available_tag", "")
    if not tag or not getattr(sys, "frozen", False) or not getattr(client, "brain_pid", None):
        return notice(client, "Chỉ cập nhật trực tiếp từ bản cài đặt hoặc EXE độc lập.")
    reason = blocked(client)
    if reason:
        return notice(client, reason)
    if ctypes.windll.shell32.IsUserAnAdmin():
        return notice(client, "Hãy mở Mini bằng quyền người dùng thường để cập nhật.")
    app = Path(sys.executable)
    client._updating = True
    client.update_button.configure(state="disabled")
    notice(client, "Đang xác minh bản phát hành…")
    window = client._settings_window
    result = queue.SimpleQueue()

    def worker():
        folder = helper = None
        try:
            folder = Path(tempfile.mkdtemp(prefix="MiniUpdate-", dir=app.parent))
            digest = download(tag, folder, result.put)
            tool = folder / "UpdateMini.exe"
            shutil.copyfile(Path(sys._MEIPASS) / tool.name, tool)
            helper = subprocess.Popen([str(tool), str(os.getppid()), str(client.brain_pid),
                                       "exe", str(app), digest], cwd=folder)
            for _ in range(120):
                if (folder / "ready").exists():
                    result.put((folder, helper))
                    return
                if helper.poll() is not None:
                    break
                time.sleep(.1)
            raise OSError("helper")
        except Exception as exc:
            if folder:
                discard(folder, helper)
            result.put(exc)

    def poll():
        try:
            while True:
                item = result.get_nowait()
                if not isinstance(item, str):
                    break
                if window.winfo_exists():
                    notice(client, item)
        except queue.Empty:
            client.root.after(100, poll)
            return
        client._updating = False
        if window.winfo_exists():
            client.update_button.configure(state="normal")
        if isinstance(item, Exception):
            return notice(client, str(item) if type(item) is ValueError else
                          "Không thể tải hoặc chuẩn bị bản mới. Kiểm tra mạng và quyền ghi.")
        folder, helper = item
        reason = blocked(client) if window.winfo_exists() else "Đã đóng Cài đặt. Hủy cập nhật."
        if reason or helper.poll() is not None or not client._request_owned_backend_shutdown():
            threading.Thread(target=discard, args=(folder, helper), daemon=True).start()
            return notice(client, reason or "Chưa thể đóng dịch vụ. Hãy thử lại.")
        try:
            (folder / "apply").touch()
        except OSError:
            threading.Thread(target=discard, args=(folder, helper), daemon=True).start()
            return notice(client, "Không ghi được lệnh cập nhật. Hãy mở lại Mini.")
        client.stop_flag.set()
        client._wake_live_event()
        client.root.destroy()

    threading.Thread(target=worker, daemon=True, name="update-download").start()
    client.root.after(100, poll)


def discard(folder, helper):
    try:
        if helper:
            (folder / "cancel").touch()
            helper.wait(timeout=4)
        for name in ("ready", "cancel", "new.exe", "UpdateMini.exe"):
            (folder / name).unlink(missing_ok=True)
        folder.rmdir()
    except (OSError, subprocess.TimeoutExpired):
        pass
