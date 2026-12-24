import asyncio
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from PIL import Image,ImageDraw
import pytest
from skydive_agent.actions.parser import parse_action_line
from skydive_agent.api.skydive_session import _SkydiveWireExecutor
from skydive_agent.note_position import location,occupancy
from skydive_agent.types import ScreenFrame


@pytest.mark.parametrize("space,box", [("pixel","400 90 800 450"),("normalized","250 100 500 500")])
def test_wire(space,box):
    session=Mock()
    session._resolved_target.return_value="windows"
    session.emit=AsyncMock()
    session.runtime.cfg.agent.coord_space=space
    cmd=parse_action_line(f'say_near {box} "Nút này lưu thay đổi."')
    assert cmd.verb=="say"
    asyncio.run(_SkydiveWireExecutor(session).execute(cmd,ScreenFrame(b"",1600,900)))
    session.emit.assert_awaited_once_with("say", text="Nút này lưu thay đổi.", near=[.25,.1,.5,.5])


def test_bad_anchor():
    assert parse_action_line('say_near -4 5 2 1 "Xin chào"').args=={"text":"Xin chào"}
    assert parse_action_line('say "Xin chào"').args=={"text":"Xin chào"}


@pytest.mark.parametrize("width,height",[(1024,576),(1920,1080),(2560,1440)])
def test_visual_margin(width,height):
    img=Image.new("RGB",(width,height),"white")
    draw=ImageDraw.Draw(img)
    draw.rectangle((width//2,0,width,height),fill="blue")
    for y in range(0,height//2,9):
        draw.line((0,y,width//2,y),fill="black",width=3)
    buf=BytesIO()
    img.save(buf,"JPEG")
    density=occupancy(SimpleNamespace(jpeg_bytes=buf.getvalue()))
    args=((width,height),(285,94),int,density)
    x,y=location(*args)
    assert x+285<=width//2 and y>=height//2
    assert location(*args)==(x,y)


def test_near_but_outside():
    left=location((1920,1080),(270,80),int,near=(.15,.35,.25,.45))
    right=location((1920,1080),(270,80),int,near=(.75,.35,.85,.45))
    assert left[0]<480 and right[0]>1100
    assert left[1]+80<=378 or left[1]>=486 or left[0]+270<=288 or left[0]>=480
    box=(*left,left[0]+270,left[1]+80)
    assert location((1920,1080),(270,80),int,near=(.15,.35,.25,.45),avoid=[box])!=left
