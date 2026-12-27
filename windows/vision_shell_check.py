"""Portable local review of screenshots from other machines. Never open the assistant."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from time import perf_counter

from PIL import Image, ImageOps, ImageTk
from skydive_agent.windows_shell_vision import detect

GROUPS = {'desktop':'Desktop', 'apps':'Ứng dụng', 'tray':'Khay hệ thống'}
COLORS = {'desktop':'#30f5b2', 'apps':'#ffda38', 'tray':'#53caff'}
EDGES = {None:'không thấy', 'left':'trái', 'right':'phải', 'top':'trên', 'bottom':'dưới'}


def load(path):
    if Path(path).stat().st_size > 40*1024*1024:
        raise ValueError('size')
    with Image.open(path,formats=('PNG','JPEG','BMP','WEBP')) as source:
        if (min(source.size)<240 or max(source.size)>10000 or source.width*source.height>16_000_000
                or getattr(source,'is_animated',False)):
            raise ValueError('size')
        oriented = ImageOps.exif_transpose(source)
        if 'A' in oriented.getbands() or 'transparency' in oriented.info:
            rgba = oriented.convert('RGBA')
            image = Image.new('RGB', rgba.size, 'white')
            image.paste(rgba, mask=rgba.getchannel('A'))
        else:
            image = oriented.convert('RGB')
        image.info.clear()
    return image


def measurements(image):
    start=perf_counter()
    result=detect(image)
    return {'schema':'miniskydive.shell/1','source':'manual_image','elapsed_ms':round(1000*(perf_counter()-start),2),
            'detected':result, 'rejected':[], 'missing':[], 'reviewed':False}


def save(path,report):
    path=Path(path)
    if path.suffix.lower()!='.json':
        raise ValueError('extension')
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
            tmp=Path(f.name)
            f.write((json.dumps(report,indent=2,allow_nan=False)+'\n').encode('utf8'))
        os.replace(tmp,path)
    finally:
        if tmp:tmp.unlink(missing_ok=True)


class Review:
    def __init__(self,root):
        self.root=root
        self.picture=None
        self.data=None
        self.history=[]
        self.dirty=False
        self.native=tk.BooleanVar(root,False)
        self.reviewed=tk.BooleanVar(root,False)
        self.mode=tk.StringVar(root,'reject')
        self.status=tk.StringVar(root,'Chọn ảnh chụp một màn hình, giữ nguyên kích thước. Không cần khóa AI.')
        root.title('MiniSkydive   /   Desktop & Taskbar   ·   Thử ngoại tuyến')
        root.geometry(f'{min(1240,root.winfo_screenwidth()-44)}x{min(820,root.winfo_screenheight()-95)}')
        root.minsize(680,430)
        tools=ttk.Frame(root,padding=(10,8));tools.pack(fill='x')
        ttk.Button(tools,text='Mở ảnh…',command=self.open).pack(side='left')
        ttk.Checkbutton(tools,text='Xem 1:1',variable=self.native,command=self.render).pack(side='left',padx=12)
        ttk.Button(tools,text='Hoàn tác',command=self.undo).pack(side='left')
        ttk.Button(tools,text='Xuất JSON',command=self.export).pack(side='right')
        ttk.Checkbutton(tools,text='Đã kiểm tra toàn ảnh',variable=self.reviewed,command=self.review).pack(side='right',padx=10)
        options=ttk.Frame(root,padding=(10,0,10,8));options.pack(fill='x')
        for name,label in [('reject','Đánh dấu điểm sai'),*[(k,'Bổ sung: '+s) for k,s in GROUPS.items()]]:
            ttk.Radiobutton(options,text=label,variable=self.mode,value=name).pack(side='left',padx=5)
        footer=ttk.Frame(root,padding=(10,6));footer.pack(side='bottom',fill='x')
        ttk.Label(footer,textvariable=self.status,wraplength=1030).pack(anchor='w')
        ttk.Label(footer,text='Chỉ chấm trên ảnh. Xanh lá: desktop · vàng: ứng dụng · xanh dương: khay · đỏ: sai · trắng: bổ sung.',wraplength=990).pack(anchor='w')
        area=ttk.Frame(root);area.pack(fill='both',expand=True);area.rowconfigure(0,weight=1);area.columnconfigure(0,weight=1)
        self.canvas=tk.Canvas(area,bg='#172435',bd=0,highlightthickness=0,cursor='crosshair')
        x=ttk.Scrollbar(area,orient='horizontal',command=self.canvas.xview)
        y=ttk.Scrollbar(area,orient='vertical',command=self.canvas.yview)
        self.canvas.configure(xscrollcommand=x.set,yscrollcommand=y.set)
        self.canvas.grid(row=0,column=0,sticky='nsew');x.grid(row=1,column=0,sticky='ew');y.grid(row=0,column=1,sticky='ns')
        self.canvas.bind('<Configure>',lambda e:self.render())
        self.canvas.bind('<Button-1>',self.edit)
        root.protocol('WM_DELETE_WINDOW',self.close)

    def discard(self):
        return not self.dirty or messagebox.askokcancel('Chưa xuất','Bỏ phần đánh giá chưa xuất?',default='cancel',parent=self.root)

    def open(self):
        if not self.discard():return
        path=filedialog.askopenfilename(parent=self.root,filetypes=[('Ảnh tĩnh','*.png *.jpg *.jpeg *.webp *.bmp')])
        if not path:return
        try:
            picture=load(path); data=measurements(picture)
        except (ValueError,OSError,Image.DecompressionBombError,MemoryError):
            messagebox.showerror('Không đọc được ảnh','Dùng ảnh tĩnh, mỗi cạnh 240–10.000 px, tối đa 16 triệu pixel và 40 MiB.',parent=self.root);return
        self.picture,self.data=picture,data
        self.reviewed.set(False);self.dirty=False;self.history.clear();self.native.set(False);self.mode.set('reject')
        self.canvas.xview_moveto(0);self.canvas.yview_moveto(0);self.render()

    def review(self):
        if self.data is not None:
            self.data['reviewed']=self.reviewed.get();self.dirty=True

    def render(self):
        c=self.canvas;c.delete('all');w,h=c.winfo_width(),c.winfo_height()
        if min(w,h)<2:return
        if self.picture is None:
            c.create_text(w/2,h/2,text='Mở ảnh desktop hoặc ứng dụng có thanh tác vụ\nẢnh chỉ được xử lý trên máy, không gửi mạng.',
                          fill='white',font=('Segoe UI',14),justify='center');return
        sw,sh=self.picture.size;ratio=1 if self.native.get() else min(w/sw,h/sh,1)
        iw,ih=max(1,round(sw*ratio)),max(1,round(sh*ratio));self.sx,self.sy=iw/sw,ih/sh
        self.ox,self.oy=max(0,(w-iw)//2),max(0,(h-ih)//2)
        self.photo=ImageTk.PhotoImage(self.picture.resize((iw,ih),Image.Resampling.LANCZOS),master=self.root)
        c.configure(scrollregion=(0,0,max(w,iw),max(h,ih)))
        c.create_image(self.ox,self.oy,anchor='nw',image=self.photo);self.points()

    def points(self):
        c=self.canvas;c.delete('point');d=self.data;raw=d['detected']
        def mark(point,color):
            x,y=self.ox+point[0]*self.sx,self.oy+point[1]*self.sy
            c.create_oval(x-5,y-5,x+5,y+5,fill=color,outline='#101010',width=2,tags='point')
        for group in GROUPS:
            for i,pt in enumerate(raw[group]):
                mark(pt,'#ff4038' if [group,i] in d['rejected'] else COLORS[group])
        for group,pt in d['missing']:mark(pt,'white')
        counts='  ·  '.join(f'{GROUPS[k]}: {len(raw[k])}' for k in GROUPS)
        self.status.set(f"{counts}  ·  Taskbar: {EDGES[raw['edge']]}  ·  Sai: {len(d['rejected'])}  ·  Bổ sung: {len(d['missing'])}")

    def edit(self,event):
        if not self.data:return
        c=self.canvas;x=(c.canvasx(event.x)-self.ox)/self.sx;y=(c.canvasy(event.y)-self.oy)/self.sy
        if not (0<=x<self.picture.width and 0<=y<self.picture.height):return
        choice=self.mode.get();d=self.data
        if choice=='reject':
            candidates=[(((x-u)*self.sx)**2+((y-v)*self.sy)**2,k,i) for k in GROUPS for i,(u,v) in enumerate(d['detected'][k])]
            if not candidates or min(candidates)[0]>13**2:
                self.status.set('Bấm sát một chấm có màu, hoặc chọn Bổ sung để đánh dấu vị trí bị bỏ sót.');return
            _,k,i=min(candidates);item=[k,i];key='rejected'
        else:
            item=[choice,[int(x),int(y)]];key='missing'
        remove=item in d[key]
        if remove:d[key].remove(item)
        else:d[key].append(item)
        self.history.append((key,item,remove));self.reviewed.set(False);self.review();self.points()

    def undo(self):
        if self.history:
            key,item,remove=self.history.pop();items=self.data[key]
            if remove:items.append(item)
            else:items.remove(item)
            self.reviewed.set(False);self.review();self.points()

    def export(self):
        if not self.data:return
        from datetime import datetime
        path=filedialog.asksaveasfilename(parent=self.root,defaultextension='.json',filetypes=[('JSON','*.json')],
             initialfile=datetime.now().strftime('MiniSkydive-Shell-%Y%m%d-%H%M%S.json'),confirmoverwrite=True)
        if path:
            try:save(path,self.data)
            except (OSError,ValueError):
                messagebox.showerror('Không thể lưu','Chọn tệp JSON trong thư mục có quyền ghi.',parent=self.root);return
            self.dirty=False;self.status.set('Đã lưu hình học và đánh giá cho ảnh này. JSON không chứa ảnh, tên tệp hay tên máy.')

    def close(self):
        if self.discard():self.root.destroy()


if __name__=='__main__':
    if sys.argv[1:]==['--check']:
        if detect(Image.new('RGB',(640,480)))['pitch'] is not None:
            sys.exit(1)
    else:
        if sys.platform=='win32':
            import ctypes
            ctypes.windll.user32.SetProcessDPIAware()
        window=tk.Tk();Review(window);window.mainloop()
