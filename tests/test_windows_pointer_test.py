"""No Tk interpreter, desktop, cursor or Windows API required."""
import json
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from skydive_agent import windows_pointer_test as pointer


def _reader(x, y):
    def read(point):
        point._obj.x, point._obj.y = x, y
        return 1
    return read


def test_signed_physical_position_preferred(monkeypatch):
    user = SimpleNamespace(GetPhysicalCursorPos=_reader(-320, -7), GetCursorPos=Mock())
    monkeypatch.setattr(pointer.ctypes, 'windll', SimpleNamespace(user32=user), raising=False)
    assert pointer._cursor() == ((-320, -7), False)
    user.GetCursorPos.assert_not_called()


@pytest.mark.parametrize('physical', [None, Mock(return_value=0), Mock(side_effect=OSError)])
def test_cursor_fallback_and_failure(monkeypatch, physical):
    user = SimpleNamespace(GetCursorPos=_reader(-24, 53))
    if physical is not None:
        user.GetPhysicalCursorPos = physical
    monkeypatch.setattr(pointer.ctypes, 'windll', SimpleNamespace(user32=user), raising=False)
    assert pointer._cursor() == ((-24, 53), True)
    user.GetCursorPos = lambda _: 0
    with pytest.raises(OSError):
        pointer._cursor()


@pytest.fixture
def dialog(monkeypatch):
    tk = SimpleNamespace(Toplevel=Mock(), Canvas=Mock(), Label=Mock(), Frame=Mock(),
                         Button=Mock(), TclError=RuntimeError)
    monkeypatch.setitem(sys.modules, 'tkinter', tk)
    top, board = tk.Toplevel.return_value, tk.Canvas.return_value
    top.winfo_screenwidth.return_value = 1920
    top.winfo_screenheight.return_value = 1080
    top.winfo_fpixels.return_value = 96
    board.winfo_containing.return_value = board
    board.winfo_toplevel.return_value = top
    jobs = {}

    def schedule(fn):
        key = object()
        jobs[key] = fn
        return key

    top.after.side_effect = lambda delay, fn: schedule(fn)
    top.after_idle.side_effect = schedule
    top.after_cancel.side_effect = lambda key: jobs.pop(key, None)
    read = Mock()
    monkeypatch.setattr(pointer, '_cursor', read)
    results = []
    assert pointer.start(Mock(), results.append) is top
    assert not results
    top.mainloop.assert_not_called()
    top.wait_window.assert_not_called()
    bindings = {c.args[0]: c.args[1] for w in (top, board) for c in w.bind.call_args_list}
    top.destroy.side_effect = lambda: bindings['<Destroy>'](SimpleNamespace(widget=top))

    def click(dx=0, dy=0, offset=(0, 0), fallback=False, drag=0):
        x, y = board.create_text.call_args.args[:2]
        x, y = x + dx, y + dy
        bindings['<ButtonPress-1>'](SimpleNamespace(x=x+drag, y=y))
        event = SimpleNamespace(x=x, y=y, x_root=x-750, y_root=y+100)
        read.return_value = ((event.x_root + offset[0], event.y_root + offset[1]), fallback)
        bindings['<ButtonRelease-1>'](event)

    return SimpleNamespace(tk=tk, top=top, board=board, jobs=jobs, read=read, results=results,
                           click=click, bindings=bindings, close=top.protocol.call_args.args[1])


def test_three_distinct_targets_misses_retry_without_mapping_failure(dialog):
    d = dialog
    d.bindings['<ButtonRelease-1>'](None)  # no press on this board
    d.click(20, 20)  # outside the disk but inside its bounding box
    d.click(drag=40)  # dragging in is not a click
    d.read.assert_not_called()
    assert d.board.create_text.call_count == 1
    d.click(5, 12, offset=(-2, 0))  # boundary of mapping tolerance, not aim tolerance
    d.click(-8, 0, fallback=True)
    assert not d.results
    d.click()
    assert len({c.args[:2] for c in d.board.create_text.call_args_list}) == 3
    result, = d.results
    assert result['ok'] is True and result['hits'] == result['targets'] == 3
    assert result['misses'] == 2 and result['mapping_mismatches'] == 0
    assert result['max_aim_error_px'] == 40 and result['max_mapping_error_px'] == 2
    assert result['fallback_samples'] == 1 and 'GetCursorPos' in result['summary']
    assert json.loads(json.dumps(result, allow_nan=False)) == result
    assert not d.jobs
    d.close()
    assert len(d.results) == 1
    d.top.destroy.assert_called_once()


def test_coordinate_mismatch_and_wrong_widget_are_not_misses(dialog):
    d = dialog
    d.click(offset=(2, 1))
    d.board.winfo_containing.assert_called_once_with(*d.read.return_value[0])
    d.board.winfo_containing.return_value = None
    d.click()
    d.board.winfo_containing.return_value = d.board
    d.click()
    result, = d.results
    assert result['ok'] is False and 'Không khớp' in result['summary']
    assert result['mapping_mismatches'] == 2 and result['hit_test_failures'] == 1
    assert 'sai vùng' in result['summary']
    assert result['max_mapping_error_px'] == 2.236
    assert result['max_aim_error_px'] == result['misses'] == 0


@pytest.mark.parametrize('via', ['escape', 'wm', 'button', 'focus', 'timeout', 'parent', 'unreadable'])
def test_cancel_or_error_only_finishes_once(dialog, via):
    d = dialog
    d.click()
    d.bindings['<Destroy>'](SimpleNamespace(widget=d.board))
    d.top.focus_displayof.return_value = d.board
    d.bindings['<FocusOut>'](None)
    d.jobs.popitem()[1]()  # dispatch the latest job: internal focus transfer
    assert not d.results and len(d.jobs) == 1  # inactivity timer still armed
    d.bindings['<FocusOut>'](None)
    if via == 'escape':
        d.bindings['<Escape>'](None)
    elif via == 'wm':
        d.close()
    elif via == 'button':
        d.tk.Button.call_args.kwargs['command']()
    elif via == 'focus':
        d.top.focus_displayof.return_value = None
        d.jobs.popitem()[1]()
    elif via == 'timeout':
        d.jobs.pop(next(iter(d.jobs)))()  # dispatch the inactivity timer
    elif via == 'parent':
        d.bindings['<Destroy>'](SimpleNamespace(widget=d.top))
        d.top.destroy.assert_not_called()
    else:
        d.read.side_effect = OSError
        d.click()
    assert not d.jobs
    d.close()
    d.bindings['<Escape>'](None)
    result, = d.results
    assert result['ok'] is False and result['hits'] == 1 and result['summary']
    json.dumps(result, allow_nan=False)


def test_leaving_during_last_click_cancels_before_idle(dialog):
    d = dialog
    d.click()
    d.click()
    x, y = d.board.create_text.call_args.args[:2]
    event = SimpleNamespace(x=x, y=y, x_root=x-750, y_root=y+100)
    d.bindings['<ButtonPress-1>'](event)
    d.top.focus_displayof.return_value = None
    d.bindings['<FocusOut>'](None)
    d.bindings['<ButtonRelease-1>'](event)
    result, = d.results
    assert result['ok'] is False and result['hits'] == 2 and not d.jobs
    assert d.read.call_count == 2


def test_window_creation_failure(monkeypatch):
    tk = SimpleNamespace(Toplevel=Mock(side_effect=RuntimeError), TclError=RuntimeError)
    monkeypatch.setitem(sys.modules, 'tkinter', tk)
    results = []
    assert pointer.start(Mock(), results.append) is None
    result, = results
    assert result['ok'] is False and result['hits'] == 0 and result['summary']
