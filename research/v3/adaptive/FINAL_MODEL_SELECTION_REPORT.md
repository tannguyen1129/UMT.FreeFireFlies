# Phase 4 · Chọn ứng viên phát triển

**Chọn V3-B1-M3, LightGBM với trọng số theo chân trời.** Giữ Persistence ở 1h. Ở 2h và 3h, áp dụng P + α(M − P). Đây là đề xuất duy nhất để kiểm chứng tiếp. Chưa cho phép đổi production hay tiến hành xác nhận độc lập.

## Chọn theo tiêu chí nào?

[Kế hoạch phát triển](DEVELOPMENT_PLAN.md) được ghi trước khi fit selector ở commit f0fe9ca, sau khi đã thấy Phase 3. Các ngưỡng 1%, 24 và 72 giờ cùng biên 0,10 do người triển khai chọn cho thăm dò. Đây không phải đăng ký trước cho Paper 1. Bốn phương pháp vượt bộ lọc gồm B1-M3, B2-M4, B2-M3 và B2-M6. Không phương án A nào đạt. B1-M3 chỉ cần hai hệ số khác 0 và được ưu tiên trước B2 theo quy tắc đặt ra. Xem [kết quả từng điều kiện](results/selection_checks.json).

| Chỉ số trên F, gộp 2–3h | Persistence | B1-M3 | B2-M3 |
|---|---:|---:|---:|
| MAE |2,34362|2,32002|2,24854|
| RMSE |3,78203|3,75214|3,68296|
| MAE nhóm cao |6,50145|6,42814|6,42407|
| Tuần giảm MAE so với Persistence |–|2/2|2/2|
| MAE nếu giữ hệ số tuần đầu |2,34362|2,32993|2,26341|
| MAE trên R khi học riêng |4,53721|4,31191|4,18535|

B2-M3 có sai số quan sát thấp nhất. Mức giảm 4,0567% trên F lớn hơn B1-M3. B2 phân biệt hướng tăng giảm của dự báo so với thay đổi PM gần nhất và mức PM tại gốc. Ở lượt F đầu, khi PM dưới 35 và phần hiệu chỉnh cùng chiều biến động 1h, B2 cho trọng số 2h bằng 0,40. Khi khác chiều hoặc đứng yên, trọng số bằng 0. Đây là một phát hiện đáng kiểm tra độc lập. Không điều chỉnh quy tắc đã đặt dựa trên thứ hạng này.

## Thiết kế và phạm vi

- Dự báo ngoài mẫu M3/M4/M6 và M0 từ sáu Parquet Phase 3, kiểm tra hash và khóa grid–origin–horizon. Không dùng M7 hay dữ liệu xác nhận tương lai. F là nhãn công bố lần đầu, đầu vào dựng lại từ PostgreSQL. R là chuỗi lịch sử đã sửa và thời tiết hồi cứu. Hai bộ khác nhau về thời kỳ, số tuần, đầu vào và bản chất nhãn. Không gộp thứ hạng hay dùng R để fit F.
- Lượt đầu dùng 165 gốc sau khi bỏ ba gốc cuối tuần đầu. Lượt kế tiếp thêm 168 gốc. Bộ chọn chỉ nhận PM tại gốc, PM trước đó một giờ và dự báo cơ sở khi suy luận. B1 không cần PM trước đó cho bước chọn α. Không dùng nhãn của tuần đang chấm. Theo dõi mốc kiểm tra trong [weights.json](results/weights.json). Nhãn trưởng thành theo valid time trong mô phỏng, chưa chứng minh giờ có thể đọc nhãn thật.
- F gồm 336 giờ từ 01/12 đến trước 15/12/2026 UTC, R gồm 840 giờ từ 26/11 22h đến trước 31/12 22h năm 2025 UTC. Mỗi giờ có 25 điểm. Mỗi ứng viên có 16.800 khóa F và 42.000 khóa R cho hai horizon chính. 1h được báo riêng. Cột h=0 trong [metrics.csv](results/metrics.csv) gộp riêng 2–3h, khác h=0 của Phase 3. Mặt nạ nhóm cao dùng M0 ≥35 µg/m³. F có 265 cặp điểm–giờ cao, R có 5.300.
- Bootstrap khối vòng theo giờ, giữ nguyên mọi điểm và hai horizon, 3.000 lượt, seed 1042+h. B1-M3 trên F có ΔMAE −0,02360, khoảng 95% khối 24 giờ [−0,03553; −0,01237] và 48 giờ [−0,03483; −0,01282]. Chưa hiệu chỉnh việc thử nhiều phương án. Chỉ hai tuần và các chuỗi không độc lập. Không tuyên bố ưu thế xác nhận.
- B1-M3 giảm 1,00684% trên F và 4,96574% trên R khi học riêng. B1-M3 giảm 2/2 tuần F và 4/5 tuần R. Giữ hệ số tuần đầu chỉ giảm 0,58% trên F. Điều kiện 1% do đó nhạy với cách cập nhật. [Phân tích độ nhạy](results/sensitivity.csv) chỉ cố định selector, các mô hình nền vẫn theo lịch Phase 3.
- M3 có chi phí suy luận theo batch khoảng 0,082 ms/gốc trên F từ Phase 3. M4 và M6 lần lượt khoảng 0,116 và 0,149. Đây là chi phí đã đo cho mô hình nền, không phải độ trễ dịch vụ. Chưa đo được chi phí vận hành đầu cuối V3.

## Cấu hình và trạng thái

Trong đánh giá F, α theo thứ tự 1h, 2h, 3h lần lượt là (0; 0,10; 0) và (0; 0,20; 0,10). Sau khi chọn, ước lượng lại trên 501 gốc OOF của F cho (0; 0,20; 0,15). Đã đóng gói mô hình nền học lại cùng cấu hình này trong [bundle.json](results/bundle.json). **Chưa có điểm độc lập cho gói refit.** Không đổi kết luận chính thức V2.

Ngày 17/12 lúc 09:52 giờ Việt Nam, kiểm tra chỉ đọc VM2 xác nhận timer hoạt động, bốn lượt gần nhất không lỗi. Kho có 175 hàng F và 600 forecast ICON. verify() trả 225/600 AQ lịch sử, 225/600 weather lịch sử và 75/75 weather tương lai, window_verified=false. P4-01 đạt kiểm tra trạng thái tại thời điểm đọc. P4-02 còn chờ cửa sổ thực, sau đó cần kiểm tra khác biệt gió OpenWeather và ICON. P4-03 đến P4-06 đã chạy cho phát triển. Không mở Phase 5 hoặc thu xác nhận 30 ngày.
