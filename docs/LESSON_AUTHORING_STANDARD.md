# Chuẩn soạn và lưu bài giảng Toán 5BMath

Áp dụng từ yêu cầu ngày 13/11/2026. Đây là quy ước mặc định cho những lần người dùng đưa đề Toán để giải/soạn trong dự án. Chỉ đạo riêng mới nhất được ưu tiên. Không cần xin lại xác nhận để soạn và lưu nháp; công bố lên website là bước riêng.

## Cấu trúc bắt buộc

Đề bài phải giữ đủ dữ kiện, câu hỏi, đơn vị và nguồn. Mỗi bài giảng có ba phần theo đúng thứ tự, **cả ba đều có khung**:

1. **Định hướng tư duy**: câu hỏi dẫn dắt để nhận ra đại lượng/quan hệ và chọn cách giải; không chép lại toàn bộ phép tính. Có câu “Em thử nghĩ” phù hợp, không bắt học sinh bấm mới được đọc lời giải.
2. **Điểm mấu chốt**: một ý quyết định và một lưu ý dễ nhầm; bài phức tạp có thể thêm ý thực sự cần thiết. Không dùng lại nhãn “Key vấn đề”.
3. **Bài giải chi tiết**: từng bước giải thích phép tính, công thức/đơn vị, hình sát bước đang giảng; đáp số. Theo chỉ đạo ngày 21/11/2026, không hiển thị phần “Thử lại” cuối bài giải trên mọi màn hình hoặc trong các tệp tải về; vẫn tự kiểm toàn bộ dữ kiện khi soạn. Theo chỉ đạo ngày 20/11/2026, không thêm mục “Em thử vận dụng”, câu vận dụng hoặc gợi ý/đáp án riêng của mục này trong bài giải trên các màn hình.

Bài đơn giản viết ngắn; không kéo dài để lấp khung. Tham khảo `PHUONG_PHAP_GIAI_TOAN_TIEU_HOC.md` và hai tập trong Learn. Ưu tiên số học/sơ đồ phù hợp lớp. Nếu đề thiếu hình hoặc mâu thuẫn, lưu bản mô tả vấn đề và hỏi phần thiếu, không tạo một lời giải hoàn chỉnh giả định là đúng.

## Hình và giao diện

- Bài hình học có hình đúng quan hệ, tên điểm/ký hiệu và mô tả hỗ trợ đọc màn hình. Không đo ảnh để suy ra dữ kiện không có trong đề.
- Bài khác dùng sơ đồ đoạn thẳng, quãng đường, bảng hoặc minh họa trạng thái khi có ích. Nhãn và ký hiệu phải đủ hiểu khi không phân biệt được màu.
- Dùng token Vườn Toán trong `frontend/styles.css`. Ba khung có cùng nhịp lề/bo góc; tư duy xanh nhạt, mấu chốt cam nhạt, giải chi tiết nền sáng viền rõ.
- Nội dung chính có sẵn trong HTML, không phụ thuộc JavaScript. Tương tác chỉ bổ trợ. Kiểm tra điện thoại, tablet và desktop, cả dọc/ngang. Mẫu hiện tại trong `work/solution-format-review-20261113/`.

## Kho dữ liệu cục bộ

**Database cho bài mới từ 21/11/2026:** `content/lesson-library-clean/lessons.sqlite3`. Kho này đã loại 2.475 bài mẫu thuộc lô `5bmath.samples.20261119.*` và hình không còn liên kết. Kho cũ `content/lesson-library/lessons.sqlite3` giữ nguyên để lưu trữ và phục vụ các công việc đang tham chiếu; không dùng kho cũ làm seed hoặc mặc định cho bài mới. Không nhập lại lô 2.475 câu đã bỏ. Các đầu ra video/ảnh và nguồn SGK, Learn, Exams, design, outputs được giữ nguyên. Toàn bộ thư mục kho và các bản xuất giữ cục bộ/được Git ignore vì có học liệu người dùng cung cấp. Mã quản lý kho: `backend/lesson_library.py`. Đây là kho soạn bài riêng, **chưa phải database đang phục vụ học sinh** và không tự liên kết quyền Free/VIP hoặc nộp bài.

| Bảng | Vai trò |
|---|---|
| `lesson_documents` | ID ổn định của bài giảng |
| `lesson_revisions` | Phiên bản, khối lớp, nhãn nháp, nguồn và cây nội dung JSON |
| `lesson_media` | Hình SVG gốc, MIME và SHA-256; nội dung nằm ngay trong DB |
| `lesson_revision_media` | Hình thuộc chính xác phiên bản nào |

Không lưu một trang HTML hoàn chỉnh làm dữ liệu bài giảng. Nội dung có `prompt`, `overview`, `sections`; mỗi section có khóa ngữ nghĩa cố định `thinking`, `key`, `detail` và tiêu đề chuẩn. Renderer sinh ba khung, độc lập với nội dung.

Các khối hiện hỗ trợ: `text`, `element` với danh sách tag/attribute cho phép (đoạn văn, nhấn mạnh, danh sách bước, bảng, callout, câu hỏi và gợi ý), `media` tham chiếu SVG theo SHA, `math` gồm LaTeX và MathML đã kiểm. Không nhận script, handler, style tùy ý hoặc URL ngoài trong cây nội dung/SVG. Công thức trong ba mẫu hiện tại dùng văn bản Unicode; phân số phức tạp nên dùng `math`.

Ví dụ phần metadata và section (lược bớt nội dung):

```json
{
  "schemaVersion": 1,
  "id": "bai-toan-on-dinh",
  "revision": 1,
  "grade": 5,
  "status": "draft",
  "reviewerType": "assistant",
  "title": "Tên bài",
  "eyebrow": "TOÁN LỚP 5",
  "sourceLabel": "Đề người dùng cung cấp",
  "source": {"kind": "user-provided", "independentTeacherReview": "pending"},
  "prompt": [{"type": "text", "text": "Đề bài đầy đủ"}],
  "overview": [],
  "sections": [
    {"key": "thinking", "title": "Định hướng tư duy", "blocks": [{"type": "text", "text": "Cách tiếp cận và câu tự nghĩ"}]},
    {"key": "key", "title": "Điểm mấu chốt", "blocks": [{"type": "text", "text": "Quan hệ quyết định và lỗi dễ nhầm"}]},
    {"key": "detail", "title": "Bài giải chi tiết", "blocks": [{"type": "text", "text": "Các bước và đáp số"}]}
  ]
}
```

Bundle nhập có `{schemaVersion:1, lessons:[...], assets:[...]}`. SVG trong assets có `sha256`, `mimeType: image/svg+xml`, `base64`. Bản thực tế đầy đủ tham khảo `content/lesson-library/sample-lessons.json`; mẫu lược trên chỉ giải thích trường dữ liệu, không thay mẫu biên tập đầy đủ.

## Quy trình mặc định mỗi lần nhận đề

1. Đọc đúng đề/ảnh, ghi nguồn và kiến thức phù hợp. Tự giải và thử lại độc lập với đáp án kèm theo.
2. Soạn ba phần, hình và câu tự nghĩ; kiểm hình với lời giải và không ghi sai tình trạng duyệt.
3. Tạo bundle trong `content/lesson-library-clean/`, chọn ID mới cho đề mới. Nếu sửa cùng bài, tăng revision; giữ phiên bản trước. Một revision khác nội dung sẽ bị từ chối, nhập lại cùng nội dung không nhân bản. Toàn batch được ghi nguyên tử.
4. Nhập nháp, xuất JSON/HTML từ chính database, xem lại nội dung và giao diện. Không đánh dấu giáo viên đã duyệt nếu mới do trợ lý tự kiểm.
5. Gửi người dùng bản xem để duyệt. Không tự publish, sửa live DB hay dùng API AI trả phí.

Lệnh chạy từ gốc dự án, dùng Python thật (trên máy này có thể dùng đường dẫn runtime theo README khi alias `python` không hoạt động):

Chuẩn bị `new-lessons.json` từ bài mới đã soạn trước khi chạy; lệnh nhập không tự tạo học liệu.

```powershell
python -m backend.lesson_library --db content/lesson-library-clean/lessons.sqlite3 import content/lesson-library-clean/new-lessons.json
python -m backend.lesson_library --db content/lesson-library-clean/lessons.sqlite3 export content/lesson-library-clean/export.json
python -m backend.lesson_library --db content/lesson-library-clean/lessons.sqlite3 render content/lesson-library-clean/articles.html
python -m unittest tests.test_lesson_library -v
```

`render` xuất các article có nội dung đầy đủ; trang bao cần CSS và tài nguyên chung. Bản demo đã có bộ ghép trang để kiểm xuất DB: `node work/solution-format-review-20261113/render-from-library.cjs` (sau bước `render`), tạo `5BMath-tu-database.html`. Tương tác chuyển bi hiện là tài nguyên của demo, không phải engine tương tác tổng quát trong kho. Nếu soạn bài mới cần tương tác khác, bổ sung renderer tương ứng; phần tĩnh vẫn phải đủ đọc.

## Ranh giới tích hợp website

Backend hiện tại có `question_versions.solution_steps_json`, `media_assets`, các bảng nối và renderer rich content; chưa có đủ ba section. Kho mới không thay các bảng đó. Trước khi tích hợp, cần ánh xạ **question-version → lesson-revision**, bảo toàn prompt/đáp án/chấm/quyền mở lời giải, mở rộng editor để không làm mất block, và phục vụ media đúng danh sách tài nguyên cho phép. Không copy cả thư mục kho vào frontend hay công khai SQLite.

Chưa có nút AI tự sinh trên website hoặc dịch vụ chạy nền: “tự sinh” ở phạm vi hiện tại là trợ lý mặc định soạn và lưu bài khi nhận đề trong chat dự án theo AGENTS.md. Ảnh bitmap PNG/WebP và video chưa được importer này hỗ trợ; bổ sung định dạng trước khi lưu chúng như media bài giảng. Đề gốc dạng ảnh có thể giữ ở tệp nguồn riêng và ghi nguồn trong metadata. Trước phát hành thực tế phải nghiệm thu luồng học/quyền, SEO trang công khai và quy trình release; việc lưu nháp không đồng nghĩa phát hành.

## Hình thức bài tập — cập nhật 14/11/2026

Một đáp số dùng tự nhập. Câu nhiều ý, nhiều đối tượng cần tìm hoặc nhiều kết quả dùng trắc nghiệm bốn phương án; từng phương án chứa đầy đủ nhãn, đáp số và đơn vị. Soạn ba nhiễu theo lỗi giải hợp lý và giải thích từng lỗi, không sinh số ngẫu nhiên cho đủ lựa chọn. Tự kiểm chỉ một phương án đúng với mọi dữ kiện, giữ cùng cách trình bày giữa các phương án. Bài giảng vẫn trình bày đầy đủ lời giải ba phần; lựa chọn không thay phần giải thích. Xem [quy tắc đáp án](TYPED_ANSWERS.md).

## Template slide giảng dạy — chỉ đạo ngày 15/11/2026

- Phân biệt ba vùng: **header** cố định chứa lớp/chủ đề và thương hiệu; **tiêu đề** nêu tên kiến thức với cỡ chữ lớn nhất, tình huống là phụ đề; **nội dung** gồm đề bài, hình/sơ đồ và phần đang giảng. Không trộn cả ba thành một khối tiêu đề.
- Logo chính thức đi cùng chữ **5bmath.vn** đủ lớn, dễ nhìn trên mọi slide/nhịp, cả màn hình hẹp và ngang. Tên miền là văn bản, không cần liên kết bấm; mặc định template không gắn hyperlink.
- Chỉ dùng **một Mầm Sách** làm linh vật dẫn chuyện. Chỉ thêm linh vật khác khi ví dụ có nhiều nhân vật/đối tượng thật sự cần minh họa và phân biệt; mỗi linh vật phải có vai trò trong đề, không thêm chỉ để trang trí.
- Khi phù hợp, ví dụ phải gắn với hoạt động của linh vật trên slide. Mẫu hiện tại: Mầm Sách chăm bồn hoa và làm thêm bồn hoa mới. Giữ nhất quán tình huống, lời dẫn và ví dụ.
- Giữ phong cách Vườn Toán và ba phần tư duy → mấu chốt → giải chi tiết. Với bản trình chiếu, giáo viên chủ động mở từng nhịp; học liệu đọc tĩnh vẫn đủ nội dung. Dùng hiệu ứng để chỉ vào quan hệ đang giải thích, không tự chuyển khi giáo viên chưa bấm.
- Template và demo để duyệt: `work/slide-mau-tuan12-14-20261115/v3/Template-5BMath.html`, cấu hình `TEMPLATE-5BMath.json`, demo `5BMath-demo-template-v3.html`. Đây là tệp thiết kế của dự án; chưa phải phê duyệt sản xuất hàng loạt.


## Bài giảng quay video — chỉ đạo mới ngày 15/11/2026

Áp dụng cho các bộ slide theo tuần dùng để quay video của dự án. Người dùng đã phản hồi bộ Tuần1 quá dài; đây là yêu cầu thiết kế mới, không phải phê duyệt nội dung demo Tuần11.

- Mỗi video tối đa **10 phút**. Chọn trọng tâm và ví dụ tiêu biểu, lời giảng liền mạch, không viết giáo án tổ chức lớp hoặc chờ học sinh trả lời trực tiếp. Ghi rõ thời lượng dự kiến; chưa có thu âm thì không gọi đó là thời lượng đã đo.
- Slide mở đầu **hiện sẵn toàn bộ** nội dung sẽ học, **không animation**. Có slide cuối **Tổng kết những gì đã học**; demo hiện hành cũng để tổng kết tĩnh.
- Mỗi ý/ví dụ được giải **trọn trong một slide**. Animation chỉ **bổ sung dần**, giữ nguyên phần đã mở. Đến nhịp cuối phải xem được toàn bộ ý, ví dụ và lời giải, giúp giảng viên chốt ý; không thay một khung nội dung bằng khung tiếp theo như mẫu Tuần1 cũ.
- Không dùng ô nhập, lựa chọn đáp án hay hoạt động tương tác trực tiếp trong bản quay. Quy tắc hình thức câu trả lời trong học liệu tương tác vẫn áp dụng ở bối cảnh tương tác, không ép vào video này.
- Giữ header/tiêu đề/nội dung riêng, logo 5BMath và 5bmath.vn plain text trên mọi slide; một Mầm Sách, ví dụ đời sống gắn Mầm Sách khi phù hợp. Khung quay16:9, điều khiển giảng viên nằm ngoài khung và có chế độ ẩn khi quay. Hỗ trợ bàn phím và reduced motion.
- Demo hiện hành: `work/toan5-tuan11-video/5BMath-Tuan-11-Video.html` —9slide/7vídụ, kịch bản dự kiến08:50/PDF2trang. `VIDEO-TEMPLATE.json` ghi hợp đồng thiết kế. **Chờ người dùng duyệt demo trước triển khai hàng loạt**; giữ bản v3 và Tuần1 cũ làm lịch sử.


## Hai mạch sư phạm của video — chỉ đạo tiếp theo ngày 15/11/2026

- **Bài ôn tập:** nhắc lại một lượt lý thuyết/công thức cần dùng **trước** khi làm bài tập. Sau phần nhắc nhớ, giải từng ví dụ theo đúng ba bước **Định hướng tư duy → Điểm mấu chốt → Bài giải chi tiết**, có đáp số; không thêm phần “Thử lại” cuối bài giải. Không trộn các đợt giảng lại quy tắc dài vào giữa những bài luyện.
- **Lý thuyết/bài học mới:** xuất phát từ tình huống hoặc kiến thức đã biết; **phân tích từng bước vì sao đúng rồi mới rút công thức/quy tắc**. Trên slide có thể dùng ba khung **Quan sát tình huống → Phân tích từng bước → Rút ra quy tắc**. Không bật sẵn quy tắc trước phần phân tích. Nhãn ba section ngữ nghĩa của kho vẫn giữ thinking/key/detail; nội dung ánh xạ theo thứ tự lập luận, không ép nhãn bài giải vào bài mới.
- Nếu có cách nhìn khác đơn giản, đúng và vừa sức tiểu học, giới thiệu thêm, giải thích tại sao tương đương; phân biệt **5BMath diễn giải bổ sung** với nguyên văn/ý tưởng gán cho SGK. Không đưa mẹo thiếu căn cứ chỉ để khác sách. Ví dụ hiện hành: đổi cả độ dài dải băng và độ dài mỗi đoạn về cm để hiểu phép chia cho0,01.
- Giữ các yêu cầu video trước: mỗi video≤10phút, mở đầu/tổng kết tĩnh, mỗi ý/ví dụ trọn một slide, hiện cộng dồn, giữ toàn bộ ở cuối; một MầmSách/logo+5bmath.vn plain text. Đây là chỉ đạo cách soạn, **chưa phải phê duyệt demo mới**.
- Demo hiện hành để duyệt: `work/toan5-video-theory-review/tuan11/5BMath-Tuan-11.html` (lý thuyết,8slide/09:00dựkiến) và `tuan16/5BMath-Tuan-16.html` (ôn tập,9slide/08:40dựkiến). Mỗi kịch bảnPDF2trang; chưa thu âm/đo video thật. BảnTuần11trước giữ lịch sử và có STATUS.json dẫn sang bản mới.


## Tiêu đề và hai trang đầu/cuối — cập nhật 16/11/2026

- **Bài mới/lý thuyết:** tiêu đề chính bám sát tên/nội dung bài trong SGK. Câu hỏi gợi mở hoặc tiêu đề sáng tạo đặt ở phụ đề; không dùng chúng để thay tên bài SGK. Đây là chỉ đạo cho việc soạn/sửa bài mới tiếp theo; lượt này chỉ giao sửa bản ôn tập.
- **Mở đầu bài ôn:** liệt kê cụ thể các kiến thức sẽ ôn bằng **đầu mục**, không viết nội dung chi tiết và không dùng lời chung chung như “Ôn lại lý thuyết một lượt”. Phần nhắc lại kiến thức chi tiết vẫn ở các slide kế tiếp, trước các bài tập.
- **Cuối bài ôn:** chốt lưu ý dễ nhầm và mẹo phù hợp chính bài học; bỏ ba dòng tổng kết chung “Bước1/Bước2/Bước3”. Ba bước Định hướng tư duy/Điểm mấu chốt/Bài giải chi tiết vẫn dùng ở các slide giải bài tập.
- Bản Tuần16 hiện hành được sửa ngay tại `work/toan5-video-theory-review/tuan16/5BMath-Tuan-16.html`: mở đầu5đầu mục, tổng kết6nhóm lưu ý/mẹo,9slide, dựkiến08:50, lời giảngPDF2trang. Chờ người dùng duyệt; chưa triển khai hàng loạt.


## Linh vật và tệp trình chiếu sửa được — chỉ đạo mới nhất 16/11/2026

- **Thay các mặc định chỉ dùng Mầm Sách nêu ở phần lịch sử phía trên:** mỗi bài giảng chọn ngẫu nhiên **một linh vật** trong danh sách dự án, dùng xuyên suốt bài; không đổi giữa các slide. Lưu lựa chọn và nguồn ảnh để tái xuất không bốc lại. Logo Mầm Sách trong thương hiệu chính thức vẫn giữ.
- Ví dụ có bối cảnh dùng tình huống phù hợp linh vật đã chọn; nếu không có tình huống tự nhiên, dùng sự vật/sự việc đời thường như bài tập thông thường. Không ép gán linh vật vào phép tính thuần túy; không thêm nhân vật trang trí ngoài nhu cầu của đề.
- Khi xuất bộ slide hoàn chỉnh, dùng **PPTX chỉnh sửa được**: chữ, phép tính, khung, sơ đồ là đối tượng native; có thể thêm/xóa/sắp xếp slide. Dùng logo/ảnh linh vật gốc, không thay toàn slide bằng screenshot. Kịch bản giáo viên đặt trong Notes từng slide; ghi nguồn, nhịp click và thời gian dự kiến.
- Animation native, giáo viên bấm từng nhịp, cộng dồn giữ nội dung; intro/summary tĩnh. Bảo toàn yêu cầu video≤10phút và trình tự ôn lý thuyết trước bài tập3phần.
- Trình chiếu bằng PowerPoint desktop hỗ trợ Pen/Highlighter để ghi chú/tô sáng. Kiểm trên bản sao bằng ứng dụng thực trước bàn giao; nêu phạm vi đã kiểm. Không khẳng định mọi ứng dụng đọc PPTX giữ animation/ink tương đương.
- Mẫu chuẩn **đã được người dùng duyệt ngày 16/11/2026**: work/toan5-tuan16-pptx/output/5BMath-Tuan-16-Ho-Dung-Cam.pptx,9slide/Hổ Dũng Cảm/Notes dựkiến08:50. Áp dụng mặc định cho yêu cầu làm slide giảng theo SGK về sau. Phê duyệt mẫu không tự phê duyệt mọi nội dung mới; giữ lịch sử HTML cũ.

## Phạm vi được giao sản xuất ngày 16/11/2026

Người dùng: “Duyệt mẫu PowerPoint này. Với các yêu cầu làm slide để giảng theo nội dung Sách Giáo Khoa về sau, hãy làm theo mẫu này. Trước tiên xuất slide cho tôi 10 tuần đầu”. Được phép xuất riêng đủ Tuần1–10 theo kế hoạch35tuần đã duyệt, không cần hỏi duyệt lại mẫu hay hỏi lại từng tuần. Phạm vi ban đầu là Tuần1–10; chỉ đạo tiếp theo bên dưới mở rộng đến hết Tuần35. Không được tự đăng website. Mỗi tuần là một video trọng tâm≤10phút, không biến thành giáo án đầy đủ nhiều tiết. Nội dung mới tự kiểm và lưu nháp chờ người dùng kiểm; không gắn nhãn tất cả bài mới đã được duyệt chỉ từ việc duyệt template.


## Hoàn tất các tuần còn lại — chỉ đạo tiếp theo 16/11/2026

Người dùng: “Làm nốt các slide còn lại”. Phạm vi là Tuần11–35 của kế hoạch35tuần đã duyệt, giữ mẫu PPTX Tuần16. Đã xuất25bộ/225slide tại work/toan5-weeks11-35/weekNN/output/5BMath-Tuan-NN.pptx; mỗi bộ9slide, Notes và animation hiện cộng dồn, video dự kiến08:38 (riêng mẫu Tuần16 giữ nguyên08:50). Cộng Tuần1–10 là35bộ/318slide. Mẫu và phạm vi được duyệt; nội dung mới lưu nháp, chờ giáo viên kiểm. Không suy quyền phát hành website hoặc thay ứng dụng.


## Bộ mẫu chương trình lớp 1–5 — chỉ đạo riêng ngày 19/11/2026

<!-- CURRICULUM-MCQ-OVERRIDE-20261119 -->

Người dùng duyệt khung lớp 1–4 và giao tạo mẫu toàn chương trình lớp 1–5. **Mọi câu mới trong batch `5bmath.curriculum.samples.20261119` đều trắc nghiệm bốn phương án**, kể cả chỉ có một đáp số. Người dùng còn nhắc lại riêng rằng tất cả câu Free phải là trắc nghiệm. Mỗi chuyên đề:10FreeCơbản,10FreeNângcao,10trảphí7–8,3trảphíHọcSinhGiỏi9–10. Giữ ba nhiễu có lý do theo lỗi giải, kiểm duy nhất, đúng kiến thức lớp và đa dạng bối cảnh. Bài giảng/lời giải giữ ba phần chuẩn. Đây là ngoại lệ cho batch mới, không sửa các bài làm/lựa chọn/phiên bản lịch sử. Nguồn thiếu trang dùng ví dụ tự biên soạn trong phạm vi khối đã xác nhận, không gán là nội dung SGK đã đọc hoặc giáo viên đã duyệt. Chỉ được giao sử dụng trênlocalhost; không suy quyền push/phát hành công khai.


## Bỏ phần Thử lại hiển thị — chỉ đạo ngày 21/11/2026

Áp dụng cho mọi nơi xem bài giải chi tiết (kể cả bài cũ, lịch sử, kết quả và các màn thử nghiệm) và các tệp tải về có lời giải. Bỏ tiêu đề và nội dung phần “Thử lại” ở cuối bài giải, không để khoảng trống thừa. Giữ ba khung tư duy → mấu chốt → giải chi tiết, các bước giải, hình/sơ đồ, đáp số và giải thích phương án sai khi có. Việc tự giải và kiểm toàn bộ dữ kiện là bước kiểm soát chất lượng khi biên soạn, không thêm lại thành mục cuối hiển thị cho học sinh. Dữ liệu/phiên bản gốc và bài làm cũ được giữ nguyên; áp dụng chính sách trình bày khi đọc/xuất.

## Giải tóm tắt cho câu Free đơn giản — chỉ đạo 27/11/2026

Người dùng yêu cầu bổ sung **Giải tóm tắt** để câu đơn giản không phải chia thành ba khung. Đây là lựa chọn được duyệt, không thay cấu trúc mặc định của bài cần phân tích.

- Bài ngắn có `solutionMode: "summary"`, một section `{key: "summary", title: "Giải tóm tắt", blocks: [...]}`. Viết một giải thích ngắn, phép tính và đáp số/đơn vị vừa đủ. Vẫn tự kiểm toàn bộ dữ kiện trong khâu biên tập.
- Bài cần phân tích giữ `solutionMode: "detailed"` hoặc không khai báo trường này, dùng thinking/key/detail như trước. Không ép mọi câu Free phải ngắn nếu cần lập luận.
- `backend/lesson_library.py` kiểm và render cả hai chế độ, giữ tương thích các bản nháp cũ. Không thêm Thử lại hoặc Em thử vận dụng vào lời giải/bản in.
- Bộ demo 50 câu ngày27/11 là nháp tự kiểm, chờ người dùng/giáo viên duyệt. Nhãn Free và mục đích lesson/practice/arena/group-games ghi trong metadata; chưa tự nhập vào nguồn cấp câu thật của các chức năng đó.
