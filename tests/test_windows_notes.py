import asyncio
from types import SimpleNamespace
from unittest.mock import Mock, AsyncMock

import pytest

from skydive_agent import windows_notes as notes
from skydive_agent.agent.reflector import PostActionReflector
from skydive_agent.llm.client import LLMCallResult


@pytest.mark.parametrize("second,ok", [('{"task_completed":true,"should_continue":false}',True),
                                      ('{"task_completed":',False)])
def test_malformed_decision_retries_only_once(second,ok):
    llm = SimpleNamespace(
        reflect_deep=AsyncMock(return_value=LLMCallResult('{"task_completed": false, "should_continue": true,')),
        reflect_low_thinking=AsyncMock(return_value=LLMCallResult(second)))
    memory = Mock()
    memory.messages.return_value = [{"role":"user","content":"Review"}]
    result = asyncio.run(PostActionReflector(llm)._run_reflect_turn(
        prompt="review",memory=memory,frame=None,extra_frames=None,tag_prefix="test"))
    assert result.decision.task_completed is ok
    assert not result.decision.should_continue
    assert llm.reflect_deep.await_count == llm.reflect_low_thinking.await_count == 1
    assert memory.append_assistant.call_count == 1


def test_cards(monkeypatch):
    monkeypatch.setattr(notes,"Surface",Mock())
    c = SimpleNamespace(screen_w=1024,screen_h=576,root=None,_sp=int,task_active=True,status_label="Planning")
    n = notes.Notes(c)
    n.tick(1)
    n.tick(7.1)
    assert n.progress
    n.add("Kiểm tra tiếng Việt có dấu")
    n.tick(7.2)
    assert not n.progress
    image,x,y = n.surface.paint.call_args.args
    assert x>=0 and y>=0 and x+image.width<=1024 and y+image.height<=576
    assert n.last.startswith("Kiểm tra")
    n.replay()
    assert n.queue[0][0] == n.last
    n.clear()
    assert not n.queue


def test_pages_keep_all_lines():
    lines = ["Dòng thử số "+str(i) for i in range(35)]
    groups = notes.pages("\n".join(lines),int,1366)
    assert len(groups)==6
    assert [line for group in groups for line in group]==lines


@pytest.mark.parametrize("scale", [1,1.25,1.5,2])
def test_reveal_and_fit(scale):
    sp=lambda x:round(x*scale)
    art=notes.Lines(["Đã tìm thấy thông tin trên màn hình.", "Đúng rồi!"],sp)
    start,duration,_,width,glyphs=art.layers[0]
    frames=[art.frame(duration*f,10) for f in (.2,.5,.85,1.)]
    boxes=[im.getchannel("A").point(lambda a:255 if a>100 else 0).getbbox() for im in frames]
    assert len({b[0] for b in boxes})==1
    assert all(a[2]<b[2] for a,b in zip(boxes,boxes[1:]))
    assert all(im.size==art.size for im in frames)
    assert boxes[-1][2]-boxes[-1][0] <= width+sp(24)
    assert boxes[-1][3] < art.layers[1][2]+art.pad
    full=art.frame(art.enter,10)
    assert full.getbbox()[3] > boxes[-1][3]
    assert full.getpixel((boxes[-1][2]-1,art.layers[1][2]+art.pad+sp(12)))[3]==0
    assert not art.frame(art.enter+10,0).getbbox()


def test_frame_skip_keeps_all_text():
    text=["Bước một","Bước hai","Xong!"]
    a,b=notes.Lines(text,int),notes.Lines(text,int)
    for i in range(35):
        a.frame(i/60,10)
    assert a.frame(9,10).tobytes()==b.frame(9,10).tobytes()
