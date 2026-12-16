# Phase 2 · Đã duyệt ngày 17/12/2026, thực hiện ngoại tuyến

1. Xác minh collector AQ và weather trên VM2, lưu tình trạng, độ trễ và gap qua hai chu kỳ. Kiểm tra bản sao phục hồi được trên DB dùng riêng. Dừng chuyển bước nếu thiếu bằng chứng.
2. Thống nhất cutoff trước khi lập trình. Đề xuất ưu tiên origin UTC nghiêm ngặt, ghi riêng thời gian tạo và phát. Với mọi bản ghi lưu provider, grid, valid, retrieved, ingested, issue nếu biết, revision, hash payload và đơn vị. Không suy đoán issue khi API thiếu.
3. Ghi thêm lịch sử phiên bản theo cơ chế append-only trong môi trường thử nghiệm. Khóa idempotent cho bản trùng, giữ mọi revision khác nội dung. Kiểm thử đến muộn, thay thế, thiếu và lệch múi giờ. Giữ bộ V1/V2 chỉ đọc.
4. Dùng chung phép nối theo thời điểm cho huấn luyện và phục vụ. Chỉ lấy phiên bản có bằng chứng khả dụng trước cutoff. Định nghĩa trước cách xử lý khi thiếu. Tái chạy thử 275 vị trí trễ và năm khóa đúng giờ như ca kiểm thử, không chấm lại gate chính thức.
5. So sánh song song không phát ra production. Yêu cầu không có input sau cutoff, mọi hàng truy vết được hoặc gắn cờ thiếu, không trùng khóa dự báo, replay nhất quán và có báo cáo coverage, drift, ô lưới, đơn vị. Duyệt riêng trước chuyển production. Phase 3 mới xét benchmark và ablation.

## Trạng thái sau triển khai

Đã hoàn thành kho tách biệt, schema, kiểm tra cutoff, replay, export, đối chiếu manifest và kiểm thử ngoại tuyến cho bước 2–4. Bước 1 mới kiểm chứng bản sao tệp và restore SQLite. Việc kết nối production, restore dịch vụ DB, kiểm tra hai chu kỳ và chạy song song ở bước 5 còn mở. Chưa chuyển sang benchmark hoặc thay đổi dịch vụ.

### Cập nhật sau khi truy cập VM2

Đã xác nhận collector và độ phủ AQ theo ingestion trong 24 origin. Đã chạy thử một lần API weather từ workspace. Còn mở nguồn issue time, thu liên tục vào kho có phiên bản, đo coverage nghiêm ngặt trên luồng mới, phục hồi dịch vụ DB trong môi trường riêng và chạy song song trước chuyển production.

### Trạng thái VM2 sau triển khai

Đã kiểm tra nguồn phát hành, bật lịch song song, diễn tập restore và chạy test inference. Chờ cửa sổ thật đầu tiên. Bộ kiểm tra chạy tự động, không tự chuyển pha. Chưa kết luận đủ dữ liệu cho huấn luyện.
