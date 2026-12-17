# Phase 5 · Báo cáo kiểm tra giao thức

Ngày 17/12/2026. **8/9 hạng mục đạt, đợt chạy thử đầu cuối còn chờ đường mô hình trên dữ liệu thật.** Chưa khóa đăng ký. Mã ở [serving/](../serving), kiểm thử ở [test_serving.py](../serving/test_serving.py). Tất cả kiểm thử dùng dữ liệu tổng hợp hoặc dữ liệu shadow ngoài cửa sổ chính thức.

| # | Hạng mục master plan | Kết quả | Bằng chứng |
|---|---|---|---|
| 1 | Suy luận đúng | Đạt | Loader tối giản trùng từng bit với `bundle.Candidate` trên 12 bản ghi golden và một bản ghi do `features.build` dựng. Golden cũng đạt trong container trên VM2. |
| 2 | Đầu vào đúng thời điểm | Đạt | Thêm AQ và một bản chạy ICON đến sau cutoff không đổi dự báo. Trên VM2, phát lại 4 gốc 03–06 UTC sau 1–4 giờ vẫn trùng từng byte. |
| 3 | Fallback khi thiếu đầu vào | Đạt | Kênh gió không hợp lệ thì về Persistence ở điểm đó. `build` thiếu dữ liệu thì toàn lưới về Persistence. Điểm thiếu PM hiện tại thì không phát. VM2 lúc 07:00 UTC fallback đúng vì thiếu ICON trước giờ khởi động shadow. |
| 4 | Khởi động lại | Đạt | Phát lại cùng gốc trả `verified_identical`. Bản ghi khác thì báo `Conflict`, bản ghi đầu giữ nguyên. Timer không chạy bù. |
| 5 | Lưu trữ và idempotent | Đạt | Kho riêng có trigger chặn UPDATE/DELETE và kiểm tra application_id. Phát lần đầu sau hạn 15 phút bị từ chối. |
| 6 | Khóa forecast và nhãn | Đạt | Khóa (gốc, điểm, h, mô hình), nhãn tại gốc + h theo `asof` cutoff bằng giờ nhãn. Persistence lấy từ cùng tệp nhãn nên sự cố của forecaster không làm mất khóa. |
| 7 | Evaluator trên fixture | Đạt | 7 kiểm thử có đáp án biết trước: ITT, trễ hạn, mất hiệu lực, G4 đủ/thiếu mẫu, G5, sai hash, khoảng trống > 24 giờ, sai cửa sổ nhãn. Kiểm thử đã bắt một lỗi đọc nhầm cột path ở G7, đã sửa trước khi commit. |
| 8 | Kiểm tra độc lập chỉ số | Đạt | Bản Python thuần tính lại MAE, chuỗi chênh lệch theo giờ và phân vị bootstrap, khớp tới 1e-10. |
| 9 | Chạy thử đầu cuối | **Một phần** | Timer chạy thử hằng giờ phút 07 từ 17/12, kho dryrun-20261217.sqlite. Replay 4 gốc đi hết forecaster → nhãn → evaluator trong container. Chưa có gốc nào đi qua đường mô hình. |

## Còn chờ

- **Đường mô hình trên dữ liệu thật.** Shadow cần đủ 24 giờ AQ và ICON, dự kiến từ gốc 17:00 UTC ngày 17/12. Chạy `deployment/dryrun-e2e.sh 2026-12-17T17:00:00Z 2026-12-18T17:00:00Z` trên VM2 **sau 19:15 UTC ngày 18/12**, khi đích 3h của gốc cuối (16:00) đã được thu. Cần thấy 0 conflict, tỷ lệ qua mô hình gần 100% và G5, G6 đạt. Kết quả G1–G3 của đợt chạy thử không có giá trị kết luận và không được dùng để chỉnh giao thức.
- **Hai mô hình đối chứng V2: đã giải quyết theo phương án A.** [comparators.py](../serving/comparators.py) gọi nguyên văn `infer_dynamic` và `select_v2` của V2 trên tensor mà `features.build` tạo cho V3. FIELDS của V3 trùng FEATURE_NAMES của V2. Trước khi chạy, mã kiểm tra manifest mô hình V2 đã đăng ký (a4720114…) và hash từng tệp trọng số. Kiểm thử cho kết quả trùng với `create_record` của V2 trên cùng đầu vào, cả ba nhánh selector, đạt trên máy phát triển và trong container VM2. Mã V2 trong image trùng hash với container V2 đang chạy. Kết quả ghi vào bảng riêng, chỉ ghi thêm, không bao giờ chặn dự báo chính thức, và không có cổng quyết định. Khác biệt duy nhất so với hệ thống V2: thời tiết là ICON Single Runs thay vì Open-Meteo best match gọi lúc chạy. Do đây là mô hình V2 trên đầu vào V3, không tái tạo dự báo V2 đã lưu được vì V2 không lưu giá trị thời tiết.

## Rủi ro đã thấy

- `build` đòi đủ 24 giờ ICON quá khứ và 3 giờ ICON tương lai, dù M3 chỉ dùng gió tại gốc. Nếu thiếu một bản chạy ICON quá 24 giờ, toàn lưới về fallback. G7 cho phép tối đa 10% không qua mô hình. Không nới hợp đồng này vì features.py đã nằm trong danh sách hash.
- Image dựng từ python:3.12-slim tại thời điểm build. Khi khóa phải ghi image ID chính thức và không build lại trong cửa sổ.
- Forecaster và shadow cùng chạy trên VM2, ổ đĩa đã dùng 84%.

## Tái lập

```bash
cd research/v3/serving
python -B -m unittest -v test_serving     # cần numpy, lightgbm; thêm torch/pyarrow để chạy cả so sánh bundle gốc
python -B make_golden.py                  # chỉ khi cần tạo lại golden, trong môi trường Phase 4
```

## Sửa theo phản biện ngày 17/12 (draft-4, image 0018483)

- **Hạn phát hành rút từ origin + 50 phút xuống origin + 15 phút.** Đích 1h được chọn trong các quan trắc thuộc [origin + 15 phút, origin + 1 giờ], và shadow thu AQ mỗi 10 phút. Với hạn 50 phút, một dự báo phát muộn có thể ra sau khi quan trắc đủ điều kiện làm đích đã xuất hiện. Đầu vào không rò rỉ vì cutoff vẫn là origin, nhưng thời gian báo trước thực tế gần như bằng 0. Timer chạy phút 07 và thử lại phút 13. Lượt 08:00 UTC phát lúc 08:04:55.
- **G2:** khoảng tin cậy gộp 2–3h là kiểm định chính. Ràng buộc riêng cho 2h và 3h giữ theo master plan.
- **G4:** có ba trạng thái PASS / FAIL / NOT_EVALUABLE, kèm số đợt ô nhiễm. Kết luận tổng thể dùng các nhãn SUPPORTED, SUPPORTED_WITHIN_OBSERVED_RANGE, NOT_ESTABLISHED và INVALIDATED, cùng hai trường `overall_supported` và `high_pollution_validated`.
- **Evaluator** báo thời điểm phát thực tế, thời gian báo trước tối thiểu của dự báo 1h, và tỷ lệ qua mô hình hoặc fallback.
- **Đối chứng V2** đổi tên thành V2-ICON-*. Image gốc ghim theo digest.
- **Dung lượng VM2:** đo được shadow tăng khoảng 10 MB/ngày và PostgreSQL khoảng 10 MB/ngày, tổng khoảng 1–1,5 GB tới 04/02/2027. Thêm `green-aqi-v3-diskcheck`, chạy hằng giờ, cảnh báo qua webhook hiện có khi dùng ≥ 90% hoặc còn < 8 GiB.
- 19 kiểm thử đạt trên máy phát triển. Trong container VM2 đạt 18 bài; bài so với bundle gốc tự bỏ qua vì cần môi trường Phase 4.

Đợt chạy thử chuyển sang kho dryrun-20261217c.sqlite. Các kho 20261217 và 20261217b giữ làm hồ sơ của image cũ.
