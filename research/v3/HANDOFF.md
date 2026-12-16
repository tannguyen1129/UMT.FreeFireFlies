# Bàn giao Phase 0–1

Đọc RESEARCH_AUDIT_REPORT.md trước. Chạy từ src/green-aqi-v3/research/v3 trong bố cục gốc, giữ src/UMT.FreeFireFlies, research-data và vm2-runtime cạnh worktree như PROJECT_INVENTORY.md. Gói báo cáo không chứa dữ liệu gốc. Chạy trên bản sao workspace nếu cần giữ byte đầu ra chẩn đoán.

```bash
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install -r requirements.txt
bash reproduce.sh
```

reproduce.sh tạo lại manifest và các CSV truy nguyên, audit_summary.json rồi chạy unit test và gọi evaluator trong bộ nhớ với evaluated_at đã ghi. Không dùng python -O vì mã có assert. Kiểm tra 5140 tệp và 654 đối chiếu, danh sách lỗi rỗng. Xem PROGRESS_REPORT.md cho giới hạn. Không chạy lại CLI ghi kết quả chính thức. Bộ test gốc có một bài yêu cầu mount /datasets/green-aqi-v3 và /experiments kèm Torch CPU. Chưa triển khai backlog.
