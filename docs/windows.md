# MiniSkydive for Windows 10/11 (x64)

## Cài MiniSkydive VN 1.2.0

1. Tải [bộ cài MSI x64](https://github.com/YIZ006/MiniSkydive-support-VN/releases/download/v1.2.0/MiniSkydive-VN-1.2.0-x64.msi) và [tệp SHA-256](https://github.com/YIZ006/MiniSkydive-support-VN/releases/download/v1.2.0/MiniSkydive-VN-1.2.0-x64.msi.sha256). Bộ cài chưa ký số. Có thể so sánh kết quả `Get-FileHash .\MiniSkydive-VN-1.2.0-x64.msi -Algorithm SHA256` trong PowerShell với mã ở tệp đi kèm.
2. Đóng phiên MiniSkydive cũ sau khi lưu công việc. Chạy MSI và mở **MiniSkydive VN** trong Start. Python và dịch vụ nội bộ đã đi kèm. Máy cần có mạng để gọi AI.
3. Nhập ít nhất một khóa AI rồi chọn **Lưu và mở**. Khi gặp giới hạn HTTP 429, ứng dụng thử theo thứ tự Agnes AI → Gemini → xKiro và bỏ qua dịch vụ thiếu khóa. Cửa sổ chỉ kiểm tra định dạng. Dịch vụ xác thực khi nhận yêu cầu.
4. Mic mặc định tắt. Thêm khóa **Deepgram** để nói tiếng Việt với Nova-3. Có thể gõ ngay khi chưa có khóa Deepgram. Nhấp phải thanh nổi và chọn **Cài đặt** → **Khóa AI** hoặc **Giọng nói** để thay đổi khóa. Để trống các ô khóa để giữ nguyên.
5. Gõ lệnh rồi nhấn Enter. Nút vuông dừng tác vụ. “Mở YouTube” mở trang web. “Mở YouTube xem piano” chuyển cả yêu cầu cho AI. Dùng “Mở app YouTube” nếu muốn tìm ứng dụng đã cài.

Khi bạn giao việc, AI có thể nhận ảnh màn hình, nội dung lệnh và điều khiển máy. Khi bật mic, âm thanh được gửi đến Deepgram. Đóng hoặc che nội dung riêng tư trước khi dùng. Bản cài tắt tính năng chạy lệnh shell của trình lập kế hoạch theo mặc định.

Bản cài lưu cấu hình bằng Windows DPAPI tại `%LOCALAPPDATA%\MiniSkydive-VN\profile.dpapi` và lịch sử trong thư mục `runs` bên cạnh. Bản cài dùng hồ sơ riêng, giữ nguyên cấu hình của bản chạy từ mã nguồn. Gỡ trong Windows Settings → Apps. Hồ sơ và lịch sử vẫn còn sau khi gỡ. Nếu muốn xóa hẳn, đóng ứng dụng và xóa thư mục `%LOCALAPPDATA%\MiniSkydive-VN` sau khi sao lưu dữ liệu cần giữ.

## Sudoku trên màn hình

Mở một bàn Sudoku 9×9 tiêu chuẩn trên màn hình chính. Để cả 10 đường kẻ mỗi chiều hiện rõ và tắt ghi chú bút chì. Phóng to nếu số nhỏ. Giữ cửa sổ game ở phía trước. Game cần hỗ trợ chọn ô bằng chuột và nhập số từ bàn phím.

- **Gợi ý Sudoku** chỉ đọc vị trí và số của ô trống đầu tiên.
- **Giải Sudoku một ô** điền một số rồi dừng.
- **Giải Sudoku** điền lần lượt các ô trống và kiểm tra lại từng nước. Nhấn Esc hoặc nút dừng để ngắt.

Ba lệnh trên dùng ảnh màn hình gốc và bộ giải cục bộ. Mini chỉ nhập khi đọc được một bàn có đúng một nghiệm. Nếu bàn bị che, đổi cửa sổ, số không hiện như dự kiến hoặc game mở hộp thoại chiến thắng, Mini dừng và có thể chưa xác nhận được ô cuối. Bàn biến thể, ô có ghi chú nhỏ, bàn chỉ dùng nút số trên trang hoặc phông cách điệu chưa được hỗ trợ.

## Nhận tiếng Việt trực tiếp

Với Deepgram mặc định trên Windows, khi bật mic và chế độ nhận tạm, Mini gửi lần lượt các đoạn giọng nói qua WebSocket. Chữ tạm có thể thay đổi. Mini chờ kết quả cuối mới thực hiện lệnh. Khi mất kết nối, Mini có thể gửi lại cả câu tới cùng dịch vụ qua REST. Có thể đặt `MINISKYDIVE_DEEPGRAM_STREAM=0` để dùng luồng REST cũ. Tắt mic để đóng luồng nghe.

## Khi khởi động gặp lỗi kết nối

Mini đợi dịch vụ trên máy trả về cấu hình trong tối đa 60 giây trước khi mở thanh nổi. Nếu dịch vụ thoát sớm, hãy ghi lại mã lỗi. Với bản MSI, mở **MiniSkydive VN** từ Start. Với mã nguồn, chạy lại **windows\install_windows.bat** nếu thiếu thư viện, rồi mở **windows\start_windows.bat**. Nếu đã đặt **PORT_BRAIN**, kiểm tra dịch vụ đang dùng cổng đó. Không cần gửi khóa API khi báo lỗi.

## Screen annotations on Windows

Right-click the companion and open **Chú thích**, then select a display. The toolbar begins in **Xem**. Desktop clicks pass through the artwork in this mode. **Bút**, **Tô** and **Chữ** draw strokes, highlights and labels. **Chọn** lets you drag an object or its blue resize handle. Double-click a label to edit its text. The color dot applies to the selection and future marks. **Tẩy** cuts a path into pieces or removes a touched label. **Xóa nét** removes one item. **Xóa màn** clears the indicated screen. Right-click the drawing area to return to viewing. Closing the tools keeps the annotations. Use **Ẩn chú thích** to hide the layers.

Marks are kept in memory until cleared or the application exits. Captions and the AI pointer still expire. The primary screen is the camera input. AI ink uses the existing screenshot mapping by default. For a specific display, append a zero-based display index. For example, **label 500 500 "Review" color=white size=20 display=1** uses the second screen. **pen -400 300 -200 310 width=5 space=desktop** uses raw desktop pixels. Sizes and widths use device-independent units. **clear** targets the primary display and **clear display=1** clears only the second.

## Tăng tốc xử lý ảnh bằng Rust trên Windows x64

Đóng phiên Mini đang dùng DLL cũ trước khi biên dịch. Từ thư mục dự án, dùng Rust stable cho x86_64-pc-windows-msvc và chạy `windows\build_native.bat`. Lệnh chạy ngoại tuyến với rust-lld. Sau đó chạy `windows\start_windows.bat` như bình thường. Khi có DLL, `build_exe.bat` tự đưa thư viện vào bản đóng gói.

Mini kiểm tra phiên bản DLL, SSE4.1 và kết quả thu nhỏ một ảnh mẫu so với Pillow. Mini dùng Pillow nếu kiểm tra thất bại, tỉ lệ thu nhỏ vượt 4 lần hoặc ảnh dọc cần thu chiều cao trước để giữ đúng màu. Muốn tắt tăng tốc cho phiên hiện tại, mở CMD và chạy `set MINISKYDIVE_NATIVE=0` trước khi chạy file BAT. Xóa biến bằng `set MINISKYDIVE_NATIVE=` để bật lại trong lần mở kế tiếp.

Khi bật Live, Mini giữ tối đa một ảnh gốc gần nhất trong bộ nhớ đệm của luồng chụp. Chỉ dùng lại JPEG nếu từng byte ảnh, kích thước và thông số nén đều giống nhau. Khi tạm dừng Live, Mini bỏ bộ đệm này. Yêu cầu chụp mới luôn đọc màn hình lại.

Chạy `.venv\Scripts\python.exe windows\benchmark_native.py --samples 40 --edge 1600 --quality 75` để đo xen kẽ hai chế độ. Ảnh chỉ nằm trong RAM. Dòng “Unchanged live” đo xử lý sau khi đã có ảnh gốc. Dòng “Fresh desktop” bao gồm cả chụp màn hình. Phép đo không gọi API AI. Dùng `.venv\Scripts\python.exe -m pytest tests/test_native_image.py` để kiểm tra dữ liệu ảnh, chuyển về Python và xử lý đồng thời.

## Build the Windows installer

From a checkout with the Windows dependencies, Silero VAD and PyInstaller installed, use 64-bit Python 3.12 and run `windows\build_exe.bat` followed by `.venv\Scripts\python.exe windows\build_msi.py dist`. The installer builder uses Python 3.12's msilib. The default output directory is `dist`. Credentials, source configuration and optional SenseVoice weights stay outside the bundle.

## Floating controls and follow-ups

Nhấn **Ctrl+,** khi thanh đang nhận phím để mở **Cài đặt**. Trong **Giao diện**, nhập cạnh dài và chất lượng JPEG rồi chọn **Lưu và áp dụng**. Trên màn hình 1920 × 1080, cạnh dài 1600 cho ảnh 1600 × 900. Nút **Theo màn hình** áp dụng ngay cạnh dài của màn hình chính (giới hạn 640–3840 px) và JPEG 75. Mini giữ tỉ lệ ảnh và không phóng to ảnh nhỏ. Nút này chỉ lưu hai thông số ảnh, giữ nguyên các thay đổi đang soạn ở mục khác và không chỉnh độ phân giải Windows.

The source Windows client uses a fixed right-hand anchor, an animated translucent surface and a native text editor. Click the status to type, or right-click for **Thu gọn**, **Mở rộng**, **Cài đặt** and microphone controls. Drag horizontally along the top edge. Pulling down gives a little resistance and springs back on release. The blue flower sits above the voice status. Typing widens the field, then wraps up to five visible lines. Shift+Enter adds a line break. The right control stays inside the primary screen with room for the full input. Replies appear in order, with the latest seven lines visible.

While using the Windows HTTP session, add a detail by voice or text, for example “Thêm cột ngày tháng”. Confirmed additions update the active goal and preserve the actions already executed. “Việc mới, mở Notepad” queues another task. “Đổi hướng, mở Calculator” cancels the previous work and backlog. “Dừng lại”, Stop and Esc cancel the current task and clear queued work. Muting the microphone by itself keeps the current task running. The configured AI receives a short text context with the current goal, recent action names, plan, corrections and new utterance. The companion pauses dispatch during this decision. If the model times out or gives an unclear answer, it asks for clarification. You can explicitly prefix a request with “Bổ sung:”, “Việc mới:” or “Đổi hướng:”. Stop and “Dừng lại” work without a model call. One-step local launches and game actions finish separately from new requests. A stop cannot reverse an action already delivered to Windows.

## Opening Windows apps

In Windows HTTP VLM mode, use “Mở app ChatGPT”, “Mở web ChatGPT”, “Mở file báo cáo tháng 5.pdf”, “Mở thư mục Dự án”, or “Tìm và mở ứng dụng …”. Use quotes around names with conjunctions, such as “Mở file "Học và làm.txt"”. A full local drive path also works. “Tìm file …” lists matches for selection.

“Mở” và “Bật” dùng danh sách ứng dụng, đường dẫn được chỉ định hoặc các tệp và thư mục nằm ngay trong các vị trí quen thuộc như Desktop, Downloads và Documents. Nếu không có một kết quả rõ ràng và an toàn, thanh nổi sẽ gợi ý cách tìm. Hộp tìm kiếm chỉ dành cho yêu cầu tìm rõ ràng như “Tìm tệp báo cáo” hoặc “Tìm và mở thư mục Dự án”. Khi tìm sâu, hãy kiểm tra đường dẫn rồi nhấn Enter để chọn hoặc Esc để hủy. Tệp thực thi tìm thấy trên ổ đĩa cần được xác nhận.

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

With the Gemini OpenAI-compatible endpoint configured in **Cài đặt → Nâng cao**, `start_windows.bat` tries Agnes AI first, then Gemini, then xKiro when a request is rate limited. Each service may receive the task, conversation context and screenshots. MiniSkydive sends up to the three newest images to xKiro using `qwen/qwen3.8-omni-flash:free` by default. Voice transcription keeps the configured ASR provider.

Right-click the floating bar and choose **Cài đặt → Khóa AI** to enter or replace the Agnes or xKiro key. The dialog does not display existing secrets. Keys are protected with Windows DPAPI for the current user and stored under `%LOCALAPPDATA%\MiniSkydive`. If a saved key is absent, the backend checks `AGNES_API_KEY` or `XKIRO_API_KEY`. Keep the Gemini key and model in **Cài đặt → Khóa AI** and **Nâng cao**, or `.env.local` fields. The optional model overrides are `SKYDIVE_AGNES_MODEL` and `SKYDIVE_XKIRO_MODEL`.

Missing keys are skipped. A 429 pauses that provider for the Retry-After interval, or 60 seconds by default. Each new request starts at the first available provider. A partially streamed command is never replayed. Other errors such as an invalid key are reported directly. To use only the original HTTP configuration, set `MINISKYDIVE_AUTO_ROUTE=0` before launch. Custom endpoints, Realtime and the separate Agnes trial retain their own behavior.


### Interpreting local event logs

A persistent desktop history can receive events from more than one session.
In newly written JSONL, use **event_id** for identity, **writer_id** to group
records from one active history writer, and **idx** as that writer's local
counter. Use line order for append order and **ts** for event time; these need
not be the same. Older logs are not rewritten.
