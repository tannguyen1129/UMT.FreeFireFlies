# Bản nháp đăng ký trước · Đánh giá tương lai 30 ngày V3

Ngày 17/12/2026, draft-4. **Chưa khóa.** Tệp máy đọc là [green-aqi-v3-prospective.json](green-aqi-v3-prospective.json). Bản nháp cố định mô hình V3-B1-M3 bằng SHA-256 của toàn bộ tạo phẩm và ghi trước mọi ngưỡng, trước khi có bất kỳ dữ liệu nào của cửa sổ chính thức. Sau khi khóa, mọi thay đổi đều phải làm lại đăng ký với cửa sổ mới.

Draft-4 sửa theo phản biện ngày 17/12: hạn phát hành, vai trò của kiểm định gộp trong G2, ba trạng thái của G4, cận trên của xác suất đạt đồng thời, và đổi tên đối chứng V2.

## Cố định gì

- **Mô hình:** P + α(M3 − P), α = 0 / 0,20 / 0,15, cây m3_h2.txt và m3_h3.txt từ gói refit Phase 4. Không học lại trong cửa sổ.
- **Đầu vào:** `features.build` với AQ OpenWeather và thời tiết ICON, cutoff bằng giờ gốc. Theo [P4-02](../p402/P4_02_REPORT.md), dùng gió ICON thay OpenWeather chỉ đổi mức giảm MAE trên F từ 1,0068% còn 1,0016–1,0028%.
- **Hạn phát hành:** giờ gốc + 15 phút. Đích 1h được chọn trong các quan trắc thuộc khoảng [gốc + 15 phút, gốc + 1 giờ], nên lúc phát chưa có quan trắc nào đủ điều kiện làm đích. Chạy lúc phút 07 và thử lại lúc phút 13. Phát muộn bị từ chối và không chạy bù. Evaluator báo thời điểm phát thực tế và thời gian báo trước tối thiểu của dự báo 1h.
- **Cửa sổ đề xuất:** gốc từ 05/01/2027 00:00 UTC đến trước 04/02/2027, tức 720 gốc × 25 điểm × 3 horizon. Mở đánh giá sớm nhất 04/02/2027 03:00 UTC, sau khi đóng băng nhãn. Không gia hạn.
- **Phép thử chính:** ΔMAE gộp 2–3h so với Persistence. Bootstrap khối vòng ghép cặp theo giờ, khối 24 giờ, 10.000 lượt, seed 20270105.

## Bảy cổng

| Cổng | Điều kiện | Ước lượng từ dữ liệu phát triển F |
|---|---|---|
| G1 | MAE thấp hơn Persistence ở 2h và ở 3h | 2h −1,74%, 3h −0,48% |
| G2 | Kiểm định chính: cận trên khoảng 95% của ΔMAE gộp < 0. Ràng buộc thêm: cận trên < 0 ở riêng 2h và riêng 3h | Xác suất đạt khoảng 1,00 (gộp), 1,00 (2h), 0,93 (3h) |
| G3 | Giảm MAE gộp ≥ 1,0%, tính trên ước lượng điểm | **Khoảng 52%** |
| G4 | MAE nhóm Persistence ≥ 35 không tăng. Trạng thái PASS / FAIL / NOT_EVALUABLE | F có 265 cặp trong 32 gốc |
| G5 | 1h trùng Persistence | Đúng theo cấu hình |
| G6 | Phát trước hạn, provenance và hash hợp lệ, không ghi đè | Đã kiểm ở Phase 5 |
| G7 | Phát hành ≥ 95%, đi qua mô hình ≥ 90%, không gián đoạn > 24 giờ | Shadow 7 ngày không thiếu giờ nào |

Kết luận tổng thể có bốn mức:

| Nhãn | Điều kiện |
|---|---|
| `SUPPORTED` | G1–G7 đều đạt, G4 là PASS |
| `SUPPORTED_WITHIN_OBSERVED_RANGE` | G1–G3 và G5–G7 đạt, G4 là NOT_EVALUABLE |
| `NOT_ESTABLISHED` | Có bất kỳ cổng nào trượt, kể cả G4 là FAIL |
| `INVALIDATED` | Thiếu quá 10% gốc |

Kết quả máy đọc có thêm hai trường `overall_supported` và `high_pollution_validated`. Mỗi cổng vẫn được báo cáo riêng.

Ba mức kết luận cần đọc tách nhau:
1. MAE giảm: có cải thiện quan sát được.
2. Khoảng tin cậy hoàn toàn dưới 0: có bằng chứng thống kê về ưu thế.
3. MAE giảm ít nhất 1%: đạt ngưỡng thực tiễn G3. Vì G3 tính trên ước lượng điểm, đạt G3 không chứng minh hiệu ứng thật ít nhất 1%.

## G4 là cổng có điều kiện

Ngày 16–17/12, PM2.5 trên VM2 chỉ ở mức 2,3–10,1 µg/m³.
- G4 chỉ được đánh giá khi có ít nhất 100 cặp điểm–gốc với Persistence ≥ 35, trải trên ít nhất 12 gốc khác nhau.
- Nếu không đủ, G4 là NOT_EVALUABLE. Khi đó `high_pollution_validated = false`, và kết luận chỉ áp dụng cho dải nồng độ đã quan sát. Không được tuyên bố gì về đợt ô nhiễm, và NOT_EVALUABLE không được tính là PASS.
- Báo cáo kèm số đợt ô nhiễm riêng biệt: các gốc cao cách nhau quá 3 giờ được tính là đợt mới. Mục đích là để thấy 100 cặp có phải chỉ đến từ một đợt kéo dài hay không.
- Ngưỡng 25 µg/m³ và phân tích theo đợt chỉ để mô tả.
- Ngưỡng 100 cặp và 12 gốc là lựa chọn thực dụng, không dựa trên tính toán lực thống kê.

## Độ chính xác của 720 giờ

[mde.py](../p402/mde.py) ước lượng độ chính xác dưới các giả định sau:
- Chuỗi chênh lệch sai số theo giờ của tháng 1/2027 có phân phối và tự tương quan giống dữ liệu phát triển: F là 336 giờ, R là 840 giờ.
- Sai số chuẩn của trung bình 720 giờ lấy từ lấy mẫu khối vòng 24 giờ.
- Xác suất đạt tính bằng xấp xỉ chuẩn, giả định hiệu ứng thật bằng ước lượng phát triển.
- Một phía 2,5%, lực 80%.

Kết quả:
- Với chế độ F, sai số chuẩn của ΔMAE gộp là 0,0041 µg/m³, hiệu ứng nhỏ nhất phát hiện được là 0,49% MAE Persistence.
- Với chế độ R, nơi Persistence sai gấp đôi, con số này là 4,53%.

Chỉ riêng chế độ dữ liệu của tháng 1/2027 đã có thể quyết định khả năng kết luận. Không khẳng định 30 ngày là đủ lực thống kê.

Hiệu ứng phát triển 1,007% gần như trùng ngưỡng G3. Kể cả khi hiệu ứng thật đúng bằng mức này, ước lượng điểm chỉ vượt 1% khoảng một nửa số lần. **Xác suất đạt đồng thời mọi cổng không thể cao hơn xác suất đạt riêng G3 (khoảng 52%), và có thể thấp hơn nhiều.** Đây là cận trên dưới giả định chế độ F, không phải xác suất thành công. Giữ 1% vì đây là ngưỡng đã đặt trước ở Phase 4. Hạ ngưỡng sau khi đã biết mức hiệu ứng là điều chỉnh tiêu chí theo mô hình. Kết quả null vẫn được báo cáo đầy đủ.

## Đối chứng phụ

V2-ICON-Dynamic-STGNN và V2-ICON-Safe-Selector là trọng số V2 đóng băng chạy trên bản ghi V3. Thời tiết là ICON thay vì Open-Meteo best match, nên đây là đối chứng phương pháp trong điều kiện vận hành mới, không phải tái lập hệ thống V2. Hai mô hình này không có cổng quyết định.

## Còn phải làm trước khi khóa

1. VM2 xác nhận `window_verified=true` trên cửa sổ thật.
2. Chạy thử đầu-cuối qua đường mô hình, theo [PROTOCOL_VERIFICATION_REPORT.md](PROTOCOL_VERIFICATION_REPORT.md). Chỉ chấm sau khi đích 3h cuối cùng đã được thu.
3. Điền `code_commit`, xác nhận lại cửa sổ, kiểm tra lifecycle R2 cho tiền tố v3-shadow.
4. Sao lưu khóa `age` ra ngoài VM2.
5. Ghi image ID chính thức, không build lại trong cửa sổ.
6. Tạo green-aqi-v3-prospective-lock.json và bằng chứng OpenTimestamps trước gốc đầu tiên.
