"""First-run wizard integration. No real profile, desktop IO, input or HTTP."""
import copy
import json
import threading
from types import SimpleNamespace
from unittest.mock import Mock

from PIL import Image
import pytest

from skydive_agent import (windows_calibration as wizard, windows_calibration_report as reports,
    windows_shell_calibration as adaptive, windows_shell_preview as preview, windows_vision_real as real)

SIZE = (1920, 1080)
BASE = dict(edge=1920, quality=75, manual=False, constrained=False)
DISPLAY = [0,0,*SIZE,0,0,*SIZE,96,1,['DISPLAY',0,0,*SIZE,96]]


def measure(**kwargs):
    return adaptive.evaluate(SIZE, 96, BASE, threading.Event(), lambda *_: None, **kwargs)


def row(mode='balanced', **changes):
    result = dict(mode=mode, side_ok=True, edge=1920, quality=75,
                  **{k:dict(hits=10,total=10,extra=0) for k in adaptive.GROUPS})
    result.update(changes)
    return result


def accepted():
    return dict(status='verified', version=1, rounds=[row()], validation=row(), review='not_run', applied=True)


def profile():
    spec = dict(version=4, display=copy.deepcopy(DISPLAY), edge=1920, quality=75)
    stats = {'mss':dict(median_ms=10,error=1)}
    rounds = wizard.actions_probe.empty_rounds()
    for name in ('vision','private'):
        rounds[name].update(hits=50, attempts=50, status='passed')
    rounds['physical']['status']='skipped'
    rounds['vision'].update(mean_px=.5, max_px=1.)
    actions = dict(rounds=rounds, total=50, ok=True, cancelled=False)
    record = dict(signature=spec, shell=accepted(), level='standard', mode='standard', stats=stats,
                  backend='mss', error=1, tests=dict(actions=actions), virtual={'ok':True},
                  measurements=[dict(grid=dict(count=25, passes=3, max_error_px=1.), stats=stats,
                                     bounds=list(DISPLAY[:4]), backend='mss', error=1.)])
    return dict(calibration=record, settings=wizard.capture_settings(record))


@pytest.mark.parametrize('sparse', [False,True])
def test_real_renderer_and_independent_verification(sparse):
    data = measure(sparse=sparse)
    assert data['status']=='verified', adaptive.describe(data)
    assert len(data['rounds']) == (2 if sparse else 1)
    assert adaptive.selection(data)['mode'] == ('sparse' if sparse else 'balanced')
    assert data['validation']['apps']['total'] != data['rounds'][0]['apps']['total']
    assert 'jpeg_bytes' not in json.dumps(data)
    assert adaptive.active(dict(shell=data,level='standard',signature=BASE)) is None


def test_bounded_adjustments_and_reject_bad_holdout(monkeypatch):
    monkeypatch.setattr(adaptive,'_scene',lambda *a:None)
    seen=[]
    def trial(scene,size,edge,quality,mode):
        seen.append((edge,quality,mode))
        data = row(mode,edge=edge,quality=quality)
        if len(seen) != 3:
            data['desktop']['extra'] = 1
        return data
    monkeypatch.setattr(adaptive,'_measure',trial)
    result = measure()
    assert seen == [(1920,75,'balanced'),(1920,75,'strict'),(1920,85,'strict'),(1920,85,'strict')]
    assert result['status']=='limited' and not adaptive.selection(result)
    for flag in ('manual','constrained'):
        seen.clear()
        result = adaptive.evaluate(SIZE,96,dict(BASE,**{flag:True}),threading.Event(),lambda *_:None)
        assert len(seen)==2 and not adaptive.selection(result)


def test_stop_and_unavailable_never_start_measurement(monkeypatch):
    probe=Mock(side_effect=AssertionError('should not run'))
    monkeypatch.setattr(adaptive,'_measure',probe)
    stop=threading.Event()
    assert adaptive.evaluate((240,240),96,BASE,stop,Mock())['status']=='unsupported'
    with pytest.raises(InterruptedError):
        adaptive.evaluate(SIZE,96,BASE,stop,lambda *_:stop.set())
    probe.assert_not_called()


@pytest.mark.parametrize('bad', ['changed','unconfirmed','extra','mismatch','empty','missing','bool','level'])
def test_invalid_or_stale_calibration_cannot_enable_marks(monkeypatch,bad):
    p=profile();record=p['calibration'];data=record['shell']
    monkeypatch.setattr(wizard,'display',lambda:copy.deepcopy(DISPLAY))
    assert real.calibrated_shell(json.loads(json.dumps(p)),SIZE)['mode']=='balanced'
    if bad=='changed': p['settings']['capture_max_edge']=1280
    if bad=='unconfirmed': data.pop('applied')
    if bad=='extra': data['validation']['tray']['extra']=1
    if bad=='mismatch': data['validation']['mode']='strict'
    if bad=='empty': data['rounds']=[]
    if bad=='missing': data['validation'].pop('apps')
    if bad=='bool': data['validation']['desktop']['hits']=True
    if bad=='level': record['level']='quick'
    assert real.calibrated_shell(p,SIZE) is None
    assert real.calibrated_shell(p,(1280,720)) is None


def test_profile_rollback_and_display_change(monkeypatch):
    p=profile();record=p['calibration'];spec=record['signature']
    assert wizard.valid_profile(record,spec)
    monkeypatch.setattr(wizard,'display',lambda: DISPLAY[:8]+[144]+DISPLAY[9:])
    assert not real.calibrated_shell(p,SIZE)
    del record['shell']
    assert wizard.valid_profile(record,spec) and not adaptive.active(record)
    record['measurements'][0]['grid']['max_error_px']=2.1
    assert not wizard.valid_profile(record,spec)


def test_annotated_frame_uses_only_matching_unmasked_files(monkeypatch):
    monkeypatch.setattr(wizard,'display',lambda:copy.deepcopy(DISPLAY))
    monkeypatch.setattr(real.ocr,'recognize',lambda im:dict(words=[],status='ok'))
    native=Image.new('RGB', SIZE, 'white');frame,controls,content=real.normalize(native)
    detect=Mock(return_value=dict(apps=[[960,1050]],tray=[],desktop=[],pitch=None,thickness=48))
    monkeypatch.setattr(adaptive.shell,'detect',detect)
    def scan(masks,state):
        return real.scan(frame,controls,masks,content,state,SIZE,native=native,profile=profile())
    view=scan([],'file')
    assert view.items[0]['source']=='apps' and list(real.abc.center(view.items[0]['box']))==[640,700]
    assert not scan([[635,690,645,710]],'file').items and not scan([],'ok').items
    assert detect.call_count==1


def test_report_filters_paths_text_and_real_pixels():
    data=accepted();data.update(image=b'secret',path='secret',review='secret')
    data['rounds'][0]['apps']['text']='secret'
    data['rounds'][0]['mode']='secret'
    result=reports.build(dict(shell=data))
    assert result['shell']['rounds'][0]['apps']['hits']==10
    assert 'secret' not in json.dumps(result) and 'secret' not in reports.summary(result)
    assert 'secret' not in reports.summary(reports.build(dict(shell=dict(rounds=[{'edge':'secret'}]))))


def test_wizard_skip_quick_and_reject(monkeypatch):
    w=object.__new__(wizard.Wizard)
    w.auto=Mock();w.auto.get.return_value=True;w.strict=w.auto
    w.record={};w.spec={};w.level='quick';w.mark=Mock();w.stage=Mock();w.overview=Mock()
    w.image_done(BASE);w.stage.assert_called_once_with(3,w.board)
    w.level='standard';w.paused=False;w.shell_intro=Mock();w.image_done(BASE)
    w.shell_intro.assert_called_once();w.shell_next(False)
    assert w.record['shell']['status']=='skipped'
    w.record['shell']=accepted();w.record['shell'].pop('applied');w.shell_next(False)
    assert not adaptive.active(w.record) and w.record['shell']['status']=='declined'
    assert w.spec==dict(edge=1920,quality=75)


def test_consent_cancel_never_schedules_capture(monkeypatch):
    from tkinter import messagebox
    w=object.__new__(wizard.Wizard);w.root=Mock()
    monkeypatch.setattr(messagebox,'askokcancel',lambda *a,**kw:False)
    show=Mock();monkeypatch.setattr(preview,'show',show)
    w.shell_preview();show.assert_not_called();w.root.after.assert_not_called()


def test_accepted_upgrade_remeasures_and_precedes_grid(monkeypatch):
    w=object.__new__(wizard.Wizard);data=accepted();data.pop('applied')
    w.record=dict(shell=data, image=dict(BASE,edge=1280), hardware={},signature={})
    w.spec=dict(display=DISPLAY,edge=1280,quality=60);w.level='standard';w.closing=threading.Event()
    w.page=Mock();w.overview=Mock();w.mark=Mock();w.stage=Mock();w.save=Mock()
    w.worker=lambda job,done:done(job())
    probe=Mock(return_value=BASE);monkeypatch.setattr(wizard.image_probe,'evaluate',probe)
    w.shell_next(True)
    assert probe.call_args.kwargs['manual']==(1920,75) and w.spec['edge']==1920
    assert data['applied'];w.stage.assert_called_once_with(3,w.board);w.save.assert_not_called()


def test_second_launch_reuses_shell_without_another_preflight(monkeypatch):
    from windows import miniskydive_win as win
    from skydive_agent import windows_setup as setup
    store = {'settings': {'unrelated': 3}}
    def start(spec, save, original):
        save(profile()['calibration'])
        return True
    run = Mock(side_effect=start)
    monkeypatch.setattr(win, '_STANDALONE', True)
    monkeypatch.setattr(win, '_ACTIVE_CALIBRATION', None)
    monkeypatch.setattr(win, 'enable_windows_dpi_awareness', lambda: None)
    monkeypatch.setattr(wizard, '_verified', None)
    monkeypatch.setattr(wizard, 'display', lambda: copy.deepcopy(DISPLAY))
    monkeypatch.setattr(wizard, 'run', run)
    monkeypatch.setattr(setup, 'load_profile', lambda: copy.deepcopy(store))
    monkeypatch.setattr(setup, 'save_profile', lambda p: store.update(json.loads(json.dumps(p))))
    win._prepare_calibration()
    win._prepare_calibration()
    run.assert_called_once()
    assert store['settings']['unrelated'] == 3
    assert real.calibrated_shell(store, SIZE)['mode'] == 'balanced'
    assert adaptive.active(win._ACTIVE_CALIBRATION)['quality'] == 75
    assert (store['settings']['capture_max_edge'],store['settings']['capture_jpeg_quality']) == (1920,75)


def test_true_screen_veto_disables_proposal(monkeypatch):
    from tkinter import messagebox
    w=object.__new__(wizard.Wizard)
    w.root=Mock();w.shell_result=Mock();w.record={'shell':accepted()}
    monkeypatch.setattr(messagebox,'askokcancel',lambda *args,**kwargs:True)
    monkeypatch.setattr(preview,'show',lambda owner,choice,reviewed:reviewed(False))
    w.shell_preview()
    assert w.record['shell']['review']=='rejected'
    assert not adaptive.selection(w.record['shell'])
    assert w.record['shell']['status']=='declined'
