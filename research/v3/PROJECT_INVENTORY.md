# Kiểm kê ngày 16/12/2026

Gốc dự án chứa src/UMT.FreeFireFlies (repo), vm2-runtime (dump và volumes), research-data (owm-forecasts, owm-revisions, v2-completeness, waqi-stations), backups, archive, docs, paper và báo cáo TeX/PDF. ARTIFACT_MANIFEST.json dùng đường dẫn tương đối từ gốc, mỗi tệp có số byte và SHA-256. Phạm vi gồm research, experiments, datasets, config, docs, deploy, vm2-runtime và research-data, bỏ symlink và cache Python. 5.140 tệp, 654 đường dẫn kiểm tra khớp checksums.json, metadata dataset, lock và hai evaluator.

Trong research/ml có runner prospective_forecast, evaluate_safe_selector, evaluate_selector_v2_{holdout,prospective}, block_bootstrap, protocol_lock, protocols và bằng chứng .ots. research/sql/aq_first_release_hourly.sql định nghĩa F. experiments chứa các lần chạy M4–5.3, mô hình, scaler, safe-selector-v1 cùng model-manifest và ba đánh giá future/holdout/prospective. Datasets v1–v4 là tài sản cũ, kể cả dataset tên v3. Audit dùng v5-holdout-2023/24/25 và v6-first-release/future.

Trước khi tạo worktree, sha256sum -c vm2-runtime/project.sha256 khớp 69.987/69.990. Ba sai khác ở hai .git/index (repo và web-dashboard) cùng graphify-out/cache/last_query_stamp sau truy vấn graphify. Log ở backups/v3/check. 17 sidecar SHA-256 cũ của backups/postgres và research khớp sau ánh xạ tiền tố /opt/green-aqi/. Chưa xác thực độc lập attestation Bitcoin.

backups/v3/snapshot.tar (quyền riêng, cùng ổ) chứa vm2-runtime gồm PostgreSQL, Mongo, forecasts, research-data và research, datasets, experiments, docs, config của repo. Đã so tar df và sha256sum -c backups/v3/snapshot.sha256. SHA-256 b2cdd0e5f44e5ce91e548411db3ab984173b70bc1f6397aa6be6c3dc10b5e28d. Chưa diễn tập restore hoặc tạo bản ngoài máy.
