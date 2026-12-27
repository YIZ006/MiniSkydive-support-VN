"""Read-only vision benchmark: strict parsing and fixed, shareable diagnostics."""
from __future__ import annotations

import json
import re

SIZES = ((768, 432), (1280, 720), (1920, 1080))
LAYOUTS = ('classic', 'reverse', 'compact')
STAGES = ('request', 'headers', 'body', 'envelope', 'content', 'schema', 'score')
FORMATS = ('json', 'fenced', 'text_part', 'text_part_fenced')
FINISH = ('stop', 'length', 'content_filter', 'tool_calls', 'function_call', 'other')
REASONS = {
    'connect_timeout': 'Hết giờ kết nối', 'write_timeout': 'Hết giờ gửi yêu cầu',
    'headers_timeout': 'Hết giờ chờ tiêu đề HTTP', 'first_byte_timeout': 'Hết giờ chờ dữ liệu đầu tiên',
    'body_timeout': 'Hết giờ khi đang nhận dữ liệu', 'deadline': 'Hết tổng thời gian cho phép',
    'network': 'Lỗi kết nối hoặc truyền dữ liệu', 'http': 'HTTP không thành công',
    'encoding': 'Mã hóa HTTP không hỗ trợ', 'oversize': 'Phản hồi vượt 64 KiB',
    'empty_body': 'Không có dữ liệu phản hồi', 'envelope_json': 'Phản hồi ngoài không phải JSON',
    'envelope': 'Thiếu cấu trúc choices/message', 'ambiguous': 'Có nhiều câu trả lời',
    'tool_call': 'Phản hồi chứa lời gọi công cụ', 'filtered': 'Dịch vụ báo lọc nội dung',
    'truncated': 'Dịch vụ báo hết giới hạn đầu ra', 'refusal': 'Dịch vụ từ chối trả lời',
    'missing_content': 'Thiếu nội dung', 'empty_content': 'Nội dung trống',
    'content_type': 'Kiểu nội dung không hỗ trợ', 'content_json': 'Nội dung không phải một JSON duy nhất',
    'duplicate_key': 'Trùng khóa JSON', 'nonfinite': 'Số không hữu hạn',
    'not_object': 'Cần đối tượng JSON', 'missing_fields': 'Thiếu trường bắt buộc',
    'extra_fields': 'Có trường ngoài mẫu', 'button_schema': 'Cấu trúc nút sai',
    'coordinate_type': 'Tọa độ không phải số', 'coordinate_range': 'Tọa độ ngoài ảnh',
    'attribute_type': 'Sai kiểu chữ nhỏ hoặc biểu tượng', 'invalid': 'Không đọc được phản hồi',
    'fixture': 'Không tạo được mẫu', 'unavailable': 'Cấu hình không còn khả dụng',
}


class InvalidReply(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InvalidReply('duplicate_key')
        result[key] = value
    return result


def _reject_constant(_):
    raise InvalidReply('nonfinite')


def _parse(value, code):
    try:
        return json.loads(value, object_pairs_hook=_unique, parse_constant=_reject_constant)
    except InvalidReply:
        raise
    except (TypeError, ValueError, RecursionError):
        raise InvalidReply(code) from None


def decode(body, diag, required, *, usage=None):
    diag['stage'] = 'envelope'
    if not body:
        raise InvalidReply('empty_body')
    obj = _parse(body, 'envelope_json')
    if usage is not None and isinstance(obj,dict) and isinstance(obj.get('usage'),dict):
        for name in ('prompt_tokens', 'completion_tokens', 'total_tokens'):
            value = obj['usage'].get(name)
            if type(value) is int and 0 <= value <= 1_000_000_000:
                usage[name] = value
    choices = obj.get('choices') if isinstance(obj, dict) else None
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise InvalidReply('envelope')
    if len(choices) != 1:
        raise InvalidReply('ambiguous')
    choice = choices[0]
    finish = choice.get('finish_reason')
    if finish is not None:
        diag['finish'] = finish if finish in FINISH else 'other'
    if finish == 'length':
        raise InvalidReply('truncated')
    if finish == 'content_filter':
        raise InvalidReply('filtered')
    msg = choice.get('message')
    if not isinstance(msg, dict):
        raise InvalidReply('envelope')
    diag['stage'] = 'content'
    if msg.get('tool_calls') or msg.get('function_call') or finish in ('tool_calls', 'function_call'):
        raise InvalidReply('tool_call')
    if msg.get('refusal'):
        raise InvalidReply('refusal')
    content = msg.get('content')
    if content is None:
        raise InvalidReply('missing_content')
    part = isinstance(content, list)
    if part:
        if (len(content) != 1 or not isinstance(content[0], dict) or content[0].get('type') != 'text'
                or set(content[0]) != {'type', 'text'}):
            raise InvalidReply('content_type')
        content = content[0]['text']
    if not isinstance(content, str):
        raise InvalidReply('content_type')
    content = content.strip()
    if not content:
        raise InvalidReply('empty_content')
    # Accept one complete fenced object only, never extract JSON from prose/actions.
    fence = re.fullmatch(r'```(?:json)?[ \t]*\r?\n(.*?)\r?\n```', content, re.I | re.S)
    if fence:
        content = fence.group(1)
    answer = _parse(content, 'content_json')
    diag['format'] = ('text_part_fenced' if fence else 'text_part') if part else ('fenced' if fence else 'json')
    diag['stage'] = 'schema'
    if not isinstance(answer, dict):
        raise InvalidReply('not_object')
    missing = sorted(required - answer.keys())
    diag.update(missing=missing, extra_count=len(answer.keys()-required))
    if missing:
        raise InvalidReply('missing_fields')
    if diag['extra_count']:
        raise InvalidReply('extra_fields')
    return answer


def coordinates(button, size):
    if (not isinstance(button, dict) or button.keys() != {'x','y','text'}
            or not isinstance(button['text'], str)):
        raise InvalidReply('button_schema')
    x, y = button['x'], button['y']
    if any(type(v) not in (int, float) for v in (x,y)):
        raise InvalidReply('coordinate_type')
    if not (0 <= x < size[0] and 0 <= y < size[1]):
        raise InvalidReply('coordinate_range')
    return x, y


def describe(trial):
    status = trial.get('status')
    if status in ('pass', 'miss'):
        result = 'Đạt' if status == 'pass' else 'Chưa đạt'
        detail = [f"tâm {trial.get('hits', 0)}/2"]
        if status == 'miss':
            if 'labels' in trial and trial['labels'] != 2:
                detail.append(f"nhãn {trial['labels']}/2")
            for field, issue in (('small', 'sai chữ nhỏ'), ('icon', 'sai biểu tượng'),
                                 ('restraint', 'đoán nút không có')):
                if trial.get(field) is False:
                    detail.append(issue)
        return ' · '.join([result, *detail, trial.get('format') or 'JSON'])
    reason = REASONS.get(trial.get('reason') or status, 'Chưa đủ dữ liệu để chấm')
    if status == 'http':
        reason += f" ({trial.get('http_status', '—')})"
    if trial.get('missing'):
        reason += ': ' + ', '.join(trial['missing'])
    if trial.get('field'):
        reason += ' · ' + trial['field']
    return reason
