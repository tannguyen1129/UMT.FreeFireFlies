# Green-AQI Phase 3 · Đánh giá dự báo PM2.5

17/12/2026 · Thử nghiệm phát triển trên máy cục bộ · Tất cả mốc bên dưới là UTC.

**Giữ Persistence làm mốc.** Mô hình học máy tốt nhất thay đổi theo nguồn dữ liệu. Không có bằng chứng nhất quán về lợi ích của đồ thị gió. Đọc [báo cáo ba trang](results/Green-AQI-Phase-3.pdf) và [quyết định lựa chọn](MODEL_SELECTION_REPORT.md).

## Hai bộ phép thử

| Bộ | Gốc đánh giá, không bao gồm mốc cuối | Gốc train từng lượt | Gốc đánh giá | Khóa mỗi phương pháp |
|---|---|---|---:|---:|
| F | 24/11 00h – 15/12 00h năm 2026 | 142, 310, 478 | 3 × 168 | 37.800 |
| R | 19/11 22h – 31/12 22h năm 2025 | 1.196, 1.532, 1.868 | 3 × 336 | 75.600 |

Khóa chung gồm gốc, điểm, horizon. Đích đúng t+h, h thuộc 1–3h. 25 điểm, cùng trọng số. Mỗi tập mở rộng từ đầu snapshot. Bỏ ba gốc trước mỗi lượt kiểm tra để nhãn huấn luyện cuối cách gốc kiểm tra đầu một giờ. Chuẩn hóa theo thời gian huấn luyện, kể cả 23 slot đầu cần cho lịch sử, không dùng thống kê kiểm tra. Khi chuyển lượt có thể học lại trên các quan sát cũ có nhãn trước ranh giới. Các chân trời khác nhau có thể chung giờ đích. Không coi các hàng là độc lập.

- F dùng nhãn v6-first-release. Dựng AQ và gió từ dump PostgreSQL, lấy valid gần nhất với valid ≤ ingested ≤ slot, tuổi AQ tối đa 45 phút, gió tối đa hai giờ. Chỉ dùng payload dạng current. Không thiếu AQ hay gió trên 672 giờ. V2 đã mở nên dùng làm dữ liệu phát triển. Đây là mô phỏng theo giờ ghi trong snapshot có thể đã upsert. Không chứng minh giờ nhận gốc, lịch sử revision hay giờ nhãn thực sự sẵn sàng ở mỗi lần fit.
- R lấy v5-holdout-2025 từ 30/09 đến 01/01 00h, bỏ hai giờ cuối không có nhãn. Dùng chuỗi AQ và bảy biến thời tiết lịch sử ở thời điểm ≤ gốc, không giả định đã có bản lưu dự báo khí tượng tại gốc. R và F khác cả phân phối, thời gian train và số kênh. Chưa cô lập tác động của phiên bản dữ liệu.
- M7 trên F là dự báo thật đã lưu, kiểm tra hash, replay quy tắc và ghép trên cùng khóa. Do thời điểm có dữ liệu và nguồn weather khác, dùng issued_M0 để đối chiếu với M7. Có 10/12.600 cặp điểm–gốc mà M0 dựng lại và M0 đã phát khác nhau. Trên R, M7 dùng trọng số M5.3 F7 đã học trên năm 2026 và ngưỡng V2 chọn sau năm 2025. Chỉ tham chiếu, không đủ điều kiện so sánh cuốn chiếu độc lập. Không dùng M7 trên R làm cột dự báo ngoài mẫu cho selector.
- Không sử dụng cửa sổ xác nhận tương lai của V3, không chấm lại gate V2. Tại lúc khởi chạy VM2 chưa tích lũy đủ 24 giờ. Không thêm provider benchmark do chưa xác nhận issue time. Dữ liệu là ước lượng OpenWeather, không phải phép đo trạm đối chứng.

## Kết quả MAE gộp, µg/m³

| Mô hình | F | R |
|---|---:|---:|
| M0 Persistence |2,3653|3,5258|
| M1 chu kỳ ngày |8,5769|10,8216|
| M2 Ridge |2,9307|3,3967|
| M3 LightGBM |2,5313|3,4106|
| M4 GRU |2,5035|3,6021|
| M5 STGNN tĩnh |2,5428|3,6392|
| M6 STGNN gió |2,5412|3,6420|
| M7 Selector V2 đóng băng |2,3476|3,4518|
| M6 trực tiếp |6,7042|5,2248|
| M6 kèm ngưỡng V2 |2,3680|3,4479|

F có 1.235/12.600 cặp gốc–điểm ≥35 µg/m³. R có 5.611/25.200. Dùng cùng mặt nạ từ M0 dựng lại cho mọi mô hình. Xem [bảng so sánh](results/model_comparison.csv) cho MAE, RMSE, R², bias = dự báo trừ đích, P95 và P99 của sai số tuyệt đối, toàn bộ và nhóm cao. h=0 biểu thị gộp. [Theo tuần](results/weekly.csv) tính từng 168 giờ từ gốc đầu. [Theo điểm](results/grid.csv) có đủ 25 điểm, kể cả chuỗi trùng nhau.

## Cấu hình cố định

Không tìm kiếm siêu tham số. Một cấu hình mỗi phương pháp, seed 42. Cắt dưới ở 0. Các mô hình mới cùng lịch sử 24 giờ. Đặc trưng gồm PM2.5, các biến khí tượng của bộ tương ứng, sin/cos giờ và thứ trong tuần, tọa độ.

- M0 giữ giá trị t. M1 dùng giá trị t+h−24. M2 dùng Ridge α=10. M3 dùng ba LightGBM L1, 80 vòng, 15 lá, ít nhất 60 mẫu mỗi lá, tốc độ học 0,05. M2–M3 học phần dư trên 24 giá trị PM kết thúc ở gốc và các kênh còn lại tại gốc.
- M4–M6 dùng GRU chung các điểm, 16 chiều ẩn, một đầu ra ba horizon. Nối đầu vào tại điểm với thông điệp lân cận từng giờ. M4 dùng kênh thông điệp bằng 0. M5 dùng bốn láng giềng địa lý, đối xứng hóa và tự nối, chuẩn hóa từng hàng. M6 dùng dynamic_adjacency hiện có, hướng vận chuyển ngược hướng gió đến, α=2, tốc độ tham chiếu 5 m/s. Cùng Adam 0,004, batch 64 gốc, L1 trên nhãn chuẩn hóa, clip gradient 1, sáu epoch. Đây là cấu hình gọn để cô lập đồ thị, không phải mạng F7 đã khóa.
- M6_direct dự báo giá trị thay vì phần dư. M6_gate áp quy tắc V2 cố định trên M6, chỉ dùng M6 ở 2h/3h khi gốc ≥35. Chưa huấn luyện bộ chọn Phase 4. M7 dùng đúng mô hình cũ. Phần dư có lợi so với trực tiếp trong ngân sách này. Không suy rộng sang ngân sách khác.
- [Ablation](results/ablation_results.csv) báo ΔMAE mô hình trừ đối chứng. Bootstrap vòng 3.000 lượt, khối 24 giờ, seed 1042+h. Gom 25 điểm và các horizon liên quan trong giờ trước lấy mẫu. Khoảng percentile 95% mô tả, không hiệu chỉnh so sánh nhiều lần, không phản ánh biến thiên giữa các seed.

## Tài nguyên và tái lập

CPU i7-12800HX, hai tiến trình F/R chạy đồng thời, một luồng tính toán mỗi tiến trình. F mất 17,85 giây, đỉnh RSS 468 MiB. R mất 54,39 giây, đỉnh RSS 526 MiB. M6 trung bình khoảng 0,149 ms/gốc F và 0,130 ms/gốc R. ms_origin là thời gian suy luận theo batch chia số gốc, không gồm đọc dữ liệu hay dựng đồ thị. M6_gate tính lại chi phí M6, không cộng dồn. M7 trên F dùng tệp đã phát nên không báo độ trễ. Tài nguyên đo một lần, không phải cam kết vận hành.

Chạy tại research/v3/benchmark với repo nguồn và dump theo HANDOFF.md của Phase 2. Không chạy python -O. Giữ thứ tự import Torch trước LightGBM để nạp OpenMP trên máy này.

```bash
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install -r requirements.txt --extra-index-url https://download.pytorch.org/whl/cpu --index-strategy unsafe-best-match
bash reproduce.sh
python -B report.py
```

reproduce.sh ghi lượt mới vào thư mục tạm, so từng byte sáu Parquet và bảng ablation, rồi chạy 6 test. Đã đạt trên máy này. report.py dùng font DejaVu Sans trên Linux và số liệu đã chốt. [JSON](results/benchmark_results.json) ghi hash, ranh giới, chi phí, chỉ số và cặp so sánh. Các tệp F1–3, R1–3 chứa dự báo cuốn chiếu theo từng lượt. Chỉ sử dụng đầu ra M0–M6 đúng thẩm quyền thời gian cho phát triển, không chuyển nhãn, sai số hoặc M7 hồi cứu vào đặc trưng.
