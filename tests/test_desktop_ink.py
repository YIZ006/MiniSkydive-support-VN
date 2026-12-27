from skydive_agent.annotations import Display, Notebook
from skydive_agent.actions.parser import parse_action_line, match_instant_clear
from skydive_agent.api.skydive_session import _ink_payload
from skydive_agent.windows_annotations import measure, render


def notebook():
    return Notebook([Display("main", 0,0,1920,1080), Display("left",-1366,-300,1366,768,1.5)],measure)


def send(book, line):
    cmd = parse_action_line(line)
    assert cmd, line
    return book.apply(_ink_payload(cmd,None,"normalized"),lambda c,d:c or d)


def test_split_across_negative_origin_and_clear_only_one():
    book = notebook()
    assert send(book,"marker -200 100 360 100 width=15 space=desktop")=={"left","main"}
    assert send(book,'label -200 -120 "Ghi chú" color=#111111 size=18 space=desktop')=={"left"}
    left = book.sheets["left"]
    assert left.items[-1].points==((1166,180),)
    assert left.items[-1].size==18
    image,x,y = render(left,left.items)
    assert x<0 and y<0 and image.getchannel("A").getextrema()[1]==255
    assert send(book,"clear display=1")=={"left"}
    assert not left.items and len(book.sheets["main"].items)==1
    assert not send(book,"clear display=7")
    assert send(book,"circle -220 218 40 color=red space=desktop")=={"left"}
    assert match_instant_clear("Xóa chú thích trên màn hình chính")
    assert not match_instant_clear("xóa tệp trên màn hình")


def test_dpi_and_hotplug_keeps_mark_with_display():
    book=notebook()
    send(book,'label 500 500 "Xin chào" size=18 display=1')
    sheet=book.sheets["left"]
    mark = sheet.items[0]
    assert mark.points==((683,384),)
    w,h = measure(mark,1.5)
    book.sync(book.displays[:1])
    assert not send(book,"clear display=1")
    book.sync([*book.displays,Display("left",1920,-80,1800,1200,2)])
    assert sheet.items==[mark] and measure(mark,2)[1]>h
    image,x,y = render(sheet,sheet.items)
    assert x==1920+683-2 and y==384-80-2
    assert image.width>w


def test_move_resize_and_eraser():
    book=notebook()
    send(book,"pen 100 100 500 100 color=#112233 width=4 space=desktop")
    send(book,'label 230 300 "Số liệu" size=15 space=desktop')
    sheet=book.sheets["main"]
    original=sheet.items[-1]
    assert sheet.pick((232,302))==1
    moved=original.transform((230,300),(20,30),2.)
    sheet.items[1]=moved
    assert moved.points==((250,330),) and moved.size==30 and sheet.pick((232,302)) is None
    assert sheet.erase((300,100),10)
    assert len(sheet.items)==3 and sheet.items[-1] is moved
    assert sheet.pick((300,100)) is None and sheet.pick((180,100))==0 and sheet.pick((450,100))==1
    assert sheet.items[0].points[-1][0]==288 and sheet.items[1].points[0][0]==312
    sheet.items.pop(sheet.pick((180,100)))
    assert len(sheet.items)==2 and sheet.pick((450,100))==0


def test_overlay_alpha_and_command_limits():
    book=notebook()
    send(book,"marker 50 50 150 50 width=20 space=desktop")
    sheet=book.sheets["main"]
    image,x,y=render(sheet,sheet.items)
    assert 0<image.getpixel((80-x,50-y))[3]<160
    assert not parse_action_line('label 1 1 "oops" size=nan')
    assert not parse_action_line("clear display=-1")
    assert not parse_action_line("clear history")
    assert not send(book,"pen 2 3 4 5 display=7")


def test_releasing_hidden_bitmap_invalidates_same_size_repaint():
    from unittest.mock import Mock
    from skydive_agent.windows_surface import Surface

    layer = Surface.__new__(Surface)
    layer.bitmap, layer.old, layer.bits = 23, 12, 44
    layer.dc, layer.size, layer.gdi = 1, (400, 100), Mock()
    layer.free_bitmap()
    layer.free_bitmap()
    layer.gdi.DeleteObject.assert_called_once_with(23)
    assert layer.bitmap is None and layer.size is None and layer.bits is None
