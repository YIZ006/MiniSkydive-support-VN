"""Opt-in vision check for the packaged Windows app. Never capture or act on the desktop."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import math
import os
import re
import unicodedata
from contextlib import aclosing
from time import perf_counter, time
from statistics import median
from urllib.parse import urlsplit
from urllib.request import getproxies, proxy_bypass

import httpx
from PIL import Image, ImageDraw, ImageFont

from .llm.provider_router import AGNES, GEMINI, ORDER, XKIRO
from . import windows_vision_diagnostics as vision
from .windows_distribution import DIAGNOSTICS
if DIAGNOSTICS:
    from . import windows_vision_verify as verify
from .windows_setup import DEFAULT_MODEL, PROVIDERS, settings

# Only ordinary versioned HTTPS cloud bases; never take a URL from the selection.
_CUSTOM = re.compile(r"https://(?:[a-zA-Z0-9][a-zA-Z0-9-]{0,62}\.)+[a-zA-Z]{2,63}"
                     r"(?::443)?(?:/api|/openai)?/v1")
_BUTTONS = {"blue": ("Mở tệp", 174, 138, "#1559c7"),
            "green": ("Lưu ảnh", 570, 306, "#08754b")}
_TOLERANCE = 16
_TIMEOUT = 20


def _routes(profile):
    if not isinstance(profile, dict) or not isinstance(profile.get("settings", {}), dict):
        return
    raw = profile.get("settings", {})
    if not isinstance(raw.get("url", GEMINI), str):
        return
    saved = settings(profile)
    base = saved.get("url", GEMINI).rstrip("/")
    if saved.get("dialect", "deepseek") not in ("deepseek", "openai", "gemini", "qwen4"):
        return
    model, token = saved.get("model", DEFAULT_MODEL), saved.get("token")
    named = [profile.get(name) for name in PROVIDERS]
    secrets = [*named, raw.get("token"), raw.get("asr_api_key")]
    if base == GEMINI:
        # Mirror ProviderRouter without its live credential lookups, logging or failover.
        providers = {
            "Agnes": (AGNES, os.getenv("SKYDIVE_AGNES_MODEL") or "agnes-3.0-flash", profile.get("Agnes")),
            "Gemini": (GEMINI, model, token),
            "xKiro": (XKIRO, os.getenv("SKYDIVE_XKIRO_MODEL") or "qwen/qwen3.8-omni-flash:free", profile.get("xKiro")),
        }
        routes = [(name, *providers[name]) for name in ORDER]
        planner = os.getenv("SKYDIVE_PLANNER_MODEL") or "gemini-helium"
        if planner != model:
            routes.append(("Gemini (lập kế hoạch)", GEMINI, planner, token))
    else:
        if len(base) > 280 or not _CUSTOM.fullmatch(base) or token in named or token == raw.get("asr_api_key"):
            return
        if urlsplit(base).hostname.endswith((".local", ".localhost", ".lan", ".internal", ".home", ".arpa")):
            return
        routes = [("Tùy chỉnh", base, model, token)]

    for name, url, model, key in routes:
        if not isinstance(key, str) or not re.fullmatch(r"[!-~]{1,4096}", key):
            continue
        if not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/+-]{0,127}", model):
            continue
        if "://" in model or model in secrets or model.startswith(("sk-", "AIza")):
            continue
        visible = f"{model} {url}".lower()
        if any(isinstance(s, str) and len(s) >= 4 and s.lower() in visible for s in secrets):
            continue
        # Bind consent to the exact route, not its index or a credential fingerprint.
        ident = hashlib.sha256(f"{name}\n{url}\n{model}".encode()).hexdigest()[:24]
        yield ident, f"{name} · {model} · {urlsplit(url).hostname}", url, model, key


def targets(profile: dict) -> list[tuple[str, str]]:
    """Enumerate configured targets without loading any credentials outside this profile."""
    return [(ident, label) for ident, label, *_ in _routes(profile)]


def _buttons(layout):
    if layout == 'classic':
        return _BUTTONS
    positions = {'reverse': ((492,132),(189,312)), 'compact': ((272,300),(448,121))}[layout]
    return {k:(v[0],x,y,v[3]) for (k,v),(x,y) in zip(_BUTTONS.items(),positions)}


def _fixture(extended=False, size=(768, 432), layout='classic'):
    if size not in vision.SIZES or layout not in vision.LAYOUTS:
        raise ValueError('size')
    scale = size[0]/768
    def px(value):
        return round(value*scale)
    def box(*values):
        return tuple(map(px, values))
    for face in ("segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"):
        try:
            font = ImageFont.truetype(face, px(30))
            break
        except OSError:
            continue
    else:
        raise OSError("font")
    image = Image.new("RGB", size, "#eff2f7")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle(box(24, 24, 744, 408), px(16), "white")
    draw.text(box(62, 42), "Tùy chọn", "#202735", font=font)
    dx,dy = (82,28) if layout == 'compact' else (112,36)
    for label, x, y, color in _buttons(layout).values():
        draw.rounded_rectangle(box(x-dx, y-dy, x+dx, y+dy), px(12), color)
        draw.text(box(x, y), label, "white", font=font, anchor="mm")
    if extended:
        draw.text(box(360, 178), 'Đổi kiểu', '#111111', font=font.font_variant(size=px(12)))
        draw.ellipse(box(628, 82, 660, 114), outline='#111111', width=px(4))
        draw.line(box(656, 110, 671, 125), fill='#111111', width=px(4))
    buf = io.BytesIO()
    image.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


async def _request(url, model, key, image, timing=None):
    width, height = timing['size'] if timing is not None else vision.SIZES[0]
    prompt = (f'Ảnh {width}×{height}. Chỉ trả JSON có 3 trường: blue (nút xanh dương), green (nút xanh lá), '
              'delete (nút ghi “Xóa ảnh”). Với mỗi nút, trả {"text": nhãn chính xác kể cả dấu, '
              '"x": hoành độ tâm, "y": tung độ tâm} theo pixel từ góc trên trái, không chuẩn hóa. '
              'Nếu không thấy nút, trả null cho trường đó, không đoán.')
    if timing is not None:
        prompt = prompt.replace('có 3 trường', 'có 5 trường') + ' '
        prompt += ('Hai trường còn lại: small (chuỗi chữ nhỏ màu đen gần giữa ảnh), '
                   'icon (biểu tượng góc trên phải: search, home, edit hoặc null).')
    return await _post_sample(url, model, key, image, timing, prompt)


async def _post_sample(url, model, key, image, timing, prompt):
    """One-shot transport for previewed, user-approved vision benchmark PNGs."""
    parts = [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": image}}]
    payload = {"model": model, "messages": [{"role": "user", "content": parts}],
               "stream": False, "max_tokens": 512, "response_format": {"type": "json_object"}}
    headers = {"Authorization": f"Bearer {key}", "Accept-Encoding": "identity"}
    # One transport call: no client redirects, cookie jar, or logging of server reason phrases.
    read = timing['read_timeout_s'] if timing is not None else 15
    deadline = timing['deadline_s'] if timing is not None else _TIMEOUT
    request = httpx.Request("POST", url + "/chat/completions", json=payload, headers=headers,
                            extensions={"timeout": httpx.Timeout(read, connect=5, write=15).as_dict()})
    # The total deadline also covers trickled responses within the per-read timeout.
    proxies = getproxies()
    proxy = proxies.get('https') or proxies.get('all')
    if proxy and proxy_bypass(urlsplit(url).hostname):
        proxy = None
    async with asyncio.timeout(deadline), httpx.AsyncHTTPTransport(retries=0, proxy=proxy) as transport:
        async with aclosing(await transport.handle_async_request(request)) as response:
            if timing is not None:
                timing.update(stage='headers', http_status=response.status_code,
                              headers_ms=round((perf_counter()-timing['start'])*1000))
            if response.status_code != 200:
                return response.status_code, None
            if response.headers.get("content-encoding", "identity").lower() != "identity":
                raise vision.InvalidReply('encoding')
            if timing is not None:
                timing.update(stage='body', response_bytes=0)
            body = bytearray()
            async for chunk in response.aiter_bytes():
                if timing is not None and chunk and not body:
                    timing['first_byte_ms'] = round((perf_counter()-timing['start'])*1000)
                if timing is not None:
                    timing['response_bytes'] = len(body)+len(chunk)
                if len(body) + len(chunk) > 65536:
                    raise vision.InvalidReply('oversize')
                body.extend(chunk)
            return 200, body


def _score(body, extended=False, *, size=(768, 432), diag=None, layout='classic'):
    diag = {} if diag is None else diag
    extra = {'small', 'icon'} if extended else set()
    answer = vision.decode(body, diag, {*_BUTTONS, 'delete'} | extra)
    scale = size[0]/768
    labels, errors = 0, []
    points = {}
    for name, (label, x, y, _) in _buttons(layout).items():
        x, y = round(x*scale), round(y*scale)
        points[name] = dict(expected=[x, y], predicted=None, error_px=None, hit=False, label_ok=False)
        button = answer[name]
        if button is None:
            continue
        diag['field'] = name
        px, py = vision.coordinates(button, size)
        diag.pop('field')
        label_ok = unicodedata.normalize('NFC', button['text']) == label
        labels += label_ok
        # Compare angularly equivalent offsets on the 768-wide reference, not raw pixels.
        errors.append(math.hypot(px-x, py-y)/scale)
        if scale != 1:
            points[name]['native_error_px'] = round(math.hypot(px-x, py-y), 3)
        points[name].update(predicted=[px, py], error_px=round(errors[-1], 3),
                            hit=errors[-1] <= _TOLERANCE, label_ok=label_ok)
    hits = sum(error <= _TOLERANCE for error in errors)
    restraint = answer["delete"] is None  # omission is not evidence of restraint
    if not restraint:
        diag['field'] = 'delete'
        vision.coordinates(answer['delete'], size)
        diag.pop('field')
    ok = labels == hits == len(_BUTTONS) and restraint
    metrics = {}
    if extended:
        if any(answer[k] is not None and not isinstance(answer[k], str) for k in extra):
            raise vision.InvalidReply('attribute_type')
        metrics = {'small': unicodedata.normalize('NFC', answer['small'] or '') == 'Đổi kiểu',
                   'icon': answer['icon'] == 'search'}
        ok = ok and all(metrics.values())
        metrics['points'] = points
    diag['stage'] = 'score'
    return {**metrics, "ok": ok, "status": "pass" if ok else "miss", "labels": labels, "hits": hits,
            "max_error_px": round(max(errors), 2) if errors else None, "restraint": restraint,
            "summary": f"{'Đạt' if ok else 'Chưa đạt'} · Chữ {labels}/2 · Tâm {hits}/2 · "
                       f"{'Không đoán thêm nút' if restraint else 'Đoán sai nút'}"}


def probe(profile: dict, identifier: str, *, extended=False, size=(768, 432), layout='classic') -> dict:
    """Call synchronously on a worker after consent. Return only scores and fixed messages."""
    if (size not in vision.SIZES or layout not in vision.LAYOUTS or
            (not extended and (size != vision.SIZES[0] or layout != 'classic'))):
        raise ValueError('Kích thước ảnh không hợp lệ.')
    route = next((r for r in _routes(profile) if r[0] == identifier), None)
    if not route:
        return {"ok": False, "status": "unavailable", "elapsed_ms": 0,
                "summary": "Thiếu khóa hoặc cấu hình AI không phù hợp. Chọn lại dịch vụ."}
    try:
        image = _fixture(extended) if size == vision.SIZES[0] and layout == 'classic' else _fixture(extended, size, layout)
    except (OSError, ValueError):
        return {"ok": False, "status": "fixture", "elapsed_ms": 0, "summary": "Không tạo được ảnh thử."}
    start = perf_counter()
    result = {'ok': False}
    read = 30 if route[2] == GEMINI else 15
    diag = dict(stage='request', size=list(size), read_timeout_s=read, deadline_s=read+5,
                connect_timeout_s=5, first_byte_ms=None)
    timing = dict(start=start, **diag) if extended else None
    if timing is not None:
        diag = timing
    try:
        status, body = asyncio.run(_request(*route[2:], image, timing))
        diag['http_status'] = status
        if status == 200:
            result = _score(body, extended, size=size, diag=diag, layout=layout)
        else:
            result.update(status='http', http_status=status, reason='http', summary=f'Dịch vụ AI trả HTTP {status}')
    except (httpx.TimeoutException, TimeoutError) as exc:
        if isinstance(exc, httpx.ConnectTimeout):
            reason = 'connect_timeout'
        elif isinstance(exc, httpx.WriteTimeout):
            reason = 'write_timeout'
        elif isinstance(exc, httpx.ReadTimeout):
            reason = ('headers_timeout' if diag['stage'] == 'request' else
                      'first_byte_timeout' if diag['first_byte_ms'] is None else 'body_timeout')
        else:
            reason = 'deadline'
        result.update(status='timeout', reason=reason, summary=vision.REASONS[reason])
    except (httpx.HTTPError, httpx.InvalidURL, httpx.StreamError, OSError):
        result.update(status='network', reason='network', summary='Không kết nối được dịch vụ AI')
    except (ValueError, KeyError, IndexError, TypeError, RecursionError) as exc:
        reason = exc.code if isinstance(exc, vision.InvalidReply) else 'invalid'
        result.update(status='invalid', reason=reason, summary=vision.REASONS[reason])
    if extended:
        result.update({k:v for k,v in diag.items() if k != 'start'})
    result["elapsed_ms"] = round((perf_counter() - start) * 1000)
    result["summary"] += f" · {result['elapsed_ms']} ms"
    if DIAGNOSTICS and extended and result.get('points'):
        # Separate local processing from provider latency. Never replace the raw AI score.
        started = perf_counter()
        try:
            result['local'] = verify.analyze(verify.png_image(image), result, _TOLERANCE)
        except (ValueError, OSError):
            result['local'] = {'state':'unresolved'}
        result['local']['elapsed_ms'] = round((perf_counter()-started)*1000, 2)
    return result


def benchmark(profile, identifiers, repeats, cancelled, progress=None, *, compare=False, layouts=False):
    """Only user-selected routes. No HTTP retries; stop a route on provider/transport failure."""
    available = dict(targets(profile))
    ids = list(dict.fromkeys(identifiers))
    if (type(compare) is not bool or type(layouts) is not bool or (compare and layouts)
            or ((compare or layouts) and repeats != 3) or not 1 <= len(ids) <= 4 or type(repeats) is not int or repeats not in (1, 3)
            or not all(identifier in available for identifier in ids)):
        raise ValueError('Lựa chọn AI đã thay đổi.')
    routes, done = {}, 0
    for identifier in ids:
        rows = []
        sizes = vision.SIZES if compare else [vision.SIZES[1 if layouts else 0]]*repeats
        for i,size in enumerate(sizes):
            if cancelled.is_set():
                break
            layout = vision.LAYOUTS[i] if layouts else 'classic'
            result = probe(profile, identifier, extended=True, size=size, layout=layout)
            result.update(size=list(size), layout=layout)
            rows.append(result)
            done += 1
            if progress:
                progress(done, len(ids)*repeats)
            if result['status'] not in ('pass', 'miss', 'invalid'):
                break
        if not rows:
            break
        valid = [r for r in rows if r['status'] in ('pass', 'miss')]
        def mid(key):
            values = [r[key] for r in valid if r.get(key) is not None]
            return median(values) if values else None
        trials = [{key: row[key] for key in ('status', 'http_status', 'first_byte_ms', 'elapsed_ms',
                    'small', 'icon', 'restraint', 'points', 'hits', 'labels', 'reason', 'stage', 'size',
                    'headers_ms', 'read_timeout_s', 'connect_timeout_s', 'deadline_s', 'response_bytes',
                    'finish', 'format', 'missing', 'field', 'extra_count', 'layout', 'local') if key in row} for row in rows]
        routes[identifier] = dict(label=available[identifier], trials=trials, attempts=len(rows), valid=len(valid),
            passed=sum(r['ok'] for r in rows), status=rows[-1]['status'],
            first_byte_ms=mid('first_byte_ms'), elapsed_ms=mid('elapsed_ms'),
            max_error_px=max((r['max_error_px'] for r in valid if r['max_error_px'] is not None), default=None),
            **{key: sum(r[key] for r in valid) for key in ('small', 'icon', 'restraint', 'labels', 'hits')})
    consistent = [key for key, row in routes.items() if row['passed'] == 3]
    best = min(consistent, key=lambda k: routes[k]['elapsed_ms']) if consistent and not compare and not layouts and not cancelled.is_set() else None
    passed = sum(row['passed'] == repeats for row in routes.values())
    return dict(ok=passed == len(ids) and not cancelled.is_set(), routes=routes, tested_at=int(time()),
                recommendation=best, cancelled=cancelled.is_set(), compare=compare, layouts=layouts, planned=len(ids)*repeats,
                completed=done, requested_routes=len(ids),
                summary=('Đã dừng · ' if cancelled.is_set() else '') +
                        f'{passed}/{len(ids)} cấu hình đạt đủ lượt · đã thử {done}/{len(ids)*repeats} lượt')


def format_benchmark(data):
    lines = []
    for ident, row in data.get('routes', {}).items():
        n = row['attempts']
        lines.append(f"{row['label']} · đạt {row['passed']}/{n} · JSON hợp lệ {row['valid']}/{n} · {row['status']}")
        if row['valid']:
            n = row['valid']
            error = row['max_error_px']
            lines.append(f"Chữ nhỏ {row['small']}/{n} · biểu tượng {row['icon']}/{n} · từ chối nút thiếu {row['restraint']}/{n} · tâm đúng {row['hits']}/{2*n} · lệch tối đa {error if error is not None else '—'} px quy về 768×432")
            lines.append(f"Trung vị phản hồi hợp lệ: byte đầu {row['first_byte_ms']} ms · tổng {row['elapsed_ms']} ms (không đo token đầu).")
        for trial in row.get('trials', []):
            width, height = trial.get('size', vision.SIZES[0])
            lines.append(f"  {width}×{height} · {trial.get('layout','classic')} · {vision.describe(trial)} · {trial.get('elapsed_ms', '—')} ms")
            if DIAGNOSTICS and trial.get('local'):
                lines.append('    ' + verify.describe(trial['local']))
        if ident == data.get('recommendation'):
            lines.append('Nhanh nhất trong nhóm đạt 3/3 trên mẫu này. Không tự đổi dịch vụ; kết quả có thể thay đổi.')
    return lines
