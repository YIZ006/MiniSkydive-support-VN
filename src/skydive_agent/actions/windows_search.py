"""On-demand Windows name lookup. Workers only enumerate; the event loop opens one target."""
from __future__ import annotations

import asyncio
import ctypes
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
import os
from pathlib import Path
import re
import shutil
import stat
import threading
from typing import Awaitable, Callable

from . import windows_launch as launch


def folded(name: str) -> str:
    if name.isascii():
        name = name.lower()
    else:
        name = launch._plain(name)
    return " ".join(name.replace("_", " ").replace("-", " ").split())


def drives() -> list[Path]:
    k = ctypes.windll.kernel32
    mask = k.GetLogicalDrives()
    roots = [Path(chr(65 + i) + ":\\") for i in range(26) if mask & (1 << i)]
    return [p for p in roots if k.GetDriveTypeW(str(p)) in (2, 3)]


def favorites() -> list[Path]:
    home = Path.home()
    roots = [home / folder for folder in ("Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos")]
    if os.getenv("OneDrive"):
        roots.append(Path(os.environ["OneDrive"]))
    return [*roots, home]


def _shortcuts():
    for key in ("APPDATA", "PROGRAMDATA", "USERPROFILE", "PUBLIC"):
        if not os.getenv(key):
            continue
        base = Path(os.environ[key])
        menu = key in ("APPDATA", "PROGRAMDATA")
        root = base / "Microsoft/Windows/Start Menu/Programs" if menu else base / "Desktop"
        try:
            for p in root.rglob("*.lnk") if menu else root.glob("*.lnk"):
                yield p
        except OSError:
            continue


def _registered():
    """Per-user and machine-wide Windows App Paths, including 32-bit software."""
    import winreg
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, r"Software\Microsoft\Windows\CurrentVersion\App Paths",
                                    0, winreg.KEY_READ | view) as root:
                    for i in range(winreg.QueryInfoKey(root)[0]):
                        try:
                            alias = winreg.EnumKey(root, i)
                            path = os.path.expandvars(winreg.QueryValue(root, alias).strip('"'))
                            if path.lower().endswith(".exe") and re.match(r"^[A-Za-z]:[\\/]", path):
                                yield Path(alias).stem, Path(path)
                        except (OSError, AttributeError):
                            continue
            except OSError:
                continue


@dataclass(frozen=True)
class Hit:
    title: str
    target: str
    category: str
    confirm: bool = False

    def row(self):
        detail = "Ứng dụng Windows" if self.target.startswith("shell:AppsFolder") else self.target
        return {"title": self.title, "detail": detail, "kind": self.category, "confirm": self.confirm}


# A portable executable, shortcut or script found anywhere on disk needs an
# explicit click. Only trusted launcher sources and common documents auto-open.
_DOCUMENTS = set(
    ".txt .md .log .csv .doc .docx .xls .xlsx .ppt .pptx .pdf .rtf .odt .ods .odp "
    ".jpg .jpeg .png .gif .bmp .webp .tif .tiff .heic .mp3 .wav .m4a .flac .mp4 .mkv "
    ".mov .avi .webm .zip .rar .7z .json .xml .srt".split()
)


def _file_hit(path: Path, folder: bool) -> Hit:
    if folder:
        return Hit(path.name or str(path), str(path), "Thư mục")
    ext = path.suffix.lower()
    return Hit(path.name, str(path), "Chương trình" if ext == ".exe" else "Tệp", ext not in _DOCUMENTS)


def _score(needle: str, title: str, stem: bool) -> int:
    label = folded(title)
    if needle == label:
        return 0
    if stem and needle == label.rpartition(".")[0]:
        return 1
    if (" " in needle or " " in label) and needle.replace(" ", "") == (label.rsplit(".", 1)[0] if stem else label).replace(" ", ""):
        return 1
    if needle in label:
        return 2 if label.startswith(needle) else 3
    return 4


# Negative lookups reuse the packed names for directories whose metadata has
# not changed. Keep the cache bounded, process-local, and independent of the LLM.
@lru_cache(maxsize=80000)
def _listing(folder: str, modified: int) -> tuple[tuple[str, ...], str]:
    children, names = [], []
    with os.scandir(folder) as entries:
        for entry in entries:
            names.append(entry.name)
            try:
                if entry.is_dir(follow_symlinks=False) and not (
                    getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)
                    & stat.FILE_ATTRIBUTE_REPARSE_POINT
                ):
                    children.append(entry.name)
            except OSError:
                continue
    return tuple(children), folded("\0".join(names))


class Search:
    def __init__(self, name: str, kind: str, select_only=False, *, deep_search=False):
        self.select_only = select_only
        self.deep_search = deep_search or select_only
        self.name = name
        self.kind = kind
        self.needle = folded(name)
        self.stop = threading.Event()
        self._lock = threading.Lock()
        self._hits: dict[str, tuple[int, Hit]] = {}
        self.visited = 0
        self.skipped = 0
        self.truncated = False
        self._worst = 4

    def record(self, score: int, hit: Hit):
        if score > 3:
            return
        if score >= self._worst:
            self.truncated = True
            return
        key = os.path.normcase(hit.target)
        with self._lock:
            if key in self._hits and self._hits[key][0] <= score:
                return
            if len(self._hits) >= 200 and key not in self._hits:
                self.truncated = True
                worst = max(self._hits, key=lambda k: self._hits[k][0])
                self._worst = self._hits[worst][0]
                if self._worst <= score:
                    return
                del self._hits[worst]
            self._hits[key] = (score, hit)

    def results(self):
        with self._lock:
            return sorted(self._hits.values(), key=lambda pair: pair[0])

    def exact(self):
        rows = self.results()
        if rows and rows[0][0] < 2:
            return [h for score, h in rows if score == rows[0][0]]
        return []

    def apps(self, aliases):
        """Prefer registered native entries over similarly named web shortcuts."""
        mapped = aliases.get(self.name.casefold(), self.name)
        if mapped == "ms-settings:":
            self.record(0, Hit(self.name, mapped, "Ứng dụng"))
            return
        key = self.needle.removesuffix(".exe")
        # Resolve common Windows tools before starting PowerShell on a cold launch.
        if not self.deep_search and mapped.lower().endswith(".exe") and self.name.casefold() in aliases:
            system = Path(os.environ.get("SystemRoot", r"C:\Windows"))
            for folder in (system / "System32", system):
                target = folder / mapped
                if target.is_file():
                    self.record(0, Hit(self.name, str(target), "Ứng dụng"))
                    return
        # Warm the current user's Start list, then match display names with accents folded.
        launch.packaged_target(self.name)
        for title, appid in launch._catalog.items():
            if appid:
                self.record(_score(key, title, False),
                            Hit(title, "shell:AppsFolder\\" + appid, "Ứng dụng"))
        if self.exact():
            return
        for alias, path in _registered():
            score = min(_score(key, alias, False), _score(key, path.stem, False))
            if score < 4 and path.is_file():
                self.record(score, Hit(alias, str(path), "Ứng dụng"))
        if self.exact():
            return
        if re.fullmatch(r"[\w .+()-]+", mapped):
            target = shutil.which(mapped if mapped.lower().endswith(".exe") else mapped + ".exe")
            if target and os.path.isabs(target):
                self.record(0, Hit(self.name, target, "Ứng dụng", Path(target).parent == Path.cwd()))
                return
        for path in _shortcuts():
            if self.stop.is_set():
                return
            score = _score(key, path.stem, False)
            if score >= 4:
                continue
            # Desktop links may point at an arbitrary command or website.
            desktop = path.parent.name.lower() == "desktop" or key == "chatgpt"
            self.record(score, Hit(path.stem, str(path), "Lối tắt", desktop))

    def visit(self, folder):
        if self.stop.is_set():
            return ()
        try:
            info = os.stat(folder, follow_symlinks=False)
            if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                return ()
            children, names = _listing(folder, info.st_mtime_ns)
            self.visited += 1
            if self.needle in names or self.needle.replace(" ", "") in names.replace(" ", ""):
                with os.scandir(folder) as entries:
                    for entry in entries:
                        if self.stop.is_set():
                            return ()
                        is_dir = entry.is_dir(follow_symlinks=False)
                        if self.kind == "folder" and not is_dir or self.kind == "file" and is_dir:
                            continue
                        if self.kind == "app" and (is_dir or not entry.name.lower().endswith(".exe")):
                            continue
                        score = _score(self.needle, entry.name, not is_dir)
                        if score <= 3:
                            self.record(score, _file_hit(Path(entry.path), is_dir))
            return children
        except OSError:
            self.skipped += 1
            return ()

    def scan(self, roots, priority):
        # Breadth-first across all drives. Heavy system and dependency trees
        # remain searchable but must not starve a user's other drives.
        slow = {"windows", "programdata", "appdata", "$recycle.bin", "system volume information",
                "program files", "program files (x86)", "node_modules", ".git", ".venv", ".gradle",
                "windowsapps", "__pycache__", ".cache", ".codex", "libraries", "winsxs"}
        queue = deque(str(p) for p in [*priority, *roots])
        first_scope = True
        later = deque()
        seen = set()
        with ThreadPoolExecutor(max_workers=4, thread_name_prefix="local-names") as pool:
            while (queue or later) and not self.stop.is_set():
                pending = queue or later
                batch = []
                while pending and len(batch) < 48:
                    folder = pending.popleft()
                    key = os.path.normcase(folder)
                    if key not in seen:
                        seen.add(key)
                        batch.append(folder)
                for folder, children in zip(batch, pool.map(self.visit, batch)):
                    for child in children:
                        dest = later if pending is later or child.casefold() in slow else queue
                        dest.append(os.path.join(folder, child))
                if first_scope and self.exact() and not self.select_only:
                    # The non-recursive shell folders form the first search scope.
                    return
                first_scope = False

    def run(self, aliases):
        if not self.needle:
            raise ValueError("Hãy nhập tên cần tìm.")
        if re.match(r"^[a-zA-Z]:[\\/]", self.name):
            path = Path(self.name)
            if Path(path.anchor) not in drives() or not path.exists():
                return
            folder = path.is_dir()
            if self.kind == "folder" and not folder or self.kind == "file" and folder:
                return
            if self.kind == "app" and path.suffix.lower() not in (".exe", ".lnk"):
                return
            self.record(0, _file_hit(path, folder))
            return
        if any(c in self.name for c in ":\\/"):
            return
        if self.kind in ("any", "app"):
            self.apps(aliases)
            if self.exact() or self.stop.is_set():
                return
        if not self.deep_search:
            # Ordinary opens never traverse disks. Check only direct children
            # of common folders, and never treat a loose executable as an app.
            if self.kind != "app":
                for folder in favorites():
                    if self.stop.is_set():
                        return
                    self.visit(str(folder))
            return
        roots = drives()
        priority = [p for p in favorites() if Path(p.anchor) in roots and p.is_dir()]
        self.scan(roots, priority)


# The picker receives snapshots only. It can return a previously displayed hit,
# never a user-supplied path. A cancelled worker cannot dispatch any shell action.
Picker = Callable[[Search, asyncio.Task], Awaitable[Hit | None]]


async def open_named(name: str, kind: str, aliases: dict, picker: Picker | None = None, select_only=False,
                     *, deep_search=False):
    query = Search(name, kind, select_only, deep_search=deep_search)
    worker = asyncio.create_task(asyncio.to_thread(query.run, aliases))
    try:
        chosen = None
        if query.deep_search and picker:
            chosen = await picker(query, worker)
        if chosen is None:
            await worker
            matches = query.exact()
            if len(matches) == 1 and not matches[0].confirm and not select_only:
                chosen = matches[0]
            elif not query.deep_search:
                noun = {"folder": "thư mục", "file": "tệp", "app": "ứng dụng"}.get(kind, "mục")
                target = f"{noun} {name}" if kind != "any" else name
                if matches:
                    raise RuntimeError(f"Cần xác nhận {noun} này. Nói “Tìm và mở {target}” để chọn.")
                raise RuntimeError(f"Chưa thấy {noun} này. Bạn có thể ghi rõ tên hoặc nói “Tìm và mở {target}”.")
            elif query.results():
                raise RuntimeError("Có nhiều kết quả hoặc cần xác nhận. Hãy chọn trong MiniSkydive Windows.")
            else:
                raise RuntimeError(f"Không tìm thấy {name!r} trong các vị trí có quyền truy cập.")
        if chosen not in [row for _, row in query.results()]:
            raise RuntimeError("Danh sách kết quả đã thay đổi. Hãy tìm lại.")
        if not chosen.target.startswith(("shell:AppsFolder\\", "ms-settings:")) and not os.path.exists(chosen.target):
            raise RuntimeError("Tệp đã bị đổi tên hoặc di chuyển. Hãy tìm lại.")
        os.startfile(chosen.target)  # type: ignore[attr-defined]
    finally:
        query.stop.set()
        if not worker.done():
            worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
