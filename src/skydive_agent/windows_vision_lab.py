"""Opt-in Windows vision workbench. The only inputs are fixed, synthetic test scenes."""
from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageDraw, ImageTk
from . import windows_vision_abc as abc
from .windows_calibration_report import write_atomic
from .windows_theme import BG, INK, MUTED, RULE, UI_FONT, center_window, make_button, ui_scale

ACCENT = '#175bb6'
LIGHT = '#edf4ff'
COLORS = {'A':'#b51c37','B':'#5c35bd','C':'#006848'}


def local_line(item):
    if item.get('status')=='fixture':
        return 'Không tạo được PNG.'
    parts=[]
    if 'mark_count' in item:
        parts.append(f"B: {item['mark_count']}/{item['button_count']} vùng · đích có {item['marked_targets']} ID · {item['mark_ms']} ms")
    if 'ocr_state' in item:
        state = item['ocr_state']
        label = abc.LABELS.get(item.get('ocr_target'),abc.REASONS.get('ocr_'+state,state))
        mode=' · tăng tương phản' if item.get('ocr_preprocessing')=='bright_text' else ''
        parts.append(f"C: {label} · {item['word_count']} từ · {item['ocr_ms']} ms{mode}")
    return '   |   '.join(parts) or 'A dùng PNG gốc, không cần bộ dò.'


def result_line(row):
    text=abc.LABELS[row['status']]
    if row.get('reason'):
        text+=' · '+abc.REASONS.get(row['reason'],'Không rõ')
    if row.get('http_status') and row['http_status']!=200:
        text+=f" {row['http_status']}"
    if 'selected_id' in row:
        text+=f" · ID {row['selected_id']}"
    if 'label_correct' in row:
        text+=' · đúng nhãn' if row['label_correct'] else ' · sai nhãn'
    if 'point' in row:
        text+=f" · {row['point']} · lệch {row['error_px']:.1f} px"
    if 'elapsed_ms' in row:
        text+=f" · {row['elapsed_ms']:.0f} ms"
    return text


def totals_lines(route):
    for method,stat in route['totals'].items():
        ms=stat['median_request_ms']
        latency='—' if ms is None else f'{ms/1000:.2f} s'
        yield (f"{method}  ·  đúng {stat['statuses'].get('hit',0)}/{stat['planned']}  ·  nhầm {stat['statuses'].get('wrong_button',0)}"
               f"  ·  gọi {stat['attempted']}  ·  {latency}")


def text_report(report):
    local=report['scope']=='local_check'
    lines=['MiniSkydive   /   Vision v4   ·   1280×720',report['started_utc'],
           'KIỂM TRA CỤC BỘ · dùng nhãn chuẩn để thử bộ dò, không phải điểm AI.' if local else 'SO SÁNH AI · không bấm thật.',
           f"Đã thử {report['attempted']}/{report['planned']} yêu cầu · {report['duration_ms']/1000:.2f} s" + (' · ĐÃ DỪNG' if report['cancelled'] else ''),
           'A: pixel gốc   B: ID → tâm vùng đánh dấu   C: tên tiếng Anh → tâm chữ OCR.',
           'Đúng = nằm trong vùng đích. Gần tâm = đúng và lệch không quá 16 px. Mẫu số gồm cả lượt bị bỏ qua.',
           'Thời gian yêu cầu tính riêng, gồm cả lỗi. Thời gian dò cục bộ bên dưới chỉ đo một lần cho mỗi ảnh.',
           '', 'KIỂM TRA VÙNG VÀ OCR']
    if report.get('standby'):
        lines.insert(3, 'Agnes chính · xKiro dự phòng: ' + ('đã chuyển' if report['switched'] else 'không dùng'))
    for item in report['local']:
        lines.append(f"{abc.TITLES[item['scene']]}: {local_line(item)}")
    for route in report['routes']:
        lines+=['',route['provider']+'   /   KẾT QUẢ & TRUNG VỊ THỜI GIAN YÊU CẦU']
        for text,stat in zip(totals_lines(route),route['totals'].values()):
            combined=stat.get('median_combined_ms')
            total='—' if combined is None else f'{combined/1000:.2f} s'
            lines.append(text+f" · gần tâm {stat['near_center']} · gồm dò cục bộ: {total}")
            tokens=stat['tokens_reported']; cost=stat['estimated_usd']
            lines.append(f"    Token: {tokens if tokens is not None else '—'} ({stat['requests_with_tokens']} lượt) · Ước tính USD: {cost if cost is not None else '—'} ({stat['requests_with_cost']} lượt)")
        for trial in route['trials']:
            lines.append(f"  {abc.TITLES[trial['scene']]}  /  {trial['method']}: {result_line(trial)}")
    lines+=['','Không có giá hoặc thiếu số token thì không ước tính phí. Không tính cache, phí ảnh riêng hay phụ phí.',
            'Mẫu nhân tạo, nhãn tiếng Anh. Kết quả không chứng nhận độ an toàn trên ứng dụng thật.']
    return '\n'.join(lines)+'\n'


def save(path, report):
    path=Path(path)
    if path.suffix.lower() not in ('.json','.txt'):
        raise ValueError('extension')
    # abc.run constructs records only from fixed enums, internally generated geometry and numbers.
    text=text_report(report) if path.suffix.lower()=='.txt' else json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+'\n'
    write_atomic(path,text)


def _overlay(image, local, trials):
    draw=ImageDraw.Draw(image)
    if local and local.get('target_box'):
        x,y,u,v=local['target_box']
        draw.rounded_rectangle([x-4,y-4,u+4,v+4],8,outline='#0b142c',width=3)
    for row in trials:
        if not row.get('point'):continue
        x,y=row['point']; m=row['method']; radius={'A':22,'B':15,'C':8}[m]
        for color,stroke in [('white',7),(COLORS[m],4)]:
            draw.ellipse((x-radius,y-radius,x+radius,y+radius),outline=color,width=stroke)
    return image


class Lab:
    def __init__(self,root,profile):
        from .windows_login import brand
        self.root,self.profile = root,profile
        self.routes = abc.net.targets(profile)
        self.rates={}
        self.stop=threading.Event()
        self.running=False
        self.record=None
        self.job=None
        self.scale=ui_scale(root,1060,720,max_scale=1.4)
        p=self.p
        root.title('MiniSkydive  ·  So sánh thị giác A/B/C')
        root.configure(bg=BG)
        root.resizable(False,False)
        brand(root)
        center_window(root,p(1060),p(720))
        root.protocol('WM_DELETE_WINDOW',self.close)
        root.bind('<Escape>',lambda _:self.halt() if self.running else self.close())
        self.page=tk.Frame(root,bg=BG,padx=p(22),pady=p(15)); self.page.pack(fill='both',expand=True)
        self.selected=tk.StringVar(root,value=abc.scenes.SCENES[0])
        self.all_scenes=tk.BooleanVar(root,value=False)
        self.marked=tk.BooleanVar(root,value=False)
        named={label.split(' · ',1)[0]:ident for ident,label in self.routes}
        self.primary=named.get('Agnes')
        self.backup=named.get('xKiro') if self.primary else None
        self.use_backup=tk.BooleanVar(root,value=bool(self.backup))
        self.providers={ident:tk.BooleanVar(root,value=ident==self.primary) for ident,_ in self.routes}
        self.methods={m:tk.BooleanVar(root,value=True) for m in abc.METHODS}
        self.setup()

    def p(self,n):return max(1,round(n*self.scale))

    def label(self,parent,text,size=13,bold=False,color=INK,**opts):
        return tk.Label(parent,text=text,fg=color,bg=parent['bg'],font=(UI_FONT,-self.p(size),'bold' if bold else 'normal'),
                        anchor='w',justify='left',bd=0,**opts)

    def button(self,parent,name,command,main=False):
        return make_button(tk,parent,name,command,self.p,primary=main,padx=self.p(12))

    def check(self,parent,name,var,cmd=None):
        return tk.Checkbutton(parent,text=name,variable=var,command=cmd or self.count,bg=parent['bg'],fg=INK,
                              activebackground=parent['bg'],selectcolor=BG,font=(UI_FONT,-self.p(13)),
                              anchor='w',bd=0,highlightthickness=0,justify='left',wraplength=self.p(256))

    def frame(self,parent,bg=BG,**kw):
        return tk.Frame(parent,bg=bg,**kw)

    def layout(self,title):
        p=self.p
        for w in self.page.winfo_children():w.destroy()
        head=self.frame(self.page);head.pack(fill='x')
        self.label(head,title,22,True).pack(side='left')
        self.label(head,'MINISKYDIVE    /    VISION  04',12,True,ACCENT).pack(side='right')
        self.footer=self.frame(self.page);self.footer.pack(side='bottom',fill='x',pady=(p(10),0))
        self.status=self.label(self.page,'',13,False,MUTED,wraplength=p(1000))
        self.status.pack(side='bottom',fill='x',pady=p(5))
        self.frame(self.page,RULE,height=1).pack(side='bottom',fill='x')
        self.right=self.frame(self.page,'#f3f5f8',width=p(336),padx=p(14),pady=p(10))
        self.right.pack(side='right',fill='y',pady=p(12));self.right.pack_propagate(False)
        self.left=self.frame(self.page);self.left.pack(side='left',fill='both',expand=True,padx=(0,p(16)),pady=p(12))
        line=self.frame(self.left);line.pack(fill='x')
        self.scene_buttons={}
        for key in abc.scenes.SCENES:
            b=self.button(line,abc.TITLES[key],lambda k=key:self.choose(k));b.pack(side='left',padx=p(2))
            self.scene_buttons[key]=b
        self.goal=self.label(self.left,'',14,True,wraplength=p(655));self.goal.pack(fill='x',pady=p(8))
        self.image=tk.Label(self.left,bd=0,bg='#f6f7f9');self.image.pack()
        row=self.frame(self.left);row.pack(fill='x',pady=p(6))
        self.check(row,'Hiện ID như ảnh B',self.marked,self.draw).pack(side='left')
        self.label(row,'PNG 1280 × 720   ·   không chụp desktop',12,False,MUTED).pack(side='right')
        self.legend=self.label(self.left,'',13,False,MUTED,wraplength=p(650));self.legend.pack(fill='x')

    def choose(self,key):
        self.selected.set(key);self.draw()

    def draw(self):
        key=self.selected.get()
        for name,b in self.scene_buttons.items():
            b.configure(bg=LIGHT if name==key else '#f3f5f8',fg=ACCENT if name==key else INK)
        im,truth=abc.scenes.scene(key)
        self.goal.config(text=truth['goal'])
        if self.marked.get():im,_=abc.scenes.mark(im)
        if self.record:
            local=next((s for s in self.record['local'] if s['scene']==key),None)
            trials=[]
            if self.record['routes']:
                route=self.record['routes'][self.route_index]
                trials=[t for t in route['trials'] if t['scene']==key]
                for m,widget in self.lines.items():
                    row=next((t for t in trials if t['method']==m),None)
                    widget.config(text=f"{m}  ·  "+(result_line(row) if row else 'Chưa đo'))
            elif local and local.get('ocr_point'):
                trials=[dict(method='C',point=local['ocr_point'])]
            _overlay(im,local,trials)
            self.legend.config(text=local_line(local) if local else 'Không có phép đo cục bộ cho ảnh này.')
        im.thumbnail((self.p(660),self.p(371)),Image.Resampling.LANCZOS)
        self.image.image=ImageTk.PhotoImage(im,master=self.root);self.image.config(image=self.image.image)

    def setup(self):
        self.record=None
        p=self.p
        self.layout('So sánh cách AI chọn nút')
        self.legend.config(text='A và C nhận ảnh gốc. B chỉ nhận ảnh có ID. Ảnh minh họa có nhãn tiếng Anh, không phải cửa sổ đang mở trên máy.')
        self.label(self.right,'Phương pháp',15,True).pack(fill='x')
        for m,name in [('A','A   Tọa độ pixel do AI trả về'),('B','B   ID → tâm vùng đã đánh số'),('C','C   Tên nút → OCR Windows')]:
            self.check(self.right,name,self.methods[m]).pack(fill='x',pady=p(3))
        self.check(self.right,'Thử cả 5 ảnh thay vì ảnh đang xem',self.all_scenes).pack(fill='x',pady=p(8))
        self.frame(self.right,RULE,height=1).pack(fill='x',pady=p(6))
        self.label(self.right,'Dịch vụ AI',15,True).pack(fill='x',pady=p(4))
        box=self.frame(self.right,self.right['bg']);box.pack(fill='both',expand=True)
        canvas=tk.Canvas(box,bg=box['bg'],highlightthickness=0,bd=0,width=p(280),height=p(140))
        scroll=ttk.Scrollbar(box,orient='vertical',command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y');canvas.pack(side='left',fill='both',expand=True)
        pane=self.frame(canvas,box['bg']);canvas.create_window((0,0),window=pane,anchor='nw')
        pane.bind('<Configure>',lambda _:canvas.configure(scrollregion=canvas.bbox('all')))
        if self.backup:
            self.backup_check=self.check(pane,'xKiro chỉ dự phòng cho Agnes',self.use_backup)
            self.backup_check.pack(fill='x',pady=p(4))
        for ident,label in self.routes:
            if ident==self.backup:
                label='So sánh riêng: '+label
            self.check(pane,label,self.providers[ident]).pack(fill='x',pady=p(5))
        if not self.routes:
            self.label(pane,'Chưa có cấu hình tương thích. Vẫn có thể kiểm tra bộ dò cục bộ.',13,False,MUTED,wraplength=p(270)).pack()
        self.counter=self.label(self.right,'',14,True,ACCENT);self.counter.pack(fill='x',pady=p(8))
        self.button(self.footer,'Đóng',self.close).pack(side='left')
        self.button(self.footer,'Kiểm tra cục bộ · 0 API',lambda:self.start(True)).pack(side='left',padx=p(8))
        self.button(self.footer,'Thử AI đã chọn',lambda:self.start(False),True).pack(side='right')
        if self.routes:self.button(self.footer,'Đơn giá tùy chọn',self.prices).pack(side='right',padx=p(8))
        self.count();self.draw()

    def standby(self,ids):
        return self.backup if ids==[self.primary] and self.use_backup.get() else None

    def count(self):
        ids=[k for k,v in self.providers.items() if v.get()]
        if self.backup:
            self.backup_check.config(state='normal' if ids==[self.primary] else 'disabled')
        n=len(ids)*sum(v.get() for v in self.methods.values())*(5 if self.all_scenes.get() else 1)
        caption=f'{n} lượt Agnes · tối đa {n+1} nếu lỗi' if n and self.standby(ids) else f'Tối đa {n} yêu cầu AI'
        self.counter.config(text=caption)
        self.status.config(text='Cục bộ: kiểm tra ID và OCR trên cả 5 ảnh với đáp án có sẵn, không chấm AI. Thử AI có thể tính phí; Mini không thực thi kết quả.')

    def prices(self):
        p=self.p
        win=tk.Toplevel(self.root,bg=BG);win.title('Đơn giá ước tính');win.transient(self.root);win.grab_set()
        self.label(win,'USD / 1 triệu token: đầu vào, đầu ra',16,True).pack(anchor='w',padx=p(15),pady=p(10))
        fields={}
        for ident,label in self.routes:
            row=self.frame(win);row.pack(fill='x',padx=p(15),pady=p(4))
            self.label(row,label.split(' · ')[0],13,True,width=23).pack(side='left')
            fields[ident]=[]
            for current in self.rates.get(ident,('','')):
                var=tk.StringVar(win,value=str(current));fields[ident].append(var)
                tk.Entry(row,textvariable=var,width=11).pack(side='left',padx=p(3))
        self.label(win,'Để trống cả cặp nếu không biết. Chỉ tính khi dịch vụ trả đủ token. Không tính giá ảnh riêng, cache hay phụ phí. Giá nhập sẽ có trong báo cáo, không lưu vào hồ sơ.',13,False,MUTED,wraplength=p(460)).pack(padx=p(15),pady=p(10))
        def apply():
            rates={}
            try:
                for key,pair in fields.items():
                    values=[v.get().strip().replace(',','.') for v in pair]
                    if any(values):
                        rates[key]=list(map(float,values))
                        if not all(0<=v<=1e6 for v in rates[key]):raise ValueError
            except ValueError:
                messagebox.showerror('Đơn giá','Nhập đủ hai số từ 0 tới 1.000.000 hoặc để trống cả cặp.',parent=win);return
            self.rates=rates;win.destroy()
        self.button(win,'Áp dụng cho lần thử',apply,True).pack(pady=p(10))
        win.update_idletasks();center_window(win,win.winfo_reqwidth()+p(10),win.winfo_reqheight()+p(5),self.root)

    def start(self,offline):
        if self.running:return
        keys=list(abc.scenes.SCENES) if offline or self.all_scenes.get() else [self.selected.get()]
        methods=['B','C'] if offline else [k for k,v in self.methods.items() if v.get()]
        ids=[] if offline else [k for k,v in self.providers.items() if v.get()]
        standby=None if offline else self.standby(ids)
        if not offline:
            if not ids or not methods:
                self.status.config(text='Hãy chọn ít nhất một phương pháp và một dịch vụ. Chưa gửi yêu cầu.');return
            count=len(keys)*len(methods)*len(ids)
            labels='\n'.join(n for ident,n in self.routes if ident in ids)
            if standby:
                count+=1
                labels+='\nDự phòng: '+dict(self.routes)[standby]+'\nNếu Agnes lỗi tạm thời, xKiro nhận lượt lỗi và phần còn lại. Có thể tốn phí ở cả hai dịch vụ.'
            names=', '.join(abc.TITLES[k] for k in keys)
            if not messagebox.askokcancel('Xác nhận thử AI',f'{labels}\n\n{names} · {", ".join(methods)}\nTối đa {count} yêu cầu có thể tính phí. Chỉ gửi PNG mẫu 1280×720 và mục tiêu thử. Không chụp màn hình, không bấm. Dừng không thu hồi các yêu cầu đã gửi.',parent=self.root,default='cancel'):
                return
        self.running=True;self.stop=threading.Event();self.queue=queue.SimpleQueue()
        p=self.p
        for w in self.page.winfo_children():w.destroy()
        self.label(self.page,'Kiểm tra cục bộ' if offline else 'So sánh AI trên ảnh mẫu',22,True).pack(pady=p(48))
        self.status=self.label(self.page,'Chuẩn bị ảnh…',16);self.status.pack(pady=p(15))
        self.bar=ttk.Progressbar(self.page,length=p(610),mode='determinate');self.bar.pack(pady=p(12))
        note='Agnes chính · chỉ chuyển một lần sang xKiro nếu lỗi tạm thời.' if standby else 'Lỗi mạng, HTTP hoặc hết giờ sẽ dừng riêng dịch vụ đó.'
        self.label(self.page,note+'\nKhông bấm thật. Esc dừng sau tác vụ đang chạy.',14,False,MUTED).pack(pady=p(20))
        self.button(self.page,'Dừng sau lượt này',self.halt).pack()
        rates={k:v for k,v in self.rates.items() if k in ids or k==standby}
        def work():
            try:
                report=abc.run(self.profile,ids,keys,methods,self.stop,lambda *args:self.queue.put(('progress',args)),offline=offline,rates=rates,standby=standby)
            except Exception:
                report=None
            self.queue.put(('done',report))
        threading.Thread(target=work,daemon=True,name='VisionABC').start()
        self.job=self.root.after(60,self.receive)

    def receive(self):
        self.job=None
        while not self.queue.empty():
            kind,data=self.queue.get_nowait()
            if kind=='done':
                self.running=False
                if not data:
                    self.setup();self.status.config(text='Không thể hoàn thành. Kiểm tra cấu hình trước khi chạy lại; yêu cầu trước có thể đã tính phí.');return
                self.results(data);return
            if not self.stop.is_set():
                text,done,n=data
                self.status.config(text=f'{text}   ·   {done}/{n} đã xử lý')
                self.bar.configure(value=done,maximum=n)
        self.job=self.root.after(60,self.receive)

    def halt(self):
        self.stop.set();self.status.config(text='Đang dừng, đợi lượt hiện tại hoàn tất…')

    def close(self):
        if self.running:
            self.halt();return
        if self.job:self.root.after_cancel(self.job)
        self.root.destroy()

    def results(self,report):
        self.record=report;self.route_index=0;self.lines={}
        p=self.p
        self.selected.set(report['scenes'][0]);self.marked.set(False)
        local=report['scope']=='local_check'
        self.layout('Kiểm tra cục bộ  /  Không chấm AI' if local else 'Kết quả  /  So sánh A, B, C')
        for key,b in self.scene_buttons.items():
            if key not in report['scenes']:b.config(state='disabled')
        if local:
            self.label(self.right,'Kiểm tra bộ dò',16,True).pack(fill='x',pady=p(6))
            self.label(self.right,'Dùng nhãn chuẩn có sẵn, không có dự đoán AI. B kiểm tra đích có một ID; C kiểm tra tâm chữ có nằm trong nút.',13,False,MUTED,wraplength=p(290)).pack(fill='x',pady=p(8))
            for item in report['local']:
                b='đạt' if item.get('marked_targets')==1 else 'chưa đạt'
                c='đạt' if item.get('ocr_target')=='hit' else 'chưa đạt'
                self.label(self.right,abc.TITLES[item['scene']],14,True).pack(fill='x',pady=(p(8),0))
                self.label(self.right,f'B: {b}     ·     C: {c}').pack(fill='x')
            self.label(self.right,'Viền đen: nút chuẩn. Vòng xanh: tâm chữ OCR nếu có.',13,False,ACCENT,wraplength=p(290)).pack(fill='x',pady=p(12))
        else:
            self.route=ttk.Combobox(self.right,state='readonly',values=[r['provider'] for r in report['routes']]);self.route.pack(fill='x',pady=p(6));self.route.current(0)
            self.route.bind('<<ComboboxSelected>>',self.switch)
            self.label(self.right,'Tổng hợp · đúng / số lượt dự kiến',14,True).pack(fill='x',pady=p(6))
            self.total=self.label(self.right,'',13,False,INK,wraplength=p(304));self.total.pack(fill='x')
            self.label(self.right,'Thời gian trung vị gồm cả lỗi, chưa cộng bộ dò. Nhầm = chọn nút khác.',12,False,MUTED,wraplength=p(298)).pack(fill='x',pady=p(6))
            self.frame(self.right,RULE,height=1).pack(fill='x',pady=p(8))
            self.label(self.right,'Ảnh đang xem',14,True).pack(fill='x')
            for m in report['methods']:
                self.lines[m]=self.label(self.right,'',13,True,COLORS[m],wraplength=p(298));self.lines[m].pack(fill='x',pady=p(6))
            self.label(self.right,'Viền đen: đích. Vòng màu: vị trí dự đoán. Xem chi tiết để kiểm tra lỗi và chi phí.',12,False,MUTED,wraplength=p(298)).pack(fill='x',pady=p(6))
            self.switch()
        self.draw()
        route_note='Đã chuyển sang xKiro · ' if report.get('switched') else ''
        self.status.config(text=('Đã dừng · ' if report['cancelled'] else '')+route_note+f"{report['attempted']}/{report['planned']} yêu cầu AI · {report['duration_ms']/1000:.1f} s. Xuất trước khi thử lại hoặc đóng. Không thay cấu hình điều khiển Mini.")
        self.button(self.footer,'Đóng',self.close).pack(side='left')
        self.button(self.footer,'Thử lại',self.setup).pack(side='left',padx=p(8))
        self.button(self.footer,'Xuất báo cáo',self.export,True).pack(side='right')
        self.button(self.footer,'Xem chi tiết',self.details).pack(side='right',padx=p(8))

    def switch(self,event=None):
        self.route_index=self.route.current()
        self.total.config(text='\n'.join(totals_lines(self.record['routes'][self.route_index])))
        self.draw()

    def details(self):
        win=tk.Toplevel(self.root);win.transient(self.root);win.title('MiniSkydive · Chi tiết A/B/C')
        center_window(win,self.p(870),self.p(610),self.root)
        bar=ttk.Scrollbar(win);bar.pack(side='right',fill='y')
        view=tk.Text(win,wrap='word',font=(UI_FONT,-self.p(14)),padx=self.p(18),pady=self.p(10),spacing3=self.p(6),yscrollcommand=bar.set)
        view.pack(expand=True,fill='both');bar.config(command=view.yview)
        view.insert('end',text_report(self.record));view.config(state='disabled')
        win.bind('<Escape>',lambda _:win.destroy());win.grab_set()

    def export(self):
        path=filedialog.asksaveasfilename(parent=self.root,initialfile=datetime.now().strftime('MiniSkydive-ABC-%Y%m%d-%H%M%S'),
              defaultextension='.json',confirmoverwrite=True,filetypes=[('JSON · từng lượt','*.json'),('TXT · tóm tắt','*.txt')])
        if not path:return
        try:save(path,self.record)
        except (ValueError,TypeError,OSError):
            messagebox.showerror('Không lưu được','Chọn .json hoặc .txt ở thư mục cho phép ghi.',parent=self.root);return
        self.status.config(text='Đã lưu tệp không mã hóa, gồm thời gian, số đo, tên dịch vụ và đơn giá nếu nhập. Kiểm tra trước khi chia sẻ.')


def show(profile):
    root=tk.Tk()
    Lab(root,profile)
    root.mainloop()
