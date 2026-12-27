"""Offline calibration engine tests. No real desktop, profile, input or network."""
import copy
import io
import json
from unittest.mock import Mock
import threading

from PIL import Image, ImageDraw
import pytest

from skydive_agent import (windows_action_probe as action, windows_adaptive as adaptive,
    windows_calibration as c, windows_calibration_grid as g, windows_capture_probe as capture,
    windows_model_probe as model, windows_image_probe as image, windows_app_profiles as apps,
    windows_hardware_probe as hardware, windows_setup as setup)
from skydive_agent.types import ScreenFrame
from windows import miniskydive_win as win


def jpeg(im, edge, quality=70):
    buf = io.BytesIO()
    im = im.resize(capture._capture_size(im.size, edge), Image.Resampling.BILINEAR)
    im.save(buf, 'JPEG', quality=quality)
    return ScreenFrame(buf.getvalue(), *im.size)


def board(size, count, edge, offset=0, skip=False):
    im = Image.new('RGB', size, 'white')
    draw = ImageDraw.Draw(im)
    radius = g.marker_radius(*size, edge, count)
    for x, y in g.grid_points(*size, count)[int(skip):]:
        draw.rectangle((x-radius+offset,y-radius,x+radius+offset,y+radius),fill='#111111')
    return jpeg(im, edge)


@pytest.mark.parametrize('size,edge', [((1920,1080),1470), ((3840,2160),1600), ((1080,1920),1440), ((1366,768),1366)])
@pytest.mark.parametrize('count',[9,25,49,81])
def test_grid_recovers_real_jpeg_markers(size,edge,count):
    grid = g.measure_grid(board(size,count,edge),(-size[0],-32,*size),count)
    assert grid['count'] == len(grid['vectors']) == count
    assert grid['mean_error_px'] <= grid['max_error_px'] <= 2
    assert max(grid['edge_corner_max_error_px'],grid['center_max_error_px']) == grid['max_error_px']
    assert all(p['x'] < 0 for p in grid['vectors'])
    assert not grid['systematic_drift']
    json.dumps(grid,allow_nan=False)


def test_missing_drift_and_invalid_grid():
    with pytest.raises(ValueError):
        g.grid_points(1920,1080,12)
    with pytest.raises(ValueError):
        g.measure_grid(board((1280,720),81,1280,skip=True),(0,0,1280,720),81)
    grid = g.measure_grid(board((1280,720),81,1280,offset=6),(0,0,1280,720),81)
    assert grid['systematic_drift'] and grid['max_error_px'] >= 5


def test_virtual_negative_monitors_and_dpi_identity():
    mons = [dict(name='main', left=0, top=0, width=1920, height=1080, dpi=96),
            dict(name='second',left=-1080, top=-380, width=1080, height=1920, dpi=144,negative_coords=True)]
    mapping = g.check_virtual_desktop_mapping(mons,(-1080,-380,3000,1920))
    assert mapping['ok'] and mapping['negative_coords_tested']
    assert not g.check_virtual_desktop_mapping(mons,(0,0,1920,1080))['ok']
    for dpi in (96,120,144,168,192):
        assert g.topology([dict(mons[0],dpi=dpi)])[0][-1] == dpi


def test_secondary_capture_retains_worst_pass_and_closes(monkeypatch):
    bounds = (-960,0,960,540)
    source=Mock()
    source.maintain.return_value = None
    monkeypatch.setattr(capture,'ScreenSource',lambda:source)
    snap=Mock(side_effect=[board((960,540),25,1280,x) for x in (0,1,0)])
    monkeypatch.setattr(capture,'capture_monitor_frame',snap)
    spec=dict(display=[0,0,1920,1080],edge=1280,quality=65)
    updates=[]
    result = capture.benchmark(spec,lambda f,b:g.measure_grid(f,b,25),threading.Event(),
                               monitor=bounds,progress=lambda i,n:updates.append(i))
    assert updates == [1,2,3] and result['grid']['passes'] == 3
    assert result['grid']['max_error_px'] == result['error'] >= 1
    assert snap.call_count == 3 and snap.call_args.args[0] == bounds
    source.maintain.assert_called_once_with(False)
    source.close.assert_called_once()
    cancelled=threading.Event(); cancelled.set()
    with pytest.raises(RuntimeError):
        capture.benchmark(spec,c.measure,cancelled,monitor=bounds)
    assert snap.call_count == 3 and source.close.call_count == 2


def test_isolated_marker_rejects_overlay_and_duplicates():
    im=Image.new('RGB',(450,250),'white')
    draw=ImageDraw.Draw(im)
    draw.rectangle((90,90,109,109),fill='black')
    def locate():
        return action.locate(jpeg(im,450),(-200,10,450,250),10)
    x,y=locate()
    assert abs(x+100) <= 1 and abs(y-110) <= 1
    draw.line((40,42,52,42), fill='black')
    assert locate() == (x,y)
    draw.rectangle((100,90,109,109),fill='white')
    assert locate() is None
    draw.rectangle((90,90,109,109),fill='black')
    draw.rectangle((150,90,169,109),fill='black')
    assert locate() is None


@pytest.mark.parametrize('level,n',[('quick',1),('standard',2),('advanced',3)])
def test_image_measurements_are_bounded_and_repeatable(level,n):
    metrics = image.evaluate((3840,2160),level,dict(on_battery=True))
    assert len(metrics['samples']) == n
    assert all(640<=s['edge']<=3840 and 30<=s['quality']<=95 and s['bytes']>0 for s in metrics['samples'])
    assert any(s['edge']==metrics['edge'] and s['quality']==metrics['quality'] for s in metrics['samples'])
    assert metrics['strategy'] == 'Toàn màn hình' and image.format_image(metrics)
    assert [b['px'] for b in image._render_pattern_tile((680,400))[1]['pixel_bands']][-1] == 16
    cancelled=threading.Event(); cancelled.set()
    with pytest.raises(RuntimeError):
        image.evaluate((1920,1080),level,{},cancelled)
    json.dumps(metrics,allow_nan=False)


def test_offline_hardware_handles_missing_os(monkeypatch):
    monkeypatch.setattr(hardware.sys,'platform','linux')
    monkeypatch.setattr(hardware,'_read_cpu_name',lambda:'Example')
    data=hardware.hardware(False)
    assert data['ram_mb'] is None and data['threads'] >= 1 and data['load_pct'] is None
    assert hardware.environment()['suggestions'] == []
    assert hardware.format_hardware(data)


def test_ai_consent_and_aggregate_scores(monkeypatch):
    profile={'Agnes':'dummy-test', 'Gemini':'dummy-gemini'}
    ids=[ident for ident,_ in model.targets(profile)][:2]
    calls=[]
    async def fake(url,name,key,picture,timing):
        calls.append(url)
        timing['first_byte_ms']=15
        answer={'blue':dict(x=174,y=138,text='Mở tệp'),'green':dict(x=570,y=306,text='Lưu ảnh'),
                'delete':None,'small':'Đổi kiểu','icon':'search' if url==model.AGNES else 'edit'}
        return 200, json.dumps({'choices':[{'message':{'content':json.dumps(answer)}}]})
    monkeypatch.setattr(model,'_request',fake)
    event=threading.Event()
    for invalid, repeats in [([],1),(['invalid'],1),(ids,5),(ids,True)]:
        with pytest.raises(ValueError):
            model.benchmark(profile,invalid,repeats,event)
    assert not calls
    result=model.benchmark(profile,ids,3,event)
    assert calls == [model.AGNES]*3+[model.GEMINI]*3
    assert result['recommendation'] == ids[0] and not result['ok']
    assert result['routes'][ids[1]]['icon']==0 and result['routes'][ids[1]]['valid']==3
    assert not any('dummy' in line for line in model.format_benchmark(result))
    assert 'dummy' not in json.dumps(result,allow_nan=False)
    calls.clear()
    result=model.benchmark(profile,ids,3,event,lambda a,b:event.set())
    assert len(calls)==1 and not result['ok'] and not result['recommendation']


def test_session_adjustment_never_treats_dispatch_as_hit(monkeypatch):
    monkeypatch.setattr(apps,'_installed_exe',lambda name: False)
    assert adaptive.from_record({}) is None
    engine=adaptive.from_record(dict(level='advanced',adaptive=True,apps=apps.build_profiles('advanced')))
    monkeypatch.setattr(adaptive.time,'monotonic',lambda:12.)
    for _ in range(9):
        engine.observe('chrome.exe',sent=False,changed=True)
    assert engine.version==1 and not engine.remaining()
    engine.observe('chrome.exe',sent=False,changed=True)
    assert engine.version==2 and not engine.confirm_miss()
    assert engine.rollback() and not engine.rollback()
    for _ in range(100):
        engine.observe('chrome.exe',sent=False,changed=True)
    engine.observe('chrome.exe',sent=True)
    assert 0 < engine.remaining() <= .45 and len(engine.history)<=8
    assert engine.confirm_miss() and not engine.confirm_miss()
    engine.observe('C:\\Private\\user-app.exe',sent=True)
    assert 'private' not in str(engine.rows).lower() and 'user-app' not in str(engine.rows)
    engine.disable()
    assert not engine.rows and not engine.remaining()


def test_signature_roundtrip_rollback_and_bad_profile(monkeypatch):
    d=[0,0,1280,720,0,0,1280,720,96,1,['DISPLAY',0,0,1280,720,96]]
    monkeypatch.setattr(c,'display',lambda: d)
    spec=c.signature({})
    stats={'mss':dict(median_ms=21,error=1)}
    measured=dict(bounds=d[:4],backend='mss',stats=stats,error=1,grid=dict(count=9,passes=3,max_error_px=1))
    rounds = action.empty_rounds()
    for row in rounds.values():
        row.update(status='passed', hits=10, attempts=10)
    rounds['vision'].update(mean_px=.2, max_px=1)
    record=dict(signature=spec,level='quick',mode='standard',error=1,backend='mss',stats=stats,
                measurements=[measured],virtual={'ok':True},tests=dict(actions=dict(rounds=rounds,total=10,ok=True,cancelled=False)))
    assert c.valid_profile(json.loads(json.dumps(record)),spec)
    for change in [dict(level='advanced'),dict(virtual={}),dict(tests={}),dict(measurements=[]),dict(measurements=[dict(measured,error=3)])]:
        assert not c.valid_profile(dict(record,**change),spec)
    profile={'settings':dict(capture_max_edge=1600, custom=2),'previous_calibration':copy.deepcopy(record),'Agnes':'dummy-key'}
    monkeypatch.setattr(win,'_STANDALONE',True)
    monkeypatch.setattr(setup,'load_profile',lambda:copy.deepcopy(profile))
    monkeypatch.setattr(setup,'save_profile',lambda new:profile.update(new))
    d[-1][-1]=120
    assert not win._restore_calibration()
    d[-1][-1]=96
    assert win._restore_calibration() and not win._restore_calibration()
    assert profile['settings']['capture_max_edge']==1280 and profile['settings']['custom']==2 and profile['Agnes']=='dummy-key'


def test_explicit_settings_never_report_auto_measurements():
    metrics=image.evaluate((1920,1080),'advanced',manual=(1333,83))
    assert (metrics['edge'],metrics['quality']) == (1333,83)
    assert metrics['manual'] and len(metrics['samples']) == 1
    assert 'Giữ thông số' in image.format_image(metrics)[0]


def test_provider_failure_is_not_retried_or_recommended(monkeypatch):
    profile={'Agnes':'dummy-test'}
    ident=model.targets(profile)[0][0]
    probe=Mock(return_value={'status':'http','ok':False,'http_status':429})
    monkeypatch.setattr(model,'probe',probe)
    result=model.benchmark(profile,[ident,ident],3,threading.Event())
    assert not result['ok'] and not result['recommendation'] and probe.call_count==1
    assert not result['routes'][ident]['valid']
