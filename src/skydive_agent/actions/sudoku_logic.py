"""Classic Sudoku rules. No screen access or input side effects."""
from __future__ import annotations

from dataclasses import dataclass
from numbers import Integral
import time
import unicodedata


class BoardError(ValueError):
    """No further input is permitted after any board error."""


class Contradiction(BoardError):
    pass


class Impossible(BoardError):
    pass


class Ambiguous(BoardError):
    pass


class Uncertain(BoardError):
    pass


UNITS = (
    tuple(tuple(9*r+c for c in range(9)) for r in range(9))
    + tuple(tuple(9*r+c for r in range(9)) for c in range(9))
    + tuple(tuple(9*(r+i)+c+j for i in range(3) for j in range(3))
            for r in (0,3,6) for c in (0,3,6))
)
GROUPS = tuple((i//9, 9+i%9, 18+i//27*3+i%9//3) for i in range(81))
ALL = 0b1111111110


def normalize(cells):
    """Accept a flat vector, nine rows, or digits with '.' and '0' as blanks."""
    def row(seq):
        if isinstance(seq, str):
            return list("".join(unicodedata.normalize("NFKC", seq).split()))
        try:
            return list(seq)
        except TypeError as exc:
            raise BoardError("Cần lưới Sudoku 9×9.") from exc

    values = row(cells)
    if len(values) == 9:
        rows = [row(line) for line in values]
        if any(len(line) != 9 for line in rows):
            raise BoardError("Mỗi hàng cần 9 ô.")
        values = sum(rows, [])
    if len(values) != 81:
        raise BoardError("Cần đủ 81 ô Sudoku.")
    result = []
    for v in values:
        if isinstance(v, str) and len(v) == 1 and v in "0123456789.":
            v = 0 if v == "." else int(v)
        if isinstance(v, bool) or not isinstance(v, Integral) or not 0 <= v <= 9:
            raise BoardError("Mỗi ô chỉ nhận số 1–9 hoặc dấu chấm, số 0 cho ô trống.")
        result.append(int(v))
    return tuple(result)


def _unit_name(group):
    return f"{('hàng', 'cột', 'khối')[group//9]} {group%9+1}"


def _used(cells):
    used = [0]*27
    for i, n in enumerate(cells):
        if n:
            for g in GROUPS[i]:
                if used[g] & (1 << n):
                    raise Contradiction(f"Trùng số {n} ở {_unit_name(g)}. Bạn kiểm tra lại bàn được không?")
                used[g] |= 1 << n
    return used


def _masks(board, used):
    return {i: ALL & ~(used[r] | used[c] | used[b])
            for i, (r,c,b) in enumerate(GROUPS) if not board[i]}


def candidates(cells):
    board = normalize(cells)
    return {i: tuple(d for d in range(1,10) if mask & (1 << d))
            for i, mask in _masks(board, _used(board)).items()}


def verify(clues, answer):
    try:
        start, end = normalize(clues), normalize(answer)
    except BoardError:
        return False
    return (all(not n or n == end[i] for i, n in enumerate(start))
            and all({end[i] for i in group} == set(range(1,10)) for group in UNITS))


@dataclass(frozen=True)
class Move:
    index: int
    digit: int
    reason: str
    group: int | None = None

    def hint(self):
        if self.reason == "single":
            why = "chỉ còn một ứng viên sau khi loại số theo hàng, cột và khối"
        elif self.reason == "hidden":
            why = f"đây là vị trí duy nhất của số {self.digit} trong {_unit_name(self.group)}"
        else:
            why = "đã kiểm tra các nhánh và xác nhận nghiệm duy nhất"
        return f"Hàng {self.index//9+1}, cột {self.index%9+1} điền {self.digit} vì {why}."


def _forced(options, used):
    for i, mask in options.items():
        if mask.bit_count() == 1:
            return Move(i, mask.bit_length()-1, "single")
    for g, unit in enumerate(UNITS):
        missing = ALL & ~used[g]
        while missing:
            bit = missing & -missing
            missing ^= bit
            slots = [i for i in unit if options.get(i, 0) & bit]
            if not slots:
                raise Impossible("Số còn thiếu không có vị trí hợp lệ.")
            if len(slots) == 1:
                return Move(slots[0], bit.bit_length()-1, "hidden", g)
    return None


def plan(cells, *, budget=1.5):
    """Propagate singles before each MRV choice. Discard paths from failed branches."""
    start = normalize(cells)
    initial = _used(start)
    deadline = time.monotonic()+budget
    solutions = []

    def search(board, used, moves):
        def place(move):
            board[move.index] = move.digit
            for g in GROUPS[move.index]:
                used[g] |= 1 << move.digit
            moves.append(move)

        while True:
            if time.monotonic() >= deadline:
                raise Uncertain("Chưa kịp xác minh nghiệm duy nhất. Bạn kiểm tra lại đề được không?")
            options = _masks(board, used)
            if not options:
                solutions.append((tuple(board), tuple(moves)))
                return
            if 0 in options.values():
                return
            try:
                forced = _forced(options, used)
            except Impossible:
                return
            if forced is None:
                break
            place(forced)

        index = min(options, key=lambda i: options[i].bit_count())
        mask = options[index]
        while mask and len(solutions) < 2:
            bit = mask & -mask
            mask ^= bit
            branch = board.copy()
            branch[index] = bit.bit_length()-1
            taken = used.copy()
            for g in GROUPS[index]:
                taken[g] |= bit
            search(branch, taken, moves+[Move(index, branch[index], "search")])

    search(list(start), initial, [])
    if not solutions:
        raise Impossible("Bàn vô nghiệm. Bạn kiểm tra lại các số đã điền được không?")
    if len(solutions) > 1:
        raise Ambiguous("Bàn có nhiều nghiệm. Bạn kiểm tra xem có thiếu số nào không?")
    answer, moves = solutions[0]
    if not verify(start, answer):
        raise BoardError("Đáp án không khớp số cho sẵn. Đã dừng.")
    return answer, moves


def solve(cells):
    return plan(cells)[0]
