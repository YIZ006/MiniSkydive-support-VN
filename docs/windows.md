# MiniSkydive for Windows 10/11 (x64)

## Chạy và cập nhật MiniSkydive VN

1. Tải [MiniSkydive.exe](https://github.com/YIZ006/MiniSkydive-support-VN/releases/latest/download/MiniSkydive.exe) vào thư mục có quyền ghi. EXE chưa ký số. Đối chiếu kết quả `Get-FileHash .\MiniSkydive.exe -Algorithm SHA256` với mã SHA-256 trong Assets của bản phát hành.
2. Lưu công việc và đóng Mini cũ rồi mở EXE bằng tài khoản Windows đang dùng. Bản v1.3.0 trở về trước cần chuyển thủ công một lần. Nếu từng cài MSI, hãy mở EXE mới thay vì lối tắt cũ và kiểm tra lại tùy chọn tự mở khi đăng nhập.
3. Nhập ít nhất một khóa AI rồi chọn **Lưu và mở**. Ứng dụng bỏ qua dịch vụ chưa có khóa. Cửa sổ chỉ kiểm tra định dạng. Dịch vụ xác thực khi nhận yêu cầu.
4. Mic mặc định tắt. Thêm khóa **Deepgram** để nói tiếng Việt với Nova-3. Có thể gõ ngay khi chưa có khóa Deepgram. Nhấp phải thanh nổi và chọn **Cài đặt** → **Khóa AI** hoặc **Giọng nói** để thay đổi khóa. Để trống các ô khóa để giữ nguyên.
5. Gõ lệnh rồi nhấn Enter. Nút vuông dừng tác vụ. “Mở YouTube” mở trang web. “Mở YouTube xem piano” chuyển cả yêu cầu cho AI. Dùng “Mở app YouTube” nếu muốn tìm ứng dụng đã cài.

Khi bạn giao việc, AI có thể nhận ảnh màn hình, nội dung lệnh và điều khiển máy. Khi bật mic, âm thanh được gửi đến Deepgram. Đóng hoặc che nội dung riêng tư trước khi dùng. Bản cài tắt tính năng chạy lệnh shell của trình lập kế hoạch theo mặc định.

Bản cài lưu cấu hình bằng Windows DPAPI tại `%LOCALAPPDATA%\MiniSkydive-VN\profile.dpapi` và lịch sử trong thư mục `runs` bên cạnh. Bản cài dùng hồ sơ riêng, giữ nguyên cấu hình của bản chạy từ mã nguồn. Để bỏ bản EXE, tắt tự khởi động, đóng Mini rồi xóa tệp EXE. Bản MSI cũ có thể gỡ trong Windows Settings → Apps. Hồ sơ và lịch sử vẫn còn sau khi gỡ. Nếu muốn xóa hẳn, đóng ứng dụng và xóa thư mục `%LOCALAPPDATA%\MiniSkydive-VN` sau khi sao lưu dữ liệu cần giữ.

Từ v1.3.1, trong **Cài đặt → Khởi động**, chọn **Cập nhật** khi có bản mới. Lưu thay đổi, xử lý bản nháp và chú thích trước. Mini kiểm tra SHA-256 do GitHub cung cấp, đóng phiên, thay đúng tệp EXE đang chạy rồi mở lại. Nếu không thể cập nhật, dùng liên kết tải ở trên. Bản chạy từ mã nguồn vẫn cập nhật qua Git.

## Chọn model tự động trong bản mã nguồn Windows

Khi chạy `windows\start_windows.bat` với định tuyến tự động, Mini mặc định dùng `agnes-3.0-flash` để thao tác nhanh, phân loại lời nói chen ngang và kiểm tra đơn giản. Agnes có thể yêu cầu lập kế hoạch trước khi thao tác. Khi được yêu cầu lập kế hoạch, gặp lỗi, lặp thao tác hoặc cần kiểm tra một chuỗi nhiều bước, Mini ưu tiên `gemini-helium`. Cả hai dịch vụ có thể nhận lịch sử tác vụ và ảnh màn hình. Chỉ dùng khóa và dịch vụ bạn chấp nhận chia sẻ dữ liệu.

Khi gặp HTTP 429 trước khi phát thao tác, luồng nhanh thử Agnes → Gemini theo cấu hình → xKiro. Luồng lập kế hoạch thử Helium → Agnes → xKiro. Mini không phát lại thao tác đã bắt đầu. Có thể đổi model bằng biến môi trường `SKYDIVE_AGNES_MODEL` và `SKYDIVE_PLANNER_MODEL`. Máy chủ tùy chỉnh giữ nguyên cách hoạt động.

## Sudoku trên màn hình

Mở một bàn Sudoku 9×9 tiêu chuẩn trên màn hình chính. Để cả 10 đường kẻ mỗi chiều hiện rõ và tắt ghi chú bút chì. Phóng to nếu số nhỏ. Giữ cửa sổ game ở phía trước và để con trỏ ngoài bàn khi bắt đầu.

Trên Sudoku.com, chọn Classic và để hiện đủ cụm phím 1–9 dạng 3×3 bên phải. Mini kiểm tra hình dạng và chữ số trước khi bấm, rồi chờ hiệu ứng hoàn tất hàng, cột hoặc khối. Khi không nhận ra cụm phím, Mini dùng bàn phím Windows như trước. Mini giữ nguyên bộ gõ và trạng thái Num Lock.

- **Gợi ý Sudoku** nêu ô, số và lý do, không di chuyển chuột hay gửi phím.
- **Giải Sudoku một ô** điền một số rồi dừng.
- **Giải Sudoku** điền lần lượt các ô trống và kiểm tra lại từng nước. Nhấn Esc hoặc nút dừng để ngắt.

Ba lệnh trên dùng ảnh màn hình gốc và bộ giải cục bộ. Mini chỉ nhập khi đọc được một bàn có đúng một nghiệm. Nếu bàn bị che, đổi cửa sổ, số không hiện như dự kiến hoặc game mở hộp thoại chiến thắng, Mini dừng và có thể chưa xác nhận được ô cuối. Bàn biến thể, ô có ghi chú nhỏ, bố cục phím khác và phông cách điệu có thể không được nhận diện.

### Bản mã nguồn và kiểm thử Sudoku cục bộ

Chạy `windows\start_windows.bat` từ mã nguồn đã cập nhật. Khi còn ván đang chơi, có thể dùng riêng **Gợi ý Sudoku**. Muốn tiếp tục sau khi dừng, kiểm tra và để rõ bàn rồi gửi **Giải Sudoku tiếp**. Mini đọc lại từ đầu và coi mọi số đã có là cố định. Nếu có số trùng, nét quá mờ, không có nghiệm hoặc nhiều nghiệm, Mini yêu cầu kiểm tra lại và kết thúc lượt hiện tại.

Mini so khớp hình dạng chữ số với phông trên máy, kiểm tra độ tương phản và chênh lệch giữa hai ứng viên có điểm cao nhất. Điểm tương đồng không phải xác suất đã hiệu chuẩn. Bộ giải loại số theo hàng, cột và khối, ưu tiên ô còn một ứng viên rồi tìm số chỉ có một vị trí. Khi cần, Mini thử ô ít ứng viên nhất (MRV), quay lui và tìm đến nghiệm thứ hai để phát hiện đề không duy nhất. Mini kiểm tra cả 27 nhóm và các số ban đầu trước khi gửi bất kỳ thao tác nào. Không có bước huấn luyện hay cập nhật trọng số mô hình.

Từ thư mục dự án, dùng môi trường Python hiện có để chạy các lệnh sau.

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider tests/test_sudoku.py tests/test_sudoku_pipeline.py
.\.venv\Scripts\python.exe -B tests/benchmark_sudoku.py
.\.venv\Scripts\python.exe -B tests/benchmark_sudoku.py --regression
.\.venv\Scripts\python.exe -B tests/benchmark_sudoku.py --holdout --export dist/sudoku-fixtures
```

Bộ đo mặc định dùng 20 tình huống phát triển. Cờ `--holdout` dùng 60 tình huống với seed khác và kiểm tra dấu vân tay của đề. Cờ `--export` tùy chọn ghi ảnh PNG và dữ liệu JSON. Ba nhóm hợp lệ nhắm tới 48, 34 và 24 số cho sẵn, có thể dừng xóa sớm để giữ nghiệm duy nhất. Đây là phân nhóm theo mật độ số, không tương đương cấp độ của một trang web. Các trường hợp còn lại gồm trùng số, vô nghiệm, nhiều nghiệm và ô bị che. Đề và đáp án tham chiếu do bộ sinh độc lập tạo ra.

Bộ đo chạy từ ảnh đến lệnh nhập trên bàn mô phỏng trong bộ nhớ. Không chụp desktop, không gửi phím thật, bỏ qua thời gian chờ giao diện. Thời gian đọc gồm tìm lưới và đọc 81 ô. Thời gian giải đo riêng từ đề chuẩn. Thời gian cả ván gồm tạo lại các khung hình, kiểm tra tọa độ, ô trống và phản hồi. Mỗi dòng kết quả là tổng tích lũy. Kết quả phụ thuộc phông máy và CPU. Khi điều chỉnh thuật toán dựa trên kết quả đã xem, hãy dành một tập mới để đánh giá độc lập.

### Kết quả đo trên Windows 11, Python 3.12.4, Pillow 13.0.0 và NumPy 2.5.5

Tập đầu (seed 98514373) có một ca dừng khi đổi màu ô trên ảnh JPEG. Mini đã hoàn thành 35/36 ván hợp lệ trước khi sửa. Tập này được chuyển thành `--regression` và khi chạy lại đã đạt 36/36 ván với 0 lỗi trong 1.640 lượt nhập mô phỏng. Sau khi sửa, tập độc lập `--holdout` dùng seed 712559103, cùng bộ sinh và phông chữ nhưng khác đề, vị trí và kích thước. Kết quả đo một lượt trên máy thử như sau.

| Phép đo | Kết quả | Trung vị | P95 |
| --- | --- | --- | --- |
| Tìm lưới và đọc đúng cả 81 ô trên ảnh rõ | 54/54 ảnh, 2.054/2.054 số cho sẵn | 31,53 ms | 79,35 ms |
| Giải và đối chiếu nghiệm với bộ sinh độc lập | 36/36 | 0,78 ms | 2,70 ms |
| Hoàn thành qua giao diện mô phỏng dùng phím Windows | 36/36, 0 lỗi trong 1.636 lượt nhập | 1,405 s | 1,924 s |
| Dừng trước khi bấm với đề trùng, vô nghiệm, nhiều nghiệm hoặc bị che | 24/24, mỗi loại 6 ca | — | — |

Trong 36 đề hợp lệ, 16 đề dùng bước tìm vị trí duy nhất và 7 đề cần phân nhánh. Những số liệu này không đo thời gian thao tác trên trình duyệt thật. Bộ thử không đánh giá Killer, ảnh chụp nghiêng, màn hình phụ hoặc phản hồi của bộ gõ thực tế.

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

Biểu tượng MiniSkydive nằm trong vùng thông báo cạnh đồng hồ Windows. Nếu chưa thấy, mở danh sách biểu tượng ẩn bằng nút **∧**. Nhấp trái để ẩn hoặc hiện thanh, nhấp phải để mở **Cài đặt**. Bản mã nguồn vẫn dùng cửa sổ dòng lệnh riêng của Windows.

Khi Mini đang chạy, nhấn **Ctrl + Alt + Space** để ẩn hoặc gọi lại thanh. Ẩn thanh giữ nguyên bản nháp, tác vụ và trạng thái mic. Muốn dừng tác vụ, nhấn **Esc**.

Trong **Cài đặt → Giao diện → Gọi hoặc ẩn Mini**, bấm vào tổ hợp, nhấn phím mới rồi chọn **Lưu và áp dụng**. Dùng Ctrl hoặc Alt (có thể thêm Shift) với chữ cái, số, Space, Insert, Home, End, PageUp hoặc PageDown. Có thể dùng F1–F11 riêng. Esc hủy việc chọn phím. Nút **Mặc định** chọn lại Ctrl + Alt + Space. Nếu Windows từ chối phím mới, Mini giữ phím cũ. Khi khởi động, nếu phím đã lưu đang bận, Mini thử tạm Ctrl + Alt + Space rồi Ctrl + Alt + M. Menu chuột phải hiển thị phím đang dùng.

Lần đầu thanh hiện trong ngày, Mini chào và giới thiệu ngắn các tính năng. Mini nhớ ngày theo giờ máy trong hồ sơ hiện tại. Nếu để ứng dụng chạy qua đêm, lời chào tiếp theo xuất hiện khi bạn gọi lại thanh vào ngày mới.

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
