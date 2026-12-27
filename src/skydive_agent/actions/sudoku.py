"""Read and solve one visible, axis-aligned 9 x 9 Sudoku on the primary display."""
from __future__ import annotations

import asyncio
import ctypes
from ctypes import wintypes
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .sudoku_logic import BoardError, Uncertain, plan, solve


def _lines(mask):
    # Ignore solid panels outside the grid.
    # A toolbar or another dark window outside the board may span the same
    # scanlines. Keep thin strokes with light pixels on both sides.
    if min(mask.shape)<180:
        return np.empty(0, dtype=int)
    padded = np.pad(mask, ((5, 5), (0, 0)))
    mask = mask & ~padded[:-10] & ~padded[10:]
    return np.flatnonzero(np.count_nonzero(mask, axis=1) >= 150)


def _strokes(gray):
    # A highlighted row may be darker than the thin separators elsewhere.
    # Require local contrast on BOTH sides so panel edges don't count.
    padded = np.pad(gray, ((5, 5), (0, 0)), constant_values=255)
    sides = np.minimum(padded[:-10], padded[10:])
    level = gray.astype(np.int16)
    # A pale line between a blue selection and white background can be
    # brighter than the blue yet still distinct from both adjacent pixels.
    transition = ((gray > 180) & (sides > 180) &
                  (np.abs(padded[4:-6]-level) >= 3) &
                  (np.abs(padded[6:-4]-level) >= 3))
    stroke = (gray < 245) & ((sides >= level + 6) | transition)
    continuous = stroke[:, :-2] & stroke[:, 1:-1] & stroke[:, 2:]
    return np.flatnonzero(np.count_nonzero(continuous, axis=1) >= 130)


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
                    measured = centers[delta.argmin(axis=1)]
                    # Selection shading and JPEG ringing may move one peak
                    # onto an adjacent pixel. Use the pitch for outliers
                    # only, and still require a continuous line in _grid_ok.
                    result.append(np.where(abs(measured-expected) > 1, expected, measured))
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
        for limit in (222, 242, 155, None):
            ink = a < (limit or 245)
            xs = _axes(_lines(ink.T)) if limit else _axes(_strokes(a.T))
            if not xs:
                continue
            ys = _axes(_lines(ink)) if limit else _axes(_strokes(a))
            for y in ys:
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


def _open_digit(patch, bg, low):
    # A 3 or 5 has no enclosed counter, unlike 6, 8 or 9. Include faint
    # edges to avoid treating a barely connected loop as open.
    mask = patch < bg - (bg-low)*.3
    image = Image.fromarray(np.pad(mask.astype(np.uint8), 1)).copy()
    ImageDraw.floodfill(image, (0, 0), 2)
    return 0 not in np.asarray(image)


@lru_cache(maxsize=512)
def _digit_scores(shape, pixels):
    # Cache only the binary glyph, independent of its screen coordinates.
    mask = np.frombuffer(pixels, dtype=np.bool_).reshape(shape)
    return np.einsum("ijk,k->ij", templates(), _vector(mask)).max(axis=0)


def _read_digit(tile, r, c):
    height_px, width_px = tile.shape
    pad = max(3,round(width_px*.09))
    patch = tile[pad:-pad,pad:-pad]
    bg = int(np.median(patch))
    low = int(patch.min())
    if bg < 90:
        raise BoardError("Bàn bị che hoặc màu nền không rõ.")
    if bg-low < 28:
        if np.count_nonzero(patch.astype(np.int16) < bg-12) >= max(6, patch.size*.012):
            raise Uncertain(f"Nét quá mờ ở hàng {r+1}, cột {c+1}.")
        return 0
    mask = patch < (bg+low)//2
    rows,cols = np.nonzero(mask)
    height = rows.max()-rows.min()+1
    width = cols.max()-cols.min()+1
    if (height < .30*height_px or width > .74*width_px
            or abs((rows.max()+rows.min()+1)/2-patch.shape[0]/2) > .15*height_px
            or abs((cols.max()+cols.min()+1)/2-patch.shape[1]/2) > .15*width_px):
        raise BoardError(f"Ô hàng {r+1}, cột {c+1} có dấu nhỏ hoặc bị che. Hãy tắt ghi chú.")
    scores = _digit_scores(mask.shape,mask.tobytes())
    best, runner = np.argsort(scores)[-2:][::-1]
    if (best+1 in (3,5) and runner+1 in (6,8,9)
            and .012 <= scores[best]-scores[runner] < .032
            and _open_digit(patch, bg, low)):
        scores = scores.copy()
        scores[[5,7,8]] = 0
        runner = np.argsort(scores)[-2]
    if scores[best] < .83 or scores[best]-scores[runner] < .032:
        raise BoardError(f"Không đọc chắc ô hàng {r+1}, cột {c+1}. Hãy phóng to bàn.")
    return int(best)+1


def read(gray, grid):
    try:
        return _read_board(gray, grid)
    except BoardError as exc:
        raise Uncertain(f"{exc} Bạn kiểm tra lại rồi yêu cầu đọc lại được không?") from exc


def _read_board(gray, grid):
    xs, ys, dark = grid
    a = 255-gray if dark else gray
    if (xs[0] < 0 or ys[0] < 0 or xs[-1] >= a.shape[1] or ys[-1] >= a.shape[0]
            or not _grid_ok(a < 245, xs, ys)):
        raise BoardError("Lưới đã di chuyển hoặc bị che.")
    cells = [0]*81
    for i in range(81):
        r, c = divmod(i, 9)
        left,right = map(round, xs[c:c+2])
        top,bottom = map(round, ys[r:r+2])
        cells[i] = _read_digit(a[top:bottom,left:right], r, c)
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
    try:
        grid = locate(gray)
    except BoardError as exc:
        raise Uncertain(f"{exc} Bạn có thể để rõ một bàn Classic 9×9 rồi thử lại không?") from exc
    cells = read(gray,grid)
    solution, moves = plan(cells)
    return grid, cells, solution, moves


def _selection_matches(gray, grid, index):
    # On the web keypad layout the active empty square has a stronger tint
    # than its peers. Reject a lost click even if the numbers didn't change.
    xs, ys, _ = grid
    r,c = divmod(index,9)
    def shade(row, col):
        t,b = map(round,ys[row:row+2])
        l,h = map(round,xs[col:col+2])
        return float(np.median(gray[t+4:b-4,l+4:h-4]))

    selected = shade(r,c)
    return (selected+8 < np.median([shade(r,j) for j in range(9)]) and
            selected+8 < np.median([shade(j,c) for j in range(9)]))


def _current(grid, selected=None):
    xs, ys, dark = grid
    left,top = max(0,int(xs[0])-1), max(0,int(ys[0])-1)
    rect = (left,top,round(xs[-1])+1,round(ys[-1])+1)
    image = _capture(rect)
    local = xs-left,ys-top,dark
    cells = read(image,local)
    if selected is not None and not _selection_matches(image,local,selected):
        raise Uncertain("Chưa thấy ô cần điền được chọn. Bạn kiểm tra lại bàn được không?")
    return cells


def _last_digit(grid, index):
    xs, ys, dark = grid
    row, col = divmod(index, 9)
    rect = tuple(map(round, (xs[col],ys[row],xs[col+1],ys[row+1])))
    tile = _capture(rect)
    return _read_digit(255-tile if dark else tile, row, col)


def _input_stamp():
    """Windows updates this timestamp for both our inputs and physical input."""
    class LastInput(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]
    info = LastInput(ctypes.sizeof(LastInput), 0)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        raise BoardError("Không kiểm tra được thao tác người dùng.")
    return info.dwTime


def _pointer_at(point):
    pointer = wintypes.POINT()
    return ctypes.windll.user32.GetCursorPos(ctypes.byref(pointer)) and max(
        abs(pointer.x-point[0]),abs(pointer.y-point[1])) <= 2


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
    if any(ctypes.windll.user32.GetAsyncKeyState(k) & 0x8000 for k in (1,2,4,5,6,16,17,18,27,91,92)):
        raise BoardError("Đã dừng do có thao tác chuột hoặc phím điều khiển.")
    ok, reason = check_windows_uipi_target(*point)
    if not ok:
        raise BoardError(reason)


def _completes_unit(board, index):
    row, col = divmod(index, 9)
    corner = (row//3)*27 + (col//3)*3
    return (all(board[row*9:row*9+9]) or all(board[col::9]) or
            all(board[corner+9*r+c] for r in range(3) for c in range(3)))


def _button_matches(patch, digit):
    bg = int(np.median(patch))
    low = int(patch.min())
    if not 175 <= bg <= 248 or bg-low < 60:
        return False
    mask = patch < (bg+low)//2
    rows, cols = np.nonzero(mask)
    h, w = patch.shape
    if (not .36*h <= np.ptp(rows)+1 <= .85*h or np.ptp(cols)+1 > .56*w
            or abs(rows.max()+rows.min()+1-h) > h*.18
            or abs(cols.max()+cols.min()+1-w) > w*.18):
        return False
    scores = np.einsum("ijk,k->ij", templates(), _vector(mask)).max(axis=0)
    best, runner = np.argsort(scores)[-2:][::-1]
    return best+1 == digit and scores[best] >= .81 and scores[best]-scores[runner] >= .025


def _keypad(gray, grid, cells):
    """Recognize the optional 3x3 web keypad. Never infer a click from layout alone."""
    xs, ys, dark = grid
    side = ys[-1]-ys[0]
    x, y = round(xs[-1]), round(ys[-1]-.72*side)
    region = gray[y:round(ys[-1]-.13*side), x:x+round(.8*side)]
    if dark or region.shape[1] < .77*side:
        return None

    def spans(axis, size):
        ink = np.flatnonzero((region < 249).mean(axis=axis) > .65)
        return [(int(g[0]),int(g[-1])+1) for g in np.split(ink,np.where(np.diff(ink)>1)[0]+1)
                if abs(len(g)/side-size) < .035]

    rows, cols = spans(1,.17), spans(0,.23)
    if len(rows) != 3 or len(cols) != 3:
        return None
    pad = round(.017*side)
    buttons = {}
    for digit in range(1,10):
        if cells.count(digit) == 9:
            continue
        r,c = divmod(digit-1,3)
        t,b = rows[r]
        left,right = cols[c]
        rect = x+left+pad, y+t+pad, x+right-pad, y+b-pad
        if not _button_matches(gray[rect[1]:rect[3],rect[0]:rect[2]], digit):
            return None
        buttons[digit] = rect
    return buttons


def _park_point(grid, point, window):
    # Some desktop pointer overlays (and their shadows) are captured by MSS.
    # Move only within the same window, without clicking anything else.
    x, y, _ = grid
    px, py = point
    spots = [(round(x[0])-72,py), (round(x[-1])+72, round(y[0])+10),
             (px,round(y[0])-72), (px,round(y[-1])+72)]
    for pos in sorted(spots, key=lambda p: abs(p[0]-px)+abs(p[1]-py)):
        if _window(*pos) == (window, window):
            return pos
    return None


def _send_digit(executor, window, digit):
    user = ctypes.windll.user32
    thread = user.GetWindowThreadProcessId(wintypes.HWND(window), None)
    telex = user.GetKeyboardLayout(thread) & 0xffff == 0x042a
    if telex and not (user.GetKeyState(0x90) & 1):
        keys = executor._unicode_inputs(str(digit))
    else:
        key = (0x60 if telex else 0x30)+digit
        keys = [executor._vk_input(key),executor._vk_input(key,up=True)]
    executor._send_inputs(keys)


async def play(executor, mode, resume, cancelled):
    from .windows_executor import MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP
    if mode not in ("hint", "step", "solve"):
        raise BoardError("Bạn muốn gợi ý, điền một ô hay giải cả bàn Sudoku?")
    if cancelled.is_set():
        raise asyncio.CancelledError
    grid, cells, solution, moves = await asyncio.to_thread(_scan)
    todo = [m.index for m in moves]
    if not todo:
        return "Bàn Sudoku đã hoàn thành và hợp lệ."
    if mode == "hint":
        return moves[0].hint()
    window, foreground = _window(*center(grid,40))
    if not window:
        raise BoardError("Không xác định được cửa sổ Sudoku.")
    # Allow the command bar to restore focus, without activating other apps.
    for _ in range(30):
        if cancelled.is_set():
            raise asyncio.CancelledError
        if window == foreground:
            break
        await asyncio.sleep(.1)
        _,foreground = _window(*center(grid,40))
    if mode == "step":
        todo = todo[:1]

    if window != foreground:
        raise BoardError("Đã đổi cửa sổ. Đã dừng Sudoku.")
    stamp = None
    pointer_pos = None

    def check_input():
        if cancelled.is_set():
            raise asyncio.CancelledError
        if not resume.is_set():
            raise BoardError("Đã tạm ngừng. Hãy yêu cầu giải Sudoku tiếp.")
        if stamp is not None and (_input_stamp() != stamp or
                                  (pointer_pos and not _pointer_at(pointer_pos))):
            raise BoardError("Có thao tác mới của người dùng. Đã dừng Sudoku.")

    separate = getattr(executor, "separate_mouse", False) is True

    def move(point):
        nonlocal stamp, pointer_pos
        check_input()
        _guard(window,point)
        executor._move_abs(*point)
        pointer_pos = point
        stamp = _input_stamp()

    async def click(point):
        nonlocal stamp
        if separate:
            check_input()
            _guard(window, point)
            executor._window_mouse("click", point, {})
            await asyncio.sleep(.008)
            check_input()
            return
        move(point)
        await asyncio.sleep(.008)
        check_input()
        _guard(window, point)
        executor._send_inputs([executor._mouse_input(MOUSEEVENTF_LEFTDOWN),
                               executor._mouse_input(MOUSEEVENTF_LEFTUP)])
        stamp = _input_stamp()

    buttons = None
    park = False
    for index in todo:
        point = center(grid,index)
        check_input()
        if cells[index] or await asyncio.to_thread(_current,grid) != cells:
            raise BoardError("Bàn đã thay đổi. Đã dừng trước khi chọn ô.")
        if index == todo[0]:
            _guard(window,point)
            stamp = _input_stamp()
            frame = await asyncio.to_thread(_capture)
            if await asyncio.to_thread(read,frame,grid) != cells:
                raise BoardError("Bàn đã thay đổi khi kiểm tra phím số.")
            buttons = _keypad(frame, grid, cells)
            park = bool(buttons)
        await click(point)
        parked = False

        def clear_pointer():
            nonlocal park, parked
            if separate or parked or cancelled.is_set() or not resume.is_set():
                return False
            _guard(window, point)
            pos = _park_point(grid, point, window)
            if not pos:
                return False
            move(pos)
            parked = park = True
            return True

        if park:
            clear_pointer()
        await asyncio.sleep(.022)
        check_input()
        # A second box animation can start after the previous digit has
        # already been verified. Re-read only, never re-click the cell.
        for attempt in range(7):
            try:
                selected = await asyncio.to_thread(_current,grid,index if buttons or separate else None)
                break
            except BoardError:
                if attempt == 6 or (not clear_pointer() and not parked and not buttons):
                    raise
                await asyncio.sleep(.12 if not attempt else .24)
                check_input()
                _guard(window,point)
        if selected != cells:
            raise BoardError("Bàn đã thay đổi khi chọn ô. Chưa gửi phím số.")
        check_input()
        _guard(window,point)
        digit = solution[index]
        if buttons:
            rect = buttons[digit]
            if not _button_matches(await asyncio.to_thread(_capture,rect),digit):
                raise BoardError("Phím số trên màn hình đã thay đổi. Đã dừng Sudoku.")
            _guard(window,point)
            l,t,r,b = rect
            await click(((l+r)//2,(t+b)//2))
            parked = False
            clear_pointer()
        else:
            _send_digit(executor,window,digit)
            stamp = _input_stamp()
        expected = cells[:index]+(digit,)+cells[index+1:]
        if buttons and expected == solution:
            # The other 80 cells matched immediately before this click.
            # Sample the last tile before the victory animation hides it.
            for delay in (.008,.012,.02,.03,.05,.08):
                await asyncio.sleep(delay)
                check_input()
                _guard(window,point)
                try:
                    last = await asyncio.to_thread(_last_digit,grid,index)
                except BoardError:
                    continue
                if last == digit:
                    return f"Đã điền và kiểm tra {len(todo)} ô Sudoku. Bàn đã đủ 81 số."
                if last:
                    raise BoardError("Số cuối trên màn hình khác dự kiến. Đã dừng.")
        # The site flips completed rows, columns and boxes after first
        # showing the new digit. Don't click the next cell mid-animation.
        delays = (.024,.045,.09,.18,.3)
        animating = buttons and 0 in expected and _completes_unit(expected, index)
        if animating:
            delays = (.7,.18,.24,.25,.3,.4,.45)
        for delay in delays:
            await asyncio.sleep(delay)
            check_input()
            _guard(window,point)
            try:
                actual = await asyncio.to_thread(_current,grid)
            except BoardError:
                clear_pointer()
                continue
            if actual == expected:
                cells = actual
                break
            if actual != cells:
                if animating and all(value in (0, want) for value,want in zip(actual,expected)):
                    continue  # fading digits, wait without sending any more input
                raise BoardError("Kết quả trên màn hình khác dự kiến. Đã dừng.")
        else:
            if expected == solution:
                raise BoardError("Đã gửi số cuối nhưng chưa đọc lại được bàn. Hãy xem kết quả trên trang.")
            raise BoardError(f"Chưa xác minh được hàng {index//9+1}, cột {index%9+1}. Đã dừng, không nhập lại.")
    return f"Đã điền và kiểm tra {len(todo)} ô Sudoku."
