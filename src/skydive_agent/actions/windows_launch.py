"""Resolve Windows desktop launches locally, including packaged Start menu apps."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import unicodedata

from ..types import ActionCommand


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).split())


_OPEN = re.compile(
    r"(?:(?:ban |hay |giup (?:minh|toi) |please |lam on )*)"
    r"(?:(?:tim(?: kiem)? (?:va |roi )?|find and )?(?:mo|bat|khoi dong|chay|open|launch|start)|tim(?: kiem)?|find)\s+"
    r"(?:(?:giup|cho|dum|ho) (?:minh|toi|em|anh) )?"
)
_CHATGPT = r"chat\s*g\s*p\s*t"
_WEB = r"(?:trang web|web|website|trang|site|trinh duyet|browser)"
_KINDS = {
    "folder": r"thu muc|folder|directory",
    "file": r"tep tin|tap tin|tep|file|tai lieu|document",
    "app": r"app|ung dung|phan mem|application|desktop app|chuong trinh",
}
# Language and speech variants only. Installed software is discovered on demand.
_SYNONYMS = {
    "trinh quan ly tep": "Explorer", "file explorer": "Explorer",
    "trinh quan ly tac vu": "Task Manager", "cai dat windows": "Settings",
    "may tinh bo tui": "Calculator",
}


def pending_launch(text: str) -> bool:
    """A partial filename may be followed by an extension or a different target."""
    plain = _plain(text)
    if re.search(r"\b(?:ve do thi|ve ham so|plot|su\s*do\s*ku|cau ca|canh phao|giat can)\b", plain):
        return True
    if re.search(r"\b(?:browser|trinh duyet)\b", plain):
        return False
    return bool(_OPEN.match(plain + " ") or "minecraft" in plain.replace(" ", "") or re.match(r"di (?:den|toi) (?:cai )?cay", plain))


def _fishing_command(plain: str, game: str) -> ActionCommand | None:
    # A bare Vietnamese imperative is a local request too. Execution still
    # requires a verified single-player window. Do not match questions/prose.
    words = re.sub(r"\s*[,:]\s*", " ", plain).strip()
    words = re.sub(rf"^(?:{game} )| {game}$", "", words)
    words = re.sub(r"^(?:(?:hay|giup toi|giup minh|mini|tu) )+", "", words)
    words = re.sub(r"(?: (?:nhe|di|giup toi|giup minh))+$", "", words)
    if re.fullmatch(r"(?:bam )?(?:tro lai tro choi|vao lai game) (?:roi |va )?(?:cau ca|canh phao)", words):
        return ActionCommand(verb="minecraft_fish", args={"resume_menu": True},
                             raw="minecraft_fish resume_menu")
    if re.fullmatch(r"cau ca|canh phao|giat can khi ca can cau", words):
        return ActionCommand(verb="minecraft_fish", args={}, raw="minecraft_fish")
    dusk = r"(?:khi|luc|neu) (?:troi )?(?:(?:sap|chuan bi) )?toi"
    sleep = r"(?:tu dong )?(?:tim giuong )?(?:di |thu )?ngu"
    if re.fullmatch(
        rf"cau ca(?: di)?(?: (?:roi|va))?(?: thu can)?(?: (?:roi|va))? "
        rf"(?:{dusk}(?: thi)? (?:thu can (?:roi |va )?)?{sleep}|(?:thuc hien )?{sleep} {dusk})",
        words,
    ):
        return ActionCommand(verb="minecraft_fish_sleep", args={}, raw="minecraft_fish_sleep")
    # Require an explicit duration or repeat intent. Do not pass open-ended
    # mouse loops to the generic desktop planner.
    lead = r"(?:(?:bam )?(?:tro lai tro choi|vao lai game) (?:roi |va )?)?"
    repeat = (r"(?:tu )?(?:tha can lai )?(?:cau ca|cau(?= lien tuc)|canh phao)(?: di)?"
              r"(?: (?:cu lam|lien tuc|mai|lap lai|khong ngung))?"
              r" (?:(?:cho )?(?:den|toi)(?: khi)?|khi) (?:troi )?(?:sap )?toi"
              r"(?: thi)?(?: (?:tu )?thu can)?(?: (?:roi|va))?")
    bedtime = r"(?:tu |tu dong )?(?:tim giuong (?:roi )?)?(?:di |thu )?ngu(?: luon)?"
    request = re.fullmatch(rf"({lead}){repeat}(?: ({bedtime}))?", words)
    if request:
        args = {"continuous": True, "resume_menu": bool(request[1])}
        verb = "minecraft_fish_sleep" if request[2] else "minecraft_fish"
        return ActionCommand(verb=verb, args=args, raw=verb + " continuous")
    if re.fullmatch(rf"({lead})(?:cau ca|canh phao) lien tuc", words):
        return ActionCommand(verb="minecraft_fish", args={"continuous": True,
                             "resume_menu": words.startswith(("tro lai", "vao lai", "bam"))},
                             raw="minecraft_fish continuous")
    if re.match(rf"^{lead}(?:cau ca|canh phao) (?:di )?(?:cu lam|lien tuc|cho den|cho toi|den khi|toi khi|lap lai|mai)\b", words):
        return ActionCommand(verb="minecraft_fish", args={"clarify_repeat": True},
                             raw="minecraft_fish clarify_repeat")
    return None


def match_windows_launch(text: str) -> ActionCommand | None:
    """Preserve the user's spelling and path while parsing unaccented Vietnamese."""
    if any(ch in text for ch in "\n\r\0"):
        return None
    original = text.strip().rstrip(" .!…")
    plain = _plain(original)
    sudoku = re.fullmatch(
        r"(?:(?:hay|ban|mini|giup toi|giup minh|please) )*"
        r"(giai|choi|dien|goi y|solve|play|hint)(?: giup (?:minh|toi))? "
        r"(?:(?:game|ban|tro choi) )?su\s*do\s*ku"
        r"(?: (?:nay|tren man hinh|dang mo|hien tai))?"
        r"(?: (mot o|1 o|mot buoc|1 buoc|tiep))?"
        r"(?: (?:giup minh|giup toi))?"
        # Only accept explicit continuation modifiers. Never strip a general
        # negation such as 'khong bam' or 'khong dien'.
        r"(?:,? (?:khong (?:ngat(?: quang)?|gian doan|dung(?: lai)?|nghi)"
        r"|lien tuc|mot mach|den (?:khi xong|het)|cho den khi xong|het ban))?"
        r"(?: (?:nhe|di))?", plain)
    if sudoku:
        mode = ("hint" if sudoku[1] in ("goi y", "hint") else
                "step" if sudoku[2] and sudoku[2] != "tiep" else "solve")
        return ActionCommand(verb="sudoku", args={"mode": mode}, raw="sudoku " + mode)
    game = r"(?:trong )?mine\s*craft(?: java)?"
    fishing = _fishing_command(plain, game)
    if fishing:
        return fishing
    walk = r"(?:(?:hay|giup toi) )?(?:di|di chuyen|tien) (?:toi|den|lai gan) (?:cai |than )?cay(?: gan nhat)?"
    if re.fullmatch(rf"(?:{game}[,:]? {walk}|{walk} {game})", plain):
        return ActionCommand(verb="minecraft_tree", args={}, raw="minecraft_tree")
    start = _OPEN.match(plain)
    if not start:
        return None
    target = plain[start.end():]
    target = re.sub(
        r"(?: (?:len|nhe|nha|di|voi|please|(?:giup|cho|dum|ho) (?:minh|toi|em|anh)))*$",
        "", target,
    )
    if re.fullmatch(rf"(?:{_WEB} {_CHATGPT}|{_CHATGPT} (?:{_WEB}|tren (?:web|trinh duyet))|(?:https?://)?chatgpt\.com/?)", target):
        url = "https://chatgpt.com/"
        return ActionCommand(verb="open_url", args={"text": url}, raw=f'open_url "{url}"')
    select_only = bool(re.search(r"(?:^| )(?:tim(?: kiem)?|find) (?!va |roi |and )", start.group()))
    kind = "any"
    first = len(start.group().split())
    for key, pattern in _KINDS.items():
        prefix = re.match(rf"(?:the )?(?:{pattern}) (?:co ten |ten la |ten |named )?", target)
        if prefix:
            # File Explorer is an application, not a file called Explorer.
            if target == "file explorer":
                break
            first += len(prefix.group().split())
            target, kind = target[prefix.end():], key
            break
    if kind == "any" and (start.group().strip() == "start" or re.match(
        r"(?:quan sat|che do|nhac|bai hat|video|live observation|recording|listening|watching)\b", target
    )):
        return None
    if select_only and kind == "any":
        return None
    if kind in ("app", "any") and not re.match(r"^[a-z]:", target) and target != "desktop":
        target = re.sub(r" (?:app|desktop|ban desktop|tren may|tren windows|tren may tinh)$", "", target)
    words = list(re.finditer(r"\S+", original))
    if not target or first + len(target.split()) > len(words):
        return None
    name = original[words[first].start():words[first + len(target.split()) - 1].end()]
    quoted = name.startswith(('"', '“')) and name.endswith(('"', '”'))
    if quoted:
        name = name[1:-1].strip()
    elif (re.search(r"(?:^| )(?:roi|sau do|tiep theo|va|and|then|de toi|de minh|khong|nhung|type|click|bam|nhap) ", target)
          or re.search(r"[;&|<>?,]", name)):
        return None
    if not name or re.search(r'["*?<>|]', name) or "://" in name:
        return None
    # Only a single launch belongs to the disk resolver. Pass the full goal to
    # the planner when a second verb introduces playback, search or navigation.
    if not quoted and kind in ("app", "any") and not re.match(r"^[a-z]:|^\\\\", target):
        if re.search(r" (?:mo|bat|xem|nghe|phat|tim|truy cap|vao|open|watch|play|search|listen) ", target):
            return None
        if kind == "any" and re.fullmatch(r"you\s*tube", target):
            url = "https://www.youtube.com/"
            return ActionCommand(verb="open_url", args={"text": url}, raw=f'open_url "{url}"')
        if kind == "any" and re.match(r"you\s*tube ", target):
            return None
    if kind == "any" and (re.match(rf"{_WEB}\b", target)
                          or re.search(r"\b(?:web|trinh duyet|browser|website)\b", target)
                          or re.search(r"\.(?:com|io|vn|net|org|ai|dev|edu|gov|co|app)(?:/|$)", target)):
        return None
    if kind in ("app", "any"):
        if re.fullmatch(_CHATGPT, target):
            name = "ChatGPT"
        else:
            name = _SYNONYMS.get(target, name)
    # The kind is attached here only for a direct user intent, never parsed
    # from a model-generated action. Do not put search results in model memory.
    deep_search = bool(re.search(r"\b(?:tim|find)\b", start.group()))
    return ActionCommand(verb="open_app", args={"text": name, "lookup": kind, "select_only": select_only,
                                                "deep_search": deep_search},
                         raw="open_app " + json.dumps(name, ensure_ascii=False))



# Only installed package identities qualify. Exclude browser links and PWA shortcuts.
_PACKAGE_ID = re.compile(r"[\w.-]+_[a-zA-Z0-9]{13}![\w.-]+")
_catalog: dict[str, str] = {}
_refresh_at = 0.0


def _read_packages() -> dict[str, str]:
    # Fixed command: never interpolate the requested app name into PowerShell.
    shell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    command = (
        "$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.Encoding]::UTF8; "
        "Get-StartApps | Where-Object { $_.AppID -like '*!*' } | "
        "Select-Object Name,AppID | ConvertTo-Json -Compress"
    )
    proc = subprocess.run(
        [str(shell), "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True, timeout=6, check=True, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    data = json.loads(proc.stdout.decode("utf-8-sig") or "[]")
    found: dict[str, str] = {}
    for item in data if isinstance(data, list) else [data]:
        name, appid = item["Name"].strip().casefold(), item["AppID"]
        if name and _PACKAGE_ID.fullmatch(appid):
            if name in found and found[name] != appid:
                found[name] = ""  # ambiguous display name
            else:
                found[name] = appid
    return found


def packaged_target(name: str) -> str | None:
    """Called in a worker thread. Refresh periodically to pick up installs and removals."""
    global _catalog, _refresh_at
    if sys.platform != "win32":
        return None
    if time.monotonic() >= _refresh_at:
        try:
            _catalog = _read_packages()
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
            return None
        _refresh_at = time.monotonic() + 60
    appid = _catalog.get(name.strip().casefold().removesuffix(".exe"))
    return "shell:AppsFolder\\" + appid if appid else None
