"""Windows build policy. Diagnostic tools are absent from normal frozen builds."""
from importlib.util import find_spec
import sys

# No runtime flag can install absent tools. Source checkouts retain the test lab.
DIAGNOSTICS = not getattr(sys, 'frozen', False) or find_spec('skydive_agent.windows_calibration_report') is not None


def compact(record):
    """Keep evidence needed by valid_profile and session timing, not debug traces."""
    if not record:
        return {}
    keep = ('signature', 'level', 'mode', 'backend', 'error', 'measured_at', 'adaptive', 'apps')
    result = {key: record[key] for key in keep if key in record}
    result['virtual'] = {'ok': record['virtual']['ok']}
    result['measurements'] = []
    for measurement in record['measurements']:
        row = {k: measurement[k] for k in ('bounds', 'error', 'backend') if k in measurement}
        row['grid'] = {k: measurement['grid'][k] for k in ('count', 'passes', 'max_error_px', 'mean_error_px')
                       if k in measurement['grid']}
        row['stats'] = {key: {k: stat[k] for k in ('median_ms','max_ms','error') if k in stat}
                        for key, stat in measurement.get('stats', {}).items()}
        result['measurements'].append(row)
    result['stats'] = result['measurements'][0]['stats']
    tests = record['tests']
    result['tests'] = {'actions': {key: tests['actions'][key] for key in ('ok', 'cancelled', 'total', 'rounds')}}
    for key in ('manual', 'pointer', 'uia', 'ai'):
        if isinstance(tests.get(key), dict):
            result['tests'][key] = {'ok': tests[key].get('ok') is True}
    if record.get('shell'):
        data = record['shell']
        result['shell'] = {'status': data['status']}
        if data['status'] == 'verified':
            def proof(row):
                return {k: row[k] for k in ('edge','quality','mode','side_ok','desktop','apps','tray')}
            result['shell'].update(version=data['version'], applied=True, review=data['review'],
                                   rounds=[proof(r) for r in data['rounds']], validation=proof(data['validation']))
    return result
