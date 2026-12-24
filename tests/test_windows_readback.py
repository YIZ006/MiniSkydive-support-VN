import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from skydive_agent.actions.bash_tool import check_bash_safety, BashExecResult
from skydive_agent.agent.windows_turn import WindowsTurn
from skydive_agent.agent.reflector import PostActionReflector
from skydive_agent.types import ReflectionDecision
from skydive_agent.annotations import Mark, Display
from skydive_agent.actions.windows_access import align_label
from skydive_agent.windows_notes import Lines, pages
from skydive_agent.windows_annotations import retract, measure

def test_nested_tool():
    assert check_bash_safety("echo first && run_bash echo second",platform="win32")
    assert check_bash_safety("echo hello",platform="win32") is None

def test_failed_read_cannot_finish():
    d=ReflectionDecision(task_completed=True,should_continue=False,next_action_plan='say "read it"')
    reflector=PostActionReflector(None)
    reflector._run_reflect_turn=AsyncMock(return_value=SimpleNamespace(decision=d))
    r=asyncio.run(reflector.evaluate_with_bash(goal="inspect",step=1,memory=None,
                bash_result=BashExecResult("read",1,"","failed",4)))
    assert not r.decision.task_completed and r.decision.should_continue
    assert 'read it' not in r.decision.next_action_plan

def test_fade():
    m=Mark("pen",((0,0),(40,0),(100,0)),"#FFFFFF",4)
    assert retract(m,.5).points[-1]==(50,0)
    assert retract(m,.5).alpha==.5
    assert retract(m,1).alpha==0 and m.alpha==1

def test_misses():
    t=WindowsTurn("tìm hiểu về nguồn gốc")
    assert t.research and "primary source" in t.prompt()
    assert [t.stalled(v) for v in [True,True,False,True,True,True]]==[False]*5+[True]

@pytest.mark.parametrize("scale",[1,1.25,1.5,2])
def test_quick_note(scale):
    sp=lambda n:round(n*scale)
    lines=["Dòng tiếng Việt số "+str(i) for i in range(9)]
    groups=pages("\n".join(lines),sp,1920,1080)
    assert groups==[lines]
    art=Lines(groups[0],sp)
    assert art.enter<=.46 and art.size[1]<1080
    art.frame(.5,5)
    assert art.finished==9

def test_anchor_visible_text():
    from skydive_agent.actions.windows_access import named_bounds
    items = [dict(k="Text",name="Network",x=220,y=700,w=75,h=17)]
    assert named_bounds(items,"Khoanh Network",200,640)==(220,700,295,717)
    assert named_bounds(items,"Khoanh Bluetooth",200,640) is None
    assert named_bounds(items*2,"Khoanh Network",200,640) is None

def test_fit_label():
    m=Mark("label",((945,565),),"#FFFFFF",21,"Độ phân giải")
    d=Display("screen",0,0,1920,1080)
    row=[("Resolution","",681,929,539,40)]
    x,y,r,b=align_label(m,d,row,measure).bounds(1,measure)
    assert 681<=x<r<=929 and 505<y<b<573
