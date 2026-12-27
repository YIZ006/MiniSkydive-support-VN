"""Vision workbench: test the entire request path with a bounded offline HTTP transport."""
import base64
import io
import json
import sys
import threading
from unittest.mock import Mock

import httpx
from PIL import Image
import pytest

from skydive_agent import windows_vision_abc as a, windows_vision_lab as lab


PROFILE={'Agnes':'never-export-this-key','Gemini':'dummy-other','settings':{'model':'demo-private'}}


def envelope(answer, usage=None):
    return {'choices':[{'message':{'content':json.dumps({'target':answer})},'finish_reason':'stop'}], 'usage':usage}


@pytest.fixture
def transport(monkeypatch):
    calls=[]
    replies=[]
    def handler(request):
        calls.append(request)
        assert replies, 'unexpected request'
        result=replies.pop(0)
        if isinstance(result,Exception):raise result
        if type(result) is int:return httpx.Response(result,headers={'location':'https://example.invalid'})
        return httpx.Response(200,json=result)
    monkeypatch.setattr(a.net,'getproxies',lambda:{})
    monkeypatch.setattr(httpx,'AsyncHTTPTransport',lambda **kw:httpx.MockTransport(handler))
    monkeypatch.setattr(a.ocr,'recognize',Mock(return_value=dict(status='ok',elapsed_ms=9.5,words=[
        dict(text='Download',box=[830,574,925,594]),dict(text='private-ocr-word',box=[100,120,200,140])])))
    return calls,replies


def run(methods='ABC',scene_ids=('browser',),n=1,**kw):
    ids=[k for k,_ in a.net.targets(PROFILE)][:n]
    return a.run(PROFILE,ids,scene_ids,methods,threading.Event(),**kw)


def test_equivalent_goals_no_ground_truth_and_cost(transport,tmp_path):
    calls,replies=transport
    usage={'prompt_tokens':90,'completion_tokens':10,'total_tokens':100,'private':'never-export'}
    replies.extend([envelope(dict(x=878,y=584),usage),envelope(3),envelope('Download',usage)])
    ident=a.net.targets(PROFILE)[0][0]
    data=run(rates={ident:[2,4]})
    assert len(calls)==data['attempted']==data['planned']==3
    assert a.ocr.recognize.call_count==1
    ims=[]
    for call in calls:
        assert str(call.url)==a.net.AGNES+'/chat/completions'
        payload=json.loads(call.content)
        text,image=payload['messages'][0]['content']
        assert 'Download' not in text['text'] and 'PDF' in text['text'] and 'tools' not in payload
        png=base64.b64decode(image['image_url']['url'].split(',')[1]);ims.append(png)
        im=Image.open(io.BytesIO(png));assert im.size==a.SIZE and not im.info
    assert ims[0]==ims[2] and ims[0]!=ims[1]
    route=data['routes'][0]
    assert all(v['statuses']=={'hit':1} for v in route['totals'].values())
    assert route['totals']['A']['estimated_usd']==.00022
    assert route['totals']['B']['estimated_usd'] is None
    for ext in ('json','txt'):
        dest=tmp_path/('abc.'+ext);lab.save(dest,data);raw=dest.read_text('utf8')
        for item in ['never-export','private','data:image','apihub','Download',ident]:assert item not in raw
    assert json.loads((tmp_path/'abc.json').read_text('utf8'))==data


def test_no_identifier_no_request(transport):
    calls,_=transport
    for identifiers,tests,methods in [([],['browser'],'ABC'),(['changed'],['browser'],'ABC'),
            ([a.net.targets(PROFILE)[0][0]],['desktop'],'ABC'),([a.net.targets(PROFILE)[0][0]],['browser'],'AD')]:
        with pytest.raises(ValueError):a.run(PROFILE,identifiers,tests,methods,threading.Event())
    data=a.run({},[],['browser'],'BC',threading.Event(),offline=True)
    assert data['local'][0]['ocr_target']=='hit' and data['local'][0]['marked_targets']==1
    assert data['scope']=='local_check' and not data['routes'] and not calls


@pytest.mark.parametrize('err,reason',[(503,'http'),(302,'http'),(httpx.ReadTimeout('never-export'),'headers_timeout'),
                                       (httpx.ConnectError('never-export'),'network')])
def test_error_stops_only_one_provider(transport,err,reason):
    calls,replies=transport;replies.extend([err,envelope(None),envelope(1),envelope('private-text')])
    data=run(n=2);one,two=data['routes']
    assert data['attempted']==len(calls)==4 and data['planned']==6
    assert one['trials'][0]['reason']==reason
    assert [t['status'] for t in one['trials'][1:]]==['skipped','skipped']
    assert [t['status'] for t in two['trials']]==['abstain','wrong_button','not_found']
    assert not any(s in json.dumps(data) for s in ['private-text','never-export','dummy-other'])


def test_cancellation_during_request_preserves_partial_results(transport,monkeypatch):
    stop=threading.Event();ids=[a.net.targets(PROFILE)[0][0]];calls=[]
    async def respond(*args):
        calls.append(1);stop.set();return 200,json.dumps(envelope(None)).encode()
    monkeypatch.setattr(a.net,'_post_sample',respond)
    data=a.run(PROFILE,ids,['browser','form'],'ABC',stop)
    assert data['cancelled'] and data['attempted']==len(calls)==1
    assert [row['status'] for row in data['routes'][0]['trials']]==['abstain']+['cancelled']*5


def test_local_unavailable_does_not_spend(transport,monkeypatch):
    calls,replies=transport;replies.append(envelope({'x':250,'y':200}))
    monkeypatch.setattr(a.scenes,'mark',lambda im:(im,{}))
    monkeypatch.setattr(a.ocr,'recognize',lambda im:dict(status='unavailable',elapsed_ms=0,words=[]))
    data=run();assert len(calls)==1
    rows=data['routes'][0]['trials'];assert [r['status'] for r in rows]==['outside','local_error','local_error']
    assert rows[2]['reason']=='ocr_unavailable'


@pytest.mark.parametrize('method,value',[('A',{'x':False,'y':10}),('A',{'x':1280,'y':5}),('A',{'x':0,'y':2,'action':'private'}),
                                          ('B',True),('B','3'),('C',['private']),('C','private\ncommand')])
def test_invalid_outputs_never_leak(transport,method,value):
    transport[1].append(envelope(value));result=run(method)
    assert result['routes'][0]['trials'][0]['status']=='invalid' and 'private' not in json.dumps(result)


def test_ambiguous_missing_and_unknown(transport):
    calls,replies=transport
    a.ocr.recognize.return_value['words'].append({'text':'Download','box':[20,30,150,50]})
    replies.extend([envelope(999),envelope('Download')])
    result=run('BC');b,c=result['routes'][0]['trials']
    assert b['status']=='unknown_id' and c['label_correct'] and c['status']=='ambiguous'
    assert 'point' not in b and 'point' not in c and len(calls)==2


def test_abc_standalone(monkeypatch):
    from windows import miniskydive_win as app
    from skydive_agent import windows_setup
    show=Mock();fail=Mock(side_effect=AssertionError('not a desktop session'))
    monkeypatch.setattr(lab,'show',show);monkeypatch.setattr(windows_setup,'load_profile',lambda:PROFILE)
    monkeypatch.setattr(app,'enable_windows_dpi_awareness',lambda:None);monkeypatch.setattr(app,'_prepare_calibration',fail)
    monkeypatch.setattr(windows_setup,'save_profile',fail);monkeypatch.setattr(sys,'argv',['MiniSkydive.exe','--vision-abc'])
    app.main();show.assert_called_once_with(PROFILE);fail.assert_not_called()


PRIORITY = {**PROFILE, 'xKiro':'dummy-backup'}


def priority_run(stop=None, backup='xKiro'):
    ids={label.split(' · ')[0]:k for k,label in a.net.targets(PRIORITY)}
    return a.run(PRIORITY,[ids['Agnes']],['browser'],'ABC',stop or threading.Event(),standby=ids[backup])


@pytest.mark.parametrize('first', [envelope(None),envelope({'x':0,'y':0}),envelope('invalid')])
def test_standby_does_not_repeat_valid_or_bad_predictions(transport, first):
    calls,replies=transport
    replies.extend([first,envelope(3),envelope('Download')])
    report=priority_run()
    assert not report['switched'] and report['attempted']==report['planned']==len(calls)==3
    assert [r['provider'] for r in report['routes']]==['Agnes']
    assert all(str(c.url).startswith(a.net.AGNES) for c in calls)
    assert 'không dùng' in lab.text_report(report)


@pytest.mark.parametrize('failure',[429,503,httpx.ReadTimeout('timeout'),httpx.ConnectError('connect')])
def test_standby_transfers_only_unfinished_requests(transport,failure):
    calls,replies=transport
    replies.extend([envelope(None),failure,envelope(3),envelope('Download')])
    report=priority_run()
    assert report['switched'] and report['planned']==report['attempted']==4
    assert [str(c.url).removesuffix('/chat/completions') for c in calls]==[a.net.AGNES]*2+[a.net.XKIRO]*2
    assert [t['method'] for t in report['routes'][1]['trials']]==['B','C']
    assert report['routes'][1]['fallback_from']=='Agnes' and 'đã chuyển' in lab.text_report(report)
    assert 'dummy-backup' not in json.dumps(report)


@pytest.mark.parametrize('error',[401,403,404,302])
def test_standby_no_switch_on_permanent_failure(transport,error):
    calls,replies=transport;replies.append(error)
    report=priority_run()
    assert not report['switched'] and len(calls)==1


def test_standby_consent_and_cancellation(transport,monkeypatch):
    with pytest.raises(ValueError,match='standby'):
        priority_run(backup='Gemini')
    stop=threading.Event()
    async def cancel(*args):
        stop.set();return 503,None
    monkeypatch.setattr(a.net,'_post_sample',cancel)
    report=priority_run(stop)
    assert report['cancelled'] and not report['switched'] and report['attempted']==1


def test_both_failed_stop_without_loop(transport):
    calls,replies=transport;replies.extend([503,503]);report=priority_run()
    assert report['switched'] and len(calls)==2
    assert [r['status'] for r in report['routes'][1]['trials']]==['http','skipped','skipped']
