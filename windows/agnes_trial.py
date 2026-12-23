"""Run an isolated Agnes session, or test with a synthetic screen via --check."""
from __future__ import annotations

import argparse
import asyncio
import base64
import getpass
import io
import os
import socket
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from PIL import Image, ImageDraw

from skydive_agent.actions.parser import parse_action_line
from skydive_agent.agent.prompts import build_system_prompt
from skydive_agent.api.server import create_app
from skydive_agent.config import load_config
from skydive_agent.types import ReflectionDecision

ROOT = Path(__file__).resolve().parents[1]
MODEL = "agnes-2.5-flash"


def trial_config(key, folder):
    cfg = load_config(ROOT / "config.toml")
    cfg.llm.dialect = "openai"
    cfg.llm.base_url = "https://apihub.agnes-ai.com/v1"
    cfg.llm.model = MODEL
    cfg.llm.api_key_value = key
    cfg.llm.fallback_base_url = ""
    cfg.llm.fallback_api_key_value = ""
    cfg.context.runs_dir = str(Path(folder) / "runs")
    cfg.context.persistent_desktop_memory = False
    cfg.context.restore_recent_memory = False
    cfg.agent.device_target = "windows"
    cfg.agent.auto_capture_screen = False
    return cfg


async def check(llm):
    # No screenshots or mouse events. The model's output is only parsed.
    im = Image.new("RGB", (640, 360), "#f0f2f5")
    draw = ImageDraw.Draw(im)
    for x, y, color in [(115, 108, "#2865cf"), (490, 250, "#00ac49"), (220, 248, "#f0352b")]:
        draw.rounded_rectangle((x-54, y-28, x+54, y+28), 10, color)
    fp = io.BytesIO()
    im.save(fp, "JPEG", quality=90)
    url = "data:image/jpeg;base64," + base64.b64encode(fp.getvalue()).decode("ascii")

    def messages(prompt):
        return [
            {"role": "system", "content": build_system_prompt("windows")},
            {"role": "user", "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": url}},
            ]},
        ]

    prompt = "[MODE: FAST_ACTION]\nTrigger: text\nScreenshot 640x360 pixels.\nDi chuyển con trỏ tới giữa nút xanh lá, không bấm."
    t = time.monotonic()
    answer = "".join([s async for s in llm.stream_fast_action(messages(prompt))])
    parsed = [parse_action_line(line) for line in answer.splitlines()]
    actions = [cmd for cmd in parsed if cmd and cmd.verb not in ("done", "say", "noop")]
    ok = False
    if len(actions) == 1 and actions[0].verb == "move":
        x, y = int(actions[0].args["x"]), int(actions[0].args["y"])
        ok = abs(x-490) <= 54 and abs(y-250) <= 28
        print(f"move {x} {y}, inside green button={ok}")
    print(f"Action {time.monotonic()-t:.2f}s, {len(answer)} response characters")
    result = await llm.reflect_low_thinking(messages(
        "[MODE: LOW_THINK_REFLECT]\nScreenshot 640x360 pixels. Goal: show exactly three buttons, red, green and blue. Verify and return JSON."
    ))
    status = ReflectionDecision.model_validate_json(result.content)
    print(f"Reflection {result.elapsed_ms/1000:.2f}s, complete={status.task_completed}, continue={status.should_continue}")
    return ok and status.task_completed and not status.should_continue


def run(cfg, check_only):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        cfg.server.host, cfg.server.port = sock.getsockname()
        cfg.agent.dry_run = check_only
        app = create_app(cfg)
        if check_only:
            async def run_check():
                async with app.router.lifespan_context(app):
                    print(f"Agnes {MODEL} / ASR {cfg.asr.mode} / synthetic input", flush=True)
                    return await check(app.state.runtime.llm)
            return 0 if asyncio.run(run_check()) else 1
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 20
            while not server.started:
                if not thread.is_alive() or time.monotonic() > deadline:
                    raise RuntimeError("Unable to start local Brain")
                time.sleep(.05)
            print(f"Agnes {MODEL} / ASR {cfg.asr.mode} / port {cfg.server.port}", flush=True)
            from miniskydive_win import MiniSkydiveWindowsClient
            ui = MiniSkydiveWindowsClient(f"ws://127.0.0.1:{cfg.server.port}/v1/session")
            ui.root.title("MiniSkydive - Agnes")
            ui.root.protocol("WM_DELETE_WINDOW", ui._quit_app)
            ui._apply_live_state(False)
            ui.run()
            return 0
        finally:
            server.should_exit = True
            thread.join(timeout=8)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Synthetic vision test only")
    args = parser.parse_args()
    if args.check:
        print("Test only. No desktop images or personal history are sent.")
    else:
        print("Live control. Requests and screenshots go to Agnes AI during tasks.")
        print("Microphone starts off. Close the floating bar to end this trial.")
    key = os.environ.pop("AGNES_API_KEY", "").strip() or getpass.getpass("Agnes API key (hidden): ").strip()
    if not key or not key.isascii() or any(c.isspace() for c in key):
        raise SystemExit("Missing or invalid Agnes API key.")
    with tempfile.TemporaryDirectory(prefix="miniskydive-agnes-") as folder:
        os.environ["MINISKYDIVE_TRIAL_SETTINGS"] = str(Path(folder) / "settings.json")
        return run(trial_config(key, folder), args.check)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
    except Exception as exc:
        print("Agnes trial failed:", type(exc).__name__)
        raise SystemExit(1)

