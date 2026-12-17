# Đăng ký phân tích ngày 16/12/2026

| ID | Loại | Nguồn | Kết quả |
|---|---|---|---|
| A01 | Tái lập hồi cứu | V5, nối UTC | audit_summary.json historical |
| A02 | Replay xác nhận đã kết thúc | lock, origins-v2, F/R | test_audit.py, official_gates |
| A03 | Chẩn đoán | F/R, dự báo cố định, nhóm chuỗi | prospective trong audit_summary.json |
| A04 | Chẩn đoán | SQL dump và provenance | exact.csv, late.csv, origin_differences.csv |

Không huấn luyện. A02–03 dùng 10.000 lượt, seed 42+h và 1042+h, còn lại xác định.

## Phase 2 ngày 17/12/2026

P2-01 nhập hai snapshot V6 và kiểm kê archive theo manifests/sources.json. P2-02 kiểm tra cutoff trên late.csv và exact.csv. P2-03 replay và khôi phục SQLite theo manifests/legacy.json. Không dùng số ngẫu nhiên hoặc huấn luyện. Fixture chỉ sử dụng trong test.

P2-04 đối chiếu VM2 chỉ đọc, P2-05 quét cửa sổ V2, P2-06 thử API thời tiết một lần. Kết quả trong manifests/vm2.json, coverage.json, weather_probe.json. Phân tích vận hành, không dùng chấm mô hình.

P2-07 shadow VM2, P2-08 restore 16/12, P2-09 inference mô hình cũ trong container chỉ đọc. Chi tiết ở SHADOW_OPERATIONS.md và manifests/shadow_start.json. Kiểm thử cửa sổ mô phỏng không phải bằng chứng cửa sổ vận hành.

P3-F và P3-R ngày 17/12/2026, seed 42, ba lượt mỗi bộ, dự báo ngoài mẫu M0–M6, M7 tham chiếu. Chi tiết benchmark/results/benchmark_results.json.

P4-F, P4-R và kiểm tra cố định trọng số tuần đầu, 17/12/2026. 12 selector cộng Persistence, 2 tuần F và 5 tuần R, 3.000 bootstrap vòng seed 1042+h. Xem adaptive/results và adaptive/FINAL_MODEL_SELECTION_REPORT.md.

P4-02 ngày 17/12/2026. Chạy lại ba fold M3 F khớp Phase 3, thay gió ở giờ suy luận bằng ICON Historical Forecast và Previous Runs day1, áp α B1-M3 đã khóa. Đối chiếu 325 cặp gió tại giờ gốc trên VM2. Phân tích độ chính xác 720 giờ, 10.000 lượt khối 24 giờ. Xem p402/results.
