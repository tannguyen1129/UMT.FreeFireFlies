# Trạng thái ngày 16/12/2026

## Phase 0 · Bảo toàn, còn mở phần vận hành

Đọc AGENTS.md, master plan, git tree, protocols, cấu hình Docker, dump và metadata. Dùng graphify query, git status, branch, tag, log, show, ls-tree, worktree list, submodule, docker ps, zgrep COPY, sha256sum -c, tar cf/df và git worktree add. Tạo PROJECT_INVENTORY, ENVIRONMENT_INVENTORY, V3_BRANCH_PLAN, inventory.py, ARTIFACT_MANIFEST và backups/v3. Bằng chứng đối chiếu và ba sai khác metadata ghi trong PROJECT_INVENTORY.md. Không xác nhận được dịch vụ live, OTS độc lập hoặc restore. Cần kiểm tra VM2 trước thay đổi.

## Phase 1 · Hoàn thành phân tích trên snapshot

Đọc evaluator V2, gates V1, block_bootstrap, prospective_forecast, run_dynamic_stgnn, SQL F, collector, entity, backfill, Parquet V5/V6, origins-v2 và PostgreSQL COPY. Tạo audit.py, temporal.py, origins.py, test_audit.py, requirements.txt, reproduce.sh, CSV, JSON, báo cáo chuyên đề và tài liệu quản lý tại research/v3. Chạy uv venv, uv pip install, uvx ruff format, bash reproduce.sh và graphify update . trong worktree mới. Graphify tạo cache graphify-out riêng.

Đã tái tạo toàn bộ trường trả về bởi evaluate() prospective trong bộ nhớ, so với JSON chính thức sau chuẩn hóa khóa JSON. Lần thử NumPy 2.5.5 và PyArrow 26.0.1 khác ở horizons, chưa xác định riêng tác nhân. Dùng phiên bản đã khóa cho kết quả khớp. Tự tính metric độc lập với sai số cho phép 1e−10, CI và đối chiếu khóa. Không có module test_block_bootstrap riêng, kiểm tra CI khối trong audit.py. Lần cuối 3 test audit đạt, 12 test gốc đạt, 1 bỏ qua vì thiếu mount VM2. Chưa tái inference Torch trên holdout. Kết quả hồi cứu tái tính độc lập giới hạn ở Persistence.

Xem ROOT_CAUSE_ANALYSIS và ISSUE_REGISTER cho phát hiện, giới hạn và mức ưu tiên. Tiếp theo cần duyệt IMPLEMENTATION_BACKLOG, đặc biệt mốc chốt dữ liệu và kiểm tra collector.

## Phase 2 · 17/12/2026

Mục tiêu là tách phiên bản, kiểm soát cutoff và dùng chung đặc trưng. Đã đọc master plan, kết quả audit, prospective_forecast.py, run_static_stgnn.py, owm_forecast_snapshot.py, hai snapshot V6, archive OWM, late.csv và exact.csv. Thêm pipeline/, manifests/, DATA_PIPELINE_V3_REPORT.md và cập nhật backlog, handoff, quyết định, registry, changelog.

Đã chạy docker ps, graphify query/update, python -B -m pipeline.archive, python -B -m unittest pipeline.test_pipeline test_audit, hai suite test_evaluate_selector_v2_* trong research/ml, uvx ruff check và format --check. 17 test pipeline, 3 test audit và 12 test gốc đạt. Một test inference V2 cũ bỏ qua do thiếu mount. Manifest nhất quán qua nhiều lượt chạy. Trích backup bằng tarfile và kiểm tra SHA-256, thử restore SQLite độc lập.

32.525 sự kiện F/R được lưu, 0 đủ tiêu chuẩn vận hành. 701 file forecast AQ, 729 file revision, chưa có forecast khí tượng đủ chứng cứ. P0 về kiểm soát cutoff có kiểm thử ngoại tuyến, chưa xác minh VM2. Cần kiểm chứng collector và source_issued_at trước chạy song song, xem DATA_PIPELINE_V3_REPORT.md.

## Phase 2 · Kiểm tra trực tiếp ngày 17/12/2026

VM2 đã xác nhận qua VM1. Đọc compose.research.yml, research-collector.service.ts, research-health.service.ts, trạng thái Docker, log và PostgreSQL read-only. Đã chạy pipeline/check_vm2.sh, pipeline.cycles, pipeline.coverage và pipeline.weather_probe. Thêm mã, test và ba manifest, cập nhật báo cáo cùng tài liệu quản lý. Không sửa máy chủ. Cả hai nguồn quan trắc đạt kiểm tra hai chu kỳ, 600/600 cửa sổ AQ đủ theo ingestion. Thiếu giờ phát hành ở 750 hàng forecast khí tượng thử nghiệm. Chưa chạy collector V3 định kỳ. Cần nguồn forecast có bằng chứng phát hành trước đánh giá vận hành đầy đủ.

Kiểm tra cuối gồm bash -n, Ruff, 21 test pipeline, 3 audit và 12 test V2 đạt. Một test inference V2 bỏ qua ở workspace do thiếu mount. Graphify đã cập nhật.

## 17/12/2026 · Collector song song đã chạy

Đọc cấu hình collector, metadata ICON và API Single Runs, backup, grid và schema. Thêm pipeline/shadow.py, verify_shadow.py, deployment/, SHADOW_OPERATIONS.md, manifest và test. Chạy qua SSH trên VM2, dùng docker exec cho SELECT READ ONLY, docker run --rm --network none cho restore và inference, systemd-analyze verify, systemctl start/enable cho unit mới, kiểm tra timer và hash 9 tệp. Khởi động đầu gặp timestamp PostgreSQL 5 chữ số thập phân, đã khắc phục và kiểm tra lại, không xóa dữ liệu. Mẫu ICON khởi tạo 12:00 UTC, công bố 16:24:41 UTC, nhận 17:21:03 UTC ngày 16/12. Service chạy theo lịch thành công, trạng thái gốc vẫn healthy.

26 test pipeline, 3 test audit và 12 test V2 đạt tại workspace. Test inference còn lại đạt trên VM2, tổng cộng 42 test riêng biệt. Ruff và graphify update đã chạy. Cơ chế kiểm tra tự động chờ 24 slot thật, không tự bắt đầu benchmark. Phục hồi thành công trên DB cô lập. Chưa xác nhận độ phủ thật đủ 24h.

## 17/12/2026 · Phase 3

Đã chạy benchmark phát triển F và R cục bộ, kiểm tra 6 test và replay khớp 6 Parquet cùng bảng ablation. Đọc benchmark/BENCHMARK_REPORT.md, MODEL_SELECTION_REPORT.md và results/Green-AQI-Phase-3.pdf. VM2 chỉ được đọc trạng thái. Chưa đủ cửa sổ V3, không triển khai mô hình.

## Phase 4 · 17/12/2026

Đã chạy phát triển cục bộ theo adaptive/DEVELOPMENT_PLAN.md. Đọc dự báo Phase 3, script huấn luyện và các điểm kiểm soát VM2 ở chế độ chỉ đọc. Thêm selector, đánh giá, 12 tệp kết quả, model card, báo cáo chọn, PDF và kiểm thử trong adaptive/. Chạy python experiment.py, bundle.py, report.py, unittest, bash reproduce.sh, Ruff, graphify update. 10 kiểm thử đạt. Khớp M3 F1 và replay khớp 12 tệp. Chọn V3-B1-M3 theo thứ tự ưu tiên trước chạy, B2-M3 có MAE thấp nhất. Cần phân biệt quy trình cuốn chiếu với bộ hệ số refit cố định. Chưa xác nhận vận hành, chưa khóa Phase 5. VM2 lúc 09:52 ICT có 9/24 giờ lịch sử, 75/75 forecast tương lai. Không sửa dịch vụ.
