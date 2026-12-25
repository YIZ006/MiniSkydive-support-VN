"""Optional per-user launch at Windows sign-in. No registration on import."""
from pathlib import Path
import os
import sys

RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"


def target(packaged):
    if packaged:
        return "MiniSkydiveVN", f'"{sys.executable}"'
    bat = Path(__file__).resolve().parents[2] / "windows" / "start_windows.bat"
    cmd = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "cmd.exe"
    return "MiniSkydiveSource", f'"{cmd}" /d /s /c ""{bat}""'


def enabled(packaged):
    if sys.platform != "win32":
        return False
    import winreg
    name, command = target(packaged)
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN) as key:
            return winreg.QueryValueEx(key, name) == (command, winreg.REG_SZ)
    except OSError:
        return False


def configure(packaged, active):
    import winreg
    name, command = target(packaged)
    if active and len(command) > 260:
        raise ValueError("Đường dẫn quá dài để khởi động cùng Windows.")
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN, 0,
                            winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as key:
        if active:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, command)
        else:
            try:
                if winreg.QueryValueEx(key, name) == (command, winreg.REG_SZ):
                    winreg.DeleteValue(key, name)
            except FileNotFoundError:
                pass


def app_icon():
    folder = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    return folder / "assets" / "MiniSkydive.ico"


def identify_app():
    """Group the settings and setup windows under Mini instead of Python."""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("YIZ006.MiniSkydive.VN")


def brand(win, header=None):
    if not hasattr(win, "tk"):
        return
    import tkinter as tk
    icon = app_icon()
    try:
        if win.master is None:
            win.iconbitmap(default=str(icon))
        win.iconbitmap(str(icon))
        if header is not None:
            image = tk.PhotoImage(master=win, file=str(icon.with_suffix(".png")))
            win.brand_image = image.subsample(8)
            tk.Label(header, image=win.brand_image, bg=header.cget("bg"), bd=0).pack(side="left", padx=(0, 9))
    except (tk.TclError, OSError):
        pass
