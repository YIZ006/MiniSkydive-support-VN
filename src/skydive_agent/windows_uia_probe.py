"""Read-only UIA preflight for Mini's own window. Run off the pumping Tk thread."""
import ctypes as ct
import json
import os
import subprocess
import sys


# The short-lived MTA process owns all UIA objects, even if a provider hangs.
_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$uia = [System.Windows.Automation.AutomationElement]
$root = $uia::FromHandle([IntPtr]$hwnd)
if ($root.Current.ProcessId -ne $owner -or ($root.Current.NativeWindowHandle -band 4294967295L) -ne $hwnd) { exit 2 }
$owned = [System.Windows.Automation.PropertyCondition]::new($uia::ProcessIdProperty, $owner)
$counts = @{controls=0; invoke=0; scroll=0}
foreach ($item in $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $owned)) {
    if (!$item.Current.IsControlElement) { continue }
    $counts.controls++
    if ($item.GetCurrentPropertyValue($uia::IsInvokePatternAvailableProperty)) { $counts.invoke++ }
    if ($item.GetCurrentPropertyValue($uia::IsScrollPatternAvailableProperty)) { $counts.scroll++ }
}
$counts | ConvertTo-Json -Compress
"""


def _own_root(hwnd, pid):
    user = ct.WinDLL('user32')
    user.GetAncestor.restype = ct.c_void_p

    def owned(handle):
        owner = ct.c_uint32()
        return user.GetWindowThreadProcessId(ct.c_void_p(handle), ct.byref(owner)) and owner.value == pid

    if owned(hwnd):
        root = user.GetAncestor(ct.c_void_p(hwnd), 2)  # GA_ROOT: Tk may supply its inner HWND.
        if root and owned(root):
            return root


def probe(hwnd: int) -> dict:
    """Success means UIA responded, not that any control can be operated."""
    if sys.platform != 'win32':
        return {'ok': False, 'summary': 'UIA chỉ có trên Windows.'}
    try:
        pid = os.getpid()
        root = _own_root(hwnd, pid) if type(hwnd) is int and 0 < hwnd <= 0xffffffff else None
        if not root:
            return {'ok': False, 'summary': 'UIA: không xác nhận được cửa sổ Mini.'}
        shell = os.path.join(os.environ['SystemRoot'], 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe')
        result = subprocess.run(
            [shell, '-NoProfile', '-NonInteractive', '-Mta', '-WindowStyle', 'Hidden', '-Command',
             f'$hwnd={root}; $owner={pid};' + _SCRIPT],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW, timeout=4, check=True)
        data = json.loads(result.stdout)
        counts = {key: data[key] for key in ('controls', 'invoke', 'scroll')}
        if not all(type(n) is int and 0 <= n <= counts['controls'] for n in counts.values()):
            raise ValueError
    except subprocess.TimeoutExpired:
        return {'ok': False, 'summary': 'UIA: hết thời gian kiểm tra cửa sổ Mini.'}
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return {'ok': False, 'summary': 'UIA: không kiểm tra được cửa sổ Mini.'}
    summary = ('UIA: thấy {controls} điều khiển trong Mini · {invoke} Invoke · {scroll} Scroll.'.format(**counts)
               if counts['controls'] else 'UIA: nhận diện cửa sổ Mini, không thấy điều khiển con.')
    return {'ok': True, 'summary': summary, **counts}
