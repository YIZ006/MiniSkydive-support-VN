import asyncio
from types import SimpleNamespace
from unittest.mock import Mock

from PIL import Image, ImageDraw
import pytest

from skydive_agent.actions import minecraft_tree as mc
from skydive_agent.actions.windows_launch import match_windows_launch


def scene(x=96, width=12, ground="#439135"):
    # Geometric colour samples only. No game assets.
    image = Image.new("RGB", (192, 108), "#b4e0ee")
    d = ImageDraw.Draw(image)
    d.rectangle((0, 56, 191, 107), fill=ground)
    if x:
        d.rectangle((x-width//2, 26, x+width//2, 71), fill="#745329")
        d.rectangle((x-width-10, 6, x+width+10, 25), fill="#357122")
    return image


@pytest.mark.parametrize("text", ["Minecraft, đi tới cây gần nhất", "đi đến cái cây trong Minecraft",
                                  "Minecraft Java: đi tới thân cây", "mine craft di toi cay"])
def test_game_intent(text):
    assert match_windows_launch(text).verb == "minecraft_tree"
    assert match_windows_launch("đừng " + text) is None


@pytest.mark.parametrize("x,key", [(50,"A"),(96,"W"),(136,"D"),(None,"stop")])
def test_steering(x,key):
    assert mc.observe(scene(x)).key == key


def test_tree_and_ground_checks():
    assert mc.observe(scene(width=32)).key == "near"
    assert mc.observe(scene(ground="#f75a00")).key == "stop"
    assert mc.observe(scene(ground="#134dad")).key == "stop"
    assert mc.observe(Image.new("RGB",(192,108),"#473727")).key == "stop"


def test_responds_to_new_view(monkeypatch):
    monkeypatch.setattr(mc,"game_window",lambda: 4)
    monkeypatch.setattr(mc,"check_focus",lambda _: None)
    frames=iter([scene(75),scene(94),scene(96,32)])
    monkeypatch.setattr(mc,"capture",lambda _:next(frames))
    keys=[]
    async def act(ex,hwnd,key,sec):
        keys.append(key)
    monkeypatch.setattr(mc,"pulse",act)
    asyncio.run(mc.approach_tree(None))
    assert keys==["A","W"]


@pytest.mark.parametrize("mode", ["cancel","lost_focus"])
def test_release(monkeypatch,mode):
    ex=SimpleNamespace(_send_inputs=Mock(), _vk_input=lambda vk,up=False:(vk,up))
    monkeypatch.setattr(mc.ctypes, "windll",SimpleNamespace(user32=SimpleNamespace(GetAsyncKeyState=lambda vk:0)),raising=False)
    focus=Mock(side_effect=[None,RuntimeError("focus")])
    monkeypatch.setattr(mc,"check_focus",focus)
    async def run():
        task=asyncio.create_task(mc.pulse(ex,1,"W",.5))
        await asyncio.sleep(0)
        if mode=="cancel":
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            with pytest.raises(RuntimeError,match="focus"):
                await task
    asyncio.run(run())
    assert [call.args[0] for call in ex._send_inputs.call_args_list]==[[(87,False)],[(87,True)]]
