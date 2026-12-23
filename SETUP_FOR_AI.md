# AI & Quick Setup Guide (Windows 10/11 — Vietnamese + Gemini Edition)

> **Upstream Source:** Forked and customized from [**MiG-NJU/MiniSkydive**](https://github.com/MiG-NJU/MiniSkydive) ([Apache-2.0 License](LICENSE) · Paper [arXiv:2612.35593](https://arxiv.org/pdf/2612.35593)).
>
> **Note for AI Assistants (ChatGPT, Claude, Antigravity, Cursor, Codex):**
> If a user pastes this file or repository link and asks you to install/set it up, follow the exact steps below. **Only ask the user for the API key(s) marked `[REQUIRED]`** (and Deepgram only if they want Vietnamese voice input). Do **not** ask for external MCP servers or optional failover keys (`Agnes` / `xKiro`).

---

## 1. API Keys Needed (Give These Links to the User)

1. **`[REQUIRED]` Vision LLM API Key** — needed for reading the screen and generating GUI actions:
   - **Recommended (Google Gemini — `gemini-4-hydrogen`)**:
     - Get your API key here: **https://aistudio.google.com/apikey**
     - Base URL: `https://generativelanguage.googleapis.com/v1beta/openai`
     - Model: `gemini-4-hydrogen`
   - *(Alternative)* Any OpenAI-compatible Vision API or OpenAI Realtime key: **https://platform.openai.com/api-keys**

2. **`[REQUIRED ONLY FOR VIETNAMESE VOICE]` Deepgram Speech-to-Text API Key**:
   - MiniSkydive's built-in offline ASR (`SenseVoice-Small int8`) supports `zh/en/ja/ko/yue` only (not Vietnamese).
   - For **Vietnamese voice control**, get a Deepgram API key (free starter credit available): **https://console.deepgram.com/**
   - If the user only types commands or speaks English/Chinese/Japanese/Korean, skip Deepgram and set `SKYDIVE_ASR_MODE="local"`.

3. **`[NOT NEEDED]`**:
   - **No external MCP server** is required to run MiniSkydive. (`skydive-agent-mcp` in `plugin/skydive-computer-use` is only an *outbound* MCP server if you want another IDE agent to control this PC.)
   - **Agnes / xKiro failover keys** (`provider_router.py`) are strictly optional and skipped automatically when absent.

---

## 2. Windows 10/11 Installation Steps (From Source)

Requirements: **Python 3.11 or 3.12** (`python --version`), Git, and PowerShell/CMD.

```powershell
# 1. Clone this repository
git clone https://github.com/YIZ006/MiniSkydive-support-VN.git
cd MiniSkydive-support-VN

# 2. Create virtual environment & install dependencies (using uv if available, or python -m venv)
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e . mss
.\.venv\Scripts\python.exe -m pip install --no-deps silero-vad
```

*(If `uv` is installed, you can replace steps 2's `pip` lines with `uv venv .venv --python 3.12`, `uv pip install --python .venv\Scripts\python.exe -e . mss`, and `uv pip install --python .venv\Scripts\python.exe --no-deps silero-vad`.)*

---

## 3. Configure `.env.local` (Gitignored)

Copy `.env.example` to `.env.local` and fill in only the user's keys:

```env
# Required: Vision LLM (Gemini OpenAI-compatible)
SKYDIVE_API_BASE_URL="https://generativelanguage.googleapis.com/v1beta/openai"
SKYDIVE_MODEL="gemini-4-hydrogen"
SKYDIVE_API_TOKEN="<PASTE_GEMINI_API_KEY>"

# Required only for Vietnamese voice input (otherwise set SKYDIVE_ASR_MODE="local")
SKYDIVE_ASR_MODE="deepgram"
SKYDIVE_ASR_URL="https://api.deepgram.com/v1/listen"
SKYDIVE_ASR_MODEL="nova-3"
SKYDIVE_ASR_LANGUAGE="vi"
SKYDIVE_ASR_TOKEN="<PASTE_DEEPGRAM_API_KEY>"
```

Never commit `.env.local` or `models/` to Git.

---

## 4. Launch & Verify

```bat
windows\start_windows.bat
```

- The launcher starts the local Brain (`http://127.0.0.1:8790` by default, or the next free port) and opens the Windows floating companion bar.
- Press **`Ctrl+D`** (or click the mic button) to toggle voice listening; type commands directly in the floating bar and press **`Enter`**.
- Press **`Esc`** to stop the active task, or **`Esc` twice** to pause listening.
- To run unit tests (after installing `pytest`):

```powershell
.\.venv\Scripts\pytest.exe -q
```

---

## 5. Architecture & Safety Notes (Read Before Running Live)

- **Windows Preview status**: Desktop automation uses Win32 `SendInput`, GDI/`mss` capture, and `tkinter` floating overlays. Launch `windows\start_windows.bat` from your normal desktop Explorer/PowerShell (not a restricted sandbox) so `SendInput` works across desktop windows.
- **Data leaving the PC**: Screenshots during tasks are sent to your configured Vision LLM (`generativelanguage.googleapis.com` or custom URL), and voice clips (when using `deepgram`) are sent to `api.deepgram.com`. Keep passwords/secrets off-screen when running tasks.
- **Quota control**: `proactive_screen_watch` is set to `false` in `config.toml` by default in this fork so idle screen changes do not consume Vision LLM quota automatically.
- **Shell tool**: `allow_slow_bash` defaults to `true` in `config.toml`; set it to `false` if you do not want the planning model to execute local shell commands.
