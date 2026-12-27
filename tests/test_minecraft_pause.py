"""Geometric fixtures, no screenshots or live input."""
import asyncio
from unittest.mock import AsyncMock, Mock

import numpy as np
import pytest

from skydive_agent.actions import minecraft_pause as pause, minecraft_fishing as fish
from skydive_agent.actions.windows_launch import match_windows_launch


def menu(unit):
    # Abstract control bands and label marks, not game assets.
    half = 100 * unit
    x, y = 180*unit, 112*unit
    img = np.full((320*unit, 2*x, 3), [23, 55, 107], np.uint8)
    for row in (0, 1, 3, 4):
        cy = y + row*24*unit
        img[cy-9*unit:cy+9*unit, x-half:x+half] = 105
        for dx in (-half//2, half//2):
            img[cy-unit:cy+unit, x+dx-10*unit:x+dx+10*unit] = 240
        if row in (1,3):
            img[cy-10*unit:cy+10*unit, x-4*unit:x+4*unit] = 0
    return img, (x,y)


@pytest.mark.parametrize("unit", [1,2,3,4])
def test_position_and_reject_partial_menu(unit):
    rgb, pos = menu(unit)
    assert pause.resume_target(rgb) == pos
    rgb[:pos[1]+unit*12] = 0
    assert pause.resume_target(rgb) is None


def test_opt_in_only():
    assert match_windows_launch("Minecraft, trở lại trò chơi rồi câu cá").args["resume_menu"]
    assert match_windows_launch("Trở lại trò chơi rồi câu cá").args["resume_menu"]
    assert not match_windows_launch("câu cá").args
    assert not match_windows_launch("đừng trở lại trò chơi rồi câu cá")


@pytest.mark.parametrize("change", ["none", "target", "window", "controls", "stop", "inventory"])
def test_verify_before_click(change, monkeypatch):
    go, cancel = asyncio.Event(), asyncio.Event()
    go.set()
    state = [(42, "menu")]
    monkeypatch.setattr(pause.game, "window_status", lambda **_:state[0])
    sent = Mock(return_value=True)
    monkeypatch.setattr(pause, "send_resume", sent)
    count = []
    def read(handle):
        count.append(handle)
        if change == "inventory":
            return None
        if len(count)==2:
            if change == "stop":
                cancel.set()
            if change == "window":
                state[0] = (23, "menu")
            if change == "target":
                return (720,472), (340,120)
        return (720,472), (360,140)
    monkeypatch.setattr(pause, "read_button", read)
    clicked = asyncio.run(pause.try_resume(None, go, cancel, lambda: change == "controls"))
    assert clicked == (change=="none")
    if clicked:
        sent.assert_called_once_with(None, 42, (720,472), (360,140))
    else:
        sent.assert_not_called()


@pytest.mark.parametrize("resumed", [True, False])
def test_one_attempt_even_when_game_ignores_click(monkeypatch, resumed):
    from test_minecraft_fishing import mock_window
    ticks = mock_window(monkeypatch, lambda t: (42, "ready") if resumed and t>=15 else (None, "menu"))
    click = AsyncMock(return_value=True)
    monkeypatch.setattr(pause, "try_resume", click)
    go, cancel = asyncio.Event(), asyncio.Event()
    go.set()
    wait = fish.wait_for_game(go, cancel, AsyncMock(), timeout=3, resume_executor=object())
    if resumed:
        assert asyncio.run(wait) == 42 and ticks[0]>=18
    else:
        with pytest.raises(fish.Uncertain, match="Hết 3 giây"):
            asyncio.run(wait)
    click.assert_awaited_once()

