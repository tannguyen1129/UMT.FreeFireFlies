# 16/12/2026

- Tách worktree từ HEAD vì checkout gốc có sửa đổi. Không sao chép thay đổi chưa commit vào code V3.
- Đối chiếu theo UTC, dùng chính dự báo đã lưu. Mốc created_at chỉ đại diện giờ tạo. Không sửa V2 theo kết quả đối chiếu ingestion.
- Chọn ngưỡng gần trùng 0,5 µg/m³ trên ≥90% thời gian chung chỉ để thăm dò. Giữ nguyên gate và cách cân chính.
- Khóa NumPy và PyArrow theo môi trường gốc sau khi bản mới hơn không khớp tuyệt đối. Hoãn thay đổi phương pháp và vận hành đến khi duyệt.

## 17/12/2026

Phase 2 được duyệt. Dùng SQLite riêng để kiểm thử ngoại tuyến, không di chuyển DB production. Chọn cutoff origin UTC bao gồm dấu bằng, AQ 45 phút, weather 24 giờ tính từ issue đến min(slot, cutoff). Chặn mẫu thiếu bằng chứng. R và F tách riêng. Không thay thế forecast khí tượng bằng forecast AQ. Chưa khóa giao thức xác nhận.

Kiểm tra qua VM1 bằng đường quản trị do chủ dự án xác nhận. Chỉ đọc dịch vụ và DB VM2. Không dùng độ phủ theo ingestion để thay thế bằng chứng truy xuất phiên bản. Tách lần lấy weather thực khỏi DB lịch sử và chặn các hàng thiếu issue.

Ngày 17/12 chọn Single Runs ICON Global cho nhánh thử nghiệm. Phân biệt giờ init, công bố trên Open-Meteo, giờ nhận và giờ ghi V3. Thu AQ qua bản trích DB chỉ đọc để không nhân số cuộc gọi tới OWM. Chạy timer V3 riêng, dừng ở lớp dữ liệu. Dùng template0 cho restore cô lập vì DB mặc định có extension phụ thuộc PostGIS.

17/12/2026 · Phase 3 giữ Persistence làm đối chứng và mặc định. Xem benchmark/MODEL_SELECTION_REPORT.md.

17/12/2026 · Hướng Data-Vintage-Aware Adaptive Residual Forecasting. Áp dụng kế hoạch f0fe9ca, ưu tiên B1-M3 trong bốn phương án đạt sàng lọc. Chọn đúng một cấu hình phát triển. Không chọn lại theo kết quả xác nhận tương lai. Không suy diễn hiệu quả của cấu hình refit từ điểm OOF.

17/12/2026 · P4-02 đạt. Gió ICON khi vận hành lệch xa gió OpenWeather lúc huấn luyện nhưng B1-M3 gần như không đổi. Giữ ICON làm nguồn thời tiết vận hành, không học lại M3. Xem p402/P4_02_REPORT.md.

17/12/2026 · Soạn bản nháp đăng ký prospective/green-aqi-v3-prospective.json, chưa khóa. Giữ ngưỡng G3 1% đã đặt ở Phase 4 dù xác suất ước lượng điểm vượt ngưỡng chỉ khoảng 52%. Ghi trước quy tắc khi không đủ cặp nồng độ cao. Bật backup V3 mã hóa ra R2.

17/12/2026 · Phase 5: phục vụ V3 bằng loader tối giản trong container cô lập mạng, kiểm chứng trùng từng bit với bundle.Candidate. Persistence và nhãn lấy từ tệp nhãn đóng băng. Dự báo V3 thiếu hoặc trễ được tính bằng Persistence. Bật timer chạy thử trên VM2. Chưa quyết định cách xử lý hai mô hình đối chứng V2.

17/12/2026 · Chọn phương án A cho đối chứng V2: chạy trọng số V2 đóng băng qua bộ chuyển đổi trên bản ghi V3, cùng cutoff, không có cổng quyết định. Không sửa container V2 vì cửa sổ ghi cứng trong mã đã đăng ký.

17/12/2026 · Theo phản biện: rút hạn phát hành xuống origin + 15 phút, G2 lấy khoảng gộp làm kiểm định chính, G4 là cổng có điều kiện với ba trạng thái và không tính NOT_EVALUABLE là PASS, đổi tên đối chứng V2-ICON. Giữ V3-B1-M3, ICON và G3 1%. Bản đăng ký draft-4.
