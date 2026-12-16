# Bàn giao Phase 0–1

Đọc RESEARCH_AUDIT_REPORT.md trước. Chạy từ src/green-aqi-v3/research/v3 trong bố cục gốc, giữ src/UMT.FreeFireFlies, research-data và vm2-runtime cạnh worktree như PROJECT_INVENTORY.md. Gói báo cáo không chứa dữ liệu gốc. Chạy trên bản sao workspace nếu cần giữ byte đầu ra chẩn đoán.

```bash
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install -r requirements.txt
bash reproduce.sh
```

reproduce.sh tạo lại manifest và các CSV truy nguyên, audit_summary.json rồi chạy unit test và gọi evaluator trong bộ nhớ với evaluated_at đã ghi. Không dùng python -O vì mã có assert. Kiểm tra 5140 tệp và 654 đối chiếu, danh sách lỗi rỗng. Xem PROGRESS_REPORT.md cho giới hạn. Không chạy lại CLI ghi kết quả chính thức. Bộ test gốc có một bài yêu cầu mount /datasets/green-aqi-v3 và /experiments kèm Torch CPU. Chưa triển khai backlog.

## Phase 2 · Chạy ở research/v3 với môi trường trên

```bash
python -B -m unittest pipeline.test_pipeline test_audit
python -B -m pipeline.archive ../../../../data/v3-phase2
python -B -m pipeline.collect --help
python -B -m pipeline.export --help
```

Archive yêu cầu nguyên bố cục nguồn và manifest đã khóa. Dùng DB riêng cho collector, tuyệt đối không dùng đường dẫn legacy.sqlite cho dữ liệu mới. Ví dụ sau dùng biến do môi trường thử nghiệm cung cấp. RAW_AQ là phản hồi current, RAW_WEATHER là một bản forecast UTC, GRID_JSON dùng cấu trúc points với id, lat, lon. Không truyền API key. Chỉ đặt WEATHER_ISSUE khi có bằng chứng từ nhà cung cấp.

```bash
python -m pipeline.collect "$DEV_DB" "$RAW_AQ" --grid "$GRID_ID" --kind F --fetched-at "$AQ_FETCH"
python -m pipeline.collect "$DEV_DB" "$RAW_WEATHER" --grid "$GRID_ID" --kind weather_forecast --fetched-at "$WEATHER_FETCH" --issued-at "$WEATHER_ISSUE"
python -m pipeline.export "$DEV_DB" "$GRID_JSON" "$ORIGIN" "$NEW_OUTPUT"
```

Với lịch sử OWM dùng --kind R. Nếu thiếu issue, bỏ toàn bộ tham số --issued-at và giá trị, batch weather được gắn cờ. Export chỉ thành công khi đủ 24 giờ và các horizon cho mọi điểm. Đọc DATA_PIPELINE_V3_REPORT.md trước khi cân nhắc tích hợp. Chưa cấu hình lịch thu hoặc thay đổi deployment.
