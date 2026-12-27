"""Offline: neither user32 nor PowerShell is called on the host."""
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from skydive_agent import windows_uia_probe as uia


@pytest.fixture
def windows(monkeypatch):
    owners = {10: 42, 20: 42}

    def get_pid(hwnd, out):
        out._obj.value = owners.get(hwnd.value, 0)
        return int(bool(out._obj.value))

    user = Mock()
    user.GetWindowThreadProcessId.side_effect = get_pid
    user.GetAncestor.return_value = 20
    run = Mock()
    monkeypatch.setattr(uia, 'sys', SimpleNamespace(platform='win32'))
    monkeypatch.setattr(uia.ct, 'WinDLL', lambda _: user, raising=False)
    monkeypatch.setattr(uia.os, 'getpid', lambda: 42)
    monkeypatch.setenv('SystemRoot', r'C:\Windows')
    monkeypatch.setattr(uia.subprocess, 'CREATE_NO_WINDOW', 0x08000000, raising=False)
    monkeypatch.setattr(uia.subprocess, 'run', run)
    return owners, run


def test_non_windows(monkeypatch):
    monkeypatch.setattr(uia, 'sys', SimpleNamespace(platform='linux'))
    assert uia.probe(10)['ok'] is False


@pytest.mark.parametrize('hwnd', [0, -1, True, 2**32 + 10, '10;exit', 99])
def test_reject_invalid_handle(windows, hwnd):
    assert uia.probe(hwnd)['ok'] is False
    windows[1].assert_not_called()


@pytest.mark.parametrize('foreign', [10, 20])
def test_reject_foreign_input_or_root(windows, foreign):
    owners, run = windows
    owners[foreign] = 43
    assert uia.probe(10)['ok'] is False
    run.assert_not_called()


@pytest.mark.parametrize('counts', [dict(controls=3, invoke=2, scroll=1), dict(controls=0, invoke=0, scroll=0)])
def test_only_own_root_and_aggregate_capabilities(windows, counts):
    _, run = windows
    run.return_value.stdout = json.dumps(dict(counts, extra='private')).encode()
    result = uia.probe(10)
    assert result == dict(counts, ok=True, summary=result['summary'])
    assert result['summary'].startswith('UIA:') and 'private' not in json.dumps(result)
    argv, = run.call_args.args
    options = run.call_args.kwargs
    assert argv[0].endswith('powershell.exe')
    assert {'-NoProfile', '-NonInteractive', 'Hidden'} <= set(argv)
    assert '-ExecutionPolicy' not in argv and options['creationflags'] == 0x08000000
    assert 0 < options['timeout'] <= 5 and options['check']
    script = argv[-1]
    assert '$hwnd=20;' in script and '$owner=42;' in script
    assert script.index('::FromHandle') < script.index('.Current.ProcessId') < script.index('$root.FindAll')
    assert not any(s in script for s in ('RootElement', '.Name', '.Value', '.Invoke(', '.SetFocus(', '.Scroll('))


@pytest.mark.parametrize('failure', [FileNotFoundError(), uia.subprocess.TimeoutExpired('ps', 4),
                                     uia.subprocess.CalledProcessError(2, 'ps')])
def test_shell_failure(windows, failure):
    windows[1].side_effect = failure
    result = uia.probe(10)
    assert result['ok'] is False and result['summary']


@pytest.mark.parametrize('output', [b'private', b'null', b'{}', b'{"controls":1,"invoke":2,"scroll":0}',
                                    b'{"controls":0,"invoke":false,"scroll":0}'])
def test_invalid_result_is_not_success(windows, output):
    windows[1].return_value.stdout = output
    result = uia.probe(10)
    assert result['ok'] is False and 'private' not in result['summary']
