# Green-AQI Phase 4

Đọc [báo cáo PDF](Bao-cao-Green-AQI-Phase-4.pdf), [quyết định chọn](FINAL_MODEL_SELECTION_REPORT.md) và [thẻ mô hình](V3_MODEL_CARD.md). Kế hoạch phát triển ở DEVELOPMENT_PLAN.md. Kết quả tương ứng với commit kế hoạch f0fe9ca.

Chạy trong research/v3/adaptive với bố cục dự án và dữ liệu gốc theo ../HANDOFF.md. Gói báo cáo không chứa dump PostgreSQL hoặc bí mật VM2. Cần mã gốc research/ml, thư mục benchmark của Phase 3, checkout UMT.FreeFireFlies và vm2-runtime khi fit lại. Môi trường Python 3.12, CPU, font DejaVu Sans.

```bash
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install -r ../benchmark/requirements.txt --extra-index-url https://download.pytorch.org/whl/cpu --index-strategy unsafe-best-match
python -B -m unittest test_adaptive
bash reproduce.sh
python -B report.py
```

Không chạy với python -O. reproduce.sh tạo thư mục tạm, đánh giá lại toàn bộ, so với M3 Phase 3 ở fold F đầu, refit rồi so sánh từng byte với results/. Lượt kiểm tra đã khớp 12 tệp. report.py chỉ tạo PDF từ các bảng trên máy này. Các tệp selector.parquet chứa cả nhãn và dự báo để phân tích, tuyệt đối không đưa nhãn vào suy luận. Đọc metrics.csv với h=0 cho gộp 2h và 3h. Đọc grid.csv và weekly.csv cho chênh lệch MAE từng điểm và tuần.
