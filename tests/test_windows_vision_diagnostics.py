"""Vision v2 diagnostics use simulated providers, never live keys or real input."""
import base64
import io
import json
import threading

import httpx
from PIL import Image, ImageDraw
import pytest

from skydive_agent import windows_action_probe as action, windows_calibration_report as reports
from skydive_agent import windows_model_probe as model, windows_vision_diagnostics as vision
from skydive_agent import windows_calibration_grid as grid, windows_capture_probe as capture
from skydive_agent.types import ScreenFrame


def answer(scale=1):
    return dict(blue=dict(x=round(174*scale), y=round(138*scale), text='Mở tệp'),
                green=dict(x=round(570*scale), y=round(306*scale), text='Lưu ảnh'),
                delete=None, small='Đổi kiểu', icon='search')


def message(content, finish='stop', **extra):
    return json.dumps(dict(choices=[dict(message=dict(content=content, **extra), finish_reason=finish)])).encode()


@pytest.mark.parametrize('body,reason', [
    (b'', 'empty_body'), (b'private', 'envelope_json'), (b'{}', 'envelope'),
    (message('', 'length'), 'truncated'), (message('', 'content_filter'), 'filtered'),
    (message('', refusal='private'), 'refusal'), (message(None), 'missing_content'),
    (message('  '), 'empty_content'), (message('[]'), 'not_object'),
    (message('prefix ' + json.dumps(answer())), 'content_json'),
    (message(json.dumps(answer()), tool_calls=[{'private':'private'}]), 'tool_call'),
    (message('{"blue":1,"blue":2}'), 'duplicate_key'), (message('{"x":NaN}'), 'nonfinite'),
    (message('{}'), 'missing_fields'), (message(json.dumps(dict(answer(), private='private'))), 'extra_fields'),
    (message(json.dumps(dict(answer(), green={'x':2}))), 'button_schema'),
    (message(json.dumps(dict(answer(), green=dict(x=True,y=3,text='private')))), 'coordinate_type'),
    (message(json.dumps(dict(answer(), green=dict(x=768,y=3,text='private')))), 'coordinate_range'),
    (message(json.dumps(dict(answer(), small=1))), 'attribute_type'),
])
def test_fixed_diagnostics_no_echo(body, reason):
    diag = {}
    with pytest.raises(vision.InvalidReply) as exc:
        model._score(body, True, diag=diag)
    assert exc.value.code == reason and 'private' not in str(diag)


def test_fenced_and_text_part_only():
    content = '```json\n'+json.dumps(answer())+'\n```'
    diag = {}
    assert model._score(message([dict(type='text',text=content)]), True, diag=diag)['ok']
    assert diag['format'] == 'text_part_fenced'
    for bad in (content+'\nextra', 'prefix\n'+content, content+'\n'+content,
                [dict(type='text', text=content),dict(type='text', text='more')]):
        with pytest.raises(vision.InvalidReply):
            model._score(message(bad), True)


def test_comparison_preserves_native_pixels_and_common_threshold(monkeypatch):
    profile={'Agnes':'dummy-private-key'}
    sizes=[]
    async def fake(url,name,key,picture,timing):
        im=Image.open(io.BytesIO(base64.b64decode(picture.split(',')[1])))
        sizes.append(im.size)
        assert list(im.size)==timing['size'] and im.format=='PNG'
        scale=im.width/768
        result=answer(scale)
        result['green']['x'] += round(18*scale)
        return 200, message(json.dumps(result))
    monkeypatch.setattr(model,'_request',fake)
    ident=model.targets(profile)[0][0]
    result=model.benchmark(profile,[ident],3,threading.Event(),compare=True)
    assert sizes==list(vision.SIZES) and result['recommendation'] is None
    report=reports.build({'scope':'ai_only','tests':{'ai':result}})
    assert report['ai']['size'] is None and report['ai']['completed']==3
    trials=report['ai']['routes'][0]['trials']
    assert [t['points']['green']['error_px'] for t in trials]==[18]*3
    assert trials[-1]['points']['green']['native_error_px']==45
    assert trials[-1]['points']['green']['expected']==[1425,765]
    assert '1920×1080' in reports.summary(report)
    with pytest.raises(ValueError):model.benchmark(profile,[ident],1,threading.Event(),compare=True)


@pytest.mark.parametrize('fault,reason', [('connect','connect_timeout'),('request','headers_timeout'),('empty','first_byte_timeout'),('body','body_timeout'),('write','write_timeout')])
def test_timeout_stage_and_provider_budget(monkeypatch,fault,reason):
    class Body(httpx.AsyncByteStream):
        async def __aiter__(self):
            if fault=='body':yield b'part'
            raise httpx.ReadTimeout('private')
    def serve(request):
        assert request.extensions['timeout']['read']==30
        if fault=='connect':raise httpx.ConnectTimeout('private')
        if fault=='write':raise httpx.WriteTimeout('private')
        if fault=='request':raise httpx.ReadTimeout('private')
        return httpx.Response(200,stream=Body())
    monkeypatch.setattr(model,'getproxies',lambda:{})
    monkeypatch.setattr(httpx,'AsyncHTTPTransport',lambda **kw:httpx.MockTransport(serve))
    profile={'Gemini':'dummy-private-key'}
    result=model.benchmark(profile,[model.targets(profile)[0][0]],3,threading.Event())
    report=reports.build({'tests':{'ai':result}})
    assert report['ai']['planned']==3 and report['ai']['completed']==1
    t=report['ai']['routes'][0]['trials'][0]
    assert t['reason']==reason and t['deadline_s']==35
    assert 'private' not in json.dumps(report) and 'chưa có phản hồi chấm được' in reports.summary(report)


def test_untrusted_diagnostic_strings_excluded():
    trial={key:'private' for key in ('status','reason','field','stage','finish','format')}
    trial.update(missing=['private','blue'],size=[768,'private'],raw='private')
    report=reports.build({'tests':{'ai':dict(routes={'private':dict(label='private',trials=[trial])})}})
    assert 'private' not in json.dumps(report) and 'private' not in reports.summary(report)


def frame(im):
    out=io.BytesIO();im.save(out,'JPEG',quality=75);return ScreenFrame(out.getvalue(),*im.size)


@pytest.mark.parametrize('x,y', [(25,26),(400,25),(40,210),(490,241)])
def test_board_native_pixels_not_shifted(x,y):
    im=Image.new('RGB',(546,276),'white')
    ImageDraw.Draw(im).rectangle((x-10,y-10,x+9,y+9),fill='black')
    assert action.locate(frame(im),(-750,70,546,276),10)==(x-750,y+70)


def test_failed_grid_identifies_first_missing_target(monkeypatch):
    bounds=(0,0,1280,720)
    im=Image.new('RGB',bounds[2:],'white');points=grid.grid_points(*im.size,81)
    for x,y in points[:4]:ImageDraw.Draw(im).rectangle((x-7,y-7,x+7,y+7),fill='black')
    class Source:
        def maintain(self,enabled):return None
        def close(self):pass
    monkeypatch.setattr(capture,'ScreenSource',Source)
    monkeypatch.setattr(capture,'capture_windows_screen',lambda **kw:frame(im))
    attempts=[]
    with pytest.raises(grid.GridMarkerError):
        capture.benchmark(dict(display=bounds,edge=1280,quality=75),lambda f,b:grid.measure_grid(f,b,81),threading.Event(),diagnostics=attempts)
    out=reports.build(dict(grid_checks=[dict(status='failed',monitor=1,count=81,passes=attempts)]))
    failure=out['grid_checks'][0]['passes'][0]
    assert failure['marker']==5 and failure['expected']==list(points[4]) and failure['status']=='missing_marker'
    assert 'missing_marker' in reports.summary(out) and out['screens']==[]


def test_valid_miss_explains_why_even_if_centers_are_correct():
    row = model._score(message(json.dumps(dict(answer(), small='private', icon=None))), True)
    text = vision.describe(row)
    assert 'tâm 2/2' in text and 'sai chữ nhỏ' in text and 'sai biểu tượng' in text
    assert 'private' not in text and 'sai nhãn' not in text


def test_vision_entry_only_loads_profile(monkeypatch):
    import sys
    from unittest.mock import Mock
    from windows import miniskydive_win as app
    from skydive_agent import windows_calibration as calibration, windows_setup as setup
    profile = {'settings': {}}
    run = Mock()
    monkeypatch.setattr(app, 'enable_windows_dpi_awareness', lambda: None)
    monkeypatch.setattr(setup, 'load_profile', lambda: profile)
    monkeypatch.setattr(calibration, 'run_vision_test', run)
    monkeypatch.setattr(setup, 'save_profile', Mock(side_effect=AssertionError('no writes')))
    monkeypatch.setattr(app, '_prepare_calibration', Mock(side_effect=AssertionError('not a session')))
    monkeypatch.setattr(sys, 'argv', ['MiniSkydive.exe', '--vision-test'])
    app.main()
    run.assert_called_once_with(profile)


@pytest.mark.parametrize('owner,front,code', [(False, True, 'board_owner'), (True, False, 'board_not_foreground')])
def test_unverified_board_stops_before_receiver_install(monkeypatch, owner, front, code):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from skydive_agent import windows_mouse_probe as mouse
    if not hasattr(mouse.ct, 'WinDLL'):
        pytest.skip('Windows window handles only')
    user = Mock()
    def window_pid(handle, pid):
        pid._obj.value = mouse.os.getpid() if owner else 0
    user.GetWindowThreadProcessId.side_effect = window_pid
    user.GetAncestor.return_value = 42
    dll = Mock(return_value=user)
    monkeypatch.setattr(mouse.ct, 'WinDLL', dll)
    monkeypatch.setattr(mouse, 'foreground', lambda: 42 if front else 43)
    with pytest.raises(RuntimeError) as exc:
        mouse.Receiver(SimpleNamespace(winfo_id=lambda: 101), (0, 0, 500, 200))
    dll.assert_called_once_with('user32')
    assert reports.stop_code(str(exc.value)) == code
    data = dict(cancelled=True, stop_code=code, stop_phase='mở bảng', stop_round='physical')
    report = reports.build({'tests': {'actions': data}})
    assert report['actions']['stop']['code'] == code and code in reports.summary(report)
