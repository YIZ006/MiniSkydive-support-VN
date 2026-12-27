"""Local visual comparison. Only render internally generated PNGs and bounded numeric predictions."""
from __future__ import annotations

import json
from pathlib import Path
from PIL import ImageDraw, ImageTk

from . import windows_model_probe as model, windows_vision_verify as verify
from .windows_theme import BG, INK, MUTED, UI_FONT, center_window, make_button, ui_scale

LABELS = {'classic':'Gốc', 'reverse':'Đổi bên', 'compact':'Nút nhỏ'}
PROVIDERS = ('Agnes', 'Gemini', 'Gemini (lập kế hoạch)', 'xKiro', 'Tùy chỉnh')


def samples():
    return [('Ảnh mẫu', size, 'classic', None) for size in model.vision.SIZES] + [
        ('Ảnh mẫu', (1280,720), layout, None) for layout in verify.LAYOUTS[1:]]


def entries(routes):
    """Do not use file-supplied URLs, images, metadata, local scores or executable commands."""
    if not isinstance(routes,list) or not 1 <= len(routes) <= 4:
        raise ValueError('routes')
    items = []
    for route in routes:
        name = route.get('provider')
        if name not in PROVIDERS:
            name = 'Tùy chỉnh'
        trials = route['trials']
        if not isinstance(trials,list) or len(trials)>3:
            raise ValueError('trials')
        for t in trials:
            if t.get('status') not in ('pass','miss'):
                continue
            size = tuple(t['size'])
            layout = t.get('layout','classic')
            if size not in model.vision.SIZES or any(type(v) is not int for v in size) or layout not in verify.LAYOUTS:
                raise ValueError('fixture')
            item = {'points':{}, 'restraint':t.get('restraint') is True}
            for key, (_,x,y,_) in model._buttons(layout).items():
                pt = t['points'][key]
                if pt['expected'] != [round(v*(size[0]/768)) for v in (x,y)]:
                    raise ValueError('different fixture')
                p = pt['predicted']
                if p is not None and not (isinstance(p,list) and len(p)==2 and
                        all(type(v) in (int,float) and 0<=v<edge for v,edge in zip(p,size))):
                    raise ValueError('point')
                item['points'][key] = dict(predicted=p, label_ok=pt.get('label_ok') is True)
            items.append((name,size,layout,item))
    return items


def read_report(path):
    with Path(path).open('rb') as file:
        data = file.read(2_000_001)
    if len(data)>2_000_000:
        raise ValueError('size')
    report = json.loads(data)
    if report.get('schema') not in ('miniskydive.calibration/2','miniskydive.calibration/3') or report['ai']['fixture']!='PNG':
        raise ValueError('schema')
    return entries(report['ai']['routes'])


def render(entry, overlay=True):
    _,size,layout,trial = entry
    im = verify.png_image(model._fixture(True,size,layout))
    check = verify.analyze(im,trial or {},model._TOLERANCE)
    if not overlay:
        return im,check
    draw = ImageDraw.Draw(im)
    scale = size[0]/768
    def dot(point,kind,color):
        x,y = point
        radius = round((10 if kind=='ring' else 6)*scale)
        for stroke,width in (('white',5), (color,2)):
            width = max(1,round(width*scale))
            if kind=='ring':
                draw.ellipse((x-radius,y-radius,x+radius,y+radius),outline=stroke,width=width)
            else:
                dx,dy = (radius,radius) if kind=='cross' else (radius,0)
                draw.line((x-dx,y-dy,x+dx,y+dy),fill=stroke,width=width)
                draw.line((x-dy,y+dx,x+dy,y-dx),fill=stroke,width=width)
    for key in verify.NAMES:
        if key in check.get('centers',{}):
            dot(check['centers'][key],'plus','#0f172a')
        if trial and (p:=trial['points'][key]['predicted']) is not None:
            if (units:=check.get('hypothesis')) and units!='pixel':
                dot(verify.convert(p,size,units),'ring','#7e22ce')
            dot(p,'cross','#dc2626')
    return im,check


def show(parent=None, data=None):
    import tkinter as tk
    from tkinter import filedialog, messagebox
    from .windows_calibration_report import _ai
    win = tk.Toplevel(parent) if parent is not None else tk.Tk()
    win.configure(bg=BG)
    win.title('MiniSkydive · Ảnh mẫu và tọa độ')
    scale = ui_scale(win, 804, 660, max_scale=1.25)
    def p(n): return max(1,round(n*scale))
    center_window(win,p(804),p(660),parent)
    win.resizable(False,False)
    if parent is not None:
        win.transient(parent)
        win.grab_set()
    win.bind('<Escape>',lambda _:win.destroy())
    def label(size=13,bold=False):
        lbl=tk.Label(win,anchor='w',bg=BG,fg=INK if bold else MUTED,bd=0,justify='left',
                     font=(UI_FONT,-p(size),'bold' if bold else 'normal'),wraplength=p(760))
        lbl.pack(fill='x',padx=p(18),pady=p(3))
        return lbl
    items = entries(_ai(data)['routes']) if data and data.get('routes') else []
    items = items or samples()
    index = 0
    overlay = tk.BooleanVar(win,value=bool(items[0][3]))
    head = label(18,True)
    sub = label()
    sub.config(text='Dựng lại PNG mẫu trên máy. Không chụp màn hình, không gọi API, không bấm chuột.')
    preview = tk.Label(win,bg=BG,bd=0)
    preview.pack(pady=p(4))
    legend = label(13,True)
    detail = label()
    bar = tk.Frame(win,bg=BG)
    bar.pack(side='bottom',fill='x',padx=p(16),pady=p(12))
    def display():
        item=items[index]
        name,(width,height),layout,trial=item
        head.config(text=f'{index+1}/{len(items)}   ·   {name}   /   {LABELS[layout]}   /   {width}×{height}')
        image,check=render(item,overlay.get())
        image.thumbnail((p(758),p(427)))
        preview.image=ImageTk.PhotoImage(image,master=win)
        preview.config(image=preview.image)
        if trial:
            legend.config(text='× đỏ: AI gốc     + đen: tâm dò từ màu     ○ tím: quy đổi thử nếu có. Chỉ hiện lượt có dữ liệu.' if overlay.get() else 'Ảnh mẫu chưa đánh dấu')
            text=verify.describe(check)
            if (mode:=check.get('hypothesis')):
                text+=f" · Lệch: {check['errors'][mode]} px (dương, lá)"
            detail.config(text=text+'\nKhông dùng giả thuyết này để tự bấm. Ảnh dựng lại có thể khác phông chữ.')
        else:
            legend.config(text='Dấu + là tâm dò từ màu, không phải kết quả AI.' if overlay.get() else 'Mini hỏi AI về hai nút màu, dòng chữ nhỏ và biểu tượng tìm kiếm.')
            detail.config(text='Không có nút “Xóa ảnh”: câu trả lời đúng là null. Ảnh hiển thị thu nhỏ để vừa cửa sổ.\nMở báo cáo JSON v2/v3 để xem dự đoán cũ. Không sửa tệp gốc.')
    def move(delta):
        nonlocal index
        index=(index+delta)%len(items)
        display()
    def load():
        nonlocal items,index
        path=filedialog.askopenfilename(parent=win,title='Báo cáo MiniSkydive v2/v3',filetypes=[('JSON','*.json')])
        if not path:return
        try:
            loaded=read_report(path)
            if not loaded:raise ValueError('empty')
        except (ValueError, OSError, KeyError, TypeError, AttributeError, RecursionError, OverflowError):
            messagebox.showerror('Không xem được','Cần JSON Mini v2/v3 tối đa 2 MB có kết quả AI hợp lệ trên ảnh mẫu tương ứng.',parent=win)
            return
        items,index=loaded,0
        overlay.set(True)
        display()
    def reset():
        nonlocal items,index
        items,index=samples(),0
        overlay.set(False)
        display()
    for text,fn in [('Trước',lambda:move(-1)), ('Sau',lambda:move(1)), ('Ảnh gốc',reset), ('Mở JSON',load)]:
        make_button(tk,bar,text,fn,p,primary=text=='Mở JSON').pack(side='left',padx=p(3))
    tk.Checkbutton(bar,variable=overlay,text='Đánh dấu',command=display,bg=BG,font=(UI_FONT,-p(13))).pack(side='left',padx=p(7))
    make_button(tk,bar,'Đóng',win.destroy,p).pack(side='right')
    win.bind('<Left>',lambda _:move(-1))
    win.bind('<Right>',lambda _:move(1))
    display()
    if parent is None:win.mainloop()
    return win
