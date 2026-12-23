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


@pytest.mark.parametrize("dark", [False, True])
def test_pale_lines_and_moving_selection(dark):
    def select(row, col):
        a = image(45).copy()
        a[a == 245] = 255
        a[a == 195] = 239
        rows, cols = np.indices(a.shape)
        lit = ((rows-70)//45 == row) | ((cols-100)//45 == col)
        a[lit & (a == 255)] = 218
        a[(lit | (rows == 70+45*(row+1)) | (cols == 100+45*(col+1))) & (a == 239)] = 192
        return 255-a if dark else a

    a = select(0, 0)
    grid = s.locate(a)
    assert s.read(a, grid) == PUZZLE
    assert s.read(select(4, 7), grid) == PUZZLE
    assert s.center(grid, 40) == (302, 272)


def test_open_digit_ignores_background_but_preserves_faint_loop():
    patch = np.full((28, 20), 235, dtype=np.uint8)
    patch[6:23, 4] = patch[6:23, 14] = 45
    patch[22, 4:15] = 45
    assert s._open_digit(patch, 235, 45)
    patch[6, 4:15] = 165
    assert not s._open_digit(patch, 235, 45)


def test_highlight_merges_minor_border_only():
    a = image(45).copy()
    a[a == 195] = 239
    a[206:250, 101:505] = np.minimum(a[206:250, 101:505], 230)
    assert 250 in s._strokes(a)
    assert s.read(a, s.locate(a)) == PUZZLE
    a[250, 100:505] = 255
    with pytest.raises(s.BoardError):
        s.locate(a)


def with_keypad(a):
    canvas = np.pad(a, ((0,0),(0,240)), constant_values=255)
    canvas[:,508:] = 255
    im = Image.fromarray(canvas)
    draw = ImageDraw.Draw(im)
    font = ImageFont.truetype("arial.ttf" if sys.platform=="win32" else
                              "/System/Library/Fonts/Supplemental/Arial.ttf" if sys.platform=="darwin"
                              else "DejaVuSans.ttf", 40)
    for i in range(9):
        x,y = 526+98*(i%3),194+73*(i//3)
        draw.rectangle((x,y,x+92,y+67), fill=237)
        draw.text((x+46,y+32),str(i+1),font=font,anchor="mm",fill=88)
    return im


def test_web_keypad_requires_visible_matching_buttons():
    a = image(45)
    grid = s.locate(a)
    im = with_keypad(a)
    data = np.asarray(im)
    buttons = s._keypad(data,grid,PUZZLE)
    assert buttons and len(buttons) == 9
    left,top,right,bottom = buttons[7]
    assert left < 572 < right and top < 374 < bottom
    assert not s._button_matches(data[top:bottom,left:right], 4)
    ImageDraw.Draw(im).rectangle((left,top,right,bottom),fill=237)
    assert s._keypad(np.asarray(im),grid,PUZZLE) is None
    assert s._keypad(a,grid,PUZZLE) is None


@pytest.mark.parametrize("unit", [range(27,36),range(4,81,9),(30,31,32,39,40,41,48,49,50)])
def test_wait_only_for_completing_a_unit(unit):
    cells = [0]*81
    for index in unit:
        assert not s._completes_unit(cells,index)
        cells[index] = ANSWER[index]
    assert s._completes_unit(cells,index)


@pytest.mark.parametrize("dark", [False, True])
def test_last_digit_during_victory_animation(monkeypatch,dark):
    a = image(45,dark,ANSWER).copy()
    grid = s.locate(a)
    monkeypatch.setattr(s, "_capture", lambda rect: a[rect[1]:rect[3],rect[0]:rect[2]])
    a[:420] = 0  # the other rows are already obscured
    with pytest.raises(s.BoardError):
        s.read(a,grid)
    assert s._last_digit(grid,80) == ANSWER[80]
    a[435:470,465:500] = 10 if dark else 245
    assert s._last_digit(grid,80) == 0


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


@pytest.mark.parametrize("phrase,mode", [
    ("giai sudoku khong ngat", "solve"),
    ("Giải Sudoku, không ngắt quãng nhé!", "solve"),
    ("Giải su do ku liên tục", "solve"),
    ("Giải Sudoku tiếp cho đến khi xong", "solve"),
    ("Gợi ý Sudoku không ngắt", "hint"),
    ("Giải Sudoku 1 ô nhé", "step"),
    ("Giải Sudoku không bấm", None),
    ("Giải Sudoku không điền", None),
    ("Đừng giải Sudoku liên tục", None),
    ("Giải Sudoku không ngắt nhưng chỉ đọc đáp án", None),
])
def test_sudoku_continuation(phrase,mode):
    cmd = match_windows_launch(phrase)
    assert pending_launch(phrase)
    if mode is None:
        assert cmd is None
    else:
        assert cmd.verb == "sudoku" and cmd.args["mode"] == mode


def test_commands():
    for text,mode in [("Gợi ý Sudoku","hint"),("Giải Su Do Ku một ô.","step"),
                      ("Chơi Sudoku trên màn hình","solve"),("Giải sudoku","solve")]:
        cmd=match_windows_launch(text)
        assert cmd.verb=="sudoku" and cmd.args["mode"]==mode and pending_launch(text)
    for text in ["Đừng giải Sudoku", "Giải Sudoku nhưng đừng bấm", "Sudoku là gì?"]:
        assert match_windows_launch(text) is None


def test_no_input_on_stop_or_changed_board(monkeypatch):
    monkeypatch.setattr(s, "_scan", lambda: ((None,None,False),PUZZLE,*s.plan(PUZZLE)))
    monkeypatch.setattr(s, "_window", lambda *_: (1,1))
    monkeypatch.setattr(s, "center", lambda *_: (12,12))
    monkeypatch.setattr(s, "_current", lambda *_: ANSWER)

    async def run():
        resume,cancel = asyncio.Event(),asyncio.Event()
        resume.set()
        assert "Hàng 5, cột 5 điền 5" in await s.play(None,"hint",resume,cancel)
        with pytest.raises(s.BoardError, match="thay đổi"):
            await s.play(None,"solve",resume,cancel)
        cancel.set()
        with pytest.raises(asyncio.CancelledError):
            await s.play(None,"solve",resume,cancel)
    asyncio.run(run())
