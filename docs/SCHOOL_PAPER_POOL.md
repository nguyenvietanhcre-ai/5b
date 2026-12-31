# Kho phương án đề theo trường

Hệ thống giữ tối đa20phương án có phiên bản cho mỗi trường trong `practice_schools.SCHOOLS` (hiện9trường). Ma trận và thang điểm hiện hành được giữ nguyên. Mỗi phương án là danh sách phiên bản câu theo vị trí; không tạo bài cá nhân, trừ ví hoặc gọiAI khi chuẩn bị kho.

## Cấp đề

`cdnc_school.build` lấy danh sách câu còn mới đối với học sinh bằng cơ chế danh tính câu hiện có, bao gồm câu gốc, các biến thể trả lời và các liên kết tương đương đã duyệt. `school_paper_pool.pick` chọn phương án sạch phù hợp với lịch sử chuyên đề. Khi chỉ1–2vị trí xung đột, bộ vá giữ các vị trí còn lại, chọn câu đúng dạng và đúng mức rồi kiểm tra lại toàn đề. Nếu không có phương án hợp lệ, dùng bộ ghép động cũ.

Mọi phương án đều kiểm tra đủ vị trí, dạng trả lời, mức độ, danh tính/câu gốc không lặp và các nhóm nội dung thường gặp. Fast path chỉ cấp đề đúng mức; khi phải thay+3và+3+cho nhau, bộ ghép động xử lý số vị trí thay thế tối thiểu. Không hạ chống trùng hoặc yêu cầu chuyên đề để đạt số lượng20. Kho dùng thử cố định giữ đường cấp riêng.

`school_preparation` và bước ghi hiện có vẫn kiểm tra owner,CSRF,nguồn,lịch sử,quyền,lượt tặng và xác nhận ví. Bài cá nhân, đồng hồ, snapshot và trừ lượt chỉ phát sinh trong giao dịch cấp bài thành công. `requestKey` và receipt tiếp tục bảo vệ retry.

## Phiên bản và lưu trữ

Các phương án chỉ chứa tham chiếu phiên bản câu, fingerprint và dữ kiện nguồn. Dùng bảng `public_metadata_snapshots_v1` với khóa có sẵn `(source_identity,generation,tag)`, namespace `school-pool:<identity>`,generation0vàtag gồm phiên bản pool/mã trường. Tối đa90KiB cho một trường. Không thêm migration hoặc bảng tài khoản.

Hash cấu hình gồm blueprint,rubric và chính sách chuyên đề. Thay cấu hình làm phương án cũ ngừng cấp và tạo lại kho qua worker metadata. Bổ sung câu giữ các phương án nguồn còn hợp lệ và làm mới dần; câu bị thu hồi hoặc thay type/mức bị loại khi kiểm trước cấp. Các phương án từng dùng thay mức được xét lại khi nguồn đổi. Đề cá nhân đã cấp giữ snapshot cũ.

Pool đọc tối đa20phương án cho một trường. Tác vụ nền chuẩn bị tối đa một phương án mỗi bước bằng snapshot đọc, sau đó CAS theo nguồn/cấu hình/nội dung trước khi ghi. Không ghi đè tác vụ khác khi có cạnh tranh hoặc nguồn đổi. Vòng metadata hiện có tiếp tục điều phối lịch; không lập thêm alarm độc lập. Pool namespace được bảo vệ khỏi thao tác dọn các projection hết revision.

## Vận hành và kiểm chứng

Cloud có endpoint operator `POST /__ops/school-paper-pool` với `{"action":"step"}` hoặc `{"action":"status"}`. Dùng xác thực operator hiện có, kiểm đúng tenant và phản hồi `no-store`. Một lần step chỉ chuẩn bị tối đa một phương án. Native gọi `school_paper_pool.warm(path,limit=1)` trong bộ chạy metadata.

Số20là số phương án khác nhau, không phải20đề hoàn toàn không dùng lại câu trong toàn kho. Các trường thiếu nguồn đúng dạng/mức có thể có độ giao nhau cao giữa các phương án; học sinh đã gặp câu vẫn không được cấp lại tự động. Nếu nguồn không đủ, quá trình chuẩn bị ghi trạng thái `limited`, giữ nhánh động và không bịa thêm câu/biến thể.

Kiểm thử cốt lõi: `python -m unittest test_school_paper_pool` (PYTHONPATH có `tests/`), hồi quy ghép trường/biến thể/quyền/ví/metadata và thử thực tế Workerd với nguồn giả. So sánh thời gian cấp bài và engine `rowsRead/rowsWritten` trong cùng measurement epoch, tách chi phí dựng kho khỏi cấp bài. Native fetched rows không được gọi là Cloud billed rows. Tỷ lệ dùng bộ sẵn phải ghi rõ tập tài khoản/lịch sử, không suy thành tỷ lệ production từ người mới chưa có lịch sử.
