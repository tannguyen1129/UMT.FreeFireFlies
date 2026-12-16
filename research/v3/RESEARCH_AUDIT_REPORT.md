# Green-AQI V3 · Kết quả kiểm toán Phase 0–1

**Giữ nguyên kết quả V2, supported=false.** Replay từ 672 bản ghi origin và mô hình đã khóa khớp các trường evaluator trả về. Điểm độc lập xác nhận MAE V2 1,27320 / 2,32045 / 3,20791 so với Persistence 1,27320 / 2,33404 / 3,24288. CI đã đăng ký chứa 0 ở cả 2h và 3h. Không có cơ sở tuyên bố vượt trội.

| Câu hỏi | Kết quả kiểm tra |
|---|---|
| Vì sao sai số hồi cứu cao? | [Biến động 2023–24 lớn](RETROSPECTIVE_DISCREPANCY_REPORT.md) tái tạo được khoảng cách 7,14–7,41 lần bằng phép nối độc lập. |
| Đầu vào có sẵn lúc nào? | [275 vị trí sau origin](TEMPORAL_INTEGRITY_REPORT.md), tất cả trước giờ tạo. Thiếu lịch sử phiên bản và thời điểm lấy dữ liệu. |
| Đổi nhãn ảnh hưởng thế nào? | [Trên giao 2h](DATA_VINTAGE_REPORT.md), MAE V2 tăng từ 2,36047 lên 4,05934. |
| 25 điểm có độc lập? | [Chỉ 10 chuỗi F](DATA_INTEGRITY_REPORT.md). Cân theo nhóm làm giảm lợi ích ở 2h. |
| Lợi ích có ổn định? | [Tuần 2 chi phối](STATISTICAL_VALIDITY_REPORT.md), tuần 3 đảo dấu. |

Các kết quả ghép nhãn, cân nhóm và truy nguyên trên là chẩn đoán. OpenWeather cung cấp ước lượng. Chưa có xác nhận từ trạm độc lập. Dữ liệu V2 đã mở chỉ dùng phát triển V3.

## Quyết định cần duyệt

Ưu tiên xác minh vận hành VM2, quy định rõ mốc khả dụng và lưu lịch sử bất biến trước khi thay đổi mô hình. Còn mở câu hỏi về provenance năm khóa, giờ phát hành weather, nguồn cực trị lịch sử và ánh xạ ô nhà cung cấp. Xem [phân loại](ROOT_CAUSE_ANALYSIS.md), [sổ vấn đề](ISSUE_REGISTER.csv), [kế hoạch Phase 2](IMPLEMENTATION_BACKLOG.md) và [tái lập](HANDOFF.md). Chưa triển khai Phase 2.
