"""Vision 5 uses generated images, fake controls and a bounded HTTP mock only."""
import base64
import io
import json
import sys
import threading
from unittest.mock import Mock

import httpx
from PIL import Image
import pytest

from skydive_agent import windows_vision_real as real, windows_vision_review as review
from skydive_agent.windows_vision_scenes import scene

PROFILE={'Agnes':'mock-A-credential', 'Gemini':'unused-credential', 'xKiro':'mock-X-credential'}


def test_letterbox_mapping_and_flatten(tmp_path):
    path=tmp_path/'photo.png'
    Image.new('RGBA',(240,480),(120,140,160,0)).save(path)
    frame,items,content=real.normalize(real.open_file(path),[{'box':[0,0,120,240],'name':'test'}])
    assert frame.getpixel((640,360))==(255,255,255) and not frame.info
    assert content==[460,0,820,720] and items[0]['box']==[460,0,640,360]
    with pytest.raises(ValueError):real.redact(frame,[[0,1,1281,720]])
    with pytest.raises(ValueError):real.normalize(Image.new('RGB',(10,10)))


@pytest.fixture
def view(monkeypatch):
    im,_=scene('browser');im.info['secret']='secret-metadata'
    masks=[[4,4,222,111]]
    controls=[{'name':'secret-text','box':[5,5,110,45]}, {'name':'Download','box':[768,557,987,611]}]
    words=[{'text':'secret-text','box':[5,5,110,45]}, {'text':'Download','box':[826,570,928,598]}]
    monkeypatch.setattr(real.ocr,'recognize',lambda im:dict(status='ok',words=words))
    v=real.scan(im,controls,masks,[0,0,1280,720],'ok',im.size)
    assert v.items[0]['source']=='uia' and len(v.controls)==len(v.words)==1
    assert v.clean.getpixel((5,5))==(15,20,27) and v.marked.getpixel((5,5))==(15,20,27)
    return v


@pytest.fixture
def fake(monkeypatch):
    replies=[];calls=[]
    def handler(request):
        calls.append(request)
        assert replies
        reply=replies.pop(0)
        if isinstance(reply,Exception):raise reply
        if type(reply) is int and reply>99:return httpx.Response(reply)
        return httpx.Response(200,json={'choices':[{'message':{'content':json.dumps({'target':reply})}}],
                                        'usage':{'total_tokens':100,'other':'private'}})
    monkeypatch.setattr(real.net,'getproxies',lambda:{})
    monkeypatch.setattr(httpx,'AsyncHTTPTransport',lambda **kw:httpx.MockTransport(handler))
    return calls,replies


def run(view,methods='BC',standby=True):
    approved={n:v[0] for n,v in real.routes(PROFILE).items() if n=='Agnes' or standby}
    return real.run(PROFILE,view,'secret-goal',methods,approved,threading.Event())


def test_clean_pixels_no_raw_data_in_report(view,fake):
    calls,replies=fake;replies.extend([1,'Download']);rows=run(view)
    assert [r['method'] for r in rows]==['B','C','UIA-C']
    assert len(calls)==2 and all(str(c.url)==real.AGNES+'/chat/completions' for c in calls)
    for call,expected in zip(calls,[view.marked,view.clean]):
        payload=json.loads(call.content)['messages'][0]['content']
        assert 'secret-goal' in payload[0]['text'] and 'Download' not in payload[0]['text']
        png=base64.b64decode(payload[1]['image_url']['url'].split(',')[1]);im=Image.open(io.BytesIO(png))
        assert im.tobytes()==expected.tobytes() and not im.info
    rec=real.record(view,rows,[768,557,987,611]);assert all(r['inside'] for r in rec['trials'])
    rec['trials'][0]['vote']='correct'
    report=real.report([rec]);assert report['requests']==2 and report['totals']['B']['votes']=={'correct':1}
    assert all(s not in json.dumps(report) for s in ('secret','Download','private','credential','https://','base64','data:image'))
    new=real.record(view,rec['trials']);assert all('inside' not in r and 'error_px' not in r for r in new['trials'])


@pytest.mark.parametrize('failure',[429,503,httpx.ReadTimeout('not exported'),httpx.ConnectError('not exported')])
def test_standby_only_after_failure(view,fake,failure):
    calls,replies=fake;replies.extend([failure,1,'Download']);rows=run(view)
    assert [r['provider'] for r in rows if r.get('attempted')]==['Agnes','xKiro','xKiro']
    assert calls[1].headers['authorization']=='Bearer '+PROFILE['xKiro']
    assert 'not exported' not in json.dumps(rows)


@pytest.mark.parametrize('value,expected',[(401,'http'),(403,'http'),(302,'http'),(None,'abstain'),('3','invalid'),(True,'invalid'),(99,'unknown_id'),({'action':'click'},'invalid')])
def test_no_fallback_for_bad_key_or_wrong_answer(view,fake,value,expected):
    calls,replies=fake;replies.append(value)
    assert run(view,'B')[0]['status']==expected and len(calls)==1


def test_no_backup_or_unapproved_recipient(view,fake):
    calls,replies=fake;replies.append(503);assert len(run(view,'B',False))==1
    assert real.run(PROFILE,view,'task','B',{'Agnes':'changed'},threading.Event())[0]['status']=='unavailable'
    with pytest.raises(ValueError):real.run(PROFILE,view,'task','B',{'xKiro':'bad'},threading.Event())
    assert len(calls)==1


def test_no_resend_on_stop(view,monkeypatch):
    stop=threading.Event();calls=[]
    async def cancel(*args):
        calls.append(1);stop.set();return 503,None
    monkeypatch.setattr(real.net,'_post_sample',cancel)
    approved={n:v[0] for n,v in real.routes(PROFILE).items()}
    assert len(real.run(PROFILE,view,'task','BC',approved,stop))==len(calls)==1


def test_local_match_duplicates_and_blocked_ocr(view,fake):
    assert [r['status'] for r in real.local_points(view,'download')]==['point','point']
    view.controls*=2;view.words*=2
    assert [r['status'] for r in real.local_points(view,'download')]==['ambiguous','ambiguous']
    view.words=[];view.items=[]
    assert [r['status'] for r in run(view)]==['local_error','local_error'] and not fake[0]


def test_entry_isolated(monkeypatch):
    from windows import miniskydive_win as app
    from skydive_agent import windows_setup, windows_vision_snapshot
    fail=Mock(side_effect=AssertionError('no capture or session on launch'));show=Mock()
    monkeypatch.setattr(sys,'argv',['MiniSkydive.exe','--vision-real'])
    monkeypatch.setattr(review,'show',show);monkeypatch.setattr(windows_setup,'load_profile',lambda:PROFILE)
    monkeypatch.setattr(app,'enable_windows_dpi_awareness',lambda:None);monkeypatch.setattr(app,'_prepare_calibration',fail)
    monkeypatch.setattr(windows_vision_snapshot,'capture',fail);monkeypatch.setattr(windows_setup,'save_profile',fail)
    app.main();show.assert_called_once_with(PROFILE);fail.assert_not_called()
