"""Offline only. Run with --holdout once after development, otherwise uses dev seed."""
import argparse
import asyncio
from collections import Counter
import json
from pathlib import Path
from time import perf_counter

import numpy as np
from PIL import Image
from skydive_agent.actions import sudoku as s
from skydive_agent.actions import sudoku_logic as logic
from sudoku_fixtures import cases, DEV_SEED, REGRESSION_SEED, HOLDOUT_SEED, KINDS, fingerprint
from sudoku_sim import Screen


def summary(samples):
    if not samples:
        return {}
    return dict(zip(("n", "median_ms", "p95_ms"), (len(samples), *np.round(np.percentile(samples,[50,95]),2).tolist())))


async def evaluate(holdout=False, export=None, regression=False):
    seed = HOLDOUT_SEED if holdout else REGRESSION_SEED if regression else DEV_SEED
    scenes = list(cases(seed, 12 if holdout or regression else 4))
    digest = fingerprint(scenes)
    if holdout:
        assert digest == "0ea66d69694e92432fde95bd3f7edaa4709e5a5a60f22f4008f8336db147a405"
    if regression:
        assert digest == "4c926b82bfd4afe6a252e072d232594d4d7284448b5004362fb7d14884116262"
    print("cases",len(scenes),"fingerprint",digest,flush=True)
    expected = {"duplicate":logic.Contradiction, "multiple":logic.Ambiguous,
                "unsatisfiable":logic.Impossible, "obscured":logic.Uncertain}
    total = Counter()
    times = {name:[] for name in ("read","unique_solve","play_completed")}
    for j, scene in enumerate(scenes):
        a = scene.render()
        if export:
            export.mkdir(exist_ok=True,parents=True)
            stem = export/f"{j:02d}-{scene.kind}"
            Image.fromarray(a).save(stem.with_suffix(".png"))
            stem.with_suffix(".json").write_text(json.dumps(vars(scene)),encoding="utf8")
        stats = Counter(cases=1)
        valid = scene.kind in KINDS[:3]
        if valid:
            stats["valid"] += 1
            stats["target_moves"] += scene.clues.count(0)
        if scene.kind != "obscured":
            stats["readable"] += 1
            stats["given"] += sum(bool(n) for n in scene.clues)
            t = perf_counter()
            try:
                out = s.read(a,s.locate(a))
            except s.BoardError:
                stats["abstained"] += 1
            else:
                stats["exact"] += out == scene.clues
                stats["incorrect_read"] += out != scene.clues
                stats["cells_correct"] += sum(x==y for x,y in zip(scene.clues,out))
                stats["given_correct"] += sum(x==y and x!=0 for x,y in zip(scene.clues,out))
            times["read"].append((perf_counter()-t)*1000)
            t = perf_counter()
            try:
                answer, moves = logic.plan(scene.clues)
            except s.BoardError as error:
                stats["logic_reject_ok"] += type(error) == expected.get(scene.kind)
            else:
                times["unique_solve"].append((perf_counter()-t)*1000)
                stats["solved"] += valid and answer==scene.answer and logic.verify(scene.clues,answer)
                stats["used_mrv"] += any(move.reason=="search" for move in moves)
                stats["used_hidden"] += any(move.reason=="hidden" for move in moves)
        screen = Screen(scene)
        t = perf_counter()
        try:
            await screen.run()
        except (s.BoardError,AssertionError) as error:
            if not valid and screen.clicks == 0 and type(error) == expected[scene.kind]:
                stats["rejected_correctly"] += 1
            else:
                print("failed",j,scene.kind,type(error).__name__,str(error),flush=True)
                stats["failures"] += 1
        else:
            if valid and tuple(screen.board)==scene.answer and len(screen.entries)==scene.clues.count(0):
                stats["completed"] += 1
                times["play_completed"].append((perf_counter()-t)*1000)
            else:
                stats["failures"] += 1
        stats["inputs"] += len(screen.entries)
        stats["errors"] += screen.errors
        if not valid:
            stats["unsafe_clicks"] += screen.clicks
        total.update(stats)
        if j+1 == len(scenes) or scenes[j+1].kind != scene.kind:
            print(scene.kind, dict(total),flush=True)
    print(json.dumps({k:summary(v) for k,v in times.items()}))
    return total


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--holdout", action="store_true")
    group.add_argument("--regression", action="store_true")
    parser.add_argument("--export", type=Path)
    args = parser.parse_args()
    counts = asyncio.run(evaluate(args.holdout, args.export, args.regression))
    if counts["unsafe_clicks"] or counts["errors"] or counts["failures"]:
        raise SystemExit(1)
