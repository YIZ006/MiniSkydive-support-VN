"""Per-user Windows DPAPI storage for the two optional HTTP providers."""
from __future__ import annotations

import ctypes
import os
from pathlib import Path
import sys
import tempfile


class _Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]


def _protect(data: bytes, *, decrypt: bool = False) -> bytes:
    buf = ctypes.create_string_buffer(data)
    source = _Blob(len(data), ctypes.addressof(buf))
    result = _Blob()
    api = ctypes.WinDLL("crypt32", use_last_error=True)
    fn = api.CryptUnprotectData if decrypt else api.CryptProtectData
    # CRYPTPROTECT_UI_FORBIDDEN. No machine scope, only the current Windows user.
    if not fn(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.memset(result.data, 0, result.size)
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(result.data))


def _path(provider: str) -> Path:
    if provider not in ("Agnes", "xKiro"):
        raise ValueError("Unknown provider")
    return Path(os.environ["LOCALAPPDATA"]) / "MiniSkydive" / (provider.lower() + ".dpapi")


def read_key(provider: str) -> str:
    if getattr(sys, "frozen", False) and sys.platform == "win32":
        from ..windows_setup import load_profile
        return load_profile().get(provider, "")
    if sys.platform == "win32" and os.getenv("LOCALAPPDATA"):
        try:
            return _protect(_path(provider).read_bytes(), decrypt=True).decode("ascii")
        except (OSError, UnicodeError):
            pass
    return os.getenv(provider.upper() + "_API_KEY", "").strip()


def save_key(provider: str, value: str) -> None:
    path = _path(provider)
    value = value.strip()
    prefix = {"Agnes": "sk-", "xKiro": "sk-xt-"}[provider]
    if provider == "Agnes" and value.startswith("sk-xt-"):
        raise ValueError("Hãy nhập khóa xKiro vào ô xKiro.")
    if not value.startswith(prefix) or not value.isascii() or not value.isprintable() or " " in value or len(value) < 16:
        raise ValueError(f"Khóa {provider} phải bắt đầu bằng {prefix} và không có khoảng trắng.")
    data = _protect(value.encode("ascii"))
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


if __name__ == "__main__":
    import getpass
    name = sys.argv[1]
    key = getpass.getpass(f"{name} API key (hidden): ").strip()
    save_key(name, key)
    if read_key(name) != key:
        raise SystemExit("Key could not be verified")
    print(f"{name} key saved and verified with Windows DPAPI.")
