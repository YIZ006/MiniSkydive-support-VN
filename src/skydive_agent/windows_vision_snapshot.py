"""One opt-in foreground crop, in memory. Call off the Tk thread with Mini hidden.

MSS captures *visible pixels*, including overlays. UIA metadata is best effort,
not a redaction mechanism or an atomic snapshot of changing window contents.
"""
import ctypes as ct
from ctypes import wintypes as wt
import json
import os
import subprocess
import sys

from PIL import Image


# Only HWND/PID integers from Win32 go into this command, never window text.
# Keep UIA out of the host process: a stalled provider must not strand a Tk worker.
_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$uia = [System.Windows.Automation.AutomationElement]
$root = $uia::FromHandle([IntPtr]$hwnd)
if ($root.Current.ProcessId -ne $owner -or ($root.Current.NativeWindowHandle -band 4294967295L) -ne $hwnd) { exit 2 }
$controls = [System.Windows.Automation.PropertyCondition]::new($uia::IsControlElementProperty, $true)
$types = @('Button','CheckBox','ComboBox','Edit','Hyperlink','ListItem','MenuItem','RadioButton',
           'ScrollBar','Slider','Spinner','SplitButton','TabItem','TreeItem')
$rows = @()
foreach ($item in $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $controls)) {
    try {
        $c = $item.Current
        if ($c.IsPassword -or $c.IsOffscreen -or !$c.IsEnabled) { continue }
        $kind = $c.ControlType.ProgrammaticName -replace '^ControlType\.', ''
        if ($kind -notin $types) { continue }
        $r = $c.BoundingRectangle
        if ($r.IsEmpty -or $r.Width -le 0 -or $r.Height -le 0) { continue }
        $box = @([int][Math]::Floor($r.Left), [int][Math]::Floor($r.Top),
                 [int][Math]::Ceiling($r.Right), [int][Math]::Ceiling($r.Bottom))
        $name = ''
        if ($kind -notin @('Edit','ComboBox','Spinner')) {
            $name = [string]$c.Name
            $name = $name.Substring(0, [Math]::Min(160, $name.Length))
        }
        $rows += @{box=$box; name=$name}
        if ($rows.Count -ge 512) { break }
    } catch [System.Windows.Automation.ElementNotAvailableException] { continue }
}
ConvertTo-Json -InputObject $rows -Depth 4 -Compress
"""


def _foreground():
    user = ct.WinDLL('user32')
    user.GetForegroundWindow.restype = user.GetDesktopWindow.restype = user.GetShellWindow.restype = wt.HWND
    hwnd = user.GetForegroundWindow()
    if not hwnd or hwnd in (user.GetDesktopWindow(), user.GetShellWindow()):
        raise RuntimeError('No application window')
    handle = wt.HWND(hwnd)
    pid = wt.DWORD()
    classname = ct.create_unicode_buffer(256)
    if (not user.GetWindowThreadProcessId(handle, ct.byref(pid)) or not pid.value or pid.value == os.getpid()
            or not user.IsWindowVisible(handle) or user.IsIconic(handle)
            or not user.GetClassNameW(handle, classname, len(classname))
            or classname.value in {'Progman', 'WorkerW', 'Shell_TrayWnd', 'Shell_SecondaryTrayWnd'}):
        raise RuntimeError('Invalid foreground window')
    # DWMWA_EXTENDED_FRAME_BOUNDS: physical pixels, excluding invisible resize margins.
    rect = wt.RECT()
    if ct.WinDLL('dwmapi').DwmGetWindowAttribute(handle, 9, ct.byref(rect), ct.sizeof(rect)) != 0:
        raise RuntimeError('Window bounds unavailable')
    return hwnd, pid.value, (rect.left, rect.top, rect.right, rect.bottom)


def _clip(box, bounds):
    x, y, u, v = box
    left, top, right, bottom = bounds
    return max(x, left), max(y, top), min(u, right), min(v, bottom)


def _decode(raw, bounds):
    if not isinstance(raw, bytes) or len(raw) > 1024 * 1024:
        raise ValueError
    rows = json.loads(raw.decode('utf-8-sig'))
    if not isinstance(rows, list) or len(rows) > 512:
        raise ValueError
    left, top = bounds[:2]
    controls = []
    for row in rows:
        if not isinstance(row, dict) or row.keys() != {'box', 'name'}:
            raise ValueError
        box, name = row['box'], row['name']
        if (not isinstance(box, list) or len(box) != 4
                or not all(type(n) is int and -2**31 <= n < 2**31 for n in box)
                or box[0] >= box[2] or box[1] >= box[3]
                or not isinstance(name, str) or len(name) > 160):
            raise ValueError
        x, y, u, v = _clip(box, bounds)
        if x < u and y < v:
            label = ''.join(c if c.isprintable() else ' ' for c in name).strip()
            controls.append({'box': [x-left, y-top, u-left, v-top], 'name': label})
    return controls


def _uia(hwnd, pid, bounds):
    try:
        shell = os.path.join(os.environ['SystemRoot'], 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe')
        result = subprocess.run(
            [shell, '-NoProfile', '-NonInteractive', '-Mta', '-WindowStyle', 'Hidden', '-Command',
             f'$hwnd={hwnd}; $owner={pid};' + _SCRIPT],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW, timeout=4, check=True)
        controls = _decode(result.stdout, bounds)
        return controls, 'ok' if controls else 'empty'
    except subprocess.TimeoutExpired:
        return [], 'timeout'
    except (OSError, subprocess.SubprocessError, KeyError, ValueError, RecursionError):
        return [], 'unavailable'


def capture() -> tuple[Image.Image, list[dict], str]:
    """Return native RGB crop, half-open image-relative UIA controls and UIA status."""
    if sys.platform != 'win32':
        raise RuntimeError('Windows required')
    try:
        import mss
    except ImportError:
        raise RuntimeError('MSS unavailable') from None
    try:
        target = _foreground()
        hwnd, pid, rect = target
        with (getattr(mss, 'MSS', None) or mss.mss)() as camera:
            desktop = camera.monitors[0]
            x, y = desktop['left'], desktop['top']
            bounds = _clip(rect, (x, y, x + desktop['width'], y + desktop['height']))
            left, top, right, bottom = bounds
            width, height = right-left, bottom-top
            if width <= 0 or height <= 0 or width * height > 24_000_000:
                raise RuntimeError('Window outside desktop')
            if _foreground() != target:
                raise RuntimeError('Foreground changed')
            shot = camera.grab(dict(left=left, top=top, width=width, height=height))
            if _foreground() != target or shot.size != (width, height):
                raise RuntimeError('Foreground changed')
            image = Image.frombytes('RGB', (width, height), shot.rgb)
        controls, status = _uia(hwnd, pid, bounds)
        if _foreground() != target:
            raise RuntimeError('Foreground changed')
        return image, controls, status
    except (mss.ScreenShotError, OSError, ValueError, IndexError, KeyError):
        raise RuntimeError('Window capture unavailable') from None
