# Sửa bản đồ kỹ năng và kiểm soát lượt đọc — 15/12/2026

Bản đồ phụ huynh từng tra một câu bằng cách đọc lại toàn bộ kho CĐNC. Luồng báo cáo chạy trong giao dịch ghi nên bộ đệm công khai chỉ dành cho đọc không được dùng. Lượt đọc SQL Free đã hết, dẫn tới HTTP503; gateway dùng màn hình bảo trì khi backend không khả dụng.

## Thay đổi

- `cdnc_semantics.version_tag` tra bằng khóa `version_id`, giữ tag biên tập ưu tiên và kết quả canonical/skills.
- `TransactionMemo` dùng lại SELECT nhỏ trong đúng một kết nối/giao dịch; tối đa128 hàng/mục,512 mục, khoảng1MiB dữ liệu. Không dùng cho autocommit hoặc SQL có hàm thời gian/ngẫu nhiên. Mọi ghi/DDL/ranh giới giao dịch xóa cache. Có token thay đổi chung trong request DO để quan sát cả ghi qua kết nối lồng nhau; tham số khác kiểu không dùng chung kết quả.
- Không ghi lại evidence nếu các giá trị chiếu không đổi. Thay đổi điểm, lần làm đầu và trợ giúp vẫn được cập nhật như trước.
- Kiểm rút câu theo đúng ID thay vì đọc toàn bộ danh sách rút cho mỗi câu.
- Metadata luyện tập dùng cache công khai theo đúng identity/generation; quyền/số dư/lịch sử người học luôn đọc trong phạm vi hiện tại. Writer chỉ dùng được cache đã xuất bản từ một snapshot đọc, không đưa dữ liệu chưa commit vào cache.
- Danh sách trường chỉ lấy các trường JSON hiển thị, không tải toàn bộ nội dung đề. Pin nguồn, chọn chuyên đề và bộ trial chỉ lấy metadata của tập ID đang xét qua `json_each`, không đọc toàn kho không liên quan.
- Migration0089 chỉ thêm10 chỉ mục cho lịch sử/bài đang làm/đợt mở/hạn dùng. Cleanup trial dùng tập ID từ các nhánh có chỉ mục. Không tạo bảng hoặc thay hàng nghiệp vụ.
- CI có kiểm tra ngân sách công việc khi tra một tag trong kho4.000 câu; kiểm cache/rollback/ghi lồng nhau/khác tài khoản/giới hạn bộ nhớ; `check_read_queries.py` chặn SELECT toàn bộ mới chưa có hợp đồng rà soát.

## Số đo và nghiệm thu

Các phép đo sau dùng bản sao dữ liệu và cùng đồng hồ, không phải số liệu billing hay CPU của production.

| Luồng | Trước | Sau | Bảo toàn kết quả |
|---|---|---|---|
| Hai lần mở bản đồ |85,31s;3.099SQL;440 lần quét kho|0,229s;1.112SQL;0 lần quét kho|Hash toàn bộ phản hồi giống nhau|
| Evidence khi mở lại|40 hàng bị ghi lại|0 hàng thay đổi|Điểm/kỹ năng/giải thích giữ nguyên|
| Kiểm quyền100 câu|1.401SQL|509SQL|Kết quả giống nhau|
| Kho SGK và tùy chọn luyện tập|Đối chứng snapshot|Khớp hash đối chứng|Giữ nguyên tập câu và tùy chọn|

Native QA có dữ liệu lịch sử: HTTP bản đồ694ms lần đầu/120ms lần sau. Runtime Worker thật trên máy:1.800ms/741ms. Cả hai trả27 kỹ năng/54 nhiệm vụ/11 lịch sử; số lượng phản ánh dữ liệu kiểm thử, không phải cam kết cho mọi hồ sơ. Ba tab đạt18 tổ hợp kích thước từ320px tới1440px, gồm dọc/ngang; guest401 và hồ sơ con không thuộc gia đình404. Worker đạt thêm49 ca vai trò/trang/kích thước. Không lỗi JavaScript.

Image native cuối chạy813 lượt kiểm thử/805 test riêng biệt,0 lỗi/0 bỏ qua. Adapter61 test đạt,5 test kho native riêng tư được bỏ qua trong bộ public theo thiết kế; có gate native riêng. Thêm4 SEO/tooling, JS/typed answers/bảo trì gateway và Composequiet đạt. Kết quả CI và deployment phải đối chiếu với commit phát hành; tài liệu này không thay thế kiểm tra trạng thái máy chủ.

Localhost đã chuyển sang image mới với sao lưu lạnh ba DB và đối soát tất cả hàng nghiệp vụ/cột/schema cũ. Chỉ thêm một migration/10 index, cho phép hai timestamp vận hành mail đổi như quy trình trước. Giữ dữ liệu, quyền, số dư, đề/cursor, volume, env/secret và LAN; không nhập lại snapshot vào máy đang chạy.

## Rà soát và cách ngăn tái diễn

Đã lập danh mục tĩnh toàn bộ backend:175 tệp ở mốc audit,1.992 điểm gọi SQL,105 câu động và33 ứng viên SELECT không điều kiện. Đây là danh mục để rà soát, không đồng nghĩa mọi SELECT này sai hoặc toàn bộ1.992 chỗ đã được đo tải. Query plan cho thấy lịch sử đề thường/đề trường đã có index; đã bổ sung index cho các điểm thiếu trên.

Các SELECT còn lại gồm dữ liệu tham chiếu, thống kê quản trị, xác minh/xuất kho và chuẩn bị snapshot. Chúng phải chạy một lần theo lô hoặc ngoài luồng thao tác nhạy cảm; không được đặt lại trong vòng lặp tra từng câu. Hợp đồng trong `scripts/read-query-contracts.json` lưu fingerprint/mục đích; sửa dòng không làm lách kiểm tra. Kiểm tĩnh không phát hiện đầy đủ SQL động, truy vấn tương quan, N+1 qua lời gọi hàm hoặc polling từ frontend. Vì thế các gate chức năng/quyền/SQL budget và kiểm query plan vẫn bắt buộc.

Các lớp xử lý lâu dài:

1. **Tra cứu cá thể:** khóa/index hoặc batch đúng tập ID; không nạp cả kho để tìm một phần tử.
2. **Dữ liệu công khai:** projection theo revision, chuẩn bị ngoài writer; không cache quyền/ví/clock/đáp án chung giữa người dùng.
3. **Danh sách và lịch sử:** giới hạn/cursor; tách chi tiết khỏi metadata; tránh tính lại lịch sử không đổi.
4. **Tác vụ nền:** lấy đúng tập đến hạn bằng index, no-op không ghi; kiểm soát tần suất theo lịch nghiệp vụ.
5. **Nghiệm thu:** so sánh dữ liệu đầu ra và ghi thực tế; đo cold/warm, dữ liệu lớn, thu hồi quyền, retry/concurrency; CI ngăn hồi quy trước khi phát hành.

Không hứa mọi chức năng sẽ không còn scan: tổng hợp toàn kho, sao lưu và kiểm chứng học liệu cần đọc dữ liệu. Cũng không thể bảo đảm lưu lượng không giới hạn trong quota Free; cần đo mức dùng theo ngày/lưu lượng thực sau reset để đặt ngân sách vận hành. Không dùng đổi tenant/import lại DB để né quota.

## Giới hạn khi phát hành

Giữ Cloudflare Free. Hạn mức SQL5triệu hàng đọc/100nghìn hàng ghi mỗi ngày, reset00UTC/07VN theo [Cloudflare](https://developers.cloudflare.com/durable-objects/platform/pricing/). Quota đọc ngày15/12 đã hết trước bản sửa; deploy mã không đặt lại quota. Do đó kiểm chức năng trực tiếp trên5bmath.vn còn chờ07:00 ngày16/12 và xác minh lại sau reset. Không ghi là website đã hoạt động bình thường chỉ vì deploy thành công hoặc QA đạt.

Không nâng gói, kích hoạt R2, gọi AI/gửi mail test hoặc chuyển video.149video CĐNC tiếp tục hoãn theo lựa chọn trước. Bằng chứng có dữ liệu riêng tư/ảnh/fixture/cookie QA/backup giữ trong thư mục công việc cục bộ, không vào Git.
