# Phát hành trạng thái localhost ngày 29/11/2026

Chủ dự án yêu cầu đưa toàn bộ trạng thái localhost lên 5bmath.vn, xác nhận dữ liệu website hiện tại là dữ liệu test và cho phép thay bằng bản sao localhost. Giữ Workers Free và chia nhập qua mốc đặt lại hạn mức 07:00 giờ Việt Nam ngày 30/11; không nâng gói trả phí.

Nguồn ứng dụng là bản localhost đã tích hợp SGK Free, giới hạn câu game theo tuần, VIP/VIP+, Boss luân phiên mỗi năm phút, sửa checkpoint BOT chậm và hoạt cảnh 20 linh vật/bảy Boss. Mã Cloudflare tiếp tục dùng các adapter giao dịch, video, PDF và cổng bảo trì. Nội dung còn chờ thẩm định vẫn giữ nhãn thật.

## Chuyển dữ liệu

- Chụp SQLite nhất quán, bảo toàn tài khoản và nội dung localhost; loại phiên đăng nhập và thu hồi thiết bị trong bản sao dùng trên tên miền mới.
- Bản chính có 190 bảng, 38.392 dòng sau xử lý phiên, được chia thành 356 phần có SHA-256. Đã tái tạo và so sánh từng giá trị, kiểm toàn vẹn/khóa ngoại; workerd thật đã kiểm nhập tiếp, chống lặp, sai mã và sai thứ tự.
- Các tệp đề và snapshot AI phụ trợ được lưu riêng trong SQLite Durable Object, chỉ đọc qua API có kiểm quyền hoặc operator. Database, đáp án nguồn và bộ nhập riêng không có trong tài sản Pages hay Git công khai.
- Worker tạm `5bmath-api-release-20261129` dùng tenant mới và khóa operator riêng. Production cũ được giữ nguyên cho tới khi bản mới nhập đủ, niêm phong và kiểm tra đạt.
- Đợt một đã nhập 139/356 phần; dự toán 79.681 lượt ghi. Hạn mức Free 100.000 lượt ghi/ngày bao gồm chỉ mục, nên phần còn lại chờ ngày UTC tiếp theo.
- Ngày 30/11 đã nhập đủ 356/356 phần. Đối chiếu SHA-256 trên kiểu và giá trị từng ô của cả 190 bảng, 38.392 dòng trên Worker thật khớp snapshot. Phần nguồn mở rộng gồm 1.521 tệp đề và một snapshot AI phụ trợ, chia thành 1.590 phần; phát hiện và bổ sung 87 tệp mới qua nghiệm thu PDF theo trường.
- Adapter Cloudflare hỗ trợ trạng thái giao dịch cho sổ quyền VIP; manifest mở rộng phải đủ phần mới được coi là sẵn sàng. Bộ kiểm thử Cloudflare cập nhật: 49 trường hợp, năm trường hợp cần kho riêng được bỏ qua có lý do.

## Trạng thái

Kiểm tra trước phát hành: 322 unittest Python trên nguồn localhost đạt; 46 kiểm thử Cloudflare đạt (năm trường hợp cần kho riêng được bỏ qua có lý do); workerd nền tảng, migration từ schema cũ và cổng bảo trì đạt. Bản sao đầy đủ đã nhập đủ 1.496 phần nguồn trên workerd cục bộ, đối chiếu các bảng học liệu, SGK 795/990/1.260/1.169/1.080 câu theo khối và chấm mẫu 10/10. Docker và workerd đều qua 48 lượt browser theo trang/vai trò/sáu viewport. Bộ nhập, nguồn đề, phiên bản chính sách đã lưu và tài sản in được kiểm riêng; không coi CI công khai thay cho kiểm tra nguồn riêng.

Đây là bản chuẩn bị phát hành, chưa phải xác nhận đã thay bản trên 5bmath.vn. Việc chuyển backend/Pages chỉ thực hiện sau khi dữ liệu và kiểm tra phát hành hoàn tất. Localhost và website sau chuyển vẫn là hai database riêng.

Khóa API AI, email, webhook và cấu hình bí mật không được đóng gói vào Git/Pages. Không tự phát sinh cuộc gọi AI trả phí, gửi email, tạo video hoặc giao dịch ngân hàng thật trong nghiệm thu.
