"""Read and solve one visible, axis-aligned 9 x 9 Sudoku on the primary display."""
from __future__ import annotations

import asyncio
import ctypes
from ctypes import wintypes
from functools import lru_cache
import time

import numpy as np
from PIL import Image, ImageFont


class BoardError(ValueError):
    pass


def solve(cells):
    """Return the only solution, rejecting contradictions and ambiguity."""
    if len(cells) != 81 or any(not 0 <= n <= 9 for n in cells):
        raise BoardError("Cần đủ 81 ô Sudoku.")
    board = list(cells)
    used = [0] * 27
    groups = [(i//9, 9+i%9, 18+i//27*3+i%9//3) for i in range(81)]
    for i, n in enumerate(board):
        if n:
            for g in groups[i]:
                if used[g] & 1 << n:
                    raise BoardError("Có số trùng ở hàng, cột hoặc khối. Chưa nhập số.")
                used[g] |= 1 << n
    solutions = []
    deadline = time.monotonic()+1.5

    def search():
        if time.monotonic() > deadline:
            raise BoardError("Chưa xác minh được nghiệm duy nhất.")
        best, mask = -1, 0
        for i, n in enumerate(board):
            if n:
                continue
            r, c, b = groups[i]
            possible = 1022 & ~(used[r] | used[c] | used[b])
            if not possible:
                return
            if best < 0 or possible.bit_count() < mask.bit_count():
                best, mask = i, possible
                if mask.bit_count() == 1:
                    break
        if best < 0:
            solutions.append(tuple(board))
            return
        while mask and len(solutions) < 2:
            bit = mask & -mask
            mask ^= bit
            board[best] = bit.bit_length()-1
            for g in groups[best]:
                used[g] |= bit
            search()
            for g in groups[best]:
                used[g] ^= bit
            board[best] = 0

    search()
    if len(solutions) != 1:
        raise BoardError("Bàn Sudoku vô nghiệm hoặc có nhiều nghiệm. Chưa nhập số.")
    return solutions[0]


def _lines(mask):
    # Ignore solid panels outside the grid.
    # A toolbar or another dark window outside the board may span the same
    # scanlines. Keep thin strokes with light pixels on both sides.
    if min(mask.shape)<180:
        return np.empty(0, dtype=int)
    padded = np.pad(mask, ((5, 5), (0, 0)))
    mask = mask & ~padded[:-10] & ~padded[10:]
    return np.flatnonzero(np.count_nonzero(mask, axis=1) >= 150)


def _axes(lines):
    if not len(lines):
        return []
    groups = np.split(lines, np.where(np.diff(lines)>1)[0]+1)
    centers = np.array([(g[0]+g[-1])/2 for g in groups if len(g) <= 12])
    result = []
    for i, start in enumerate(centers):
        for second in centers[i+1:i+5]:
            pitch = second-start
            if pitch < 20 or pitch > 260:
                continue
            for stop in centers[np.abs(centers-start-9*pitch) <= 19]:
                expected = np.linspace(start, stop, 10)
                delta = np.abs(expected[:, None]-centers)
                if delta.min(axis=1).max() <= 2.6:
                    result.append(centers[delta.argmin(axis=1)])
    return result


def _grid_ok(mask, xs, ys):
    for axis, start, end, sample in ((xs, ys[0], ys[-1], mask), (ys, xs[0], xs[-1], mask.T)):
        section = sample[round(start):round(end)]
        for p in axis:
            j = round(p)
            if section[:, max(0,j-1):j+2].mean(axis=0).max() < .84:
                return False
    return True


def locate(gray):
    found = []
    for dark in (False, True):
        a = 255-gray if dark else gray
        for limit in (222, 242, 155):
            ink = a < limit
            xs = _axes(_lines(ink.T))
            if not xs:
                continue
            for y in _axes(_lines(ink)):
                for x in xs:
                    if abs((y[-1]-y[0])-(x[-1]-x[0])) > 5:
                        continue
                    if not _grid_ok(ink, x, y):
                        continue
                    if any(abs(x[0]-u[0]) < 4 and abs(y[0]-v[0]) < 4 for u,v,_ in found):
                        continue
                    found.append((x,y,dark))
                    if len(found)>1:
                        raise BoardError("Có nhiều bàn Sudoku. Chỉ để một bàn trên màn hình.")
    if not found:
        raise BoardError("Chưa thấy đủ lưới Sudoku 9×9. Phóng to và để trọn bàn trên màn hình chính.")
    return found[0]


def _vector(mask):
    image = Image.fromarray(mask.astype(np.uint8)*255)
    image = image.crop(image.getbbox()).resize((20,30), Image.Resampling.BILINEAR)
    data = np.asarray(image, dtype=np.float32).ravel()
    return data / max(1., float(np.linalg.norm(data)))


@lru_cache(1)
def templates():
    bank = []
    for name in ("arial.ttf","segoeui.ttf","calibri.ttf","tahoma.ttf","verdana.ttf",
                 "arialbd.ttf","seguisb.ttf","times.ttf","bahnschrift.ttf","DejaVuSans.ttf",
                 "/System/Library/Fonts/Supplemental/Arial.ttf"):
        for size in (18, 30, 48):
            try:
                font = ImageFont.truetype(name, size)
            except OSError:
                break
            digits = []
            for n in range(1,10):
                glyph = font.getmask(str(n), mode="L")
                a = np.asarray(glyph, dtype=np.uint8).reshape(glyph.size[::-1])
                digits.append(_vector(a >= 115))
            bank.append(digits)
    if not bank:
        raise BoardError("Thiếu phông nhận dạng số.")
    return np.asarray(bank)


def read(gray, grid):
    xs, ys, dark = grid
    a = 255-gray if dark else gray
    if not _grid_ok(a < 245, xs, ys):
        raise BoardError("Lưới đã di chuyển hoặc bị che.")
    cells = [0]*81
    for i in range(81):
        r, c = divmod(i, 9)
        left,right = map(round, xs[c:c+2])
        top,bottom = map(round, ys[r:r+2])
        pad = max(3,round((right-left)*.09))
        patch = a[top+pad:bottom-pad,left+pad:right-pad]
        bg = int(np.median(patch))
        low = int(patch.min())
        if bg < 90:
            raise BoardError("Bàn bị che hoặc màu nền không rõ.")
        if bg-low < 28:
            continue
        mask = patch < (bg+low)//2
        rows,cols = np.nonzero(mask)
        height = rows.max()-rows.min()+1
        width = cols.max()-cols.min()+1
        if (height < .30*(bottom-top) or width > .74*(right-left)
                or abs((rows.max()+rows.min()+1)/2-patch.shape[0]/2) > .15*(bottom-top)
                or abs((cols.max()+cols.min()+1)/2-patch.shape[1]/2) > .15*(right-left)):
            raise BoardError(f"Ô hàng {r+1}, cột {c+1} có dấu nhỏ hoặc bị che. Hãy tắt ghi chú.")
        scores = np.einsum("ijk,k->ij",templates(),_vector(mask)).max(axis=0)
        best, runner = np.argsort(scores)[-2:][::-1]
        if scores[best] < .83 or scores[best]-scores[runner] < .032:
            raise BoardError(f"Không đọc chắc ô hàng {r+1}, cột {c+1}. Hãy phóng to bàn.")
        cells[i] = int(best)+1
    return tuple(cells)


def center(grid, index):
    x,y,_ = grid
    row,col = divmod(index,9)
    return round((x[col]+x[col+1])/2), round((y[row]+y[row+1])/2)


def _capture(region=None):
    import mss
    from .windows_executor import enable_windows_dpi_awareness
    enable_windows_dpi_awareness()
    with (getattr(mss, "MSS", None) or mss.mss)() as camera:
        monitor = camera.monitors[1]
        if (monitor["left"],monitor["top"]) != (0,0):
            raise BoardError("Chuyển bàn sang màn hình chính.")
        shot = camera.grab(region or monitor)
        rgb = Image.frombytes("RGB", shot.size, shot.raw, "raw", "BGRX")
        return np.asarray(rgb.convert("L"))


def _scan():
    gray = _capture()
    grid = locate(gray)
    cells = read(gray,grid)
    return grid, cells, solve(cells)


def _current(grid):
    xs, ys, dark = grid
    left,top = max(0,int(xs[0])-1), max(0,int(ys[0])-1)
    rect = (left,top,round(xs[-1])+1,round(ys[-1])+1)
    return read(_capture(rect), (xs-left,ys-top,dark))


def _window(x, y):
    user = ctypes.WinDLL("user32")
    user.GetForegroundWindow.restype = user.WindowFromPoint.restype = user.GetAncestor.restype = wintypes.HWND
    user.WindowFromPoint.argtypes = [wintypes.POINT]
    user.GetAncestor.argtypes = [wintypes.HWND,wintypes.UINT]
    root = user.GetAncestor(user.WindowFromPoint(wintypes.POINT(x,y)),2)
    return root, user.GetForegroundWindow()


def _guard(window, point):
    from .windows_executor import check_windows_uipi_target
    if _window(*point) != (window, window):
        raise BoardError("Đã đổi cửa sổ hoặc có lớp che. Đã dừng Sudoku.")
    if any(ctypes.windll.user32.GetAsyncKeyState(k) & 0x8000 for k in (1,2,16,17,18,27,91,92)):
        raise BoardError("Đã dừng do có thao tác chuột hoặc phím điều khiển.")
    ok, reason = check_windows_uipi_target(*point)
    if not ok:
        raise BoardError(reason)


async def play(executor, mode, resume, cancelled):
    from .windows_executor import MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP
    grid, cells, solution = await asyncio.to_thread(_scan)
    todo = [i for i,n in enumerate(cells) if not n]
    if not todo:
        return "Bàn Sudoku đã hoàn thành và hợp lệ."
    if mode == "hint":
        i = todo[0]
        return f"Hàng {i//9+1}, cột {i%9+1} điền {solution[i]}. Bàn có một nghiệm duy nhất."
    window, foreground = _window(*center(grid,40))
    if not window:
        raise BoardError("Không xác định được cửa sổ Sudoku.")
    # Allow the command bar to restore focus, without activating other apps.
    for _ in range(30):
        if window == foreground:
            break
        await asyncio.sleep(.1)
        _,foreground = _window(*center(grid,40))
    if mode == "step":
        todo = todo[:1]

    async def checkpoint():
        await resume.wait()
        if cancelled.is_set():
            raise asyncio.CancelledError

    checked_at = 0.
    for index in todo:
        point = center(grid,index)
        await checkpoint()
        # The previous confirmation already checked all 81 cells, including
        # this one. Require a fresh read after a pause or scheduling delay.
        if time.monotonic()-checked_at > .045 and await asyncio.to_thread(_current,grid) != cells:
            raise BoardError("Bàn đã thay đổi. Đã dừng trước khi chọn ô.")
        if not resume.is_set():
            raise BoardError("Đã tạm ngừng. Hãy yêu cầu giải Sudoku tiếp.")
        await checkpoint()
        _guard(window,point)
        executor._move_abs(*point)
        await asyncio.sleep(.008)
        if not resume.is_set() or cancelled.is_set():
            raise BoardError("Đã dừng trước khi chọn ô.")
        _guard(window, point)
        pointer = wintypes.POINT()
        if not ctypes.windll.user32.GetCursorPos(ctypes.byref(pointer)) or max(
                abs(pointer.x-point[0]),abs(pointer.y-point[1])) > 2:
            raise BoardError("Con trỏ đã di chuyển. Đã dừng Sudoku.")
        executor._send_inputs([executor._mouse_input(MOUSEEVENTF_LEFTDOWN),
                               executor._mouse_input(MOUSEEVENTF_LEFTUP)])
        await asyncio.sleep(.022)
        await checkpoint()
        if await asyncio.to_thread(_current,grid) != cells:
            raise BoardError("Bàn đã thay đổi khi chọn ô. Chưa gửi phím số.")
        if not resume.is_set() or cancelled.is_set():
            raise BoardError("Đã dừng trước khi gửi phím số.")
        _guard(window,point)
        user = ctypes.windll.user32
        thread = user.GetWindowThreadProcessId(wintypes.HWND(window), None)
        # Telex may consume the number row as IME input. Never toggle NumLock.
        telex = user.GetKeyboardLayout(thread) & 0xffff == 0x042a
        if telex and not (user.GetKeyState(0x90) & 1):
            keys = executor._unicode_inputs(str(solution[index]))
        else:
            key = (0x60 if telex else 0x30)+solution[index]
            keys = [executor._vk_input(key),executor._vk_input(key,up=True)]
        executor._send_inputs(keys)
        expected = cells[:index]+(solution[index],)+cells[index+1:]
        for delay in (.024,.045,.09,.18,.3):
            await asyncio.sleep(delay)
            _guard(window,point)
            try:
                actual = await asyncio.to_thread(_current,grid)
            except BoardError:
                continue
            if actual == expected:
                cells = actual
                checked_at = time.monotonic()
                break
            if actual != cells:
                raise BoardError("Kết quả trên màn hình khác dự kiến. Đã dừng.")
        else:
            raise BoardError(f"Chưa xác minh được hàng {index//9+1}, cột {index%9+1}. Đã dừng, không nhập lại.")
    return f"Đã điền và kiểm tra {len(todo)} ô Sudoku."
