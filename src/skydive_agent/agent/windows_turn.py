"""Per-turn checks for Windows navigation and Save As corrections."""
from __future__ import annotations

import json
import re
from difflib import SequenceMatcher
from pathlib import PureWindowsPath
from urllib.parse import urlsplit, unquote, urlencode

from ..types import ActionCommand


def _search_title(title: str, goal: str) -> str:
    # A generated slug may contain a typo. Prefer a near-identical phrase
    # from the user's own request, without guessing unrelated search terms.
    size = len(title.split())
    if 2 <= size <= 16 and len(title) <= 180:
        words = re.findall(r"\w+", goal)
        for i in range(len(words) - size + 1):
            phrase = " ".join(words[i:i + size])
            if SequenceMatcher(None, phrase.casefold(), title.casefold()).ratio() >= .90:
                return phrase
    return title


class WindowsTurn:
    def __init__(self, goal):
        self.goal = goal
        self.research = bool(re.search(
            r"\b(tìm hiểu|tra cứu|nghiên cứu|kiểm chứng|tìm thông tin|tim hieu|tra cuu|nghien cuu|tim thong tin|research|investigate)\b",
            goal,re.I))
        self.web = bool(re.search(
            r"\b(wikipedia|tìm trên (?:web|mạng)|tìm kiếm trên (?:web|mạng)|web search|search the web|"
            r"trang nguồn|đừng đoán url)\b", goal, re.I))
        positive = re.sub(r"\b(?:không|đừng|chưa|khỏi|do not|don't)\s+(?:lưu|save)\b", "", goal, flags=re.I)
        self.saving = bool(re.search(r"\b(lưu|save as)\b", positive, re.I))
        self.current_folder = self.saving and bool(re.search(
            r"(?:thư mục (?:đang mở|hiện tại)|current folder)", goal, re.I))
        self.submitted = False
        self.changed = False
        self.checked = False
        self.misses = 0
        self.feedback = False
        self.inspect_only = bool(re.search(
            r"\b(?:không (?:thay đổi|đổi|chỉnh|thay) (?:cài đặt|thiết lập)|chỉ đọc|read.only|do not change settings)\b",
            goal,re.I))
        self.readable = False
        self.blocked_clicks = 0

    def stalled(self, unchanged):
        self.misses = self.misses + 1 if unchanged else 0
        return self.misses >= 3

    def prompt(self):
        if self.research:
            return ("\nResearch the user's exact subject. Inspect relevant source text, not search snippets. "
                    "Read a primary source and look for independent corroboration, including conflicting evidence. "
                    "Give citations next to claims, distinguish verified facts from inference, and name unresolved points. "
                    "If evidence is missing, search again with a different query or state the limitation. "
                    "Do not rely on previous replies, or claim to have read failed downloads.")
        if self.web:
            return (
                "\nUse search, not a guessed article path. A browser tab, URL or title alone is not proof. "
                "Read the current page body. If it reports a missing article, empty results or an error, "
                "do not claim success. If the correct article with relevant content is visible, answer "
                "from the visible evidence and finish immediately with done. Never submit a blank search. "
                "After Enter or navigation, observe the new page before taking another action."
                + (" The page changed during reasoning. Discard the prior click and inspect the latest image." if self.changed else "")
            )
        if self.saving:
            return (
                "\nVerify the active dialog and File name field. Dismiss a path error once, then inspect the "
                "new screenshot. Replace the whole File name and confirm the visible value before Save. "
                "Never press Save again with a rejected path. Never confirm an overwrite without permission. "
                "If the path is unavailable, pause and ask for a new location."
                + (" The user corrected the location. Use only the requested basename in the current folder. "
                   "Ignore any full path from previous turns." if self.current_folder else "")
            )
        return ""

    def route(self, cmd):
        """Wikipedia resolves the article title. A user-supplied URL stays literal."""
        text = str(cmd.args.get("text", ""))
        if self.web and cmd.verb == "open_url" and text and text not in self.goal:
            parts = urlsplit(text if "://" in text else "https://" + text)
            if (parts.hostname and re.fullmatch(r"(?:[a-z-]+\.)?wikipedia\.org", parts.hostname)
                    and parts.path.startswith("/wiki/")):
                title = unquote(parts.path[6:]).replace("_", " ").strip()
                if title and ":" not in title:
                    url = f"https://{parts.hostname}/w/index.php?" + urlencode({"search": _search_title(title, self.goal)})
                    return ActionCommand("open_url", {"text": url}, "open_url " + json.dumps(url))
        if self.current_folder and cmd.verb == "type" and text:
            name = PureWindowsPath(text).name
            if name and name != text and name.casefold() in self.goal.casefold():
                return ActionCommand("type", {"text": name}, "type " + json.dumps(name, ensure_ascii=False))
        return cmd

    def boundary(self, cmd):
        if (self.web or self.saving) and cmd.verb == "done":
            return True
        if self.web and (cmd.verb == "open_url" or (cmd.verb in ("press", "hotkey") and
                         any(k.casefold() in ("enter", "return") for k in cmd.args.get("keys", ())))):
            self.submitted = True
            return True
        if self.feedback and not self.web and not self.saving:
            return cmd.verb in ("click","double_click","open_app","type","scroll")
        return self.saving and cmd.verb=="type"
