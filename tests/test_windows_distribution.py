"""Packaging-policy checks. No desktop capture, real credentials or input."""
import json
import sys
from unittest.mock import Mock

import pytest
from skydive_agent import windows_calibration as calibration, windows_distribution as build
from skydive_agent import windows_model_probe as models
from windows import miniskydive_win as app
from test_windows_shell_calibration import profile


def test_normal_profile_keeps_guards_and_warning_not_traces():
    rec = profile()['calibration']
    rec['measurements'][0]['grid']['vectors'] = ['trace']
    rec['stats']['mss']['passes'] = ['trace']
    rec.update(grid_checks=['trace'], hardware={'cpu_name':'trace'}, image={'samples':['trace']})
    rec['tests']['actions']['samples'] = ['trace']
    rec['tests']['ai'] = {'ok':False, 'routes':{'trace':[]}}
    saved = build.compact(rec)
    assert 'trace' not in json.dumps(saved) and 'trace' in json.dumps(rec)
    assert saved['tests']['ai'] == {'ok':False}
    assert calibration.valid_profile(saved, rec['signature'])
    assert build.compact(saved) == saved
    assert calibration.details(saved)
    saved['measurements'][0]['grid']['max_error_px'] = 4
    assert not calibration.valid_profile(saved, rec['signature'])


@pytest.mark.parametrize('flag',['--vision-real','--vision-preview','--vision-abc','--vision-test','--calibration-demo'])
def test_no_diagnostic_entry_in_production(monkeypatch,flag):
    monkeypatch.setattr(app,'DIAGNOSTICS',False)
    monkeypatch.setattr(sys,'argv',['MiniSkydive.exe',flag])
    monkeypatch.setattr(app,'_prepare_calibration',Mock(side_effect=AssertionError('must not start')))
    with pytest.raises(SystemExit) as exc:
        app.main()
    assert exc.value.code == 2


def test_no_details_and_no_retained_ai_trials_in_production(monkeypatch):
    monkeypatch.setattr(calibration,'DIAGNOSTICS',False)
    w=object.__new__(calibration.Wizard)
    w.record={'tests':{}}; w.closing=Mock();w.closing.is_set.return_value=False;w.options=Mock()
    w.complete('ai',dict(ok=False,summary='Chưa đạt',routes={'trace':{}}))
    assert w.record['tests']['ai']==dict(ok=False,summary='Chưa đạt')
    assert calibration.details(w.record)==[]
    assert calibration.show_details(None,w.record) is None
    w.options.assert_called_once_with('Chưa đạt')


def test_regular_ai_test_still_scores_failures_without_debug(monkeypatch):
    monkeypatch.setattr(models,'DIAGNOSTICS',False)
    async def request(*args):
        buttons={'blue':{'text':'Mở tệp','x':227,'y':230},'green':{'text':'Lưu ảnh','x':743,'y':510},
                 'delete':None,'small':'Đổi kiểu','icon':'search'}
        return 200, json.dumps({'choices':[{'message':{'content':json.dumps(buttons)}}]})
    monkeypatch.setattr(models,'_request',request)
    monkeypatch.setattr(models,'_fixture',lambda *args:'synthetic')
    p={'Agnes':'dummy-test'}
    data=models.probe(p,models.targets(p)[0][0],extended=True,size=(1280,720))
    assert not data['ok'] and data['hits']==0 and data['labels']==2 and 'local' not in data
