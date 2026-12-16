# Trạng thái ngày 16/12/2026

## Phase 0 · Bảo toàn, còn mở phần vận hành

Đọc AGENTS.md, master plan, git tree, protocols, cấu hình Docker, dump và metadata. Dùng graphify query, git status, branch, tag, log, show, ls-tree, worktree list, submodule, docker ps, zgrep COPY, sha256sum -c, tar cf/df và git worktree add. Tạo PROJECT_INVENTORY, ENVIRONMENT_INVENTORY, V3_BRANCH_PLAN, inventory.py, ARTIFACT_MANIFEST và backups/v3. Bằng chứng đối chiếu và ba sai khác metadata ghi trong PROJECT_INVENTORY.md. Không xác nhận được dịch vụ live, OTS độc lập hoặc restore. Cần kiểm tra VM2 trước thay đổi.

## Phase 1 · Hoàn thành phân tích trên snapshot

Đọc evaluator V2, gates V1, block_bootstrap, prospective_forecast, run_dynamic_stgnn, SQL F, collector, entity, backfill, Parquet V5/V6, origins-v2 và PostgreSQL COPY. Tạo audit.py, temporal.py, origins.py, test_audit.py, requirements.txt, reproduce.sh, CSV, JSON, báo cáo chuyên đề và tài liệu quản lý tại research/v3. Chạy uv venv, uv pip install, uvx ruff format, bash reproduce.sh và graphify update . trong worktree mới. Graphify tạo cache graphify-out riêng.

Đã tái tạo toàn bộ trường trả về bởi evaluate() prospective trong bộ nhớ, so với JSON chính thức sau chuẩn hóa khóa JSON. Lần thử NumPy 2.5.5 và PyArrow 26.0.1 khác ở horizons, chưa xác định riêng tác nhân. Dùng phiên bản đã khóa cho kết quả khớp. Tự tính metric độc lập với sai số cho phép 1e−10, CI và đối chiếu khóa. Không có module test_block_bootstrap riêng, kiểm tra CI khối trong audit.py. Lần cuối 3 test audit đạt, 12 test gốc đạt, 1 bỏ qua vì thiếu mount VM2. Chưa tái inference Torch trên holdout. Kết quả hồi cứu tái tính độc lập giới hạn ở Persistence.

Xem ROOT_CAUSE_ANALYSIS và ISSUE_REGISTER cho phát hiện, giới hạn và mức ưu tiên. Tiếp theo cần duyệt IMPLEMENTATION_BACKLOG, đặc biệt mốc chốt dữ liệu và kiểm tra collector.
