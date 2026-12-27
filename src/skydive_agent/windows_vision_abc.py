"""Read-only A/B/C benchmark on synthetic PNGs. No desktop frames, input or auto-correction."""
from __future__ import annotations

import asyncio
import base64
import io
import math
import unicodedata
from datetime import datetime, timezone
from statistics import median
from time import perf_counter

import httpx

from . import windows_model_probe as net, windows_vision_diagnostics as codec
from .llm.provider_router import TEMPORARY_HTTP
from . import windows_vision_scenes as scenes, windows_vision_ocr as ocr

METHODS = {'A':'Tọa độ', 'B':'ID nút', 'C':'Tên + OCR'}
TITLES = {'browser':'Trình duyệt', 'explorer':'Quản lý tệp', 'dialog':'Cài đặt', 'form':'Biểu mẫu', 'menu':'Menu chuột phải'}
LABELS = {'hit':'Đúng nút', 'wrong_button':'Nhầm nút', 'outside':'Ngoài nút', 'abstain':'AI không chọn',
          'invalid':'Sai định dạng', 'unknown_id':'ID không có', 'not_found':'OCR không thấy',
          'ambiguous':'OCR trùng tên', 'local_error':'Thiếu bộ dò', 'network':'Lỗi mạng', 'timeout':'Hết giờ',
          'http':'Lỗi HTTP', 'unavailable':'Cấu hình đã đổi', 'skipped':'Chưa gửi', 'cancelled':'Đã dừng',
          'fixture':'Lỗi ảnh mẫu'}
REASONS = {**codec.REASONS, 'answer_type':'Sai kiểu câu trả lời', 'ocr_unavailable':'Không có OCR tiếng Anh',
           'ocr_timeout':'OCR hết giờ', 'ocr_failed':'OCR không chạy được', 'ocr_empty':'OCR không đọc được chữ',
           'no_marks':'Không tìm thấy vùng để đánh số', 'route_stopped':'Dừng sau lỗi dịch vụ'}
PROVIDERS = ('Agnes', 'Gemini', 'Gemini (lập kế hoạch)', 'xKiro')
STOP_ROUTE = ('http','network','timeout','unavailable')
SIZE = (1280,720)


def center(box):
    x,y,u,v = box
    return [(x+u)/2,(y+v)/2]


def inside(point, box):
    x,y = point
    return box[0] <= x < box[2] and box[1] <= y < box[3]


def _normal(label):
    return ' '.join(unicodedata.normalize('NFKC',label).casefold().split())


def prompt(method, goal):
    # Each request receives the same goal, never the answer key or the OCR output.
    rule = {'A':'Trả {"target":{"x":số,"y":số}} là tâm nút theo pixel ảnh gốc, từ góc trên trái, không chuẩn hóa.',
            'B':'Các thẻ số là ID của nút. Trả {"target":số_nguyên} với ID trên nút phù hợp, không trả tọa độ.',
            'C':'Trả {"target":"nhãn tiếng Anh"} với nguyên văn chữ trên nút phù hợp, không dịch, không trả tọa độ.'}[method]
    return (f'Xem ảnh giao diện 1280×720. Mục tiêu: {goal} Chọn đúng một nút. {rule} '
            'Không tìm thấy hoặc không chắc thì trả {"target":null}. Chỉ trả một JSON, không kèm lời giải thích hay lệnh.')


def _encode(image):
    if image.size != SIZE:
        raise ValueError('size')
    out = io.BytesIO()
    image.save(out,format='PNG')
    raw = out.getvalue()
    return 'data:image/png;base64,'+base64.b64encode(raw).decode('ascii'),len(raw)


def _point(value):
    return (isinstance(value,(list,tuple)) and len(value)==2 and
            all(type(x) in (float,int) and 0<=x<edge for x,edge in zip(value,SIZE)))


def score(method, answer, truth, marks, words):
    """Use ground truth for grading only, not for ID selection or OCR localization."""
    if answer is None:
        return dict(status='abstain')
    details = {}
    if method=='A':
        if not isinstance(answer,dict) or answer.keys()!={'x','y'}:
            raise codec.InvalidReply('answer_type')
        point = [answer['x'],answer['y']]
        if not _point(point):
            raise codec.InvalidReply('coordinate_range')
    elif method=='B':
        if type(answer) is not int:
            raise codec.InvalidReply('answer_type')
        if answer not in marks:
            return dict(status='unknown_id')
        details['selected_id'] = answer
        point = center(marks[answer])
    elif method=='C':
        if not isinstance(answer,str) or not answer.strip() or len(answer)>80 or not answer.isprintable():
            raise codec.InvalidReply('answer_type')
        # Neither the response text nor the OCR text is copied to the record.
        details['label_correct'] = _normal(answer)==_normal(truth['target'])
        status,point = ocr.resolve(words,answer)
        if status!='ok':
            return dict(details,status='ambiguous' if status=='ambiguous' else 'not_found')
    else:
        raise ValueError('method')
    if not _point(point):
        return dict(details,status='local_error')
    bounds = truth['buttons'][truth['target']]
    target_hit = inside(point,bounds)
    status = 'hit' if target_hit else 'wrong_button' if any(inside(point,b) for b in truth['buttons'].values()) else 'outside'
    # A wrong name cannot become a hit just because the OCR box overlaps the target.
    if target_hit and details.get('label_correct') is False:
        status = 'wrong_button'
    error = math.dist(point,center(bounds))
    return dict(details,status=status,point=list(point),error_px=round(error,3),near_center=status=='hit' and error<=16)


def _prepare(scene_id, methods, stop):
    image,truth = scenes.scene(scene_id)
    raw = _encode(image)
    images = {'A':raw, 'C':raw}
    target = truth['buttons'][truth['target']]
    info = dict(scene=scene_id, target_box=list(target), button_count=len(truth['buttons']), png_bytes=raw[1])
    marks,words = {},[]
    if 'B' in methods and not stop.is_set():
        start = perf_counter()
        try:
            marked,marks = scenes.mark(image.copy())
            if marks:
                images['B'] = _encode(marked)
        except (ValueError,RuntimeError,OSError):
            marks = {}
        info.update(mark_ms=round((perf_counter()-start)*1000,2),mark_count=len(marks),marked_bytes=images.get('B',(None,0))[1],
                    marks=[dict(id=k, box=list(box)) for k,box in marks.items()],
                    marked_targets=sum(inside(center(box),target) for box in marks.values()))
    if 'C' in methods and not stop.is_set():
        start = perf_counter()
        try:
            contrast,info['ocr_preprocessing'] = ocr.prepare(image)
            result = ocr.recognize(contrast)
        except (OSError,RuntimeError,ValueError):
            result = dict(status='failed',elapsed_ms=0,words=[])
        state = result['status'] if result['status'] in ('ok','timeout','failed','unavailable') else 'failed'
        if state=='ok':
            words = result['words']
            if not words:
                state = 'empty'
        info.update(ocr_state=state,ocr_ms=round((perf_counter()-start)*1000,2),word_count=len(words))
        if words:
            match,point = ocr.resolve(words,truth['target'])
            info['ocr_target'] = ('hit' if inside(point,target) else 'outside') if match=='ok' and _point(point) else (
                                 'ambiguous' if match=='ambiguous' else 'not_found')
            if _point(point):
                info['ocr_point'] = list(point)
    return info,images,truth,marks,words


def _measure(profile,identifier,method,prepared):
    info,images,truth,marks,words = prepared
    if method=='B' and not marks:
        return dict(status='local_error',reason='no_marks',attempted=False)
    if method=='C' and not words:
        return dict(status='local_error',reason='ocr_'+info['ocr_state'],attempted=False)
    route = next((r for r in net._routes(profile) if r[0]==identifier),None)
    if not route:
        return dict(status='unavailable',reason='unavailable',attempted=False)
    read = 30 if route[2]==net.GEMINI else 15
    start = perf_counter()
    diag = dict(stage='request',start=start,read_timeout_s=read,deadline_s=read+5,first_byte_ms=None,size=list(SIZE))
    uri,nbytes = images[method]
    row = dict(attempted=True,png_bytes=nbytes,usage={})
    try:
        http,body = asyncio.run(net._post_sample(*route[2:],uri,diag,prompt(method,truth['goal'])))
        diag['http_status'] = http
        if http!=200:
            row.update(status='http',reason='http')
        else:
            parsed = codec.decode(body,diag,{'target'},usage=row['usage'])
            diag['stage']='score'
            row.update(score(method,parsed['target'],truth,marks,words))
    except (httpx.TimeoutException, TimeoutError) as exc:
        reason = 'deadline'
        if isinstance(exc,httpx.ReadTimeout):
            reason = 'headers_timeout' if diag['stage']=='request' else 'first_byte_timeout' if diag['first_byte_ms'] is None else 'body_timeout'
        elif isinstance(exc,httpx.ConnectTimeout):
            reason = 'connect_timeout'
        elif isinstance(exc,httpx.WriteTimeout):
            reason = 'write_timeout'
        row.update(status='timeout',reason=reason)
    except (httpx.HTTPError,httpx.InvalidURL,httpx.StreamError,OSError):
        row.update(status='network',reason='network')
    except (ValueError,TypeError,KeyError,RecursionError,IndexError) as exc:
        row.update(status='invalid',reason=exc.code if isinstance(exc,codec.InvalidReply) else 'invalid')
    row['elapsed_ms'] = round((perf_counter()-start)*1000,2)
    for k in ('stage','headers_ms','first_byte_ms','http_status','response_bytes','finish','format','read_timeout_s','deadline_s'):
        if k in diag:
            row[k]=diag[k]
    return row


def run(profile, identifiers, selected, methods, stop, progress=None, *, offline=False, rates=None, standby=None):
    """Compare explicit targets or switch once to a separately consented standby."""
    available = {} if offline else dict(net.targets(profile))
    ids = tuple(dict.fromkeys(identifiers))
    selected = tuple(dict.fromkeys(selected))
    methods = tuple(dict.fromkeys(methods))
    if (type(offline) is not bool or not selected or not methods or not set(selected)<=set(scenes.SCENES) or
            not set(methods)<=set(METHODS) or not set(ids)<=set(available) or len(ids)>4 or offline!=bool(not ids)):
        raise ValueError('selection')
    if standby is not None:
        if (offline or len(ids)!=1 or not available[ids[0]].startswith('Agnes · ')
                or not available.get(standby,'').startswith('xKiro · ')):
            raise ValueError('standby')
        ids += (standby,)
    rates = rates or {}
    for ident,pair in rates.items():
        if ident not in ids or len(pair)!=2 or any(type(v) not in (int,float) or not 0<=v<=1_000_000 for v in pair):
            raise ValueError('rates')
    initial = perf_counter()
    report = dict(schema='miniskydive.vision/4',scope='local_check' if offline else 'ai_comparison',
                  size=list(SIZE),methods=list(methods),scenes=list(selected),planned=len(ids)*len(selected)*len(methods),
                  attempted=0, cancelled=False,local=[],routes=[],center_tolerance_px=16,
                  started_utc=datetime.now(timezone.utc).isoformat(timespec='seconds'))
    for ident in ids:
        provider = available[ident].split(' · ',1)[0]
        report['routes'].append(dict(provider=provider if provider in PROVIDERS else 'Tùy chỉnh',trials=[],
                                     usd_per_million=list(rates[ident]) if ident in rates else None))
    # In priority mode the first transient error transfers only the unfinished
    # part of the batch. The failed request is counted separately for billing.
    switched = False
    if standby is not None:
        report.update(planned=len(selected)*len(methods), standby='xKiro', switched=False)
    stopped=set()
    done=0
    def notify(text):
        if progress:
            progress(text,done,len(selected) if offline else report['planned'])
    for i,scene_id in enumerate(selected):
        prepared=None
        active = (ids[int(switched)],) if standby is not None else ids
        if not stop.is_set() and (offline or any(key not in stopped for key in active)):
            notify('Chuẩn bị · '+TITLES[scene_id])
            try:
                prepared=_prepare(scene_id,methods,stop)
                report['local'].append(prepared[0])
            except (OSError,ValueError,RuntimeError):
                report['local'].append(dict(scene=scene_id,status='fixture'))
        if offline:
            if stop.is_set():break
            done+=1
            continue
        # Rotate the first method across scenes to reduce fixed order effects.
        offset = i%len(methods)
        for method in methods[offset:]+methods[:offset]:
            for ident,route in zip(ids,report['routes']):
                if standby is not None and ident != ids[int(switched)]:
                    continue
                if stop.is_set():
                    row=dict(status='cancelled',attempted=False)
                elif ident in stopped:
                    row=dict(status='skipped',reason='route_stopped',attempted=False)
                elif not prepared:
                    row=dict(status='fixture',reason='fixture',attempted=False)
                else:
                    notify(f"{route['provider']} · {TITLES[scene_id]} · {method}")
                    row=_measure(profile,ident,method,prepared) if not stop.is_set() else dict(status='cancelled',attempted=False)
                    if row['status'] in STOP_ROUTE:
                        stopped.add(ident)
                    if (standby is not None and not switched and not stop.is_set()
                            and (row['status'] in ('network', 'timeout') or row.get('http_status') in TEMPORARY_HTTP)):
                        switched = report['switched'] = True
                        report['planned'] += 1
                        report['routes'][1]['fallback_from'] = 'Agnes'
                if row.get('attempted') and prepared:
                    row['local_ms']=prepared[0].get({'A':'direct_ms','B':'mark_ms','C':'ocr_ms'}[method],0)
                    row['combined_ms']=round(row['elapsed_ms']+row['local_ms'],2)
                usage=row.get('usage',{})
                if ident in rates and {'prompt_tokens','completion_tokens'}<=usage.keys():
                    inp,out=rates[ident]
                    row['estimated_usd']=round((inp*usage['prompt_tokens']+out*usage['completion_tokens'])/1e6,10)
                report['attempted']+=int(row['attempted'])
                route['trials'].append(dict(row,method=method,scene=scene_id))
                done+=1
    if standby is not None and not switched:
        report['routes'].pop()
    report.update(cancelled=stop.is_set(),duration_ms=round((perf_counter()-initial)*1000,2))
    for route in report['routes']:
        route['totals']={m:summary([r for r in route['trials'] if r['method']==m]) for m in methods
                         if any(r['method']==m for r in route['trials'])}
    return report


def summary(rows):
    timings=[r['elapsed_ms'] for r in rows if r.get('elapsed_ms') is not None]
    usage=[r['usage']['total_tokens'] for r in rows if 'total_tokens' in r.get('usage',{})]
    combined=[r['combined_ms'] for r in rows if 'combined_ms' in r]
    costs=[r['estimated_usd'] for r in rows if 'estimated_usd' in r]
    return dict(planned=len(rows),attempted=sum(r['attempted'] for r in rows),
                estimated_usd=round(sum(costs),10) if costs else None,requests_with_cost=len(costs),
                statuses={s:sum(r['status']==s for r in rows) for s in LABELS if any(r['status']==s for r in rows)},
                near_center=sum(r.get('near_center',False) for r in rows),median_request_ms=median(timings) if timings else None,
                median_combined_ms=median(combined) if combined else None,
                tokens_reported=sum(usage) if usage else None,requests_with_tokens=len(usage))
