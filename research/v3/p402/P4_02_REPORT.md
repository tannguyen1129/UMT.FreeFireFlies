# P4-02 · Lệch gió giữa huấn luyện và vận hành

Ngày 17/12/2026. **Kết luận: đạt.** Gió ICON khác gió OpenWeather nhiều, nhưng gần như không đổi dự báo B1-M3. Mức giảm MAE 2–3h so với Persistence trên F đi từ 1,0068% xuống 1,0028% (ICON giờ đầu) và 1,0016% (ICON trước 1 ngày). Vấn đề còn lại không nằm ở gió mà ở chỗ hiệu ứng chỉ vừa chạm ngưỡng 1%.

## Vì sao cần kiểm tra

M3 học bằng gió OpenWeather quan trắc tại giờ gốc ([data.py](../benchmark/data.py)). Khi vận hành, `pipeline.features.build` lấy gió từ `open-meteo`, tức dự báo ICON Global lưu bởi shadow V3, kể cả tại giờ gốc. Mô hình chỉ dùng hai kênh gió tại giờ gốc: tốc độ và hướng.

## Độ trễ ICON thực tế trên VM2

Ba bản chạy 12Z, 18Z ngày 16/12 và 00Z ngày 17/12 được Open-Meteo công bố sau 4,41, 3,75 và 5,33 giờ. Theo đúng quy tắc `asof()` với cutoff bằng giờ gốc, gió phục vụ cho 13 gốc từ 18:00 ngày 16/12 đến 06:00 ngày 17/12 UTC có lead 5–11 giờ, trung vị 8 giờ. 325/325 cặp điểm–giờ có đủ hai nguồn. Xem [live.json](results/live.json).

| Gió tại giờ gốc so với OpenWeather | ICON vận hành, VM2 | ICON giờ đầu, F | ICON trước 1 ngày, F |
|---|---:|---:|---:|
| Số cặp | 325 | 12.600 | 12.600 |
| Lệch tốc độ, m/s | −1,34 | −1,19 | −1,29 |
| MAE tốc độ, m/s | 1,40 | 1,35 | 1,42 |
| Tương quan tốc độ | 0,26 | 0,54 | 0,50 |
| Lệch hướng trung bình | 31° | 38° | 45° |
| Tỷ lệ lệch hướng > 45° | 21% | 30% | 37% |

ICON cho tốc độ khoảng một nửa OpenWeather. Mức lệch bằng khoảng 1,1 độ lệch chuẩn huấn luyện. Lead thực tế 5–11 giờ nằm giữa hai mức hồi cứu, nên hai cột F là cận dưới và cận trên hợp lý. Mẫu VM2 chỉ có 13 giờ nên chỉ để đối chiếu.

## Ảnh hưởng lên dự báo

[replay.py](replay.py) chạy lại ba fold M3 của Phase 3 trên F. Dự báo với gió OpenWeather khớp từng giá trị với F1–F3.parquet (sai số tuyệt đối ≤ 1e-9), và B1-M3 cho lại đúng MAE 2,32002 của Phase 4. Sau đó chỉ thay gió ở các giờ suy luận bằng ICON. Cây, chuẩn hóa và nhãn giữ nguyên. Trọng số B1-M3 theo tuần lấy từ [weights.json](../adaptive/results/weights.json), không học lại. Học lại α trên M3 dùng gió ICON cho đúng các α đó. Kết quả ở [replay.json](results/replay.json).

| 01/12–14/12, gộp 2–3h | Persistence | Gió OpenWeather | ICON giờ đầu | ICON trước 1 ngày |
|---|---:|---:|---:|---:|
| MAE B1-M3 | 2,34362 | 2,32002 | 2,32012 | 2,32014 |
| Giảm so với Persistence | – | 1,0068% | 1,0028% | 1,0016% |
| MAE nhóm cao B1-M3 | 6,50145 | 6,42814 | 6,42845 | 6,42838 |
| Tuần thắng | – | 2/2 | 2/2 | 2/2 |
| Khoảng 95% ΔMAE, khối 24h | – | [−0,0355; −0,0124] | [−0,0358; −0,0123] | [−0,0357; −0,0121] |
| Đổi trung bình của M3 | – | – | 0,061 | 0,059 |
| Đổi trung bình của B1-M3 | – | – | 0,0039 | 0,0045 |

Đơn vị µg/m³. Cây M3 dựa chủ yếu vào chuỗi PM, và α 0,20/0,15 tiếp tục giảm phần thay đổi. Do đó lệch gió lớn chỉ đổi đầu ra cỡ một phần nghìn µg/m³.

## Giới hạn

- Open-Meteo Historical Forecast ghép các giờ đầu của nhiều bản chạy, Previous Runs day1 là dự báo trước 24–47 giờ. Không tái tạo chính xác lịch công bố từng bản chạy trong quá khứ.
- Lưới ICON Global khoảng 13 km. Ô gần G001 nằm ở 10,50°N so với điểm 10,41°N.
- Mức 1,0016% vẫn vượt ngưỡng 1% nhưng chỉ do làm tròn ở chữ số thứ ba. Xem [phân tích độ chính xác](results/mde.json) trong bản đăng ký.

## Tái lập

```bash
python -B replay.py            # cùng môi trường adaptive/README.md, cần vm2-runtime và datasets
python -I -B live.py data/vm2_live_wind_20261217.jsonl.gz
python -I -B mde.py
```

Phản hồi Open-Meteo gọi một lần ngày 17/12/2026 lưu tại data/icon_hist.json.gz và data/icon_day1.json.gz. Bản trích VM2 chỉ gồm mã điểm, thời gian, tốc độ và hướng gió.
