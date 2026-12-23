"""Read public release metadata only. Never execute downloaded files."""
import json
import re
import threading
import urllib.request

VERSION = "1.3.0"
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


def check():
    req = urllib.request.Request(API, headers={"User-Agent": "MiniSkydive-VN/"+VERSION,
                                             "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=6) as reply:
        return newer(json.loads(reply.read(262144)))


def background(client, manual=False):
    if getattr(client, "_checking_update", False):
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
    if tag:
        msg = f"Có MiniSkydive {tag}. Mở Cài đặt → Khởi động để tải."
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
