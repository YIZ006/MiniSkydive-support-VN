import asyncio
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import numpy as np
import pytest

from skydive_agent.actions import sudoku as s
from skydive_agent.actions import sudoku_logic as logic
from skydive_agent.actions.windows_launch import match_windows_launch
from sudoku_fixtures import DEV_SEED, KINDS, Scene, cases
from sudoku_sim import Screen
from test_sudoku import PUZZLE, ANSWER, with_keypad

SCENE = Scene("medium", PUZZLE, ANSWER, 45, (53, 60), 0, False, 0)


def test_normalization_and_validation():
    text = "".join(map(str, PUZZLE)).replace("0", ".").replace("5", "５")
    assert logic.normalize("\n".join(text[i:i+9] for i in range(0,81,9))) == PUZZLE
    assert logic.normalize(np.asarray(PUZZLE).reshape(9,9)) == PUZZLE
    for bad in [[], text[:-1], [0]*80+[True], [0]*80+[-1], [0]*80+[2.5], text+"x"]:
        with pytest.raises(s.BoardError):
            logic.solve(bad)
    assert logic.verify(PUZZLE,ANSWER)
    assert not logic.verify(PUZZLE,PUZZLE)
    assert not logic.verify(PUZZLE,tuple(10-x for x in ANSWER))
    assert logic.solve(ANSWER) == ANSWER
    assert logic.candidates(PUZZLE)[2] == (1,2,4)
    assert logic.candidates(PUZZLE)[40] == (5,)
    with pytest.raises(logic.Uncertain):
        logic.plan(PUZZLE,budget=0)


def test_logical_and_search_steps_replay():
    # A development-only puzzle requiring nontrivial search.
    puzzle = logic.normalize("100007090030020008009600500005300900010080002600004000300000010040000007007000300")
    answer, moves = logic.plan(puzzle)
    assert {m.reason for m in moves} == {"hidden","search","single"}
    assert moves[0].reason == "hidden"
    board = list(puzzle)
    for move in moves:
        opts = logic.candidates(board)
        assert not board[move.index] and move.digit in opts[move.index]
        if move.reason == "single":
            assert len(opts[move.index]) == 1
        elif move.reason == "hidden":
            assert [i for i in logic.UNITS[move.group] if move.digit in opts.get(i,())] == [move.index]
        else:
            assert len(opts[move.index]) == min(map(len,opts.values()))
        board[move.index] = move.digit
    assert tuple(board) == answer and logic.verify(puzzle,answer)


def test_dev_image_fixtures():
    seen = set()
    for scene in cases(DEV_SEED,2):
        a = scene.render()
        grid = s.locate(a)
        seen.add(scene.kind)
        if scene.kind == "obscured":
            with pytest.raises(logic.Uncertain, match=r"\?"):
                s.read(a,grid)
            continue
        board = s.read(a,grid)
        assert board == scene.clues
        if scene.kind in KINDS[:3]:
            assert logic.solve(board) == scene.answer
        else:
            error = {"unsatisfiable":logic.Impossible, "duplicate":logic.Contradiction,
                     "multiple":logic.Ambiguous}[scene.kind]
            with pytest.raises(error):
                logic.solve(board)
    assert seen == set(KINDS)


def test_question_for_faint_foreground():
    a = SCENE.render().copy()
    l,t = SCENE.origin
    a[t+9:t+28,l+99:l+103] = 215
    with pytest.raises(logic.Uncertain, match=r"hàng 1, cột 3.*\?"):
        s.read(a,s.locate(a))


def test_highlight_confirms_selected_cell():
    a = SCENE.render(selected=40)
    grid = s.locate(a)
    assert s._selection_matches(a,grid,40)
    assert not s._selection_matches(a,grid,41)
    assert not s._selection_matches(a,grid,31)


def test_grid_stays_aligned_when_jpeg_highlight_changes():
    scene = replace(SCENE, pitch=39, origin=(156,45), style=5, dark=True, highlight=11)
    grid = s.locate(scene.render())
    assert abs(grid[0][2] - (scene.origin[0]+2*scene.pitch)) <= 1
    for index in range(9):
        assert s.read(scene.render(selected=index),grid) == PUZZLE


def test_unconfirmed_web_selection_never_presses_number(monkeypatch):
    screen = Screen(SCENE)
    monkeypatch.setattr(s, "_keypad", lambda *_: {5:(0,0,40,40)})
    monkeypatch.setattr(s, "_selection_matches", lambda *_: False)
    with pytest.raises(logic.Uncertain,match="được chọn"):
        asyncio.run(screen.run("step"))
    assert screen.clicks == 1
    assert not screen.entries


@pytest.mark.parametrize("fault", ["focus","mouse","key","change","stop","pause","wrong","ignored"])
def test_stop_without_retry(fault):
    screen = Screen(SCENE, fault)
    error = asyncio.CancelledError if fault=="stop" else s.BoardError
    with pytest.raises(error):
        asyncio.run(screen.run())
    assert screen.clicks == 1
    assert len(screen.entries) == int(fault in ("wrong","ignored"))


def test_no_controls_on_question_or_unknown_mode():
    screen = Screen(replace(SCENE,kind="obscured"))
    for mode in ("bad","solve"):
        with pytest.raises(s.BoardError,match=r"\?"):
            asyncio.run(screen.run(mode))
    assert screen.clicks == 0 and not screen.entries


def test_hint_step_resume_to_completion():
    screen = Screen(SCENE)
    assert "ứng viên" in asyncio.run(screen.run("hint"))
    assert screen.clicks == 0
    asyncio.run(screen.run("step"))
    assert screen.entries == [(40,5)]
    asyncio.run(screen.run())
    assert screen.clicks == len(set(screen.entries)) == 51
    assert tuple(screen.board) == ANSWER
    asyncio.run(screen.run())
    assert screen.clicks == 51


def test_web_keypad_to_last_tile():
    class WebScreen(Screen):
        def capture(self, region=None):
            if self.frame is None:
                self.frame = np.asarray(with_keypad(self.scene.render(self.board,self.selected)))
            return super().capture(region)

        def enter(self, *args):
            pytest.fail("Unexpected keyboard fallback")

        def _send_inputs(self, inputs):
            x,y = self.pointer
            if x < 526:
                return super()._send_inputs(inputs)
            row, col = (y-194)//73, (x-526)//98
            assert 0 <= row < 3 and 0 <= col < 3
            assert (y-194)%73 < 68 and (x-526)%98 < 93
            super().enter(self, 1, 1+3*row+col)

    screen = WebScreen(replace(SCENE, origin=(100,70)))
    assert "81" in asyncio.run(screen.run())
    assert tuple(screen.board) == ANSWER and len(screen.entries) == 51


def test_session_requires_consent_and_speaks_uncertainty(monkeypatch):
    from skydive_agent.api.skydive_session import _SkydiveWireExecutor
    runtime = SimpleNamespace(cfg=SimpleNamespace(agent=SimpleNamespace(coord_space="pixel")),
                              _resume_event=None,_cancel_event=None)
    session = SimpleNamespace(mode="drive", drive_consent=False, base_runtime=runtime, runtime=runtime,
                              emit=AsyncMock(), _resolved_target=lambda:"windows")
    wire = _SkydiveWireExecutor(session)
    monkeypatch.setattr(wire,"_local_executor",lambda:None)
    play = AsyncMock(side_effect=logic.Uncertain("Bạn kiểm tra lại hàng 3 được không?"))
    monkeypatch.setattr(s,"play",play)
    cmd = match_windows_launch("Giải Sudoku")
    assert asyncio.run(wire.execute(cmd,None)).simulated
    play.assert_not_called()
    session.drive_consent = True
    assert not asyncio.run(wire.execute(cmd,None)).ok
    assert "hàng 3" in session.emit.await_args.kwargs["text"]
