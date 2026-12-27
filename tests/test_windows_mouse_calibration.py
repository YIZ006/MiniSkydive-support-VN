"""No OS input. Exercise the real executor with the final SendInput boundary replaced."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from skydive_agent import windows_action_probe as probe, windows_mouse_probe as mouse
from skydive_agent import windows_calibration as calibration
from skydive_agent.actions import windows_executor as win


P = (180, 100)
Q = (320, 100)


def test_only_verified_events_count():
    down = (mouse.DOWN, P, 1)
    up = (mouse.UP, P, 0)
    assert mouse.received([down, up], 'click', P)
    for events in ([], [down], [up, down], [down, up, up], [down, (mouse.UP, Q, 0)]):
        assert not mouse.received(events, 'click', P)
    assert mouse.received([down, up, (mouse.DOUBLE, P, 1), up], 'double_click', P)
    assert not mouse.received([down, up], 'double_click', P)
    assert mouse.received([(mouse.RIGHT, P, 2), (mouse.RELEASE, P, 0)], 'right_click', P)
    assert mouse.received([(mouse.WHEEL, P, (-120 & 65535) << 16)], 'scroll', P)
    assert not mouse.received([(mouse.WHEEL, P, 120 << 16)], 'scroll', P)
    end = (mouse.UP, Q, 0)
    assert mouse.received([down, (mouse.MOVE, (220, 100), 1), end], 'drag', P, Q)
    assert not mouse.received([down, end], 'drag', P, Q)
    assert not mouse.received([down, (mouse.MOVE, Q, 0), end], 'drag', P, Q)
    assert mouse.unpack(0xfffeffff) == (-1, -2)


def test_no_credit_for_skipped_or_old_synthetic_test():
    data = dict(ok=True, cancelled=False, total=100, attempts=100, hits=100)
    assert not probe.valid_actions(data, 100)
    rounds = data['rounds'] = probe.empty_rounds()
    for key in ('vision', 'private'):
        extras = probe.CHALLENGES if key == 'vision' else probe.EXTRA
        rounds[key].update(status='passed', hits=100, attempts=100, extras=dict.fromkeys(extras, True))
    rounds['vision'].update(mean_px=.5, max_px=1)
    assert not probe.valid_actions(data, 100)
    rounds['physical']['status'] = 'skipped'
    assert probe.valid_actions(data, 100)
    assert 'chưa đo' in list(probe.scores(data))[-1][1]
    rounds['physical']['hits'] = 1
    assert not probe.valid_actions(data, 100)
    rounds['physical'] = dict(rounds['private'])
    assert probe.valid_actions(data, 100)
    rounds['private']['extras']['drag'] = False
    assert not probe.valid_actions(data, 100)
    rounds['private']['extras']['drag'] = True
    rounds['vision']['max_px'] = float('nan')
    assert not probe.valid_actions(data, 100)


def test_inline_consent_defaults_to_skip(monkeypatch):
    import tkinter as tk
    buttons = {}
    monkeypatch.setattr(tk, 'Frame', Mock())
    monkeypatch.setattr(tk, 'Label', Mock())
    def button(tk, panel, name, command, p, **kwargs):
        buttons[name] = Mock(invoke=command)
        return buttons[name]
    monkeypatch.setattr(probe, 'make_button', button)
    decide = Mock()
    probe.ask_physical(object(), 100, int, decide)
    decide.assert_not_called()
    buttons['Bỏ qua'].focus_set.assert_called_once()
    buttons['Bỏ qua'].invoke()
    decide.assert_called_once_with(False)


@pytest.fixture
def simulated(monkeypatch):
    receiver = SimpleNamespace(hwnd=77, check=Mock(), events=[], active=False, physical=False)
    state = SimpleNamespace(pt=(0, 0), stamp=10, flags=[], stop=False, hwnd=77)
    monkeypatch.setattr(calibration, '_verified', None)
    monkeypatch.setattr(win, 'enable_windows_dpi_awareness', lambda: None)
    monkeypatch.setattr(win, 'check_windows_uipi_target', lambda *args: (True, ''))
    for name in ('get_windows_virtual_bounds', 'get_windows_primary_bounds'):
        monkeypatch.setattr(win, name, lambda: (0, 0, 1920, 1080))
    monkeypatch.setattr(mouse, 'cursor', lambda: state.pt)
    monkeypatch.setattr(mouse, 'input_tick', lambda: state.stamp)
    monkeypatch.setattr(mouse, 'interrupted', lambda drag=False: state.stop)
    monkeypatch.setattr(mouse, 'target_at', lambda pt: state.hwnd)
    def fake_send(self, items):
        for item in items:
            mi = item.u.mi
            assert item.type == win.INPUT_MOUSE and mi.dwExtraInfo == win.SYNTHETIC_WIN_TAG
            state.flags.append(mi.dwFlags)
            state.stamp += 1
            if mi.dwFlags & win.MOUSEEVENTF_MOVE:
                state.pt = round(mi.dx*1919/65535), round(mi.dy*1079/65535)
    monkeypatch.setattr(win.WindowsExecutor, '_send_inputs', fake_send)
    return mouse.BoardExecutor(receiver), state


def test_default_executor_refuses_physical_even_after_previous_consent(simulated):
    ex, s = simulated
    ex.consent()
    other = mouse.BoardExecutor(SimpleNamespace(physical=False, active=True))
    with pytest.raises(RuntimeError):
        other._send_inputs([other._mouse_input(win.MOUSEEVENTF_LEFTDOWN)])
    with pytest.raises(ValueError):
        ex.run('type', P)
    assert not s.flags


@pytest.mark.parametrize('verb', ['click', *probe.EXTRA])
def test_physical_production_dispatch_is_not_receipt(simulated, verb):
    ex, s = simulated
    ex.consent()
    end = Q if verb == 'drag' else None
    ex.run(verb, P, end)
    assert s.pt == (end or P)
    assert s.flags[0] & win.MOUSEEVENTF_MOVE
    assert s.flags[-1] == {'right_click':win.MOUSEEVENTF_RIGHTUP, 'scroll':win.MOUSEEVENTF_WHEEL}.get(verb, win.MOUSEEVENTF_LEFTUP)
    assert not mouse.received(ex.receiver.events, verb, P, end)
    ex.guard(end or P)


@pytest.mark.parametrize('reason', ['esc', 'focus', 'moved', 'input', 'layout', 'uipi'])
def test_stop_before_sending(simulated, monkeypatch, reason):
    ex, s = simulated
    ex.consent()
    if reason == 'esc':
        s.stop = True
    elif reason == 'focus':
        ex.receiver.check.side_effect = RuntimeError('focus lost')
    elif reason == 'moved':
        s.pt = (1, 2)
    elif reason == 'input':
        s.stamp += 1
    elif reason == 'layout':
        ex.desktop = (-100, 0, 2020, 1080)
    else:
        monkeypatch.setattr(win, 'check_windows_uipi_target', lambda *a: (False, 'elevated'))
    with pytest.raises(RuntimeError):
        ex.run('click', P)
    assert not s.flags


def test_stop_between_move_and_press(simulated):
    ex, s = simulated
    ex.consent()
    s.hwnd = 78
    with pytest.raises(RuntimeError):
        ex.run('click', P)
    assert len(s.flags) == 1 and s.flags[0] & win.MOUSEEVENTF_MOVE


def test_drag_interruption_only_releases_held_button(simulated):
    ex, s = simulated
    ex.consent()
    def check(point):
        if win.MOUSEEVENTF_LEFTDOWN in s.flags:
            raise RuntimeError('stop')
    ex.receiver.check.side_effect = check
    with pytest.raises(RuntimeError, match='stop'):
        ex.run('drag', P, Q)
    assert s.flags[1:] == [win.MOUSEEVENTF_LEFTDOWN, win.MOUSEEVENTF_LEFTUP]
    assert not ex.dragging


@pytest.mark.parametrize('fault', ['moved', 'obscured', 'closed', 'outside', 'capture', 'focus'])
def test_hwnd_guard_rejects_unsafe_board(monkeypatch, fault):
    rec = object.__new__(mouse.Receiver)
    rec.hwnd, rec.root, rec.bounds = 77, 66, (100, 50, 500, 200)
    rec.physical, rec.stopped = True, fault == 'closed'
    def origin(hwnd, pos):
        pos._obj.x, pos._obj.y = (101 if fault == 'moved' else 100), 50
        return True
    def size(hwnd, rect):
        rect._obj.right, rect._obj.bottom = 500, 200
        return True
    rec.user = SimpleNamespace(GetCapture=lambda: 88 if fault == 'capture' else None,
                               ClientToScreen=origin, GetClientRect=size)
    monkeypatch.setattr(mouse, 'foreground', lambda: 67 if fault == 'focus' else 66)
    monkeypatch.setattr(mouse, 'target_at', lambda pt: 78 if fault == 'obscured' else 77)
    with pytest.raises(RuntimeError):
        rec.check((99, 100) if fault == 'outside' else P)


def test_bad_post_or_private_intervention_never_switches_to_physical(simulated, monkeypatch):
    ex, state = simulated
    ex.receiver.bounds = (100, 50, 500, 200)
    def post(self, verb, point, args, end, *, expected_hwnd, confined):
        assert expected_hwnd == 77
        confined(expected_hwnd, mouse.DOWN, 80 | (50 << 16))
        state.stamp += 1
        confined(expected_hwnd, mouse.UP, 80 | (50 << 16))
    monkeypatch.setattr(win.WindowsExecutor, '_window_mouse', post)
    with pytest.raises(RuntimeError, match='chuột riêng'):
        ex.run('click', P)
    assert not state.flags and not ex.receiver.physical


def test_direct_demo_not_available_for_saved_setup():
    wizard = object.__new__(calibration.Wizard)
    wizard.save = Mock()
    wizard.mouse_demo()
    wizard.save.assert_not_called()


def test_confirmation_release_is_not_an_interruption_before_countdown(simulated, monkeypatch):
    ex, s = simulated
    ex.receiver.user = SimpleNamespace(GetCapture=lambda: None)
    clock = [0.0]
    monkeypatch.setattr(mouse, 'time', SimpleNamespace(monotonic=lambda: clock[0]))
    quiet = mouse.QuietStart()
    assert not quiet.ready(ex.receiver, P)
    clock[0] = .3
    s.stamp += 1  # button released after confirmation
    assert not quiet.ready(ex.receiver, P)
    clock[0] = .5
    assert not quiet.ready(ex.receiver, P)
    clock[0] = .8
    assert quiet.ready(ex.receiver, P)
    ex.consent()
    ex.guard(P)
    s.stamp += 1
    with pytest.raises(RuntimeError):
        ex.guard(P)
    assert not s.flags


def test_no_start_if_capture_never_released(simulated, monkeypatch):
    ex, s = simulated
    ex.receiver.user = SimpleNamespace(GetCapture=lambda: 44)
    times = iter((1., 2., 7.))
    monkeypatch.setattr(mouse, 'time', SimpleNamespace(monotonic=lambda: next(times)))
    quiet = mouse.QuietStart()
    assert not quiet.ready(ex.receiver, P)
    with pytest.raises(RuntimeError, match='Chưa thể bắt đầu'):
        quiet.ready(ex.receiver, P)
    assert not s.flags and not ex.receiver.physical


def test_delayed_cursor_position_is_confirmed_before_press(simulated, monkeypatch):
    ex, s = simulated
    ex.consent()
    real = win.WindowsExecutor._send_inputs
    def delay(self, items):
        if items[0].u.mi.dwFlags & win.MOUSEEVENTF_MOVE:
            old = s.pt
            real(self, items)
            points = iter((old, old, s.pt))
            monkeypatch.setattr(mouse, 'cursor', lambda: next(points, s.pt))
        else:
            assert s.pt == P
            real(self, items)
    monkeypatch.setattr(win.WindowsExecutor, '_send_inputs', delay)
    ex.run('click', P)
    assert s.flags[1:] == [win.MOUSEEVENTF_LEFTDOWN, win.MOUSEEVENTF_LEFTUP]


@pytest.mark.parametrize('reason', ['timeout', 'unexpected', 'esc'])
def test_no_click_if_move_fails_or_user_intervenes(simulated, monkeypatch, reason):
    ex, s = simulated
    ex.consent()
    def stuck(self, items):
        s.flags.extend(item.u.mi.dwFlags for item in items)
        s.stop = reason == 'esc'
        if reason == 'unexpected':
            s.pt = Q
    monkeypatch.setattr(win.WindowsExecutor, '_send_inputs', stuck)
    with pytest.raises(RuntimeError):
        ex.run('click', P)
    assert len(s.flags) == 1 and s.flags[0] & win.MOUSEEVENTF_MOVE


def test_only_current_tagged_message_can_confirm_late_timestamp(simulated):
    ex, s = simulated
    ex.consent()
    ex.run('click', P)
    s.stamp += 1
    ex.receiver.tagged_tick = s.stamp
    ex.guard(P)
    s.stamp += 1
    with pytest.raises(RuntimeError):
        ex.guard(P)
    ex.receiver.active = False
    ex.receiver.tagged_tick = s.stamp
    with pytest.raises(RuntimeError):
        ex.guard(P)
