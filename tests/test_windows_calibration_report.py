"""Offline exports: no input, real provider, profile or desktop required."""
import json
import threading
from unittest.mock import Mock

import pytest

from skydive_agent import windows_calibration_report as reports, windows_model_probe as models
from skydive_agent.windows_action_probe import empty_rounds


def test_ai_coordinates_and_timings_are_not_clicks(monkeypatch, tmp_path):
    profile = {'Agnes': 'dummy-private-key'}
    route = models.targets(profile)[0][0]
    async def request(url, model, key, image, timing):
        timing['first_byte_ms'] = 28
        reply = {'blue': dict(text='Mở tệp', x=174, y=138), 'green': dict(text='private-response', x=585, y=326),
                 'delete': None, 'small': 'Đổi kiểu', 'icon': 'search'}
        return 200, json.dumps({'choices':[{'message':{'content':json.dumps(reply)}}]})
    monkeypatch.setattr(models, '_request', request)
    monkeypatch.setattr(models, '_fixture', lambda extended: 'private-image')
    data = models.benchmark(profile, [route], 3, threading.Event())
    record = dict(tests=dict(ai=data), **profile)
    for ext in ('json','txt'):
        path = tmp_path / ('đo thử.' + ext)
        reports.write_report(path, record)
        raw = path.read_text(encoding='utf8')
        assert 'private' not in raw and 'Agnes' in raw and 'apihub' not in raw and route not in raw
    result = json.loads((tmp_path/'đo thử.json').read_text('utf8'))
    assert result['actions'] is None and result['ai']['size'] == [768, 432]
    runs = result['ai']['routes'][0]['trials']
    assert len(runs) == 3 and runs[0]['status'] == 'miss' and runs[0]['first_byte_ms'] == 28
    assert runs[0]['points']['green'] == dict(expected=[570,306], predicted=[585,326], error_px=25, hit=False, label_ok=False)
    assert runs[0]['points']['blue']['hit'] is True


def test_no_untrusted_strings_or_blobs_in_report(tmp_path):
    evil = 'DO-NOT-EXPORT'
    rounds = empty_rounds()
    rounds['private'].update(hits=4, attempts=5, status='stopped', extras={evil: True})
    rounds['physical']['status'] = 'skipped'
    actions = dict(cancelled=True, total=10, stop_phase='chờ sự kiện tại đích', stop_round='private',
                   stop_code='no_receipt', rounds=rounds, summary=evil, samples=[
                       dict(round='private', index=5, expected=[85,99], located=[85,98], first_received=[85,98],
                            event_count=1, ok=False, check_ms=651, frame=b'private', last_received=[evil,5])])
    data = dict(signature=dict(display=[0,0,1920,1080,evil], quality=75, edge=1920), tests=dict(actions=actions,
                ai=dict(routes={evil:dict(label=evil, trials=[dict(status=evil, points={'blue':dict(predicted=[1,evil])})])})),
                settings=dict(token=evil), hardware=dict(cores=evil), monitors=[dict(name=evil)],
                level=evil, environment={'ime':evil}, image=dict(samples=[dict(quality=70, bytes=500, jpeg=b'raw')]))
    report = reports.build(data)
    assert report['actions']['samples'][0]['first_received'] == [85,98]
    assert report['actions']['samples'][0]['last_received'] is None
    assert report['actions']['rounds']['physical']['status'] == 'skipped'
    assert report['actions']['stop']['code'] == 'no_receipt'
    assert report['primary_bounds'] == [0,0,1920,1080]
    assert evil not in json.dumps(report) and evil not in reports.summary(report)
    assert 'Bỏ qua' in reports.summary(report)


def test_partial_and_legacy_measurements(tmp_path):
    assert reports.build({})['actions'] is None
    record = dict(measurements=[dict(backend='mss',stats={'mss': dict(median_ms=10)}, grid=dict(count=9, passes=3))],
                  tests=dict(actions={'rounds':empty_rounds()}, ai=dict(routes={'id':dict(label='Agnes · hidden · hidden', passed=0, attempts=1)})))
    report = reports.build(record)
    assert report['screens'][0]['stats']['mss']['passes'] == []
    assert report['actions']['samples'] == [] and report['ai']['routes'][0]['trials'] == []
    assert 'hidden' not in reports.summary(report)
    with pytest.raises(ValueError):
        reports.write_report(tmp_path/'invalid.exe', record)
    assert not list(tmp_path.iterdir())


def test_write_failure_preserves_previous_file(tmp_path, monkeypatch):
    path = tmp_path/'prior.json'
    path.write_text('prior',encoding='utf8')
    monkeypatch.setattr(reports.os, 'replace', Mock(side_effect=PermissionError()))
    with pytest.raises(PermissionError):
        reports.write_report(path, {})
    assert path.read_text(encoding='utf8') == 'prior' and list(tmp_path.iterdir()) == [path]


def test_export_cancel_does_not_write(monkeypatch):
    from tkinter import filedialog
    monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kw: '')
    write = Mock()
    monkeypatch.setattr(reports, 'write_report', write)
    reports.export(None, {})
    write.assert_not_called()
