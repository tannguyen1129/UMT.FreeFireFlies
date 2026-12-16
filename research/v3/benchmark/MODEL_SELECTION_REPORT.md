# Quyết định lựa chọn sau Phase 3

**Giữ M0 làm mặc định. Chưa thay mô hình đang phục vụ.** Với MAE gộp trên F, M0 tốt nhất trong nhóm dựng lại. Dự báo đã phát của M7 giảm 0,01951 µg/m³ so với Persistence đã phát, CI 95% [−0,04777; +0,00341]. Không tuyên bố vượt trội. Không dùng 21 ngày này thay kết quả chính thức V2.

| Quyết định | Bằng chứng |
|---|---|
| Giữ M2 và M3 làm đối chứng | R cho M2 giảm 0,12908 so với M0 nhưng chỉ thắng 2/6 tuần. M3 thắng 4/6 tuần. Cả hai thua M0 về MAE gộp F. M3 giảm lỗi nhóm cao trên F từ 5,2282 xuống 5,1168. |
| Giữ M4 làm đối chứng kiến trúc | So với M4, M5 tăng MAE 0,03925 trên F và 0,03709 trên R. |
| Chưa chọn M6 vì có đồ thị gió | So M5, M6 thay đổi −0,00155 trên F và +0,00275 trên R. Cả hai CI chứa 0. |
| Ưu tiên học phần dư nếu thử tiếp | M6 giảm 4,16298 trên F và 1,58281 trên R so với M6_direct. M6 vẫn thua M0 ở cả hai bộ. |
| Xem M6_gate là thí nghiệm | So với M6, giảm 0,17326 trên F. So M0, tăng 0,00270 với CI [−0,02545; +0,03313]. Chưa đủ lý do thay Persistence. |

Trước khi chọn mô hình, cần xác minh cửa sổ đầu tiên trên VM2, tích lũy đủ lịch sử để huấn luyện và đánh giá trên các tuần tách biệt, kiểm tra độ nhạy theo seed, nguồn thời tiết và nhóm điểm trùng. Đánh giá lại các ứng viên trên cùng luồng dữ liệu đã lưu. Chưa triển khai Phase 4 hay thay đổi tiêu chí V3.
