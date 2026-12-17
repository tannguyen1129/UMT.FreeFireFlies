# Bản nháp đăng ký trước · Đánh giá tương lai 30 ngày V3

Ngày 17/12/2026. **Chưa khóa.** Tệp máy đọc là [green-aqi-v3-prospective.json](green-aqi-v3-prospective.json). Bản nháp cố định mô hình V3-B1-M3 bằng SHA-256 của chín tệp và ghi trước mọi ngưỡng, trước khi có bất kỳ dữ liệu nào của cửa sổ chính thức. Sau khi khóa, mọi thay đổi đều phải làm lại đăng ký với cửa sổ mới.

## Cố định gì

- Mô hình: P + α(M3 − P), α = 0 / 0,20 / 0,15, cây m3_h2.txt và m3_h3.txt từ gói refit Phase 4. Không học lại trong cửa sổ.
- Đầu vào: `features.build` với AQ OpenWeather và thời tiết ICON, cutoff bằng giờ gốc. Theo [P4-02](../p402/P4_02_REPORT.md), việc dùng gió ICON thay OpenWeather chỉ đổi mức giảm MAE trên F từ 1,0068% còn 1,0016–1,0028%.
- Cửa sổ đề xuất: gốc từ 05/01/2027 00:00 UTC đến trước 04/02/2027, 720 gốc × 25 điểm × 3 horizon. Mở đánh giá sớm nhất 04/02/2027 03:00 UTC, sau khi đóng băng nhãn. Không gia hạn.
- Phép thử chính: ΔMAE gộp 2–3h so với Persistence. Bootstrap khối vòng ghép cặp theo giờ, khối 24 giờ, 10.000 lượt, seed 20270105.

## Bảy cổng

| Cổng | Điều kiện | Ước lượng từ dữ liệu phát triển F |
|---|---|---|
| G1 | MAE thấp hơn Persistence ở 2h và 3h | 2h −1,74%, 3h −0,48% |
| G2 | Cận trên khoảng 95% < 0 ở 2h và 3h | Xác suất đạt với 720 giờ khoảng 1,00 và 0,93 |
| G3 | Giảm MAE gộp ≥ 1,0% | **Xác suất đạt khoảng 52%** |
| G4 | MAE nhóm Persistence ≥ 35 không tăng | F có 265 cặp trong 32 gốc |
| G5 | 1h trùng Persistence | Đúng theo cấu hình |
| G6 | Ghi trước hạn, provenance và hash hợp lệ, không ghi đè | Cần kiểm ở Phase 5 |
| G7 | Phát hành ≥ 95%, đi qua mô hình ≥ 90%, không gián đoạn > 24 giờ | Shadow 7 ngày không thiếu giờ nào |

Kết luận chính thức là thành công chỉ khi cả bảy cổng đạt. Mỗi cổng vẫn được báo cáo riêng.

## Khi không có giai đoạn PM cao

Ngày 16–17/12, PM2.5 trên VM2 chỉ ở mức 2,3–10,1 µg/m³. G4 chỉ được xét khi có ít nhất 100 cặp điểm–gốc với Persistence ≥ 35, trải trên ít nhất 12 gốc khác nhau. Nếu không đủ, G4 ghi là không đánh giá được. Khi đó kết quả tổng thể được gắn nhãn "đạt, chưa kiểm chứng ở nồng độ cao" và không được tuyên bố gì về đợt ô nhiễm. Ngưỡng 25 µg/m³ và phân tích theo đợt chỉ để mô tả. Ngưỡng 100 cặp và 12 gốc là lựa chọn thực dụng, không dựa trên tính toán lực thống kê.

## Độ chính xác của 720 giờ

[mde.py](../p402/mde.py) lấy mẫu khối 24 giờ từ chuỗi chênh lệch sai số theo giờ của phát triển. Với chế độ F, sai số chuẩn của ΔMAE gộp là 0,0041 µg/m³, hiệu ứng nhỏ nhất phát hiện được với lực 80% là 0,49% MAE Persistence. Với chế độ R, nơi Persistence sai gấp đôi, con số này là 4,53%. Vì vậy chỉ riêng chế độ dữ liệu của tháng 1/2027 đã có thể quyết định khả năng kết luận. Không khẳng định 30 ngày là đủ lực thống kê.

Hiệu ứng phát triển 1,007% gần như trùng ngưỡng G3. Kể cả khi hiệu ứng thật đúng bằng mức này, ước lượng điểm chỉ vượt 1% khoảng một nửa số lần. Giữ 1% vì đây là ngưỡng đã đặt trước ở Phase 4. Hạ ngưỡng sau khi đã biết mức hiệu ứng là điều chỉnh tiêu chí theo mô hình.

## Còn phải làm trước khi khóa

1. VM2 xác nhận `window_verified=true` trên cửa sổ thật, dự kiến lượt 00:02 ngày 18/12 giờ Việt Nam.
2. Danh mục Phase 5 trong master plan, trạng thái ở [PROTOCOL_VERIFICATION_REPORT.md](PROTOCOL_VERIFICATION_REPORT.md):
   - kiểm tra suy luận khi gắn bundle với `features.build`;
   - fallback khi thiếu đầu vào;
   - khởi động lại dịch vụ và tính idempotent;
   - khóa forecast/target;
   - chạy evaluator trên fixture tổng hợp;
   - chạy thử đầu cuối ngoài cửa sổ.
3. Xác nhận khả năng vận hành của Frozen Dynamic STGNN và Safe Selector V2 trong cùng cutoff.
4. Điền `code_commit`, xác nhận lại cửa sổ, kiểm tra lifecycle R2 cho tiền tố v3-shadow.
5. Tạo green-aqi-v3-prospective-lock.json và bằng chứng OpenTimestamps trước gốc đầu tiên.
