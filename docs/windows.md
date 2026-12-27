# MiniSkydive for Windows 10/11 (x64)

## Bản người dùng và bản chẩn đoán

`windows\build_exe.bat` mặc định đóng gói bản người dùng. Không có lệnh `--vision-*`, `--calibration-demo`, nút xuất báo cáo, xem dữ liệu đo thô hoặc phản hồi lỗi dành cho thử nghiệm. Vẫn có `--calibrate`, hiệu chuẩn thích nghi, bài kiểm tra AI tự chọn và cảnh báo khi dự đoán không đạt. Hồ sơ mới không giữ từng ảnh đo, điểm bấm hoặc câu trả lời AI. Dữ liệu cũ và lịch sử phiên không tự bị xóa. Bản này khó điều tra lỗi chi tiết hơn; việc bỏ chức năng xuất báo cáo không sửa được lỗi dự đoán của AI.

Các phần dưới về Vision, demo, **Xem chi tiết**, **Báo bấm sai** và **Xuất báo cáo** chỉ dành cho mã nguồn hoặc `windows\build_exe.bat --diagnostics`. Bản chẩn đoán mặc định nằm riêng tại `dist\diagnostics`; không phát hành bản này. Trình kiểm tra gói từ chối module chẩn đoán trong bản người dùng. Hai bản vẫn dùng chung hồ sơ Windows, không nên chạy đồng thời.

## Chạy và cập nhật MiniSkydive VN

1. Tải [MiniSkydive.exe](https://github.com/YIZ006/MiniSkydive-support-VN/releases/latest/download/MiniSkydive.exe) vào thư mục có quyền ghi. EXE chưa ký số. Đối chiếu kết quả `Get-FileHash .\MiniSkydive.exe -Algorithm SHA256` với mã SHA-256 trong Assets của bản phát hành.
2. Lưu công việc và đóng Mini cũ rồi mở EXE bằng tài khoản Windows đang dùng. Bản v1.3.0 trở về trước cần chuyển thủ công một lần. Nếu từng cài MSI, hãy mở EXE mới thay vì lối tắt cũ và kiểm tra lại tùy chọn tự mở khi đăng nhập.
3. Nhập ít nhất một khóa AI rồi chọn **Lưu và mở**. Ứng dụng bỏ qua dịch vụ chưa có khóa. Cửa sổ chỉ kiểm tra định dạng. Dịch vụ xác thực khi nhận yêu cầu.
4. Mic mặc định tắt. Thêm khóa **Deepgram** để nói tiếng Việt với Nova-3. Có thể gõ ngay khi chưa có khóa Deepgram. Nhấp phải thanh nổi và chọn **Cài đặt** → **Khóa AI** hoặc **Giọng nói** để thay đổi khóa. Để trống các ô khóa để giữ nguyên.
5. Gõ lệnh rồi nhấn Enter. Nút vuông dừng tác vụ. “Mở YouTube” mở trang web. “Mở YouTube xem piano” chuyển cả yêu cầu cho AI. Dùng “Mở app YouTube” nếu muốn tìm ứng dụng đã cài.

Khi bạn giao việc, AI có thể nhận ảnh màn hình, nội dung lệnh và điều khiển máy. Khi bật mic, âm thanh được gửi đến Deepgram. Đóng hoặc che nội dung riêng tư trước khi dùng. Bản cài tắt tính năng chạy lệnh shell của trình lập kế hoạch theo mặc định.

Bản cài lưu cấu hình bằng Windows DPAPI tại `%LOCALAPPDATA%\MiniSkydive-VN\profile.dpapi` và lịch sử trong thư mục `runs` bên cạnh. Bản cài dùng hồ sơ riêng, giữ nguyên cấu hình của bản chạy từ mã nguồn. Để bỏ bản EXE, tắt tự khởi động, đóng Mini rồi xóa tệp EXE. Bản MSI cũ có thể gỡ trong Windows Settings → Apps. Hồ sơ và lịch sử vẫn còn sau khi gỡ. Nếu muốn xóa hẳn, đóng ứng dụng và xóa thư mục `%LOCALAPPDATA%\MiniSkydive-VN` sau khi sao lưu dữ liệu cần giữ.

Từ v1.3.1, trong **Cài đặt → Khởi động**, chọn **Cập nhật** khi có bản mới. Lưu thay đổi, xử lý bản nháp và chú thích trước. Mini kiểm tra SHA-256 do GitHub cung cấp, đóng phiên, thay đúng tệp EXE đang chạy rồi mở lại. Nếu không thể cập nhật, dùng liên kết tải ở trên. Bản chạy từ mã nguồn vẫn cập nhật qua Git.

## Vision v5 · Thử trên ảnh thật, không thực thi

Mở `Thu-anh-that.bat` hoặc `MiniSkydive.exe --vision-real`. Đây là trình thử độc lập: không chạy trợ lý, điều khiển chuột, tự cập nhật cấu hình hay gọi AI khi mở.

1. Mở một ảnh tĩnh (PNG, JPEG, BMP, WebP, tối đa 32 MiB và 24 triệu pixel) hoặc đồng ý chụp một lần sau 4 giây rồi chuyển sang cửa sổ cần thử. Chụp vùng nhìn thấy, kể cả phần bị cửa sổ nổi che; ảnh bảo vệ có thể trống. Không chụp dữ liệu nhạy cảm. UIA chỉ có cho cửa sổ đang mở: tối đa 512 điều khiển, không lấy giá trị ô nhập, có thể thiếu hoặc cũ khi giao diện thay đổi. Không so sánh trên cửa sổ đổi nhanh.
2. Kéo để che vùng riêng tư, rồi **Quét cục bộ · 0 API**. Chọn **Xem 1:1** và kiểm tra cả khi bật/tắt ID. Ảnh được đưa về 1280 × 720 giữ tỷ lệ, thêm lề; vùng che được tô đen, không tự phát hiện bí mật. Ảnh gốc nằm trong RAM để hoàn tác. Tối đa 80 ID từ UIA, vùng nút, chữ và biểu tượng. Bộ dò có thể nhầm trang trí với nút hoặc bỏ sót chi tiết nhỏ. OCR Windows en-US dễ đọc sai tiếng Việt; cần PowerShell/WinRT. Nhập nguyên văn nhãn rồi chọn **Tìm chữ bằng UIA và OCR** để kiểm tra cục bộ; tên trùng không tự chọn.
3. Chọn **Khoanh nút đúng** rồi kéo khung làm đáp án (không gửi đi). Nhập mục tiêu bằng lời. B mặc định gửi ảnh có ID cho Agnes; chọn thêm C để gửi riêng ảnh không ID và tìm nhãn 1–3 từ bằng OCR, đối chiếu với tên UIA trên máy (UIA-C). Nếu thiếu ID chỉ có thể chạy C khi có chữ. Ảnh chưa che hết và câu mục tiêu có thể được dịch vụ lưu. Kiểm tra tên người nhận ở hộp xác nhận. Với xKiro dự phòng, khi Agnes lỗi tạm thời thì chuyển lượt lỗi và phần còn lại đúng một lần, tổng tối đa 2 yêu cầu cho B hoặc 3 cho B+C. Có thể tính phí cả hai; Esc dừng sau yêu cầu đang gửi, không thu hồi dữ liệu. Không thử lại vì sai nhãn hoặc chọn sai ID.
4. Chọn từng dòng kết quả rồi **Đúng** hoặc **Sai** trước khi chuyển ảnh/bài thử. **Xuất JSON** lưu tất cả lượt trong phiên (`miniskydive.vision/5`). Đích là khung do người dùng khoanh, `target_ids` cho biết ID có tâm trong khung. `inside` và `error_px` dùng tọa độ ảnh xem trước 1280 × 720, không phải tọa độ desktop. `vote` là đánh giá riêng của người dùng. `evaluated` chỉ tính các điểm có khung, không bao gồm trường hợp không có điểm; đọc cả lỗi và số yêu cầu. File không mã hóa có thông tin hình học, thời gian, số token và tên dịch vụ; không chứa ảnh, đường dẫn, tên cửa sổ, mục tiêu dạng chữ, văn bản OCR/UIA, khóa hay phản hồi thô. Chưa đủ để kết luận độ an toàn khi bấm thật.

## Windows EXE · Agnes chính, xKiro dự phòng

Với cấu hình HTTP mặc định có khóa Agnes lúc khởi động, Mini dùng Agnes cho cả thao tác, phân loại và lập kế hoạch; không chuyển sang Gemini. xKiro chỉ nhận yêu cầu khi Agnes quá hạn mức (kể cả trong thời gian chờ), hết giờ, lỗi kết nối tạm thời hoặc HTTP 408/500/502/503/504 trước khi phát lệnh. Không phát lại lệnh đã bắt đầu, không chuyển khi sai khóa. Sau lỗi tạm thời, yêu cầu tiếp theo thử Agnes trước nếu hết thời gian chờ. Không có xKiro hoặc cả hai cùng lỗi thì tác vụ có thể dừng. Ảnh, nội dung và lịch sử có thể tới cả hai dịch vụ; phí và độ trễ có thể tăng. Khởi động lại sau khi thêm hoặc gỡ khóa Agnes. Không thay khóa đã lưu, máy chủ riêng, Realtime, bản chạy từ mã nguồn hoặc hồ sơ chưa có Agnes. Phần chọn dịch vụ để thử AI riêng không thay đổi chính sách điều khiển này.

## Vision v4 · So sánh tọa độ, ID và tên nút

Mở `MiniSkydive.exe --vision-abc` hoặc `So-sanh-ABC.bat`. Đây là phép đo riêng, không mở phiên điều khiển, không chụp màn hình, không bấm hoặc lưu đè hồ sơ. Mặc định bật đủ A/B/C, chỉ một ảnh và chọn Agnes nếu đã cấu hình. Khi có cả hai khóa, ô **xKiro chỉ dự phòng cho Agnes** bật sẵn. Có thể bỏ chọn để không gửi sang xKiro. Chọn thêm dịch vụ so sánh riêng sẽ tắt chế độ dự phòng; đọc danh sách và giới hạn trước khi xác nhận. **Kiểm tra cục bộ · 0 API** kiểm tra cả năm ảnh bằng đáp án sẵn có, không phải điểm AI. Bài thử dùng hình minh họa trình duyệt, quản lý tệp, cài đặt, biểu mẫu, menu chuột phải với nút tiếng Anh; không kiểm chứng mọi ứng dụng hay giao diện tiếng Việt.

- A: AI trả pixel `(x,y)` trên PNG gốc 1280×720. Không chỉnh tọa độ tự động.
- B: Mini tìm các dải màu từ pixel và gắn ID; AI chọn ID và Mini lấy tâm vùng. Có thể bỏ sót nút không viền, ảnh nén, chữ bị che hoặc gắn nhầm vùng trang trí.
- C: AI đọc tên trên cùng PNG gốc với A, Mini dùng Windows OCR en-US ngoại tuyến qua PowerShell trên ảnh trong RAM. Với ảnh quá nửa số pixel tối, Mini tách chữ sáng bằng độ tương phản cục bộ, có thể làm mất chữ tối. Không dùng nhãn chuẩn để tìm thay cho AI. Tra khớp duy nhất sau chuẩn hóa chữ và khoảng trắng; chữ trùng hay thiếu đều không sinh tọa độ. Tâm chữ có thể lệch tâm nút. Thiếu OCR, PowerShell bị chặn hoặc OCR không đọc được từ nào sẽ bỏ qua C trước khi gửi. Nếu có từ nhưng không khớp tên nút, báo cáo ghi riêng lỗi tìm tên và `label_correct`.

Cùng mục tiêu cho từng phương pháp; không gửi đáp án. Cả ba phương pháp dùng tối đa 3 yêu cầu mỗi ảnh và cấu hình đã chọn, tối đa 15 khi đo đủ 5 ảnh. Chi phí/quota có thể tăng, thời gian chờ đọc là 15 giây (Gemini 30). Lỗi mạng/HTTP/hết giờ dừng riêng cấu hình; Esc không thu hồi yêu cầu đang chạy. Chỉ khi đã xác nhận dự phòng, lỗi kết nối, hết giờ hoặc HTTP 408/429/500/502/503/504 của Agnes mới chuyển lượt đó và phần còn lại sang xKiro một lần, không lặp các lượt đã hoàn thành. Tối đa 16 thay vì 15 yêu cầu khi thử cả 5 ảnh. Đổi dịch vụ có thể tốn thêm phí, làm chậm và khiến hai nhóm kết quả không còn so sánh ngang nhau. Chọn sai nút, sai định dạng, lỗi khóa hoặc bấm dừng không kích hoạt dự phòng. Mỗi phương pháp chỉ một lượt mỗi ảnh, thứ tự được xoay vòng, không tự xếp hạng nếu số lượt khác nhau.

**Xuất báo cáo** trước khi đóng hoặc thử lại. JSON `miniskydive.vision/4` khác với hiệu chuẩn v3: `local` là đo ID và OCR một lần mỗi ảnh; `routes[].trials` ghi điểm, trạng thái, mã lỗi, độ trễ và token; `totals` tách từng phương pháp. Đúng = trong hộp đích (phải/dưới không tính), C cần đúng nhãn; gần tâm = đúng và cách tâm tối đa 16 px gốc. Độ trễ `combined_ms` cộng thời gian cục bộ như khi chạy độc lập; khi đo chung tài nguyên được dùng lại, nên không cộng các dòng để tính thời gian thực. Giá USD trên một triệu token do bạn nhập, không bắt buộc. Chỉ ước tính các lượt có đủ token vào/ra, không bao gồm cache, phụ phí hoặc chính sách tính ảnh riêng. Tệp không mã hóa chứa thời gian, nhà cung cấp, số liệu và đơn giá, không chứa ảnh, khóa, URL hoặc nội dung trả lời thô. TXT là bản tóm tắt; chức năng xem lại JSON cũ chỉ hỗ trợ báo cáo v2/v3.

## MiniSkydive System Calibration Engine · Hiệu chuẩn trước khi điều khiển

Để xem thử không cần khóa, chạy `windows\demo_calibration.bat` từ mã nguồn đã cài phụ thuộc hoặc `MiniSkydive.exe --calibration-demo`. Demo không lưu hồ sơ và không gọi dịch vụ AI. Chọn **Chỉ thử 3 vòng** hoặc **Thử riêng vòng 3** để kiểm tra trực tiếp chuột Windows. Hai lối này không kiểm tra lưới toàn màn hình, không cấp hồ sơ hợp lệ và vẫn phải xác nhận trước khi con trỏ thật di chuyển. Mở bản EXE bình thường để lưu. Tệp EXE thử nghiệm dùng chung hồ sơ DPAPI của bản Windows đã cài; đóng phiên cũ trước khi dùng. Không cần chạy quản trị viên.

| Mức | Lưới đo | Cửa sổ thử | Thử AI (tùy chọn, EXE) | Kiểm tra thêm |
| --- | --- | --- | --- | --- |
| Nhanh | 9 điểm, màn hình chính | 10 đích | Không | Phần cứng cơ bản |
| Tiêu chuẩn | 25 điểm, màn hình chính | 50 đích | 1 lượt | So sánh ảnh, môi trường, ứng dụng phổ biến |
| Chuyên sâu | 81 điểm trên từng màn hình | 100 đích + thao tác phụ | Tối đa 3 lượt cho mỗi cấu hình đã chọn | Hồ sơ chuyên biệt, kiểm tra vùng bấm chặt hơn, có thể dừng nhầm |

1. Chọn mức và **Bắt đầu kiểm tra**. Mini đọc tải CPU nhiều lần, RAM trống, GPU, bộ nhớ do trình điều khiển báo (có thể chia sẻ), tần số quét, chế độ nguồn và đo nén/đọc ảnh. Kết quả có thể lệch khi tải nền cao. Mini so sánh chi tiết vạch, chữ có dấu, biểu tượng và nút trên mẫu 680 × 400 sau thu nhỏ và nén JPEG, không phải OCR. Điểm ảnh là chỉ số nội bộ, không phải tỷ lệ AI đọc đúng. Vùng cắt 1:1 chỉ dùng đối chiếu; khi điều khiển vẫn dùng cả khung để giữ ánh xạ. Bỏ chọn tự động để giữ và đo thông số ảnh đã đặt. Ảnh nét hơn có thể tốn dữ liệu và chi phí API hơn; ảnh nhẹ dễ mất chữ nhỏ.
2. Giữ bảng đo không bị che. Ảnh chỉ ở RAM; MSS/GDI phải đạt đủ điểm trong 2 px ở cả ba lượt. Mini chọn DXGI trên màn hình chính nếu đạt và trung vị thấp hơn. Số đo bao gồm đọc và mã hóa ảnh tĩnh, không phải FPS hay độ trễ AI. Màn phụ dùng MSS; mức Chuyên sâu cần xác minh tất cả. Mini đọc DPI, chiều màn hình, trạng thái màu nâng cao khi hỗ trợ và kiểm tra ánh xạ desktop ảo; không tự bật HDR, đổi DPI hay bù tọa độ. Dữ liệu màu nâng cao không chứng nhận chất lượng HDR. **Tạm dừng** có hiệu lực giữa các bước; trong hai vòng đầu có thể tạm dừng giữa hai đích. Vòng Windows chỉ cho dừng, không tự tiếp tục. **Esc** dừng bài thử hoặc thoát trình thiết lập.

3. **Ba vòng trên cùng bảng đích**, không cần gõ. Mỗi vòng có 10, 50 hoặc 100 đích theo mức. Chỉ lưu số liệu khi chấp nhận, không lưu ảnh. Hồ sơ trước phiên bản 4 phải đo lại.
   - **Ảnh**: tìm tâm trên từng ảnh JPEG chụp vùng thử 1:1 theo chất lượng đã chọn. Đo độ lệch lớn nhất giữa hai trục (giới hạn 2 px), không phải OCR hay tỷ lệ AI bấm đúng. Chuyên sâu còn thử đổi vị trí và che nửa đích.
   - **Chuột riêng Mini**: chụp lại trước từng thao tác, gửi thông điệp Win32 tới đúng bảng, không di chuyển con trỏ hệ thống. Chỉ tính khi bảng nhận đúng chuỗi sự kiện và tọa độ. Ứng dụng khác có thể bỏ qua thông điệp dù Mini nhận được.
   - **Chuột Windows**: chỉ chạy `SendInput` nếu bạn nhấn **Cho phép di chuột thật** trên bảng mỗi lần, kể cả Demo. Mặc định **Bỏ qua**, ghi **chưa đo** và không đổi phương thức bấm đã đặt. Nhấn một lần rồi thả tay. Bảng chờ hết thao tác xác nhận (tối đa 6 giây), rồi đếm ngược 3 giây. Con trỏ sẽ di chuyển và bấm thật, có thể gián đoạn công việc và sẽ ở lại vị trí cuối. Thả chuột và bàn phím, giữ nguyên cửa sổ ở màn hình chính. Esc, mất tiêu điểm, đổi bảng hoặc phát hiện can thiệp sẽ dừng; thay đổi đúng giữa kiểm tra và gửi lệnh vẫn có nguy cơ bấm nhầm. Nếu dừng giữa lượt, cần đo lại trước khi lưu. Lớp phủ, máy từ xa và trễ xử lý có thể làm phép đo thất bại.
   - Ở mức Chuyên sâu, **mỗi vòng chuột** thử thêm bấm đúp, chuột phải, kéo thả và cuộn, chấm riêng với 100 đích. Bảng đo việc nhận thông điệp, không phải kết quả nghiệp vụ trong ứng dụng khác.
4. Bài thử bổ sung có thể bỏ qua. **Thủ công** yêu cầu tự bấm 3 đích bên trong Mini; sai số ngắm khác sai số ánh xạ. **Windows UI Automation** chỉ đếm thành phần và mẫu hành vi trong cửa sổ Mini. Kết quả đạt chỉ có nghĩa là đọc được cửa sổ, không chứng nhận ứng dụng khác. Nếu Windows chặn PowerShell hoặc quá 4 giây, bài thử này có thể không chạy được.
5. **Thử AI** cần khóa đã lưu và dịch vụ HTTP tương thích. Dùng `MiniSkydive.exe --vision-test` (hoặc `Thu-AI.bat` trong gói thử) để chạy riêng mà không cần hiệu chuẩn chuột. Không mở phiên điều khiển, không lưu vào hồ sơ; xuất trước khi thử lại hoặc đóng. Bản Demo vẫn không gọi AI. Sau xác nhận, Mini chỉ gửi PNG tạo sẵn tới các cấu hình đã chọn. Có 4 lựa chọn: 1 lượt 768×432, lặp 3 lần cùng ảnh, 3 PNG vẽ ở 768×432, 1280×720, 1920×1080 hoặc 3 bố cục 1280×720 (gốc, đổi bên, nút nhỏ). Bài 3 bố cục thay cả vị trí và kích thước ở mẫu cuối, không tách được mọi yếu tố gây sai. Tối đa 4 cấu hình × 3 yêu cầu; ảnh lớn có thể tốn thêm quota. Dừng không thu hồi yêu cầu đã gửi. Không gửi desktop, chuyển dự phòng hay thực thi phản hồi. Lỗi HTTP, mạng hoặc hết giờ bỏ các lượt còn lại của cấu hình đó. Thử Gemini chờ đọc 30 giây (tổng tối đa 35 giây), dịch vụ khác 15 giây (tổng 20 giây). Chờ lâu hơn không bảo đảm thành công, không thay đổi cơ chế điều khiển thường ngày. Chỉ gợi ý nhanh nhất khi lặp cùng mẫu đạt 3/3; một lượt mỗi kích thước không đủ xếp hạng model. JSON đơn hoặc một khối mã JSON hoàn chỉnh được kiểm tra chặt, không đoán tọa độ, không chấp nhận lệnh hay trường thừa.

   **Xem mẫu ngoại tuyến:** `MiniSkydive.exe --vision-preview` (hoặc `Xem-mau.bat`) không cần hồ sơ. Chọn **Mở JSON** để đọc lại dự đoán có thể chấm từ báo cáo v2/v3 tối đa 2 MB. Ảnh được dựng lại, phông có thể khác. × đỏ = dự đoán, + đen = tâm vùng màu dò tại máy, vòng tím = tọa độ sau quy đổi thử nếu có. Không mở ảnh, URL hay thực thi lệnh từ báo cáo.

   Báo cáo v3 bổ sung `layout` và `local`: vị trí nút lấy từ các hàng và cột màu của PNG. `zones` phân biệt trong, ngoài, nhầm nút hoặc không có dự đoán. `errors` chứa cặp sai số theo pixel ảnh gốc (xanh dương, xanh lá) cho từng giả thuyết pixel hoặc thang 0–1000 trên một hoặc cả hai trục. Cần đúng nhãn, không đoán thêm nút, cả hai tâm trong ngưỡng và trong vùng nút theo duy nhất một giả thuyết để xuất `hypothesis`. Không thay tọa độ, điểm gốc hay hành vi click. Màu gần nhau hoặc nhiều nút tương tự có thể làm sai phép dò; không dùng để tự bấm trên ứng dụng khác.

   Các trường từ v2: `stage` là giai đoạn cuối, `reason` là nguyên nhân nếu phát hiện, `finish` là mã kết thúc đã lọc, `format` chỉ cách đọc JSON. `headers_ms` và `first_byte_ms` tính từ khi bắt đầu yêu cầu, không đo token đầu. `size` từng lượt là kích thước PNG thật; `expected` và `predicted` tính theo pixel ảnh đó. `error_px` và ngưỡng 16 px quy về 768×432, `native_error_px` là sai số gốc trên hai ảnh lớn. `grid_checks` ghi cả lần đo lưới lỗi và điểm đầu tiên bị thiếu hoặc biến dạng nếu xác định được. Không ghi ảnh, khóa, câu trả lời thô hoặc tên trường lạ; có thể không xác định được nguyên nhân sâu hơn phía dịch vụ.
6. **Xác minh → Xem chi tiết** trước khi lưu. Môi trường Windows chỉ đọc, các lớp phủ có thể được nhận nhầm. Nếu chọn chỉnh thời gian chờ, Mini áp dụng mức chờ tối thiểu theo nhóm ứng dụng cho yêu cầu ảnh mới sau thao tác chuột. Không tự đổi phương thức điều khiển, không bật DOM/API. Khi vùng đích đổi ít nhất 3 lần trong 10 lần gửi hoặc dừng vì thay đổi, tăng chờ 50 ms, tối đa 450 ms. Có thể chậm hơn. Trong **Hiệu chuẩn…** có thể báo bấm sai trong 2 phút, hoàn tác chờ hoặc tắt điều chỉnh trong phiên. Chỉ giữ số đếm, độ trễ và nhóm ứng dụng trong RAM đến khi thoát, không xem lệnh đã gửi là bấm đúng.

**Xuất báo cáo:** Bấm **Xuất báo cáo** ở màn hình kết quả, kiểm tra bổ sung, khi phép đo bị dừng hoặc trong **Xem chi tiết**. Chọn JSON để xem số liệu từng lượt hoặc TXT để đọc tóm tắt. Demo cũng cho xuất thủ công nhưng không lưu hồ sơ. Xuất trước khi thử lại: mỗi lần thử thay kết quả cũ của phép đo đó, hồ sơ cũ không thể khôi phục các điểm chưa từng ghi. Không cần gọi thêm AI. Phép đo chuột dùng pixel vật lý desktop, lấy sai số lớn nhất giữa hai trục; dự đoán AI dùng khoảng cách Euclid quy về PNG 768×432, không được thực thi. `check_ms` tính cả thời gian chờ vòng lặp giao diện, không phải độ trễ phần cứng. JSON không kèm ảnh, khóa, địa chỉ dịch vụ hay phản hồi thô. Cả hai định dạng là tệp không mã hóa, có thể tiết lộ thông số máy, tên dịch vụ AI đã thử và thời gian đo; kiểm tra trước khi chia sẻ. Lưu hồ sơ mới cũng giữ số liệu từng đích, có thể tăng dung lượng hồ sơ.

### Hiệu chuẩn nhận diện trong lần mở đầu

Ở **Tiêu chuẩn** và **Chuyên sâu**, ngay sau bước đo chất lượng ảnh và trước lưới tọa độ, chọn **Bắt đầu đo** hoặc **Bỏ qua**. Mức Nhanh không chạy bước này. Với hồ sơ cũ, dùng `--calibrate` để thử; không cần xóa dữ liệu. Mục **Máy có ít biểu tượng** dùng mẫu 3 ứng dụng và kiểm chứng trên desktop một cột. Mini dựng mẫu theo DPI và tỉ lệ thu nhỏ của màn hình chính, mã hóa JPEG bằng đường chụp của ứng dụng. Mẫu có giới hạn kích thước, không phải bản sao màn hình thật. Không gọi AI trong bước này.

- Thử cân bằng trước; khi thiếu điểm thử bố cục thưa, khi thừa thử lọc chặt. Tối đa ba cấu hình. Nếu cần, lượt cuối có thể đề xuất ảnh lớn hơn (trừ cấu hình thủ công hoặc hạn chế tài nguyên), gây chậm và tăng chi phí gửi AI. Lọc thưa có thể nhầm thanh công cụ; lọc chặt có thể bỏ sót đối tượng. Không có đảm bảo cho icon tự do, taskbar ẩn, nền trong suốt hoặc nhiều DPI.
- Đạt khi đúng cạnh thanh, mỗi nhóm desktop/ứng dụng/khay khớp ít nhất 90% và không dư điểm. Đồng hồ tính là một vùng khay. Kiểm chứng cấu hình đã chọn trên mẫu khác về giao diện, vị trí thanh và bố cục; không dùng kết quả kiểm chứng để thử tiếp. Thiếu dữ liệu hoặc kiểm chứng thất bại giữ cấu hình ban đầu. Xem `shell.rounds` và `shell.validation` trong báo cáo; đây không phải tỉ lệ chọn đúng của AI.
- **Thử màn hình thật…** chỉ có trong thiết lập thật khi đã qua mẫu. Xác nhận riêng để ẩn Mini và chụp màn hình chính một lần sau 4 giây. Dọn nội dung riêng tư trước: thông báo có thể lọt vào ảnh. Ảnh không gửi mạng, không ghi vào hồ sơ hoặc báo cáo. Chọn **Sai hoặc thiếu** để loại đề xuất. **Dùng đề xuất** vẫn phải qua lưới, bảng thử và **Lưu và mở Mini**. Chế độ demo không lưu và không có bước chụp bổ sung này.
- Phiên điều khiển dùng kích thước và JPEG đã lưu; không tự chuyển điểm dò thành lệnh. Bộ dò đã xác minh cũng ưu tiên ID desktop/taskbar trong `--vision-real` cho **tệp ảnh không có vùng che, đúng kích thước màn hình chính và hồ sơ còn khớp**. Ảnh có vùng che hoặc ảnh chụp cửa sổ dùng bộ dò thông thường để không phân tích bản gốc chưa che. Không gỡ vùng che chứa dữ liệu riêng tư. Cùng kích thước vẫn có thể là ảnh máy khác. Không tự sửa tọa độ, hạ ngưỡng, gọi lại AI hoặc lặp chuột thật.

**Chạy lại:** Cài đặt → Giao diện → Hiệu chuẩn… → Hiệu chuẩn lại ở lần mở Mini tiếp theo, hoặc `MiniSkydive.exe --calibrate`. Khi mở, Mini kiểm tra hồ sơ, độ phân giải, DPI hệ thống, khung desktop ảo, số màn hình và cấu hình JPEG. Thay đổi khi đang chạy có thể buộc phải mở lại Mini. Chỉ điều khiển từ ảnh màn hình chính, kể cả khi đã đo màn hình phụ. **Khôi phục hồ sơ trước** dùng lại một bản đã xác minh phù hợp bố cục từ lần mở kế tiếp, không khôi phục khóa AI hay Windows. Không thể khôi phục bản khác phiên bản hoặc khi chưa lưu hai lần với cùng bố cục. Nếu đo thất bại, **Mở • khóa click** không phải chế độ chỉ đọc: bàn phím và các thao tác khác vẫn có thể chạy.

**Trước khi bấm:** Với lệnh chuột theo tọa độ gửi qua phiên Windows đã hiệu chuẩn, Mini giữ tối đa 24 ảnh tham chiếu nén (tối đa 16 MiB cho bộ đệm này), đối chiếu mã ảnh gốc, trạng thái dừng, dấu thời gian nhập liệu trong lúc xác minh, cửa sổ phía trước và vùng nhỏ quanh đích với ảnh mới, kể cả hai đầu kéo. Không gửi thêm ảnh xác minh này cho AI. Ảnh quá 30 giây, đã bị loại, đổi cửa sổ, đổi màn hình hoặc có biến động lớn sẽ khiến lệnh bị từ chối và các lệnh sau trong cùng đợt bị bỏ qua. Kiểm tra mất thêm thời gian, có thể dừng nhầm khi có animation, không phát hiện được hai nút giống nhau, sai suy luận hay mọi thay đổi sau lần kiểm tra cuối. Các luồng riêng như Sudoku và Minecraft có kiểm tra riêng, không dùng chung phép so sánh vùng ảnh này. Lịch sử tác vụ thông thường vẫn tuân theo chính sách lưu ảnh của ứng dụng.

**Hiệu ứng Windows** là lựa chọn riêng trong hộp Hiệu chuẩn, mặc định không thay đổi. Chỉ sau khi xác nhận, Mini lưu dấu khôi phục trước khi tắt hiệu ứng vùng nội dung cho tài khoản Windows. Có thể ảnh hưởng ứng dụng khác và khả năng tiếp cận, không đảm bảo tăng tốc. Dùng **Khôi phục hiệu ứng đã tắt** trước khi gỡ Mini hoặc chỉnh trong Trợ năng của Windows. Không đổi DPI, độ phân giải, UAC hoặc tốc độ chuột.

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

### Đọc màn hình bằng Rust và DXGI

Chạy `windows\build_native.bat` để tạo cả hai DLL. Sau đó mở lại Mini bằng `windows\start_windows.bat`. Bản EXE đóng gói sau bước này cũng chứa hai DLL. Đặt `MINISKYDIVE_DXGI=0` trước khi khởi động để dùng MSS/GDI và vẫn giữ tăng tốc thu nhỏ ảnh.

- Khi bật Live hoặc đang làm việc, Mini đọc màn hình chính qua DXGI Desktop Duplication, mục tiêu 30 lần/giây. Windows có thể cung cấp ít ảnh mới hơn khi màn hình ít thay đổi. Màn hình xoay hoặc mất quyền truy cập DXGI sẽ dùng MSS/GDI. Mini thử lại DXGI sau 10 giây.
- Bản mới giữ khung hình gần nhất trên GPU và đọc lại điểm ảnh về RAM khoảng 10 lần/giây khi có thay đổi, hoặc ngay khi cần xác minh. Khi tắt Live, Mini không truyền ảnh nền liên tục. Vẫn có ảnh ban đầu và ảnh được yêu cầu cho tác vụ. Khi tắt Live và không có việc, Mini nhả phiên DXGI.
- Khi dùng DXGI, Mini so sánh ảnh thu nhỏ với ảnh đã gửi. Mức thay đổi tối thiểu 0,5%, chờ hình ổn định khoảng 100 ms và cách nhau ít nhất 750 ms giữa hai ảnh tự động. Khi cần xác minh sau thao tác, Mini đợi lượt đọc mới, không áp dụng bộ lọc ảnh tự động. Một thông báo không có ảnh giữ kết nối với dịch vụ trên máy khi màn hình tĩnh.
- Bộ định tuyến HTTP Agnes → Gemini → xKiro giữ tối đa ba ảnh khác nhau mới nhất cho mỗi yêu cầu, giữ nguyên phần chữ và lịch sử gốc. Giới hạn này không thay đổi quota của nhà cung cấp. Cấu hình API tùy chỉnh và đường truyền âm thanh dùng cơ chế riêng.
- Đo tại máy bằng `.venv\Scripts\python.exe windows\benchmark_desktop.py --samples 32 --seconds 8 --edge 1600 --quality 75`. Giữ ô thử ở giữa màn hình không bị che. Phép đo so sánh thời gian yêu cầu ảnh đến khi có JPEG, kiểm tra độ sáng điểm giữa và đếm lượt đọc, cập nhật và JPEG được chọn. Không gửi ảnh lên mạng. Dùng `tests/test_windows_desktop.py` để thử cổng gửi ảnh với đồng hồ và WebSocket giả lập.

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

### Câu cá trong Minecraft Java chơi đơn (thử nghiệm)

* Thả cần trước, đứng yên, giữ tâm ngắm trên mặt nước và phao đỏ trắng gần giữa màn hình. Gõ hoặc nói **“câu cá”** hoặc **“Minecraft, câu cá”**. Dùng chế độ điều khiển trên Windows, phím chuột phải mặc định.
* Mini chờ tối đa 30 giây để bạn quay lại Minecraft Java chơi đơn. Đóng túi đồ bằng E (phím mặc định) hoặc bấm **Trở lại trò chơi** trên menu tạm dừng, rồi thả chuột và các phím di chuyển. **Esc sẽ hủy tác vụ**. Khi đã nhận ra phao, Mini báo đang canh cá cắn. Nếu chuyển khỏi game sau khi bắt đầu, Mini dừng và cần lệnh mới.
* Nếu đã thả phao và đang ở menu tạm dừng, có thể nói **“Trở lại trò chơi rồi câu cá”**. Mini chỉ thử bấm một lần khi hai ảnh liên tiếp có cùng nút trên menu Minecraft Java chơi đơn. Nếu bố cục khác hoặc game vẫn tạm dừng, Mini chờ bạn tự trở lại game. Lệnh ngắn “câu cá” không tự bấm menu.
* Mini theo dõi một lượt, tối đa 2 phút. Khi nhận ra phao chúi xuống hoặc chìm dưới nước, Mini gửi một lần nhấp phải rồi dừng. Không cần giường hoặc bầu trời. Không tự thả lại, không xác nhận vật phẩm đã vào túi. Nhấn Esc để dừng.
* Đây là một Action cục bộ. Mini lấy vùng ảnh quanh phao với nhịp mục tiêu 30 lần/giây, đo độ dao động của phao rồi kiểm tra chuyển động và màu sắc. Không gọi mô hình trên từng khung hình. Mất dấu đơn thuần không đủ để giật cần. Shader, gói tài nguyên, phao quá xa, trời tối, mất khung hình hoặc cửa sổ bị che có thể làm Mini bỏ lỡ.
* Lệnh riêng **“Minecraft, câu cá rồi đi ngủ khi trời tối”** chỉ dùng ở Overworld ban ngày. Cần thấy giường xanh hoặc đỏ có gối trắng trong tầm với và trời sáng hoặc bờ cỏ. Mini canh một lượt, theo dõi ánh sáng tối đa 15 phút, có thể xoay góc nhìn và thử dùng giường một lần. Không tự đi lại. Việc xoay và ngủ trong game chưa được xác minh trực tiếp.

Có thể phát lại đoạn video cục bộ để kiểm tra bộ dò mà không điều khiển game. Đặt thời gian bắt đầu sau khi đã thả phao và đứng yên. Công cụ thử cần Python có NumPy, Pillow và OpenCV. Bản Mini chạy bình thường không cần OpenCV.

```powershell
python windows/replay_fishing.py cast.mp4 --segment 0 15 --segment 20 35
```

### Minecraft Java single-player experiment

In a safe flat grassy area, face a visible tree with a brown trunk and green leaves. Use the default first-person view and WASD bindings. Say or type “Minecraft, đi tới cây gần nhất”. Return focus to the game within seven seconds. The foreground title must identify Minecraft single-player and the pointer must be hidden. Press Esc to stop.

The controller uses local pixel colours and the apparent width of visible trunks to choose a target. It tries up to 18 short W/A/D presses and checks each new frame. It cannot measure true distance, plan around obstacles, detect every hazard or guarantee the closest tree. Keep away from cliffs, lava, mobs and valuable worlds. Other textures, lighting, languages and overlays may prevent recognition. No model training or game modifications are involved.

## Option 2 · Run from Source on Windows

```bat
git clone https://github.com/YIZ006/MiniSkydive-support-VN.git
cd MiniSkydive-support-VN
windows\install_windows.bat
windows\start_windows.bat
```

The batch launcher uses port 8790 when available. If another session is using it, the new session gets its own local port, printed at startup. Set `PORT_BRAIN` before launching to select a fixed port. Closing the floating bar requests shutdown of an automatically started backend if no other sessions are using it.

### HTTP model priority on Windows

With the Gemini OpenAI-compatible endpoint configured in **Cài đặt → Nâng cao**, `start_windows.bat` tries Agnes AI first, then Gemini, then xKiro when a request is rate limited. Each service may receive the task, conversation context and screenshots. MiniSkydive sends up to the three newest images to xKiro using `qwen/qwen3.8-omni-flash:free` by default. Voice transcription keeps the configured ASR provider.

Right-click the floating bar and choose **Cài đặt → Khóa AI** to enter or replace the Agnes or xKiro key. The dialog does not display existing secrets. Keys are protected with Windows DPAPI for the current user and stored under `%LOCALAPPDATA%\MiniSkydive`. If a saved key is absent, the backend checks `AGNES_API_KEY` or `XKIRO_API_KEY`. Keep the Gemini key and model in **Cài đặt → Khóa AI** and **Nâng cao**, or `.env.local` fields. The optional model overrides are `SKYDIVE_AGNES_MODEL` and `SKYDIVE_XKIRO_MODEL`.

Missing keys are skipped. A 429 pauses that provider for the Retry-After interval, or 60 seconds by default. Each new request starts at the first available provider. A partially streamed command is never replayed. Other errors such as an invalid key are reported directly. To use only the original HTTP configuration, set `MINISKYDIVE_AUTO_ROUTE=0` before launch. Custom endpoints, Realtime and the separate Agnes trial retain their own behavior.


### Offline desktop and taskbar geometry trial

This is a separate reviewer, not a change to the live assistant or Vision v5. Run
`python scripts/check_shell_layouts.py --csv shell-layouts.csv` from the repository
root to measure synthetic layouts. The first 14 cases were used during development;
the five challenge configurations reuse the same renderer and are not real PCs.
Each point can match one graphic rectangle, excluding captions and clock text.
The clock therefore counts as an extra tray point. `hidden` in `found` means
no bar was detected, not proof that one is hidden. The scale column describes
the renderer, not tested Windows DPI virtualization. Timings exclude image loading.

For manual trials run `python windows/vision_shell_check.py` with `src` on
`PYTHONPATH`, or build separately with `python -m PyInstaller --onefile --windowed
--noupx --name MiniSkydive-Shell-Check --paths src --specpath dist/build/shell-check
--workpath dist/build/shell-check/obj --distpath dist/shell-check windows/vision_shell_check.py`.
Use an original single-monitor screenshot, review false and missing marks, then
export one JSON per image. The report includes geometry, processing time and manual
annotations but no image bytes or source filename. Positions can expose layout;
inspect before sharing. Geometry alone cannot reproduce visual errors. Unsigned
builds may be blocked. Do not disable Windows protections to run them.

Grid detection requires repeated rows and columns; taskbar detection requires at
least four regularly spaced apps and a visible boundary. Sparse layouts, transparency,
compression and repeated UI patterns can cause misses or false positives. Candidate
regions can share a function. Image positions are not validated input coordinates.

### Interpreting local event logs

A persistent desktop history can receive events from more than one session.
In newly written JSONL, use **event_id** for identity, **writer_id** to group
records from one active history writer, and **idx** as that writer's local
counter. Use line order for append order and **ts** for event time; these need
not be the same. Older logs are not rewritten.
