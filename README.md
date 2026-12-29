<img src="assets/MiniSkydive.png" width="72" height="72" alt="MiniSkydive VN">

# MiniSkydive VN

Trợ lý trên màn hình Windows 10/11 x64. Gõ yêu cầu hoặc nói tiếng Việt để mở ứng dụng, tìm tệp, đọc nội dung và đánh dấu trực tiếp trên màn hình.

[**Tải MiniSkydive.exe**](https://github.com/YIZ006/MiniSkydive-support-VN/releases/latest/download/MiniSkydive.exe) · [Bản phát hành](https://github.com/YIZ006/MiniSkydive-support-VN/releases/latest) · [Hướng dẫn Windows](docs/windows.md)

## DeepSeek Harness

Trong **Plugins → View installation → Git repository**, nhập `https://github.com/YIZ006/MiniSkydive-support-VN.git` sau khi bản có bundle được đẩy lên GitHub. Bật plugin, mở phiên mới và yêu cầu gọi `miniskydive_status`.

Từ 1.1.1, ảnh được lưu dưới dạng tệp đính kèm của Harness và có thể tồn tại trong lịch sử. Nếu phiên cũ bị `TRANSPORT` sau khi chụp ảnh, mở phiên mới sau khi cập nhật; bản sửa không thay đổi lịch sử cũ.

Bản plugin **1.1.1 cho Windows x64** cần gói có sẵn `plugin/deepseek/bin/miniskydive-mcp.exe`. Không cần Python, sửa PATH hay mở MiniSkydive VN. Bản 1.0.0 chỉ kiểm tra PATH, cần cập nhật. Nếu nguồn Git chưa chứa EXE, dùng gói đã build thay vì cài từ Git. Nhà phát triển có thể chạy `./plugin/deepseek/build.ps1` từ repo có `.venv` với các phụ thuộc dự án và PyInstaller để tạo gói trong `dist` (cần npm).

- `miniskydive_status`: chạy MCP đi kèm, kiểm tra kết nối và danh sách công cụ; không chụp ảnh.
- `miniskydive_open`: mở `notepad`, `calc` hoặc `mspaint`.
- `miniskydive_screenshot`: gửi ảnh màn hình vào phiên; cần model hỗ trợ ảnh.
- `miniskydive_action`: một lệnh `click X Y`, `move X Y` theo pixel ảnh hoặc `type "Xin chào"` (tối đa 180 ký tự, không xuống dòng, dấu nháy kép bên trong hay gạch chéo ngược).

Ngoài kiểm tra trạng thái, mỗi lệnh cần xác nhận Windows (mặc định Không). Ảnh có thể tới nhà cung cấp AI, nội dung nhập có thể lưu trong lịch sử. Không gửi bí mật. Thao tác có thể chụp ảnh nội bộ và nhắm sai nếu tiêu điểm hoặc bố cục thay đổi. Không thử lại khi chưa biết lệnh trước đã chạy chưa. Chỉ dùng gói tin cậy: EXE chưa ký có thể bị Windows chặn. Mỗi lệnh khởi động máy chủ riêng, có độ trễ; không hỗ trợ điều khiển nền liên tục.

## Bắt đầu

1. Lưu EXE trong thư mục có quyền ghi và mở trực tiếp. Python và bộ tăng tốc ảnh Rust đã được đóng gói. [Kiểm tra SHA-256](docs/windows.md) trước khi chạy.
2. Nhập khóa **Agnes AI**, **Gemini** hoặc **xKiro** trong cửa sổ thiết lập. Nếu muốn nói tiếng Việt, thêm khóa **Deepgram** rồi bật mic. Dịch vụ AI cần mạng và có thể tính phí theo tài khoản.
3. Thử gõ “Mở Notepad” hoặc “Đánh dấu tiêu đề trên màn hình”. Nhấn **Esc** để dừng tác vụ.

| Thao tác | Cách dùng |
| --- | --- |
| Gọi hoặc ẩn Mini | **Ctrl + Alt + Space** hoặc bấm trái biểu tượng Mini cạnh đồng hồ |
| Đổi phím tắt | Bấm phải biểu tượng Mini → **Giao diện → Gọi hoặc ẩn Mini** |
| Bật hoặc tắt mic | Bấm biểu tượng mic hoặc nhấn **Ctrl + D** khi thanh có focus |
| Tự mở khi đăng nhập hoặc cập nhật | **Cài đặt → Khởi động** |

Ẩn thanh giữ nguyên tác vụ, mic và bản nháp. Nếu Windows đang dùng phím tắt đã chọn, xem phím tạm trong menu chuột phải của thanh. [Hướng dẫn Sudoku và nhận tiếng Việt trực tiếp](docs/windows.md#sudoku-trên-màn-hình).

> **Upstream & Reference:** Forked and customized for Windows 10/11 & Vietnamese from [**MiG-NJU/MiniSkydive**](https://github.com/MiG-NJU/MiniSkydive) ([Apache-2.0 License](LICENSE) · Paper [arXiv:2612.35593](https://arxiv.org/pdf/2612.35593)), with Windows companion UX, follow-up/stop safety, and screen guide design inspired by [**walidboulanouar/freefall**](https://github.com/walidboulanouar/freefall) (MIT).

---

## What Changed vs. Upstream (`MiG-NJU/MiniSkydive`)

- **Vietnamese Voice Recognition (`DeepgramASR`)**: Native Deepgram REST adapter (`nova-3`, `language=vi`, `Authorization: Token`) in [`asr.py`](src/skydive_agent/audio/asr.py), `SKYDIVE_ASR_LANGUAGE` support in [`config.py`](src/skydive_agent/config.py), `/v1/config` support in [`server.py`](src/skydive_agent/api/server.py), and **Deepgram (tiếng Việt)** mode in Windows Settings.
- **Upgraded Windows Floating Companion**: Translucent anchored companion bar (`windows_companion.py`, `windows_surface.py`, `windows_picker.py`) with Vietnamese/English follow-up, queue, redirect, and stop intent routing (`task_intake.py`).
- **Local Windows App, Web & File Launcher**: Fast local resolver for opening apps, Start Menu shortcuts, websites, folders, and files (`windows_launch.py`, `windows_search.py`), e.g. *"Mở app ..."*, *"Mở web ..."*, *"Mở file ..."*, *"Tìm file ..."*.
- **Persistent Multi-Monitor Screen Annotations (`Chú thích`)**: Right-click the companion → **Chú thích** (`annotations.py`, `windows_annotations.py`) to draw, highlight, label, move/resize, and erase across displays.
- **Optional Multi-Provider Failover Router**: Priority routing (`Agnes -> Gemini -> xKiro`) on HTTP 429 rate limits with per-user Windows DPAPI key storage (`provider_router.py`, `provider_keys.py`, `windows_provider_dialog.py`, `windows/agnes_trial.py`; disable anytime via `MINISKYDIVE_AUTO_ROUTE=0`).
- **Quota-Safe Default**: `proactive_screen_watch = false` in [`config.toml`](config.toml) so background screen changes do not consume Vision LLM quota when idle.
- **Windows `.exe` Bundler & Docs**: [`windows/build_exe.bat`](windows/build_exe.bat) and expanded [`docs/windows.md`](docs/windows.md) (including experimental Minecraft Java visual tree walking in `minecraft_tree.py`).

---

## API setup for the source launcher

| Purpose | Required? | Where to Get Key | Recommended Config |
| :--- | :--- | :--- | :--- |
| **Vision LLM** (Screen understanding & actions) | **Yes** | [**Google AI Studio API Key**](https://aistudio.google.com/apikey) *(or [OpenAI API Keys](https://platform.openai.com/api-keys))* | `HTTP VLM` · `https://generativelanguage.googleapis.com/v1beta/openai` · `gemini-4-hydrogen` |
| **Vietnamese Voice (STT)** | **Only for Vietnamese speech** *(skip if typing or using EN/ZH/JA/KO offline)* | [**Deepgram Console**](https://console.deepgram.com/) *(free starter credit)* | `SKYDIVE_ASR_MODE="deepgram"` · `nova-3` · `vi` |
| **Failover Keys (`Agnes` / `xKiro`)** | **Optional** *(skip unless handling Gemini 429 limits)* | Companion menu → **Cài đặt → Khóa AI** | Encrypted locally via Windows DPAPI |

---

## Quick Start from source (Windows 10/11)

Requirements: **Python 3.11 or 3.12**, Git.

```powershell
git clone https://github.com/YIZ006/MiniSkydive-support-VN.git
cd MiniSkydive-support-VN

python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e . mss
.\.venv\Scripts\python.exe -m pip install --no-deps silero-vad
# Or simply run the 1-step installer: windows\install_windows.bat

copy .env.example .env.local
# Edit .env.local and paste your Gemini API key (+ Deepgram key if using Vietnamese voice)

windows\start_windows.bat
```

- **Toggle voice**: click the mic icon or press **`Ctrl+D`** (starts muted by default; set `MINISKYDIVE_START_MUTED=0` to auto-listen).
- **Interrupt / pause**: press **`Esc`** to stop the current task, or **`Esc × 2`** to pause listening.
- **Full Windows manual**: see [`docs/windows.md`](docs/windows.md) and [`SETUP_FOR_AI.md`](SETUP_FOR_AI.md).

---

## Safety & Limitations

- **Preview Windows automation**: Runs via Win32 `SendInput`, GDI/`mss` capture, and `tkinter` overlays. Start `windows\start_windows.bat` from your normal desktop Explorer/PowerShell (not a restricted sandbox) so `SendInput` works across desktop windows.
- **Cloud data flow**: Active task screenshots are sent to your configured Vision LLM endpoint, and Vietnamese voice clips (when using `deepgram`) are sent to `api.deepgram.com`. Keep passwords and sensitive data off-screen during tasks.
- **Shell tool**: `allow_slow_bash` is `true` in `config.toml` by default; set it to `false` if you do not want the planner model to execute local shell commands.
- **Never commit secrets or weights**: `.env.local`, `models/`, `.venv/`, `runs/`, and `*.dpapi` are excluded via `.gitignore`.

---

## Upstream Credit & License

- Built on top of [**MiG-NJU/MiniSkydive**](https://github.com/MiG-NJU/MiniSkydive) ([Apache-2.0 License](LICENSE) · Paper: [`arXiv:2612.35593`](https://arxiv.org/pdf/2612.35593)).
- Windows companion UX, follow-up/stop safety flow, and screen annotation/guide concepts also draw inspiration from [**walidboulanouar/freefall**](https://github.com/walidboulanouar/freefall) (MIT License).
- Released under the [Apache-2.0 License](LICENSE).
