# Thời gian và khả năng truy xuất

Theo UTC, 672 origin từ 17/11 đến trước 15/12/2026. Mỗi origin có 24 × 25 vị trí. Mọi AQ valid time nằm trong [slot − 45 phút, slot], slot không sau origin. Weather valid time bằng slot. Target bằng origin + h. created_at muộn hơn origin 18,46–948,79 giây và trước target đầu tiên. Đây là giờ tạo bản ghi, chưa chứng minh giờ phát ra bên ngoài. Không có dấu giờ lấy API hay giờ phát hành từng dự báo thời tiết trong provenance.

Đối chiếu toàn bộ với COPY theo grid và valid time cho đúng một hàng mỗi vị trí. 402.925 có ingested_at ≤ origin. 275 vị trí tại 150 origin có origin < ingested_at ≤ created_at (late.csv), không đạt nếu áp dụng điều kiện nghiêm ngặt phải có trong DB ngay tại origin. Không có vị trí sau created_at. Chưa thể suy ra dùng thông tin tương lai so với giờ tạo hoặc thay đổi kết quả khóa.

## 118 vị trí đúng giờ

exact.csv liệt kê từng lượt. G001 ngày 21/11 02h và 24/11 00h, mỗi khóa lặp 23 lần. G019 ngày 01/12 23h, G011 ngày 06/12 14h và G001 ngày 08/12 03h mỗi khóa lặp 24 lần. 115 lượt đạt mốc ingestion theo origin, 3 lượt đầu của ba khóa tháng 12 trễ lần lượt 28,26, 26,31 và 21,25 giây. Cả 118 đạt kiểm tra valid time. Cả 118 chưa xác minh được phiên bản tại lúc đọc.

Payload hiện tại của năm khóa có coord,observation đúng dạng backfill-air-quality.ts. research-collector.service.ts lưu response.data. Cả hai upsert theo cùng source, point, observed_at, ingested_at là CreateDateColumn. Do đó hình dạng payload cuối không chứng minh lịch sử thay thế. SQL F loại hàng đúng giờ, runner cho phép và không lọc ingestion. Cần lịch sử bất biến kèm retrieval, ingest, issue, origin và hash giá trị từng input để phân xử. Không loại 118 lượt khỏi điểm chính thức.
