# Cách ly V3

Repo nguồn research/paper1 tại d9bbe04a23065065a4076f79dd84eff988ae483e, 29 dòng status có sẵn. Local còn main, fix/security-review (worktree cũ prunable, giữ nguyên). Remote refs origin/main, develop, research/paper1. Tag olp-baseline-v1.0, v1.0.0, v1.0.1. Submodule citizen-mobile và web-dashboard có dấu trừ trong git submodule status. Không đồng bộ hay dọn dẹp.

git show d9bbe04 chỉ đổi hai proof .ots. git ls-tree xác nhận cây commit có evaluate_selector_v2_prospective.py (blob a67888b). Dữ liệu và volume nằm ngoài checkout sạch. Hai commit trước c52ee6b và 32423a0 cũng cập nhật proof.

Đã chạy git worktree add -b research/green-aqi-v3 ../green-aqi-v3 HEAD từ repo nguồn. Chỉ phát triển tại research/v3 trong worktree mới, đọc dữ liệu nguồn qua inventory.py. Giữ lại worktree gốc và bản sao riêng. Không push, merge, tag hay thay đổi triển khai trước khi được duyệt.
