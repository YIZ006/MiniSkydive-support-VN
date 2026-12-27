"""One explicitly authorized primary-display snapshot. No retained pixels or points."""
from __future__ import annotations

import io
from PIL import Image, ImageDraw, ImageTk

from . import windows_calibration_grid as grid, windows_shell_vision as shell


def _snapshot(bounds, choice):
    frame = grid.capture_monitor_frame(bounds, choice['edge'], choice['quality'])
    with Image.open(io.BytesIO(frame.jpeg_bytes)) as raw:
        picture = raw.convert('RGB')
    found = shell.detect(picture, mode=choice['mode'])
    draw = ImageDraw.Draw(picture)
    radius = max(4, round(max(picture.size)/230))
    for group, color in (('desktop','#41ffaf'), ('apps','#ffdf24'), ('tray','#40bcff')):
        for x,y in found[group]:
            draw.ellipse((x-radius,y-radius,x+radius,y+radius), fill=color, outline='black', width=2)
    return picture, sum(len(found[key]) for key in ('desktop','apps','tray'))


def show(wizard, choice, reviewed):
    from .windows_calibration import display
    root, tk = wizard.root, wizard.tk
    expected = wizard.spec['display']
    wizard.page('Đang nhận diện', 'Đang xử lý một ảnh trong RAM…', .43)
    root.withdraw()

    def done(result):
        root.deiconify()
        if not result or display() != expected:
            return reviewed(None)
        picture, count = result
        # A separate large preview avoids compressing 4K screenshots into the wizard.
        root.update_idletasks()
        top = tk.Toplevel(root)
        top.title('MiniSkydive · Xem trên màn hình chính')
        top.transient(root)
        picture.thumbnail((max(300, root.winfo_screenwidth()-100), max(200, root.winfo_screenheight()-220)))
        photo = ImageTk.PhotoImage(picture, master=top)
        label = tk.Label(top, image=photo)
        label.image = photo
        label.pack()
        tk.Label(top, text=f'{count} điểm · Xanh lá: Desktop · Vàng: ứng dụng · Xanh dương: khay. Kiểm tra cả điểm thiếu.').pack()
        def finish(answer):
            label.image = None
            top.destroy()
            reviewed(answer)
        top.protocol('WM_DELETE_WINDOW', lambda: finish(None))
        top.bind('<Escape>', lambda event: finish(None))
        wizard.button(top,'Bỏ ảnh',lambda: finish(None)).pack(side='left')
        wizard.button(top,'Sai hoặc thiếu',lambda: finish(False)).pack(side='left')
        if count:
            wizard.button(top,'Các điểm đều đúng',lambda: finish(True),True).pack(side='right')
        top.wait_visibility()
        top.grab_set()
        top.focus_set()

    def take():
        if display() != expected:
            return done(None)
        wizard.worker(lambda: _snapshot(tuple(expected[:4]), choice), done)
    wizard.pending = root.after(4000, take)
