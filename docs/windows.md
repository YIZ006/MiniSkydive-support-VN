# MiniSkydive for Windows 10/11 (x64)

MiniSkydive runs natively on Windows 10 & Windows 11 (x64) with a lightweight native floating companion bar, a click-through full-screen ink, caption & **Virtual AI Cursor** overlay (`WS_EX_LAYERED | WS_EX_TRANSPARENT`, excluded from self-capture on Win10 2004+/Win11), Per-Monitor DPI Awareness v2, Win32 `SendInput` Unicode/CJK injection, full-duplex **OpenAI Realtime** & **Google Gemini Live** WebSocket streaming (Clash / v2rayN System Proxy compatible), and built-in local `SenseVoice-Small int8` streaming speech recognition.

## Option 1 · Standalone Installer (`.exe`)

1. Download [**`MiniSkydive-Windows-x64-Setup.exe`**](https://github.com/MiG-NJU/MiniSkydive/releases/latest/download/MiniSkydive-Windows-x64-Setup.exe) (or portable [**`MiniSkydive-Windows-x64.zip`**](https://github.com/MiG-NJU/MiniSkydive/releases/latest/download/MiniSkydive-Windows-x64.zip)) from [GitHub Releases](https://github.com/MiG-NJU/MiniSkydive/releases/latest).
2. Double-click **`MiniSkydive-Windows-x64-Setup.exe`**:
   - Extracts to `%LOCALAPPDATA%\Programs\MiniSkydive` and creates a **MiniSkydive** shortcut on your Desktop & Start Menu.
   - Automatically bootstraps an isolated Python 3.12 runtime on first launch (even if Python is not installed) and pre-bundles offline `silero_vad.onnx` & `SenseVoice-Small int8`.
   - Launches the windowless native `MiniSkydive.exe` GUI floating bar.
3. Right-click the floating companion and select **Settings** (or press **Ctrl+,** in the input field).
   - Choose **`HTTP VLM`**, **`OpenAI Realtime`** (auto-fills `wss://api.openai.com/v1/realtime` & `gpt-4o-realtime-preview`), or **`Gemini Live`** (auto-fills `BidiGenerateContent` & `gemini-2.0-flash-live-001`), and enter your API Key.
   - Toggle **`↖ Virtual AI Cursor ON / OFF`** to show or hide the smooth click-through AI pointer indicator.
   - Set **`Capture max edge`** (640–3840) and **`Capture JPEG quality`** (30–95) for screen frames — the same values live in `config.toml`'s `[agent] watch_max_edge` / `jpeg_quality`, and the client re-syncs them from `/v1/config` on every connect/reconnect.
   - Click **`Save & Apply`** — switches protocol/model live without restarting the app.
4. Click the field or the flower to type, then press **Enter**. Click the microphone or press **Ctrl+D** to switch voice on or off. The square stops the current task, or exits voice mode while listening. Drag the flower or the edge of the bar to move it. Hover to see the menu and close buttons. The source launcher `start_windows.bat` starts with the mic off. Set `MINISKYDIVE_START_MUTED=0` before launch for automatic listening.

   Speak or type commands — press **`Esc`** anytime to interrupt, or **`Esc × 2`** to pause 7×24 listening.

## Screen annotations on Windows

Right-click the companion and open **Chú thích**, then select a display. The toolbar begins in **Xem**. Desktop clicks pass through the artwork in this mode. **Bút**, **Tô** and **Chữ** draw strokes, highlights and labels. **Chọn** lets you drag an object or its blue resize handle. Double-click a label to edit its text. The color dot applies to the selection and future marks. **Tẩy** cuts a path into pieces or removes a touched label. **Xóa nét** removes one item. **Xóa màn** clears the indicated screen. Right-click the drawing area to return to viewing. Closing the tools keeps the annotations. Use **Ẩn chú thích** to hide the layers.

Marks are kept in memory until cleared or the application exits. Captions and the AI pointer still expire. The primary screen is the camera input. AI ink uses the existing screenshot mapping by default. For a specific display, append a zero-based display index. For example, **label 500 500 "Review" color=white size=20 display=1** uses the second screen. **pen -400 300 -200 310 width=5 space=desktop** uses raw desktop pixels. Sizes and widths use device-independent units. **clear** targets the primary display and **clear display=1** clears only the second.

Run **windows/build_exe.bat** from an installed checkout to bundle the client and local server into **dist/MiniSkydive.exe**. The executable reads the existing project configuration at launch. Keep it in or under the checkout or use the local checkout at D:/project/MiniSkydive. API keys and the optional SenseVoice model stay outside the executable.

## Floating controls and follow-ups

The source Windows client uses a fixed right-hand anchor, an animated translucent surface and a native text editor. Click the status to type, or right-click for Collapse, Expand, Settings and microphone controls. Drag horizontally along the top edge. Pulling down gives a little resistance and springs back on release. The blue flower sits above the voice status. Typing widens the field, then wraps up to five visible lines. Shift+Enter adds a line break. The right control stays inside the primary screen with room for the full input. Replies appear in order, with the latest seven lines visible.

While using the Windows HTTP session, add a detail by voice or text, for example “Thêm cột ngày tháng”. Confirmed additions update the active goal and preserve the actions already executed. “Việc mới, mở Notepad” queues another task. “Đổi hướng, mở Calculator” cancels the previous work and backlog. “Dừng lại”, Stop and Esc cancel the current task and clear queued work. Muting the microphone by itself keeps the current task running. The configured AI receives a short text context with the current goal, recent action names, plan, corrections and new utterance. The companion pauses dispatch during this decision. If the model times out or gives an unclear answer, it asks for clarification. You can explicitly prefix a request with “Bổ sung:”, “Việc mới:” or “Đổi hướng:”. Stop and “Dừng lại” work without a model call. One-step local launches and game actions finish separately from new requests. A stop cannot reverse an action already delivered to Windows.

## Opening Windows apps

In Windows HTTP VLM mode, use “Mở app ChatGPT”, “Mở web ChatGPT”, “Mở file báo cáo tháng 5.pdf”, “Mở thư mục Dự án”, or “Tìm và mở ứng dụng …”. Use quotes around names with conjunctions, such as “Mở file "Học và làm.txt"”. A full local drive path also works. “Tìm file …” lists matches for selection.

The local resolver checks installed apps, App Paths, executables on PATH and Start Menu shortcuts. It checks common folders and local drive roots first, then searches deeper across fixed and removable drives. Search results appear as they arrive. A unique exact match in a priority scope can open immediately. Otherwise select a result and press Enter, or cancel with Esc. Ties, partial names and portable executables require a choice. Inspect the displayed path before opening. The list shows up to 200 matches. Inaccessible locations, network drives and linked directory subtrees are skipped. Names are cached in process memory. No new on-disk index is built. Existing task history and screen capture settings still apply.

### Minecraft Java single-player experiment

In a safe flat grassy area, face a visible tree with a brown trunk and green leaves. Use the default first-person view and WASD bindings. Say or type “Minecraft, đi tới cây gần nhất”. Return focus to the game within seven seconds. The foreground title must identify Minecraft single-player and the pointer must be hidden. Press Esc to stop.

The controller uses local pixel colours and the apparent width of visible trunks to choose a target. It tries up to 18 short W/A/D presses and checks each new frame. It cannot measure true distance, plan around obstacles, detect every hazard or guarantee the closest tree. Keep away from cliffs, lava, mobs and valuable worlds. Other textures, lighting, languages and overlays may prevent recognition. No model training or game modifications are involved.

## Option 2 · Run from Source on Windows

```bat
git clone https://github.com/MiG-NJU/MiniSkydive.git
cd MiniSkydive
windows\install_windows.bat
windows\start_windows.bat
```

The batch launcher uses port 8790 when available. If another session is using it, the new session gets its own local port, printed at startup. Set `PORT_BRAIN` before launching to select a fixed port. Closing the floating bar requests shutdown of an automatically started backend if no other sessions are using it.

### HTTP model priority on Windows

With the Gemini OpenAI-compatible endpoint configured in Settings, `start_windows.bat` tries Agnes AI first, then Gemini, then xKiro when a request is rate limited. Each service may receive the task, conversation context and screenshots. MiniSkydive sends up to the three newest images to xKiro using `qwen/qwen3.8-omni-flash:free` by default. Voice transcription keeps the configured ASR provider.

Right-click the floating bar and choose **Khóa AI…** to enter or replace the Agnes or xKiro key. The dialog does not display existing secrets. Keys are protected with Windows DPAPI for the current user and stored under `%LOCALAPPDATA%\MiniSkydive`. If a saved key is absent, the backend checks `AGNES_API_KEY` or `XKIRO_API_KEY`. Keep the Gemini key and model in their original Settings or `.env.local` fields. The optional model overrides are `SKYDIVE_AGNES_MODEL` and `SKYDIVE_XKIRO_MODEL`.

Missing keys are skipped. A 429 pauses that provider for the Retry-After interval, or 60 seconds by default. Each new request starts at the first available provider. A partially streamed command is never replayed. Other errors such as an invalid key are reported directly. To use only the original HTTP configuration, set `MINISKYDIVE_AUTO_ROUTE=0` before launch. Custom endpoints, Realtime and the separate Agnes trial retain their own behavior.


### Interpreting local event logs

A persistent desktop history can receive events from more than one session.
In newly written JSONL, use **event_id** for identity, **writer_id** to group
records from one active history writer, and **idx** as that writer's local
counter. Use line order for append order and **ts** for event time; these need
not be the same. Older logs are not rewritten.
