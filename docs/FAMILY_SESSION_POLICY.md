# Phiên đăng nhập gia đình và khôi phục mật khẩu

Chính sách được người dùng xác nhận ngày 26/12/2026: đăng nhập bằng email,
thiết lập/đổi mật khẩu 5BMath và khôi phục qua email không tự đăng xuất các
thiết bị khác. Phụ huynh chủ động quản lý thiết bị hoặc đăng xuất tất cả trong
Góc Phụ Huynh khi cần. Chính sách này chỉ áp dụng tài khoản gia đình, không
thay đổi quy trình tài khoản quản trị/giáo viên hay xử lý tài khoản bị khóa.

Popup Mở Góc Phụ Huynh và màn chọn hồ sơ có Quên mật khẩu. Màn chọn hồ sơ
có Đăng xuất / Dùng tài khoản khác, chỉ đăng xuất trình duyệt hiện tại. Các
route forgot/reset phải hoạt động khi còn phiên học sinh được ghi nhớ.

Khôi phục cần liên kết email còn hạn, dùng một lần. Sau khi đặt mật khẩu
mới thành công, trình duyệt xác nhận nhận phiên phụ huynh như luồng hiện có.
Các phiên con hoặc phụ huynh khác giữ cookie, CSRF, context, quyền, hồ sơ
được chọn, giới hạn childOnly và thời hạn. Không suy quyền phụ huynh từ
việc đang giữ phiên học sinh.

Thay mật khẩu tăng auth_revision và chuyển tiếp chỉ các thiết bị hợp lệ ở
revision trước trong cùng giao dịch. Không hồi sinh thiết bị đã thu hồi,
revision cũ không hợp lệ hoặc hết hạn. Liên kết khôi phục cũ được tiêu thụ,
thư reset đang chờ được hủy; mật khẩu cũ không dùng để đăng nhập lại.
Đổi mật khẩu thông thường chỉ xoay token/CSRF/context của trình duyệt thao tác.

Không xóa ví, gói, hồ sơ, đề hoặc bài làm khi đổi/khôi phục mật khẩu. Kiểm
thử phải bao gồm học sinh đọc/nộp bài đồng thời phụ huynh khôi phục, và
chứng minh đăng xuất tất cả do phụ huynh chủ động vẫn chặn được phiên cũ.

Tham chiếu kiểm thử: test_password_reset_autologin.py,
test_google_password_onboarding.py, test_mail_delivery.py,
test_reset_owned_exam_read.py và test_submit_reset_guards.py.
