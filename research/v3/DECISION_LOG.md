# 16/12/2026

- Tách worktree từ HEAD vì checkout gốc có sửa đổi. Không sao chép thay đổi chưa commit vào code V3.
- Đối chiếu theo UTC, dùng chính dự báo đã lưu. Mốc created_at chỉ đại diện giờ tạo. Không sửa V2 theo kết quả đối chiếu ingestion.
- Chọn ngưỡng gần trùng 0,5 µg/m³ trên ≥90% thời gian chung chỉ để thăm dò. Giữ nguyên gate và cách cân chính.
- Khóa NumPy và PyArrow theo môi trường gốc sau khi bản mới hơn không khớp tuyệt đối. Hoãn thay đổi phương pháp và vận hành đến khi duyệt.
