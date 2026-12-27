"""Standalone still-image reviewer. No executor, input injection, clipboard or background capture."""
from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk
from . import windows_vision_real as engine
from .windows_calibration_report import write_atomic
from .windows_theme import BG, INK, MUTED, UI_FONT, center_window, make_button, ui_scale

BLUE='#1656ab'
PANEL='#f2f5f9'
COLORS={'B':'#6c31b7','C':'#00845b','OCR':'#00845b','UIA':'#b04911','UIA-C':'#b04911'}
STATUS={**engine.abc.LABELS,'point':'Có điểm','ambiguous':'Trùng tên','not_found':'Không tìm thấy',
        'unavailable':'Không khả dụng','masked':'Vùng che / ngoài ảnh','transport_error':'Lỗi truyền dữ liệu'}


class Review:
    def __init__(self,root,profile):
        from .windows_login import brand
        self.root,self.profile=root,profile
        self.routes=engine.routes(profile)
        self.scale=ui_scale(root,1170,770,1.4)
        p=self.p
        root.title('MiniSkydive  /  Vision v5  ·  Kiểm tra trên ảnh thật')
        root.configure(bg=BG);brand(root);center_window(root,p(1170),p(770))
        root.minsize(p(1040),p(690))
        self.records=[];self.dirty=False;self.busy=False
        self.frame=self.view=self.target=self.current=self.anchor=None
        self.masks=[];self.controls=[];self.stop=threading.Event()
        self.mode=tk.StringVar(root,'mask');self.marked=tk.BooleanVar(root,False)
        self.compare=tk.BooleanVar(root,False);self.backup=tk.BooleanVar(root,'xKiro' in self.routes)
        self.goal=tk.StringVar(root);self.status=tk.StringVar(root,'Mở ảnh hoặc chụp một cửa sổ. Ảnh chỉ ở trên máy cho tới khi bạn xác nhận gửi.')
        self.summary=tk.StringVar(root,'Chưa có ảnh');self.tally=tk.StringVar(root,'0 lượt')
        self.buttons=[]
        main=tk.Frame(root,bg=BG,padx=p(21),pady=p(16));main.pack(fill='both',expand=True)
        top=tk.Frame(main,bg=BG);top.pack(fill='x')
        self.label(top,'Thử trên ảnh thật',24,True).pack(side='left')
        self.label(top,'VISION  05     /     KHÔNG BẤM THẬT',13,True,BLUE).pack(side='right')
        foot=tk.Frame(main,bg=BG);foot.pack(side='bottom',fill='x',pady=(p(10),0))
        self.label(foot,'',13,False,INK,textvariable=self.status,wraplength=p(739)).pack(side='left',fill='x',expand=True)
        self.label(foot,'',13,True,BLUE,textvariable=self.tally).pack(side='left',padx=p(8))
        self.btn(foot,'Xuất JSON',self.export).pack(side='left')
        self.cancel=make_button(tk,foot,'Dừng / Esc',self.halt,p,padx=p(9));self.cancel.pack(side='left',padx=p(6))
        bar=tk.Frame(main,bg=BG);bar.pack(fill='x',pady=p(11))
        self.btn(bar,'Mở ảnh…',self.load).pack(side='left')
        self.btn(bar,'Chụp cửa sổ sau 4 giây',self.capture).pack(side='left',padx=p(7))
        for mode,name in [('mask','Che vùng riêng tư'),('target','Khoanh nút đúng')]:
            tk.Radiobutton(bar,text=name,value=mode,variable=self.mode,bg=BG,activebackground=BG,
                           font=(UI_FONT,-p(13))).pack(side='left',padx=p(3))
        self.btn(bar,'Hoàn tác che',self.undo).pack(side='left',padx=p(5))
        self.btn(bar,'Bỏ khung đích',lambda:self.set_target(None)).pack(side='left')
        self.btn(bar,'Quét cục bộ · 0 API',self.scan,True).pack(side='right')
        side=tk.Frame(main,bg=PANEL,width=p(327),padx=p(14),pady=p(12));side.pack(side='right',fill='y');side.pack_propagate(False)
        left=tk.Frame(main,bg=BG);left.pack(side='left',fill='both',expand=True,padx=(0,p(15)))
        self.label(left,'Kéo trên ảnh để che thông tin hoặc khoanh đích. Khung đích không gửi cho AI.',14,True).pack(anchor='w',pady=(0,p(7)))
        below=tk.Frame(left,bg=BG);below.pack(side='bottom',fill='x',pady=p(6))
        self.check(below,'Hiện ID',self.marked,self.draw).pack(side='left')
        self.btn(below,'Xem 1:1',self.preview).pack(side='right')
        self.label(below,'',13,False,MUTED,textvariable=self.summary,wraplength=p(625)).pack(side='left',padx=p(9))
        self.canvas=tk.Canvas(left,bg='#e7edf5',bd=0,highlightthickness=0,cursor='crosshair')
        self.canvas.pack(fill='both',expand=True)
        self.canvas.bind('<Configure>',lambda e:self.draw());self.canvas.bind('<Button-1>',self.begin)
        self.canvas.bind('<B1-Motion>',self.drag);self.canvas.bind('<ButtonRelease-1>',self.release)
        self.label(side,'Mục tiêu',16,True).pack(fill='x')
        self.entry=tk.Entry(side,textvariable=self.goal,font=(UI_FONT,-p(15)),relief='solid',bd=1)
        self.entry.pack(fill='x',ipady=p(7),pady=p(7))
        self.label(side,'Ví dụ: “Đổi tên tệp”. Để dò không dùng AI, nhập chính xác chữ trên nút.',13,False,MUTED,wraplength=p(280)).pack(fill='x')
        self.btn(side,'Tìm chữ bằng UIA và OCR · 0 API',self.match).pack(fill='x',pady=p(7))
        self.label(side,'B · Agnes chọn ID trên ảnh',14,True,BLUE).pack(fill='x',pady=(p(6),0))
        self.check(side,'So sánh C · thêm 1 yêu cầu ảnh không ID',self.compare).pack(fill='x',pady=p(2))
        if 'xKiro' in self.routes:
            self.check(side,'xKiro dự phòng nếu Agnes lỗi tạm thời',self.backup).pack(fill='x')
        self.btn(side,'Xem lại và gửi thử…',self.send,True).pack(fill='x',pady=p(8))
        self.label(side,'Kết quả · chọn dòng để chấm',14,True).pack(fill='x',pady=(p(7),p(4)))
        self.results=tk.Listbox(side,height=4,font=(UI_FONT,-p(13)),exportselection=False,bd=0,highlightthickness=1,
                                selectbackground=BLUE,selectforeground='white',activestyle='none')
        self.results.pack(fill='x');self.results.bind('<<ListboxSelect>>',lambda e:self.draw())
        self.detail=tk.StringVar(root,'Chưa có dự đoán. Màu tím: B · xanh lá: OCR · cam: UIA.')
        self.label(side,'',13,False,INK,textvariable=self.detail,wraplength=p(280)).pack(fill='x',pady=p(6))
        votes=tk.Frame(side,bg=PANEL);votes.pack(fill='x')
        for title,value in [('Đúng','correct'),('Sai','wrong'),('Bỏ chấm',None)]:
            self.btn(votes,title,lambda v=value:self.vote(v)).pack(side='left',padx=p(2))
        self.label(side,'Ảnh và mục tiêu không được ghi trong JSON. Chỉ chấm trên ảnh tĩnh, không chạy lệnh.',12,False,MUTED,wraplength=p(278)).pack(fill='x',pady=p(9))
        root.protocol('WM_DELETE_WINDOW',self.close);root.bind('<Escape>',lambda e:self.halt())

    def p(self,n):return max(1,round(n*self.scale))

    def label(self,parent,text,size=13,bold=False,color=INK,**opts):
        return tk.Label(parent,bg=parent['bg'],text=text,fg=color,anchor='w',justify='left',bd=0,
                        font=(UI_FONT,-self.p(size),'bold' if bold else 'normal'),**opts)

    def btn(self,parent,text,cmd,primary=False):
        button=make_button(tk,parent,text,cmd,self.p,primary=primary,padx=self.p(9))
        self.buttons.append(button);return button

    def check(self,parent,text,var,cmd=None):
        box=tk.Checkbutton(parent,bg=parent['bg'],activebackground=parent['bg'],text=text,variable=var,anchor='w',
                           command=cmd,font=(UI_FONT,-self.p(13)),justify='left',wraplength=self.p(260))
        self.buttons.append(box);return box

    def lock(self,active):
        self.busy=active;self.anchor=None
        for w in self.buttons+[self.entry]:w.configure(state='disabled' if active else 'normal')

    def worker(self,job,done):
        self.lock(True);self.stop=threading.Event();sink=queue.SimpleQueue()
        def work():
            try:sink.put((True,job()))
            except Exception:sink.put((False,None))  # Never echo paths, response bodies or credentials.
        def receive():
            if sink.empty():self.root.after(60,receive);return
            ok,result=sink.get();self.lock(False);self.root.deiconify()
            if ok:done(result)
            else:self.status.set('Không hoàn tất. Kiểm tra cửa sổ, tệp ảnh hoặc cấu hình. Yêu cầu đã gửi có thể tính phí.')
        threading.Thread(target=work,daemon=True,name='StillReview').start();self.root.after(60,receive)

    def halt(self):
        if self.busy:
            self.stop.set();self.status.set('Đang dừng. Yêu cầu đã gửi không thể thu hồi.')
        else:
            self.anchor=None;self.canvas.delete('drag')

    def close(self):
        if self.busy:self.halt();return
        if self.dirty and not messagebox.askokcancel('Chưa xuất báo cáo','Đóng và bỏ các kết quả chưa xuất?',parent=self.root,default='cancel'):return
        self.root.destroy()

    def load(self):
        path=filedialog.askopenfilename(parent=self.root,filetypes=[('Ảnh tĩnh','*.png *.jpg *.jpeg *.bmp *.webp')])
        if path:
            try:self.install((engine.open_file(path),[],'file'))
            except (OSError,ValueError,Image.DecompressionBombError):self.status.set('Không mở được ảnh. Dùng PNG/JPEG/BMP/WebP tĩnh, tối đa 32 MiB và 24 triệu pixel.')

    def capture(self):
        if not messagebox.askokcancel('Chụp một lần trên máy',
                'Mini sẽ ẩn 4 giây. Hãy chuyển sang cửa sổ cần thử. Mini lấy vùng đang hiển thị của cửa sổ trước mặt và đọc tên, vị trí điều khiển UIA. Nội dung che phía trên cũng có thể lọt vào ảnh. Không dùng cửa sổ nhạy cảm. Chưa gửi API.',parent=self.root,default='cancel'):return
        from .windows_vision_snapshot import capture
        self.lock(True);self.root.withdraw()
        def take():
            self.worker(capture,lambda data: self.install(data) if not self.stop.is_set() else self.status.set('Đã bỏ ảnh.'))
        self.root.after(4000,take)

    def install(self,data):
        image,controls,state=data
        try:frame,controls,content=engine.normalize(image,controls)
        except ValueError:self.status.set('Ảnh quá nhỏ hoặc quá lớn. Hãy chọn ảnh 24 px trở lên, tối đa 24 triệu pixel.');return
        self.frame,self.controls,self.content=frame,controls,content
        self.native = image if state == 'file' and self.profile.get('calibration', {}) else None
        self.original=image.size;self.uia=state;self.masks=[];self.target=None;self.goal.set('');self.mode.set('mask')
        self.invalidate();self.status.set('Ảnh đã mở. Che dữ liệu riêng tư trước khi quét. UIA chỉ có khi chụp cửa sổ.')

    def invalidate(self):
        self.view=None;self.marked.set(False);self.current=None;self.results.delete(0,'end');self.detail.set('Chưa có dự đoán.')
        self.summary.set(f'{self.original[0]} × {self.original[1]}   ·   đã che {len(self.masks)} vùng   ·   cần quét cục bộ')
        self.draw()

    def pos(self,event):
        x,y,w,h=self.rect
        return max(0,min(1279,int((event.x-x)*1280/w))),max(0,min(719,int((event.y-y)*720/h)))

    def begin(self,event):
        if self.busy or self.frame is None:return
        x,y,w,h=self.rect
        if x<=event.x<x+w and y<=event.y<y+h:self.anchor=(event.x,event.y,*self.pos(event))

    def drag(self,event):
        if self.anchor:
            self.canvas.delete('drag');self.canvas.create_rectangle(*self.anchor[:2],event.x,event.y,outline='#ea6100',width=2,tags='drag')

    def release(self,event):
        if not self.anchor:return
        _,_,x,y=self.anchor;self.anchor=None;self.canvas.delete('drag');u,v=self.pos(event)
        a,b,c,d=min(x,u),min(y,v),max(x,u)+1,max(y,v)+1
        if c-a<4 or d-b<4:self.status.set('Kéo một hình chữ nhật lớn hơn.');return
        if self.mode.get()=='target':
            if engine.overlaps([a,b,c,d],self.masks):self.status.set('Đích trùng vùng đã che.');return
            self.set_target([a,b,c,d])
        else:
            self.masks.append([max(0,a-4),max(0,b-4),min(1280,c+4),min(720,d+4)])
            if self.target and engine.overlaps(self.target,self.masks):self.target=None
            self.invalidate();self.status.set('Đã phủ đen vùng chọn. Quét lại để cập nhật ID.')

    def undo(self):
        if self.masks:self.masks.pop();self.invalidate();self.status.set('Đã bỏ vùng che cuối. Kiểm tra kỹ trước khi gửi.')

    def set_target(self,box):
        self.target=box
        if self.current:
            engine.grade(self.view,self.current,box)
            self.dirty=True
        self.draw();self.status.set('Khung đích chỉ để chấm trên máy, không gửi cho AI.' if box else 'Đã bỏ khung đích.')

    def scan(self):
        if self.frame is None:self.status.set('Mở ảnh hoặc chụp cửa sổ trước.');return
        self.status.set('Đang dò chữ và đánh số trên máy…')
        def ready(view):
            if self.stop.is_set():self.status.set('Đã hủy quét.');return
            self.invalidate();self.view=view;self.marked.set(True);info=view.info
            from .windows_shell_calibration import NAMES
            extra = ' · ' + NAMES[view.info['shell_mode']] if 'shell_mode' in view.info else ''
            self.summary.set(f"{len(view.items)} ID  ·  OCR {len(view.words)} từ  ·  UIA {len(view.controls)} vùng  ·  {len(self.masks)} vùng đã che" + extra)
            self.status.set('Kiểm tra ID và vùng che. Nhập mục tiêu rồi chọn cách thử.' if view.items else 'Không có ID. Có thể thử C nếu OCR đọc được chữ.')
            self.draw()
        self.worker(lambda:engine.scan(self.frame,self.controls,self.masks,self.content,self.uia,self.original,
                                       native=self.native,profile=self.profile),ready)

    def preview(self):
        if self.frame is None:self.status.set('Chưa có ảnh để phóng to.');return
        # No overlays, target or predictions: exactly the pixels of the chosen variant.
        image=self.view.marked if self.marked.get() and self.view else engine.redact(self.frame,self.masks)
        win=tk.Toplevel(self.root);win.title('Ảnh 1:1 · Kéo để xem, Esc để đóng')
        win.transient(self.root);win.grab_set();win.bind('<Escape>',lambda _:win.destroy())
        win.rowconfigure(0,weight=1);win.columnconfigure(0,weight=1)
        area=tk.Canvas(win,bg=PANEL,highlightthickness=0,scrollregion=(0,0,*image.size),cursor='fleur')
        horizontal=ttk.Scrollbar(win,orient='horizontal',command=area.xview)
        vertical=ttk.Scrollbar(win,orient='vertical',command=area.yview)
        area.config(xscrollcommand=horizontal.set,yscrollcommand=vertical.set)
        area.grid(row=0,column=0,sticky='nsew');horizontal.grid(row=1,column=0,sticky='ew');vertical.grid(row=0,column=1,sticky='ns')
        area.photo=ImageTk.PhotoImage(image,master=win);area.create_image(0,0,image=area.photo,anchor='nw')
        area.bind('<Button-1>',lambda e:area.scan_mark(e.x,e.y))
        area.bind('<B1-Motion>',lambda e:area.scan_dragto(e.x,e.y,gain=1))
        center_window(win,min(1298,self.p(1050)),min(738,self.p(635)),self.root)

    def goal_text(self):
        if not self.view:self.status.set('Hãy quét cục bộ trước.');return
        text=self.goal.get().strip()
        if not text or not text.isprintable() or len(text)>240:self.status.set('Nhập mục tiêu từ 1 đến 240 ký tự trên một dòng.');return
        return text

    def match(self):
        text=self.goal_text()
        if text:self.add(engine.local_points(self.view,text))

    def send(self):
        goal=self.goal_text()
        if not goal:return
        if 'Agnes' not in self.routes:self.status.set('Thiếu cấu hình Agnes hợp lệ. Không tự chuyển sang dịch vụ khác.');return
        methods=['B'] if self.view.items else []
        if self.compare.get() and not self.view.words:
            self.status.set('OCR chưa đọc được chữ. Bỏ chọn C để chỉ thử B. Chưa gửi ảnh.');return
        if self.compare.get():methods.append('C')
        if not methods:self.status.set('Không có ID để gửi. Chọn C nếu OCR đọc được chữ.');return
        names=['Agnes']+(['xKiro'] if self.backup.get() and 'xKiro' in self.routes else [])
        approved={name:self.routes[name][0] for name in names}
        count=len(methods)+len(names)-1
        labels='\n'.join(self.routes[name][1] for name in names)
        note='\nxKiro chỉ nhận lượt lỗi tạm thời và phần còn lại.' if len(names)>1 else ''
        self.marked.set('B' in methods);self.draw(preview_only=True);self.root.update_idletasks()
        variants=', '.join('B có ID' if m=='B' else 'C không ID' for m in methods)
        if not messagebox.askokcancel('Xác nhận gửi ảnh thật',
                f'{labels}{note}\n\nMục tiêu gửi đi: {goal}\nẢnh PNG 1280 × 720: {variants}. Đã che {len(self.masks)} vùng. Không gửi khung chấm hoặc chữ UIA riêng.\n\nMọi chi tiết chưa che có thể được dịch vụ lưu. Tối đa {count} yêu cầu có thể tính phí. Dừng không thu hồi dữ liệu. Tiếp tục?',default='cancel',parent=self.root):
            self.draw();return
        self.status.set('Đang hỏi Agnes… Esc dừng sau yêu cầu đang gửi.')
        self.worker(lambda:engine.run(self.profile,self.view,goal,methods,approved,self.stop),lambda rows:self.add(rows,self.stop.is_set()))

    def add(self,rows,cancelled=False):
        self.current=engine.record(self.view,rows,self.target,cancelled);self.records.append(self.current);self.dirty=True
        self.marked.set(False);self.tally.set(f'{len(self.records)} lượt');self.results.delete(0,'end')
        best=0
        for i,row in enumerate(rows):
            label=row['method']+'  '+row.get('provider','')+'  ·  '+STATUS.get(row['status'],'Không có điểm')
            if row.get('selected_id'):label+=f"  #{row['selected_id']}"
            if row.get('http_status',200)!=200:label+=' '+str(row['http_status'])
            self.results.insert('end',label)
            if 'point' in row and 'point' not in rows[best]:best=i
        if rows:self.results.selection_set(best)
        note='Đã dùng xKiro dự phòng. ' if any(t.get('provider')=='xKiro' for t in rows) else ''
        self.status.set(('Đã dừng. ' if cancelled else '')+note+'Chọn từng kết quả để chấm. Xuất JSON gồm tất cả lượt trong phiên trước khi đóng.')
        self.draw()

    def row(self):
        selected=self.results.curselection()
        if self.current and selected:return self.current['trials'][selected[0]]

    def vote(self,value):
        row=self.row()
        if not row or 'point' not in row:self.status.set('Chọn một dòng có điểm dự đoán để chấm.');return
        if value:row['vote']=value
        else:row.pop('vote',None)
        self.dirty=True;self.draw()

    def draw(self,preview_only=False):
        canvas=self.canvas;canvas.delete('all');w,h=canvas.winfo_width(),canvas.winfo_height()
        if self.frame is None:
            canvas.create_text(w//2,h//2,text='Mở một ảnh giao diện để bắt đầu\nhoặc chụp cửa sổ đang dùng',font=(UI_FONT,-self.p(19),'bold'),fill='#486084',justify='center');return
        if w<2 or h<2:return
        frame=self.view.marked if self.view and self.marked.get() else engine.redact(self.frame,self.masks)
        ratio=min(w/1280,h/720);tw,th=max(1,int(1280*ratio)),max(1,int(720*ratio));x,y=(w-tw)//2,(h-th)//2
        self.rect=x,y,tw,th
        self.photo=ImageTk.PhotoImage(frame.resize((tw,th),Image.Resampling.LANCZOS),master=self.root)
        canvas.create_image(x,y,anchor='nw',image=self.photo)
        if preview_only:return
        if self.target:
            a,b,c,d=self.target;canvas.create_rectangle(x+a*tw/1280,y+b*th/720,x+c*tw/1280,y+d*th/720,outline='#0d85ff',width=2)
        row=self.row()
        if row and 'point' in row:
            a,b=row['point'];cx=x+a*tw/1280;cy=y+b*th/720;color=COLORS[row['method']]
            for width,fill in [(6,'white'),(3,color)]:canvas.create_oval(cx-10,cy-10,cx+10,cy+10,outline=fill,width=width)
            canvas.create_oval(cx-2,cy-2,cx+2,cy+2,fill=color,outline=color)
            vote={'correct':'Đúng','wrong':'Sai'}.get(row.get('vote'),'Chưa chấm')
            dist=(' · '+('trong' if row['inside'] else 'ngoài')+f" khung · lệch {row['error_px']:.1f} px") if 'inside' in row else ''
            self.detail.set(f'{row["method"]}  ({a:g}, {b:g}) · {vote}'+dist)
        elif row:self.detail.set('Không có tọa độ để chấm. Không bấm thật.')

    def export(self):
        if not self.records:self.status.set('Chưa có kết quả để xuất.');return
        path=filedialog.asksaveasfilename(parent=self.root,defaultextension='.json',confirmoverwrite=True,
                    initialfile=datetime.now().strftime('MiniSkydive-Real-%Y%m%d-%H%M%S.json'),filetypes=[('JSON','*.json')])
        if not path:return
        try:
            if Path(path).suffix.lower()!='.json':raise ValueError
            write_atomic(Path(path),json.dumps(engine.report(self.records),ensure_ascii=False,indent=2,allow_nan=False)+'\n')
        except (ValueError,OSError):self.status.set('Không lưu được. Chọn nơi cho phép ghi tệp JSON.');return
        self.dirty=False;self.status.set('Đã xuất JSON không mã hóa: số liệu, tọa độ, thời gian và đánh giá. Không kèm ảnh hoặc câu lệnh.')


def show(profile):
    root=tk.Tk();Review(root,profile);root.mainloop()
