import asyncio
import sys
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont
from skydive_agent.actions import sudoku as s
from skydive_agent.actions.windows_launch import match_windows_launch, pending_launch

PUZZLE = tuple(map(int,"530070000600195000098000060800060003400803001700020006060000280000419005000080079"))
ANSWER = tuple(map(int,"534678912672195348198342567859761423426853791713924856961537284287419635345286179"))


def image(step=50, dark=False, digits=PUZZLE, font=None):
    im = Image.new("L",(step*9+250,step*9+180),245)
    d = ImageDraw.Draw(im)
    if not font:
        font = ("segoeui.ttf" if sys.platform=="win32" else
                "/System/Library/Fonts/Supplemental/Arial.ttf" if sys.platform=="darwin" else "DejaVuSans.ttf")
    face = ImageFont.truetype(font,round(step*.71))
    for j in range(10):
        width = 3 if j%3==0 else 1
        col = 40 if width==3 else 195
        d.line((100+j*step,70,100+j*step,70+9*step), fill=col, width=width)
        d.line((100,70+j*step,100+step*9,70+j*step), fill=col, width=width)
    for i,n in enumerate(digits):
        if n:
            x,y = 100+step*(i%9+.5),70+step*(i//9+.5)
            d.text((x,y),str(n),anchor="mm",font=face,fill=35)
    a = np.asarray(im)
    return 255-a if dark else a


@pytest.mark.parametrize("pitch", [32,45,60,85])
@pytest.mark.parametrize("dark", [False,True])
def test_board(pitch,dark):
    a = image(pitch,dark)
    grid = s.locate(a)
    assert s.read(a,grid)==PUZZLE
    assert s.solve(PUZZLE)==ANSWER
    assert s.center(grid,40)==(round(100+pitch*4.5),round(70+pitch*4.5))
    assert s.read(image(pitch,dark,ANSWER),grid)==ANSWER


def test_refuse():
    with pytest.raises(s.BoardError):
        s.solve([0]*81)
    with pytest.raises(s.BoardError):
        s.solve([3]+list(PUZZLE[1:]))
    with pytest.raises(s.BoardError):
        s.locate(np.zeros((200,400),dtype=np.uint8))
    with pytest.raises(s.BoardError):
        s.locate(np.hstack((image(),image())))
    a = image().copy()
    grid = s.locate(a)
    a[76:84,206:211] = 25
    with pytest.raises(s.BoardError):
        s.read(a,grid)


def test_commands():
    for text,mode in [("Gợi ý Sudoku","hint"),("Giải Su Do Ku một ô.","step"),
                      ("Chơi Sudoku trên màn hình","solve"),("Giải sudoku","solve")]:
        cmd=match_windows_launch(text)
        assert cmd.verb=="sudoku" and cmd.args["mode"]==mode and pending_launch(text)
    for text in ["Đừng giải Sudoku", "Giải Sudoku nhưng đừng bấm", "Sudoku là gì?"]:
        assert match_windows_launch(text) is None


def test_no_input_on_stop_or_changed_board(monkeypatch):
    monkeypatch.setattr(s, "_scan", lambda: ((None,None,False),PUZZLE,ANSWER))
    monkeypatch.setattr(s, "_window", lambda *_: (1,1))
    monkeypatch.setattr(s, "center", lambda *_: (12,12))
    monkeypatch.setattr(s, "_current", lambda *_: ANSWER)

    async def run():
        resume,cancel = asyncio.Event(),asyncio.Event()
        resume.set()
        assert "Hàng 1" in await s.play(None,"hint",resume,cancel)
        with pytest.raises(s.BoardError, match="thay đổi"):
            await s.play(None,"solve",resume,cancel)
        cancel.set()
        with pytest.raises(asyncio.CancelledError):
            await s.play(None,"solve",resume,cancel)
    asyncio.run(run())
