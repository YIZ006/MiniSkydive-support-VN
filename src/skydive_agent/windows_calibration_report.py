"""Explicit local export. Never serialize the profile, raw AI response, images or exception text."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import tempfile

from .windows_model_probe import _TOLERANCE
from . import windows_vision_diagnostics as vision, windows_vision_verify as verify

ROUNDS = {'vision': 'Nhận diện ảnh', 'private': 'Chuột riêng Mini', 'physical': 'Chuột Windows'}
VERBS = ('click', 'drag', 'scroll', 'double_click', 'right_click', 'moved', 'covered')
PHASES = ('mở bảng', 'xác nhận', 'chờ thả chuột', 'đếm ngược', 'đọc đích', 'gửi lệnh', 'chờ sự kiện tại đích')
STOP = {
    'user_cancel': 'Đã dừng phép đo', 'pointer_moved': 'Con trỏ đã bị di chuyển ngoài lượt đo',
    'move_timeout': 'Windows chưa di chuyển con trỏ', 'busy': 'Chưa thể bắt đầu',
    'board_owner': 'Không xác minh được tiến trình của bảng thử',
    'board_not_foreground': 'Bảng thử chưa ở phía trước',
    'board_unverified': 'Bảng thử không thuộc Mini',
    'board_receiver_failed': 'Windows không cho phép đo tại bảng thử',
    'board_interrupted': 'Bảng thử đã đóng hoặc nhận thao tác chuột ngoài lượt đo',
    'board_changed': 'Bảng thử đã đổi vị trí, mất tiêu điểm hoặc bị che',
    'input_or_layout': 'Có phím, nút chuột đang giữ hoặc bố cục đã đổi',
    'cursor_unavailable': 'Không đọc được con trỏ', 'path_deviation': 'Con trỏ đã rời đường di chuyển',
    'off_target': 'Con trỏ lệch khỏi mục tiêu', 'no_consent': 'Chưa cho phép chạy chuột Windows',
    'verification_failed': 'Không xác minh được ảnh hoặc sự kiện Windows',
    'incomplete': 'Có đích hoặc thao tác chưa đạt',
    'other_input': 'thao tác khác', 'focus_lost': 'mất tiêu điểm', 'layout': 'Bố cục màn hình',
    'obscured': 'bị che', 'not_found': 'Không thấy đích', 'no_receipt': 'Không nhận đủ',
    'capture_held': 'đang giữ chuột', 'wrong_position': 'rời đích', 'extra': 'Chưa đạt:',
    'geometry': 'màn hình chính', 'interrupted': 'can thiệp', 'send_failed': 'SendInput',
}


def stop_code(reason):
    return next((code for code, phrase in STOP.items() if phrase in reason), 'other')


def _number(value):
    return type(value) in (int, float) and -1e15 <= value <= 1e15 and math.isfinite(value)


def _fields(row, names):
    return {k: row[k] for k in names.split() if k in row and
            (row[k] is None or type(row[k]) is bool or _number(row[k]))}


def _vector(value, n=2):
    if isinstance(value, (list, tuple)) and len(value) == n and all(_number(v) for v in value):
        return list(value)
    return None


def _choice(value, allowed):
    return value if type(value) is str and value in allowed else None


def _screen(item):
    stats = {}
    for method in ('mss', 'dxgi'):
        stat = item.get('stats', {}).get(method)
        if stat:
            stats[method] = _fields(stat, 'median_ms max_ms error')
            stats[method]['passes'] = [_fields(p, 'capture_ms max_error_px') for p in stat.get('passes', [])]
    grid = item.get('grid', {})
    return dict(bounds=_vector(item.get('bounds'), 4), backend=_choice(item.get('backend'), ('mss','dxgi')),
                stats=stats, grid=_fields(grid, 'count passes mean_error_px max_error_px edge_corner_max_error_px center_max_error_px systematic_drift'),
                worst_pass_vectors=[_fields(v, 'x y dx dy err') for v in grid.get('vectors', [])])


def _actions(data):
    report = _fields(data, 'ok cancelled diagnostic total duration_ms jpeg_quality')
    report['board_bounds'] = _vector(data.get('board_bounds'), 4)
    if data.get('cancelled'):
        report['stop'] = dict(phase=_choice(data.get('stop_phase'), PHASES),
                              code=_choice(data.get('stop_code'), STOP) or 'other',
                              round=_choice(data.get('stop_round'), ROUNDS))
    report['rounds'] = {}
    for key in ROUNDS:
        row = data.get('rounds', {}).get(key, {})
        report['rounds'][key] = dict(_fields(row, 'hits attempts mean_px max_px'),
            status=_choice(row.get('status'), ('passed','skipped','pending','stopped','running')),
            extras=_fields(row.get('extras', {}), ' '.join(VERBS)))
    samples = report['samples'] = []
    for row in data.get('samples', []):
        sample = _fields(row, 'index ok radius_px jpeg_bytes capture_ms locate_ms locate_error_px dispatch_ms check_ms event_count first_error_px last_error_px')
        sample.update(round=_choice(row.get('round'), ROUNDS), verb=_choice(row.get('verb'), VERBS))
        for key in ('expected', 'located', 'requested', 'end', 'first_received', 'last_received'):
            if key in row:
                sample[key] = _vector(row[key])
        samples.append(sample)
    return report


def _grid_checks(rows):
    checks = []
    for row in rows:
        check = _fields(row, 'monitor count')
        check.update(status=_choice(row.get('status'), ('pass','failed','setup','layout_changed','focus_or_layout')), passes=[])
        for item in row.get('passes', []):
            sample = _fields(item, 'index capture_ms elapsed_ms max_error_px marker')
            sample.update(status=_choice(item.get('status'), ('pass','missing_marker','distorted_marker','capture_error',
                          'size_mismatch','measurement_error','out_of_tolerance')),
                          backend=_choice(item.get('backend'), ('mss','dxgi')), expected=_vector(item.get('expected')))
            check['passes'].append(sample)
        checks.append(check)
    return checks


def _local(data):
    state = _choice(data.get('state'), verify.STATES) or 'unresolved'
    out = dict(_fields(data, 'elapsed_ms'), state=state)
    if state == 'unresolved':
        return out
    out['hypothesis'] = _choice(data.get('hypothesis'), verify.UNITS) if state == 'unique' else None
    for key, n in (('boxes',4),('centers',2)):
        out[key] = {k:_vector(data.get(key, {}).get(k),n) for k in verify.NAMES}
    out['zones'] = {k:_choice(data.get('zones',{}).get(k), ('inside','outside','absent','wrong_button')) for k in verify.NAMES}
    errors = data.get('errors', {})
    out['errors'] = {k:_vector(errors[k]) for k in verify.UNITS if k in errors}
    return out


def _ai(data):
    routes = []
    for i, row in enumerate(data.get('routes', {}).values(), 1):
        # Never include custom route labels, model names, endpoints or identifiers.
        provider = _choice(row.get('label', '').split(' · ', 1)[0], ('Agnes', 'Gemini', 'Gemini (lập kế hoạch)', 'xKiro'))
        route = _fields(row, 'attempts valid passed hits labels small icon restraint max_error_px first_byte_ms elapsed_ms')
        route.update(provider=provider or 'Tùy chỉnh', index=i, trials=[])
        for event in row.get('trials', []):
            trial = _fields(event, 'http_status first_byte_ms elapsed_ms small icon restraint hits labels headers_ms '
                                  'read_timeout_s connect_timeout_s deadline_s response_bytes extra_count')
            for key, values in (('reason', vision.REASONS), ('stage', vision.STAGES), ('finish', vision.FINISH),
                                ('format', vision.FORMATS), ('field', ('blue', 'green', 'delete'))):
                if key in event:
                    trial[key] = _choice(event[key], values)
            if isinstance(event.get('missing'), list):
                trial['missing'] = [name for name in ('blue','green','delete','small','icon') if name in event['missing']]
            trial['size'] = _vector(event.get('size')) or [768,432]
            trial['status'] = _choice(event.get('status'), ('pass','miss','invalid','fixture','unavailable','timeout','network','http'))
            trial['layout'] = _choice(event.get('layout'),verify.LAYOUTS) or 'classic'
            if isinstance(event.get('local'),dict):
                trial['local'] = _local(event['local'])
            trial['points'] = {}
            for name in ('blue', 'green'):
                pt = event.get('points', {}).get(name)
                if pt:
                    trial['points'][name] = dict(_fields(pt, 'error_px native_error_px hit label_ok'),
                        expected=_vector(pt.get('expected')), predicted=_vector(pt.get('predicted')))
            route['trials'].append(trial)
        routes.append(route)
    return dict(_fields(data, 'ok cancelled tested_at planned completed requested_routes compare layouts'),
                fixture='PNG', size=None if data.get('compare') is True else [1280,720] if data.get('layouts') is True else [768,432],
                reference_size=[768,432], tolerance_px=_TOLERANCE, routes=routes)


def _shell(data):
    from .windows_shell_calibration import NAMES, STATES, GROUPS
    if not isinstance(data, dict):
        return None
    def clean(row):
        sample = _fields(row, 'edge quality side_ok elapsed_ms')
        sample['mode'] = _choice(row.get('mode'), NAMES)
        for group in GROUPS:
            sample[group] = _fields(row.get(group, {}), 'hits total extra') if isinstance(row.get(group), dict) else {}
        return sample
    rows = data.get('rounds')
    result = dict(_fields(data, 'version applied sparse'), status=_choice(data.get('status'), STATES),
                  review=_choice(data.get('review'), ('not_run','confirmed','rejected')),
                  rounds=[clean(row) for row in rows[:3] if isinstance(row,dict)] if isinstance(rows,list) else [])
    if isinstance(data.get('validation'), dict):
        result['validation'] = clean(data['validation'])
    return result


def build(record):
    spec, tests = record.get('signature', {}), record.get('tests', {})
    display = spec.get('display', [])
    image = record.get('image', {})
    report = dict(schema='miniskydive.calibration/3', scope='ai_only' if record.get('scope') == 'ai_only' else 'calibration',
        grid_checks=_grid_checks(record.get('grid_checks', [])), exported_utc=datetime.now(timezone.utc).isoformat(timespec='seconds'),
        level=_choice(record.get('level'), ('quick','standard','advanced')),
        mode=_choice(record.get('mode'), ('standard','precision','performance')),
        session=_fields(record, 'measured_at duration_s adaptive'),
        primary_bounds=_vector(display[:4], 4), capture=_fields(spec, 'version edge quality'),
        monitors=[_fields(m, 'width height left top dpi_pct refresh_hz hdr primary') for m in record.get('monitors', [])],
        hardware=_fields(record.get('hardware', {}), 'cores threads ram_mb ram_free_mb load_pct encode_ms parallel_speedup'),
        screens=[_screen(item) for item in record.get('measurements', [])],
        shell=_shell(record.get('shell')),
        image_samples=[_fields(item, 'edge quality bytes encode_ms mae score detail_px text_threshold_px similar_delta')
                       for item in image.get('samples', [])],
        actions=_actions(tests['actions']) if 'actions' in tests else None,
        ai=_ai(tests['ai']) if 'ai' in tests else None,
        uia=_fields(tests['uia'], 'ok controls invoke scroll') if 'uia' in tests else None,
        manual=_fields(tests['pointer'], 'ok targets hits misses mapping_mismatches hit_test_failures max_mapping_error_px max_aim_error_px') if 'pointer' in tests else None,
        notes=['Bảng thử: tọa độ desktop vật lý [x,y], lỗi là độ lệch trục lớn nhất (px), ngưỡng 2 px.',
               'AI: expected/predicted theo pixel PNG từng lượt. error_px là khoảng cách Euclid quy về 768×432; native_error_px theo ảnh lớn. Không thực thi dự đoán.',
               'Không có phản hồi hợp lệ không đồng nghĩa với bấm sai. Thời gian byte đầu không phải token đầu.',
               'dispatch_ms gồm thời gian gửi lệnh. check_ms từ khi gửi xong tới lần kiểm tra, gồm thời gian chờ giao diện, không phải độ trễ phần cứng.',
               'null hoặc thiếu mẫu: chưa có dữ liệu. Điểm bảng thử không đại diện cho mọi ứng dụng.'])
    if report['scope'] == 'ai_only':
        report['notes'] = report['notes'][1:3] + ['Kết quả chỉ đại diện cho ảnh mẫu, không phải thao tác trên ứng dụng thật.']
    if report['ai']:
        report['notes'].append('local: dò vùng màu trên PNG mẫu, không sửa điểm AI. boxes = [trái, trên, phải, dưới] kể cả biên. errors = [xanh dương, xanh lá] theo px ảnh gốc. Giả thuyết khớp một lượt không phải cấu hình để bấm.')
    return report


def summary(report):
    capture = report['capture']
    level = {'quick':'Nhanh', 'standard':'Tiêu chuẩn', 'advanced':'Chuyên sâu'}.get(report['level'], '—')
    lines = ['MiniSkydive · Báo cáo hiệu chuẩn', 'Xuất lúc: ' + report['exported_utc'],
             f"Mức: {level} · Cấu hình ảnh: {capture.get('edge','—')} px / JPEG {capture.get('quality','—')}"]
    if report.get('scope') == 'ai_only':
        lines[-1] = 'Thử riêng AI · Không đo màn hình hay điều khiển chuột.'
    for check in report.get('grid_checks', []):
        if check.get('status') != 'pass':
            lines.append(f"Màn {check.get('monitor')} · lưới {check.get('count')} điểm: {check.get('status')}")
        for item in check['passes']:
            if item.get('status') != 'pass':
                lines.append(f"  {item.get('backend')} · lượt {item.get('index')}: {item.get('status')} · điểm {item.get('marker','—')} · {item.get('expected') or '—'}")
    for i, screen in enumerate(report['screens'], 1):
        g = screen['grid']
        lines.append(f"Màn {i}: {g.get('count')} điểm × {g.get('passes')} lượt · lệch tối đa {g.get('max_error_px')} px · chọn {screen['backend']}")
        for name, stat in screen['stats'].items():
            lines.append(f"  {name}: trung vị {stat.get('median_ms')} ms · chậm nhất {stat.get('max_ms')} ms")
    if report.get('shell'):
        from .windows_shell_calibration import describe
        lines.extend(describe(report['shell']))
    action = report['actions']
    if action:
        lines.append('\nBẢNG THỬ · ' + str(action.get('total', '—')) + ' đích/vòng')
        states = {'passed':'Đạt', 'skipped':'Bỏ qua', 'pending':'Chưa thử', 'stopped':'Đã dừng'}
        for key, name in ROUNDS.items():
            row = action['rounds'][key]
            line = name + ': ' + states.get(row['status'], 'Chưa có kết quả')
            if row.get('attempts'):
                line += f" · {row.get('hits')}/{row['attempts']} đích"
            if row.get('max_px') is not None:
                line += f" · TB {row.get('mean_px')} px, tối đa {row['max_px']} px"
            if row['extras']:
                line += f" · {sum(v is True for v in row['extras'].values())}/{len(row['extras'])} bài phụ"
            lines.append(line)
        if 'stop' in action:
            stop = action['stop']
            lines.append(f"Dừng: {stop['phase']} · {STOP.get(stop['code'], 'Không rõ')} ({stop['code']})")
    lines.append(f'\nAI · PNG mẫu · ngưỡng {_TOLERANCE} px quy về 768×432')
    ai = report['ai']
    if ai and 'planned' in ai:
        plan = 'Ba bố cục' if ai.get('layouts') else 'So sánh kích thước' if ai.get('compare') else 'Một kích thước'
        lines.append(f"{plan} · đã thử {ai.get('completed',0)}/{ai['planned']} lượt" +
                     (' · người dùng dừng' if ai.get('cancelled') else ''))
    if not ai or not ai['routes']:
        lines.append('Không có kết quả AI.')
    for route in (ai or {}).get('routes', []):
        score = f"đạt {route.get('passed')}/{route.get('attempts')}" if route.get('valid') else 'chưa có phản hồi chấm được'
        lines.append(f"{route['provider']} #{route['index']}: {score} · hợp lệ {route.get('valid',0)}/{route.get('attempts')} · lệch tối đa {route.get('max_error_px') if route.get('max_error_px') is not None else '—'} px")
        for i, trial in enumerate(route['trials'], 1):
            width, height = trial['size']
            lines.append(f"  Lượt {i} · {width}×{height}: {vision.describe(trial)} · {trial.get('reason') or trial['status']}")
            if trial.get('local'):
                local = trial['local']
                lines.append(f"    {trial['layout']} · {verify.describe(local)} · dò ảnh {local.get('elapsed_ms','—')} ms")
                for units, errors in local.get('errors',{}).items():
                    lines.append(f'      {verify.UNITS[units]} → {errors} px')
            first = trial.get('first_byte_ms')
            lines.append(f"    HTTP {trial.get('http_status','—')} · chờ đọc {trial.get('read_timeout_s','—')} s · byte đầu {first if first is not None else '—'} ms · tổng {trial.get('elapsed_ms','—')} ms")
            for name, pt in trial['points'].items():
                if pt['predicted'] is None:
                    lines.append(f"    {name}: chuẩn {pt['expected']} · không có dự đoán")
                else:
                    lines.append(f"    {name}: chuẩn {pt['expected']} → dự đoán {pt['predicted']} · lệch quy đổi {pt.get('error_px')} px")
    return '\n'.join([*lines, '', *report['notes'], 'Xuất JSON để xem từng lần đo.']) + '\n'


def write_report(path, record):
    path = Path(path)
    if path.suffix.lower() not in ('.json', '.txt'):
        raise ValueError('extension')
    report = build(record)
    text = summary(report) if path.suffix.lower() == '.txt' else json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    write_atomic(path,text)


def write_atomic(path, text):
    """Replace a local export only after its complete UTF-8 contents have been written."""
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            temporary = Path(tmp.name)
            tmp.write(text.encode('utf-8'))
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def export(parent, record):
    from tkinter import filedialog, messagebox
    name = 'MiniSkydive-' + datetime.now().strftime('%Y%m%d-%H%M%S')
    path = filedialog.asksaveasfilename(parent=parent, title='Xuất báo cáo cục bộ · Không kèm ảnh hay khóa API',
        initialfile=name, defaultextension='.json', confirmoverwrite=True,
        filetypes=[('JSON · số liệu từng lượt', '*.json'), ('TXT · tóm tắt tiếng Việt', '*.txt')])
    if not path:
        return
    try:
        write_report(path, record)
    except (OSError, TypeError, ValueError, AttributeError, KeyError):
        messagebox.showerror('Chưa xuất được báo cáo', 'Chọn tệp .json hoặc .txt ở thư mục có quyền ghi. Dữ liệu đo vẫn còn trong cửa sổ này.', parent=parent)
        return
    messagebox.showinfo('Đã xuất báo cáo', 'Đã lưu ' + Path(path).name + '. Không gửi qua mạng. Tệp có thông số máy, thời gian và tên dịch vụ AI đã thử; hãy xem trước khi chia sẻ.', parent=parent)
