# Vì sao Persistence khác nhau?

V5 dùng origin tháng 10–12 của từng năm 2023–2025, yêu cầu đủ 24 giờ AQ toàn lưới, weather không bị gắn cờ thiếu. Ghép trực tiếp (grid,t) với (grid,t+h), bỏ riêng nhãn thiếu. Prospective dùng Persistence đã phát với F. Kết quả khớp evaluator trong 1e−10.

| h | n V5 | MAE V5 | MAE prospective | Tỷ số |
|---|---:|---:|---:|---:|
|1|164400|9,08649|1,27320|7,14|
|2|164375|17,07200|2,33404|7,31|
|3|164350|24,01548|3,24288|7,41|

Biến động tuyệt đối 1h trên mọi cặp giá trị có sẵn trong snapshot lần lượt 12,706 / 12,746 / 1,896 ở V5 và 1,273 ở F. PM2.5 trung bình 70,86 / 75,99 / 22,29 so với 14,72. Mức cao nhất 2023 là 733,21, cần đối chiếu nguồn. Tỷ lệ origin ≥35 khoảng 46,2% so với 7,52%. Tự tương quan 1h 0,956 / 0,960 / 0,980 so với 0,978. Các năm 2023–24 chi phối sai số gộp.

Ghép độc lập giải thích được độ lớn chênh lệch bằng biến động của các chuỗi được chấm. Chưa có bằng chứng lỗi phép tính Persistence. Đổi riêng nhãn sang R làm tăng MAE, nhưng dùng cả đầu và cuối R trong cùng mùa 2026 vẫn cho sai số nhỏ. Không quy tỷ số 7 lần hoàn toàn cho revision, thời tiết hay biến đổi ô nhiễm thực. Cần đối chiếu cùng mùa, cùng phiên bản, cùng điểm và trạm độc lập.
