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

## Kiểm tra Phase 2 từ workspace

Chạy trong research/v3. Hai biến SSH đại diện cho đích quản trị đã được xác nhận. Lệnh đầu chỉ đọc thông tin Green-AQI trên VM2 và tóm tắt cục bộ. Lệnh cuối gửi tọa độ grid nghiên cứu tới endpoint công khai Open-Meteo một lần và ghi SQLite riêng. Không ghi đè các manifest đã lưu.

```bash
set -o pipefail
ssh -o BatchMode=yes -o StrictHostKeyChecking=yes "$VM1" "ssh -o BatchMode=yes -o StrictHostKeyChecking=yes $VM2 bash -s" < pipeline/check_vm2.sh | python -B -m pipeline.cycles
python -B -m pipeline.coverage ../../../../data/v3-phase2/legacy.sqlite ../../config/research-grid.json 2026-11-17T00:00Z 2026-12-15T00:00Z
python -B -m pipeline.weather_probe ../../config/research-grid.json ../../../../data/v3-phase2/weather.sqlite
```

cycles trả mã lỗi nếu kiểm tra hai chu kỳ thất bại, yêu cầu mỗi lượt đủ 25 điểm và khoảng cách nằm trong 0,5–1,5 chu kỳ cấu hình. Kết quả chỉ áp dụng cho hai nguồn quan trắc. Không dùng để xác nhận forecast khí tượng.

## Sau triển khai VM2

Xem SHADOW_OPERATIONS.md trước. Máy chủ đã có timer, không chạy lại install.sh. Kiểm tra readiness.json mới nhất và trạng thái systemd. Chỉ ghi nhận cửa sổ thật đã đạt khi window_verified=true, bản sao first-complete.sqlite tồn tại và bài replay thành công. Không sử dụng kết quả fixture thay cho kiểm tra này.

## Phase 4

Xem adaptive/README.md. Đã có gói phát triển V3-B1-M3 trên máy cục bộ. Tiếp tục kiểm tra readiness và first-complete.sqlite trên VM2 khi đủ cửa sổ, đối chiếu schema và chênh lệch nguồn gió trước khi khóa. Không đổi dự báo cũ.
