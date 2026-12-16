# Chất lượng và cách tạo đặc trưng

Các bảng AQ dùng timestamp UTC nguyên giờ và 25 grid. Không trùng khóa (tỷ lệ 0), không có PM2.5 âm hay không hữu hạn ngoài null được đánh dấu. Đơn vị theo giao thức là µg/m³, chưa kiểm chuẩn trạm. audit_summary.json → datasets có phân vị, độ lệch chuẩn tổng thể, từng giờ thiếu, số thiếu mỗi điểm, tự tương quan và thay đổi có dấu/tuyệt đối 1–3h. Các giờ thiếu đều ảnh hưởng cả 25 điểm.

| Snapshot | Số hàng AQ | Thiếu AQ | Thiếu weather | Chuỗi AQ phân biệt |
|---|---:|---:|---:|---:|
| V5 2023 |55875|1200|0|6|
| V5 2024 |55875|0|0|6|
| V5 2025 |55875|50|0|6|
| F |16850|0|không có bảng|10|
| R |16875|1200|16875|15|

Weather R trống toàn bộ nên không thể tái tạo inference từ bảng đó. R chỉ dùng làm nhãn phụ. V5 thiếu 48 giờ đầu gần ranh giới tháng 10/2023 và hai giờ cuối 01/01/2026. Kiểm tra weather gồm khóa và cờ thiếu. Chưa kiểm chứng từng giá trị khí tượng qua API.

Holdout chuyển timestamp thành UTC và gọi build_inputs như runner. Runner lấy 24 giờ, tạo đặc trưng thời gian theo slot, thời tiết Open-Meteo forecast UTC với past_days=2, gió m/s. infer_dynamic dựng adjacency trước chuẩn hóa, dùng feature_mean/std của scaler đóng băng rồi hoàn nguyên thang đích. Dữ liệu lịch sử gán observed_at bằng slot. Dù chung code, độ trễ, phiên bản AQ và thời điểm phát hành weather có thể khác. Chưa đo riêng tác động lên Dynamic.

## Phụ thuộc không gian

groups trong JSON liệt kê số grid (1 là HCMC-G001) theo chuỗi giống hệt kể cả mẫu thiếu. near liệt kê cặp khác nhau có ≥90% giờ chung và MAE ≤0,5, ngưỡng thăm dò. Có 14 cặp gần trên F, 41 trên R và 0 từng năm V5. Chưa có định danh ô mô hình của nhà cung cấp để xác nhận chung ô. Số chuỗi phân biệt chỉ mô tả độ đa dạng, không phải cỡ mẫu độc lập.

Ở mỗi horizon, full cho trọng số bằng nhau từng grid vì F đủ. unique chia đều trọng số 10 nhóm chuỗi F và chia đều trong nhóm. MAE Persistence/V2 khi cân nhóm là 1,32225/1,32225, 2,38227/2,37536 và 3,30003/3,27184. Chênh lệch 2h thu hẹp từ 0,01359 xuống 0,00691. Phân nhóm sau quan sát chỉ là kiểm tra độ nhạy.
