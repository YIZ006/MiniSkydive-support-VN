"""In-memory Windows input target. No hook, desktop capture, network or OS input."""
import asyncio
from contextlib import ExitStack
from unittest.mock import patch

from skydive_agent.actions import sudoku as s


class Screen:
    def __init__(self, scene, fault=None):
        self.scene = scene
        self.board = list(scene.clues)
        self.fault = fault
        self.selected = None
        self.frame = None
        self.stamp = self.errors = self.clicks = 0
        self.entries = []
        self.pointer = (0, 0)
        self.cancel = asyncio.Event()
        self.resume = asyncio.Event()
        self.resume.set()

    def capture(self, region=None):
        if self.frame is None:
            self.frame = self.scene.render(tuple(self.board), self.selected)
        if region is None:
            return self.frame
        l,t,r,b = region
        return self.frame[t:b,l:r]

    def _move_abs(self, x, y):
        self.pointer = x,y
        self.stamp += 1

    def _mouse_input(self, flag):
        return flag

    def _send_inputs(self, inputs):
        self.clicks += 1
        self.stamp += 1
        x, y = self.pointer
        left, top = self.scene.origin
        size = self.scene.pitch
        r,c = (y-top)//size, (x-left)//size
        if not (0 <= r < 9 and 0 <= c < 9) or self.board[r*9+c]:
            self.errors += 1
            raise AssertionError("Click outside an empty cell")
        self.selected = r*9+c
        self.frame = None
        if self.fault == "change":
            self.board[self.selected] = self.scene.answer[self.selected]
        if self.fault == "stop":
            self.cancel.set()
        if self.fault == "pause":
            self.resume.clear()

    def enter(self, executor, window, digit):
        i = self.selected
        assert executor is self and window == 1
        self.entries.append((i, digit))
        self.stamp += 1
        if i is None or self.board[i] or digit != self.scene.answer[i]:
            self.errors += 1
            raise AssertionError("Incorrect or repeated digit")
        if self.fault != "ignored":
            self.board[i] = digit if self.fault != "wrong" else digit%9+1
            self.frame = None

    def guard(self, window, point):
        if self.clicks and self.fault == "focus":
            raise s.BoardError("Đã đổi cửa sổ.")

    async def run(self, mode="solve"):
        # Only replace OS boundaries. Test the actual locate/read/plan/play path.
        stubs = {
            "_capture": self.capture,
            "_window": lambda *p: (1, 1),
            "_guard": self.guard,
            "_pointer_at": lambda p: self.pointer == p and not (self.clicks and self.fault=="mouse"),
            "_input_stamp": lambda: self.stamp,
            "_send_digit": self.enter,
        }
        original_sleep = asyncio.sleep

        async def tick(delay):
            if self.clicks and self.fault == "key":
                self.stamp += 1
            await original_sleep(0)

        with ExitStack() as stack:
            for key, value in stubs.items():
                stack.enter_context(patch.object(s, key, value))
            stack.enter_context(patch.object(s.asyncio, "sleep", tick))
            return await s.play(self, mode, self.resume, self.cancel)
