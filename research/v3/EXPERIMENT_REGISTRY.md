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
