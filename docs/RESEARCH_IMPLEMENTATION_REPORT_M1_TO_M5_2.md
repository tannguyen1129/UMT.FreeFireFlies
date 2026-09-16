# Báo cáo quá trình triển khai nghiên cứu Green-AQI đến trước M5.3

**Phiên bản báo cáo:** 1.0

**Ngày chốt số liệu:** 16/09/2026 (UTC)

**Phạm vi:** từ lúc xây dựng nền tảng nghiên cứu đến khi hoàn thành M5.2; chưa bao gồm hoạt động tích lũy và đánh giá của M5.3.

## 1. Tóm tắt điều hành

Dự án Green-AQI được xây dựng nhằm nghiên cứu dự báo PM2.5 ngắn hạn trên một lưới không gian gồm 25 điểm tại Thành phố Hồ Chí Minh. Mục tiêu thực nghiệm hiện tại là dự báo PM2.5 trước một giờ (`t + 1`) và đánh giá xem thông tin khí tượng, thời gian và quan hệ không gian động có giúp cải thiện dự báo so với các baseline đơn giản hay không.

Đến trước M5.3, dự án đã hoàn thành các phần chính sau:

1. Xây dựng hạ tầng nghiên cứu độc lập gồm PostgreSQL/PostGIS, MongoDB, Orion-LD và collector; dữ liệu được lưu bền vững, có kiểm tra sức khỏe và cơ chế sao lưu.
2. Xây dựng collector lấy dữ liệu AQ và thời tiết độc lập cho 25 điểm lưới; chu kỳ thu thập đã được giảm từ 15 phút xuống 10 phút.
3. Xây dựng quy trình backfill lịch sử có checkpoint, retry, rate limit và khả năng chạy lại an toàn.
4. Xây dựng hai phiên bản dataset bất biến, có metadata và checksum: `green-aqi-v1` trong 30 ngày và `green-aqi-v2` trong 60 ngày.
5. Huấn luyện và đánh giá Persistence, XGBoost, LSTM, Static ST-GNN, Dynamic ST-GNN và Residual Dynamic ST-GNN.
6. Thực hiện ablation study và rolling-origin evaluation bốn fold để giảm rủi ro kết luận dựa trên một lần chia dữ liệu.
7. Triển khai hệ thống cảnh báo email bằng tiếng Việt, có thông báo khi lỗi và thông báo phục hồi.

Kết quả quan trọng nhất là Dynamic ST-GNN trực tiếp cải thiện rõ so với Static ST-GNN trên `green-aqi-v1`, nhưng vẫn thua Persistence. Biến thể Residual Dynamic ST-GNN thu hẹp đáng kể khoảng cách. Trên `green-aqi-v2`, mô hình residual tốt hơn Persistence về RMSE và R² gộp, đồng thời thắng MAE ở 3/4 fold, nhưng MAE gộp vẫn kém nhẹ và chỉ thắng tại 3/25 điểm lưới. Vì vậy mô hình chưa đạt promotion gate và chưa được chuyển sang giai đoạn triển khai dự báo vận hành.

## 2. Mục tiêu và câu hỏi nghiên cứu

### 2.1. Mục tiêu tổng quát

Xây dựng một quy trình nghiên cứu có thể tái lập để thu thập dữ liệu, tạo dataset, huấn luyện và đánh giá các mô hình dự báo PM2.5 theo không gian–thời gian.

### 2.2. Các câu hỏi nghiên cứu

- Dữ liệu khí tượng có cải thiện dự báo PM2.5 trước một giờ so với chỉ sử dụng lịch sử PM2.5 hay không?
- Đặc trưng thời gian có mang lại lợi ích bổ sung hay không?
- Đồ thị không gian tĩnh có giúp mô hình hóa sự phụ thuộc giữa các điểm lưới hay không?
- Đồ thị động theo hướng và tốc độ gió có tốt hơn đồ thị tĩnh hay không?
- Học phần dư trên nền Persistence có ổn định hơn dự báo PM2.5 trực tiếp hay không?
- Kết luận có giữ được khi đánh giá trên nhiều cửa sổ thời gian liên tiếp hay không?

### 2.3. Đơn vị không gian và biến mục tiêu

Hệ thống sử dụng 25 **điểm truy vấn lưới** được định nghĩa trong `config/research-grid.json`. Đây là các tọa độ logic dùng để gọi nguồn dữ liệu mô hình hóa; không được diễn giải là 25 trạm cảm biến vật lý độc lập.

Biến mục tiêu là PM2.5 tại từng điểm lưới ở thời điểm kế tiếp:

\[
\hat{y}_{i,t+1} = f(X_{1:N,\leq t}, W_{1:N,\leq t}, A_t)
\]

trong đó `i` là điểm lưới, `X` là lịch sử chất lượng không khí, `W` là khí tượng và `A_t` là quan hệ không gian tĩnh hoặc động.

## 3. Tổng quan các giai đoạn đã thực hiện

| Giai đoạn | Nội dung chính | Đầu ra |
|---|---|---|
| M1 | Nền tảng dữ liệu và collector nghiên cứu | Stack Docker, schema, 25 điểm lưới, health check, backup |
| M2 | Backfill lịch sử và kiểm tra chất lượng | AQ lịch sử từ OpenWeather; thời tiết từ Open-Meteo Archive |
| M3 | Dataset deterministic | `green-aqi-v1`, Parquet, metadata, checksum |
| M4.1 | Persistence baseline | Mốc tham chiếu mạnh cho dự báo `+1h` |
| M4.2 | XGBoost baseline | Baseline học máy dạng cây |
| M4.3 | LSTM baseline | Baseline chuỗi thời gian |
| M4.4 | Static ST-GNN | Baseline đồ thị không gian tĩnh |
| M5 | Dynamic ST-GNN và ablation | Đồ thị theo gió, phân tích đóng góp feature |
| M5.1 | Residual Dynamic ST-GNN | Học hiệu chỉnh trên Persistence |
| M5.2 | Mở rộng dữ liệu và rolling-origin | `green-aqi-v2`, bốn fold, quyết định chưa promote |
| Vận hành hỗ trợ | Alert email và tăng tốc collector | Thu thập 10 phút/lần, cảnh báo lỗi/phục hồi |

## 4. M1 — Xây dựng nền tảng nghiên cứu

### 4.1. Nguyên tắc kiến trúc

Nền tảng Green-AQI được tách khỏi hệ thống ứng dụng hiện hữu để tránh ảnh hưởng dữ liệu và lưu lượng production. Stack nghiên cứu gồm:

- **PostgreSQL/PostGIS:** kho dữ liệu chuẩn cho quan sát AQ và thời tiết;
- **MongoDB 5:** persistence cho context broker;
- **Orion-LD:** đồng bộ ngữ cảnh gần thời gian thực;
- **Collector:** điều phối truy vấn nguồn dữ liệu, chuẩn hóa, kiểm tra và ghi dữ liệu;
- **Docker Compose:** cố định topology dịch vụ và hỗ trợ tái lập môi trường.

Ba mạng Docker `green-aqi-edge`, `green-aqi-app` và `green-aqi-data` tách luồng truy cập theo vai trò. Mạng dữ liệu là mạng nội bộ; database không công bố cổng trực tiếp ra ngoài. Dữ liệu PostgreSQL và MongoDB được gắn persistent volume để tồn tại qua vòng đời container.

### 4.2. Mô hình dữ liệu và tính toàn vẹn

Schema quan sát được chuẩn hóa theo nguồn, điểm lưới và thời điểm quan sát. Khóa duy nhất trên bộ:

`(source, grid_point_id, source_observed_at)`

giúp ngăn bản ghi trùng khi collector hoặc backfill chạy lại. Cơ chế đồng bộ schema tự động của ORM bị tắt; thay đổi cấu trúc được quản lý bằng SQL/migration nhằm tránh biến đổi không kiểm soát.

Timestamp được chuẩn hóa về UTC. Các cửa sổ thời gian dùng quy ước nửa mở `[start, end)` để tránh lặp bản ghi ở ranh giới ngày hoặc fold.

### 4.3. Thiết kế collector

Collector xử lý AQ và thời tiết như hai nhánh độc lập. Một nhánh lỗi không làm mất dữ liệu hợp lệ của nhánh còn lại. Quy trình tổng quát:

1. đọc danh sách 25 điểm lưới;
2. gọi API với giới hạn concurrency và khoảng nghỉ giữa batch;
3. retry lỗi tạm thời với backoff;
4. chuẩn hóa đơn vị, timestamp và trường dữ liệu;
5. upsert vào PostgreSQL;
6. chỉ sau khi lưu bền vững thành công mới đồng bộ context sang Orion-LD.

Thứ tự “PostgreSQL trước, Orion-LD sau” bảo đảm dữ liệu nghiên cứu không phụ thuộc vào thành công của lớp context thời gian thực. Collector ban đầu chạy mỗi 15 phút và sau đó được điều chỉnh xuống **10 phút/lần** để tăng tốc độ tích lũy quan sát mới.

### 4.4. Quan sát vận hành

Endpoint nội bộ `/internal/health/research` tổng hợp trạng thái dependency, độ mới dữ liệu, số điểm lưới có dữ liệu, lỗi collector và dấu hiệu trùng lặp. Endpoint không được công bố trực tiếp ra Internet.

Hệ thống backup PostgreSQL, kiểm tra restore và các script kiểm tra bảo mật được đóng gói trong thư mục `deploy/`. Các cấu hình nhạy cảm được nạp từ `.env`, không ghi trực tiếp vào mã nguồn hay báo cáo.

## 5. M2 — Backfill lịch sử và kiểm định nguồn dữ liệu

### 5.1. Kiểm tra khả năng truy cập nguồn

Preflight ban đầu cho thấy:

- OpenWeather Air Pollution History trả dữ liệu lịch sử thành công (`HTTP 200`);
- OpenWeather Weather History bị từ chối với `HTTP 401` do gói thuê bao không có quyền;
- Open-Meteo Archive cung cấp được dữ liệu thời tiết lịch sử cần thiết.

Vì vậy dự án dùng **OpenWeather cho AQ lịch sử** và **Open-Meteo Archive cho thời tiết lịch sử**. Quyết định này giúp hoàn thành dataset mà không mua thêm gói API và vẫn giữ tách biệt rõ nguồn dữ liệu trong metadata.

### 5.2. Thiết kế backfill

Backfill được triển khai thành command riêng, không trộn với vòng collector thời gian thực. Các đặc tính chính gồm:

- chia yêu cầu theo từng ngày và từng điểm lưới;
- lưu checkpoint để tiếp tục sau khi gián đoạn;
- retry lỗi mạng hoặc lỗi upstream tạm thời;
- giới hạn batch và khoảng nghỉ để tránh vượt quota;
- upsert theo khóa duy nhất, cho phép chạy lại an toàn;
- không ghi Orion-LD trong quá trình backfill, tránh làm context hiện tại bị thay bằng dữ liệu cũ;
- tạo báo cáo chất lượng sau mỗi đợt chạy.

### 5.3. Kết quả backfill 30 ngày đầu

Cửa sổ đầu tiên từ `2026-08-17T00:00:00Z` đến trước `2026-09-16T00:00:00Z`, gồm 720 giờ cho mỗi điểm lưới.

| Dòng dữ liệu | Số hàng kỳ vọng | Số hàng có | Độ phủ | Thiếu |
|---|---:|---:|---:|---:|
| AQ | 18.000 | 15.600 | 86,67% | 2.400 |
| Thời tiết | 18.000 | 18.000 | 100% | 0 |

Backfill AQ yêu cầu 750 cửa sổ ngày–điểm; 575 cửa sổ đầy đủ và 175 cửa sổ không đầy đủ. PM2.5 nằm trong khoảng 0,87–45,82 µg/m³, không có giá trị null hoặc âm trong các quan sát đã nhận. Khoảng thiếu xuất hiện đồng bộ trên nhiều điểm lưới, cho thấy đây là thiếu hụt từ nguồn upstream thay vì lỗi cục bộ của một điểm.

Dữ liệu thời tiết đạt đủ 18.000/18.000 hàng, không có duplicate. Không áp dụng nội suy AQ để tránh tạo dữ liệu tổng hợp không được truy vết trong thí nghiệm.

## 6. M3 — Pipeline deterministic cho `green-aqi-v1`

### 6.1. Yêu cầu thiết kế

Pipeline dataset được xây dựng theo các nguyên tắc:

- nguồn dữ liệu và cửa sổ thời gian cố định;
- resample đúng theo giờ và 25 điểm lưới;
- giữ cờ missing thay vì tự ý nội suy;
- sắp xếp hàng và cột ổn định;
- xuất Parquet cùng metadata máy đọc được;
- tạo SHA-256 checksum cho mọi artifact;
- chạy lại trên cùng đầu vào phải tạo cùng kết quả.

### 6.2. Quy trình xử lý

Pipeline đọc quan sát đã chuẩn hóa trong PostgreSQL, tạo lưới đầy đủ theo tích Descartes `timestamp × grid_point`, sau đó left join AQ và thời tiết. Mỗi hàng vì vậy tồn tại ngay cả khi AQ bị thiếu, và trạng thái thiếu được thể hiện bằng cờ riêng.

Không dùng dữ liệu sau thời điểm dự báo để điền feature. Việc chia train/validation/test diễn ra theo thời gian, không shuffle. Những nguyên tắc này ngăn leakage và giữ đúng điều kiện dự báo thực tế.

### 6.3. Kết quả `green-aqi-v1`

| Thuộc tính | Giá trị |
|---|---|
| Dataset ID | `green-aqi-v1` |
| Cửa sổ | 17/08/2026 đến trước 16/09/2026 UTC |
| Số ngày | 30 |
| Số điểm lưới | 25 |
| Số giờ | 720 |
| AQ rows | 18.000 |
| Weather rows | 18.000 |
| AQ missing | 2.400 (13,333%) |
| Weather missing | 0 |
| Duplicate | 0 |
| Nội suy AQ | Không |
| Commit sinh dữ liệu | `080e89ec72fb4cbe0589e101f5016a33f17fd1bc` |

Dataset được đóng băng cùng metadata và checksum. Đây là đầu vào bất biến cho toàn bộ thí nghiệm M4 và M5/M5.1, giúp so sánh mô hình trên cùng điều kiện dữ liệu.

## 7. Thiết kế thực nghiệm chung cho M4–M5.1

### 7.1. Bài toán dự báo

Các mô hình dự báo PM2.5 trước một giờ. Chuỗi đầu vào dài 24 giờ đối với các mô hình tuần tự và đồ thị. Ba metric chính là:

- **MAE:** sai số tuyệt đối trung bình, dễ diễn giải theo µg/m³;
- **RMSE:** nhạy hơn với sai số lớn;
- **R²:** tỷ lệ phương sai mục tiêu được giải thích.

MAE và RMSE càng thấp càng tốt; R² càng cao càng tốt.

### 7.2. Chia dữ liệu và kiểm soát leakage

`green-aqi-v1` được chia theo thời gian theo tỷ lệ 70% train, 15% validation và 15% test. Không shuffle. Scaler chỉ được fit trên train rồi áp dụng cho validation và test. Seed thí nghiệm được cố định là 42. Cấu hình, model checkpoint, prediction, metric và log được lưu theo từng experiment ID.

### 7.3. Baseline Persistence

Persistence giả định giá trị giờ tới bằng giá trị hiện tại:

\[
\hat{y}_{i,t+1}=y_{i,t}
\]

Đây là baseline đặc biệt mạnh cho chân trời một giờ vì PM2.5 có tính tự tương quan cao. Mọi mô hình phức tạp chỉ có ý nghĩa ứng dụng nếu cải thiện ổn định so với baseline này.

## 8. M4 — Các baseline

### 8.1. M4.1 — Persistence

Trên tập test gồm 2.700 mẫu hợp lệ, Persistence đạt:

| MAE | RMSE | R² |
|---:|---:|---:|
| 1,0650 | 1,9488 | 0,9637 |

Kết quả rất mạnh này thiết lập ngưỡng đánh giá thực tế cho các mô hình sau.

### 8.2. M4.2 — XGBoost

XGBoost cung cấp baseline phi tuyến dựa trên feature dạng bảng và lag lịch sử.

| MAE | RMSE | R² |
|---:|---:|---:|
| 3,8486 | 7,7373 | 0,4285 |

Mô hình học được quan hệ phi tuyến nhưng kém Persistence đáng kể. Điều này cho thấy dự báo mức PM2.5 trực tiếp trên cửa sổ dữ liệu ngắn dễ làm mất lợi thế của giá trị gần nhất.

### 8.3. M4.3 — LSTM

LSTM sử dụng cửa sổ tuần tự 24 giờ để học quan hệ thời gian.

| MAE | RMSE | R² |
|---:|---:|---:|
| 4,2882 | 7,6274 | 0,4446 |

LSTM không vượt XGBoost theo MAE và không tiếp cận Persistence. Lượng dữ liệu 30 ngày, missing AQ và số mẫu độc lập hạn chế là những nguyên nhân có khả năng ảnh hưởng đến khả năng khái quát hóa.

### 8.4. M4.4 — Static ST-GNN

Static ST-GNN kết hợp chuỗi thời gian với đồ thị KNN cố định. Đồ thị gồm 25 node, `k = 4` và 62 cạnh không hướng, phản ánh quan hệ lân cận địa lý.

| MAE | RMSE | R² |
|---:|---:|---:|
| 3,3102 | 6,1953 | 0,6336 |

Static ST-GNN cải thiện rõ so với XGBoost và LSTM, cho thấy thông tin không gian có ích. Tuy nhiên kết quả vẫn thấp hơn nhiều so với Persistence.

## 9. M5 — Dynamic ST-GNN và ablation study

### 9.1. Đồ thị động theo gió

Khác đồ thị tĩnh chỉ dựa trên khoảng cách, Dynamic ST-GNN thay đổi trọng số cạnh theo thời điểm dựa trên hướng và tốc độ gió. Hướng gió khí tượng được chuyển đúng sang hướng lan truyền, sau đó kết hợp độ thẳng hàng nguồn–đích, khoảng cách và tốc độ gió để tạo adjacency động.

Ý tưởng nghiên cứu là ô nhiễm tại một điểm không chỉ liên quan tới điểm gần nhất, mà còn liên quan tới điểm nằm ở phía thượng nguồn gió tại thời điểm đó.

### 9.2. Thiết kế ablation

Ablation giữ nguyên dataset, split, seed, horizon và khung mô hình để cô lập đóng góp của từng nhóm feature.

| Cấu hình | Nội dung | MAE | RMSE | R² |
|---|---|---:|---:|---:|
| M0 | Chỉ PM2.5 | 3,6808 | 7,1004 | 0,5187 |
| M1 | PM2.5 + thời tiết | 3,3843 | 6,2883 | 0,6225 |
| M2 | M1 + đặc trưng thời gian | 3,7290 | 6,8840 | 0,5476 |
| M3 | M2 + road/urban context | Không chạy | Không chạy | Không chạy |
| M4 | Static ST-GNN | 3,3102 | 6,1953 | 0,6336 |
| M5 | Dynamic ST-GNN | **3,2009** | **5,9795** | **0,6586** |

M3 không được chạy vì `green-aqi-v1` chưa có feature road/urban được version hóa. Việc bỏ cấu hình này thay vì ghép dữ liệu ngoài sau khi đóng băng dataset bảo toàn tính tái lập của thí nghiệm.

### 9.3. Diễn giải kết quả

- Thêm thời tiết từ M0 sang M1 cải thiện cả ba metric.
- Thêm đặc trưng thời gian ở M2 làm kết quả giảm trong cấu hình và cửa sổ dữ liệu hiện tại; không thể kết luận đặc trưng thời gian nói chung là vô ích, chỉ có thể kết luận chúng chưa giúp trong thí nghiệm này.
- Static ST-GNN cải thiện so với mô hình không gian–thời gian không có graph.
- Dynamic ST-GNN tiếp tục cải thiện Static ST-GNN, ủng hộ giả thuyết rằng quan hệ theo gió có giá trị.
- Dù là mô hình học trực tiếp tốt nhất, Dynamic ST-GNN vẫn thua Persistence rất xa. Đây là lý do chuyển hướng sang học residual ở M5.1.

## 10. M5.1 — Residual Dynamic ST-GNN

### 10.1. Động cơ

Thay vì dự báo trực tiếp mức PM2.5, mô hình học độ thay đổi so với giá trị hiện tại:

\[
\Delta y_{i,t+1}=y_{i,t+1}-y_{i,t}
\]

\[
\hat{y}_{i,t+1}=y_{i,t}+\widehat{\Delta y}_{i,t+1}
\]

Cách tiếp cận này giữ Persistence làm nền và chỉ yêu cầu mạng học phần hiệu chỉnh. Đây là biểu diễn phù hợp hơn khi horizon ngắn và chuỗi có tự tương quan cao.

### 10.2. Kết quả tổng thể trên `green-aqi-v1`

| Mô hình | MAE | RMSE | R² |
|---|---:|---:|---:|
| Persistence khớp mẫu | **1,0650** | **1,9488** | **0,9637** |
| Residual Dynamic ST-GNN | 1,3148 | 2,1629 | 0,9553 |
| Chênh lệch residual − persistence | +0,2498 | +0,2141 | −0,0084 |

Residual Dynamic ST-GNN cải thiện rất lớn so với Dynamic ST-GNN dự báo trực tiếp, nhưng vẫn chưa thắng Persistence. So sánh theo điểm lưới cho kết quả 0 thắng và 25 thua về MAE.

### 10.3. Kết quả theo mức ô nhiễm

| Band PM2.5 | Số mẫu | Residual MAE / RMSE / R² | Persistence MAE / RMSE / R² |
|---|---:|---:|---:|
| Thấp, `<15` | 2.028 | 0,6592 / 1,1583 / 0,8652 | 0,6122 / 1,1769 / 0,8609 |
| Tăng, `15–35` | 541 | 3,4369 / 4,0557 / 0,5735 | 2,7190 / 3,6467 / 0,6552 |
| Cao, `>35` | 131 | 2,7016 / 2,7777 / −0,6974 | 1,2444 / 1,3826 / 0,5794 |

Ở band thấp, residual cải thiện nhẹ RMSE và R² nhưng vẫn kém MAE. Ở các band cao hơn, Persistence tốt hơn rõ ràng. Kết quả band cao có số mẫu nhỏ nên độ bất định lớn, nhưng chưa có bằng chứng để promote mô hình.

### 10.4. Quyết định sau M5.1

Mô hình residual bị từ chối cho production tại thời điểm này. Quyết định không dựa trên độ phức tạp hay cảm nhận, mà dựa trên tiêu chí định lượng: không thắng baseline tổng thể và không thắng tại từng điểm lưới. Bước hợp lý tiếp theo là mở rộng cửa sổ dữ liệu và đánh giá nhiều fold.

## 11. Hệ thống cảnh báo và điều chỉnh collector

### 11.1. Mục tiêu

Khi tăng tốc tích lũy dữ liệu, lỗi âm thầm có thể làm hỏng nhiều ngày dữ liệu trước khi được phát hiện. Vì vậy hệ thống alert được thêm trước khi tiếp tục thu thập dài hạn.

### 11.2. Điều kiện giám sát

Monitor kiểm tra định kỳ:

- PostgreSQL, MongoDB, Orion-LD và collector có hoạt động hay không;
- dữ liệu mới nhất có bị stale;
- có đủ 25 điểm lưới trong cửa sổ gần nhất;
- có duplicate hoặc failure liên tiếp;
- pipeline AQ và thời tiết có suy giảm độc lập hay không.

Khi phát hiện lỗi, email tiếng Việt mô tả thành phần lỗi, mức độ ảnh hưởng, số điểm liên quan, bằng chứng quan sát và các bước xử lý đề xuất. Nếu lỗi kéo dài, hệ thống gửi nhắc lại theo chu kỳ 60 phút. Khi dịch vụ trở lại bình thường, email `[ĐÃ PHỤC HỒI]` xác nhận thời điểm và trạng thái mới.

### 11.3. Kênh email

SMTP Gmail dùng STARTTLS cổng 587; phương án SSL trực tiếp cổng 465 không ổn định trong môi trường triển khai. Email kiểm thử đã được máy chủ SMTP chấp nhận và người vận hành xác nhận nhận thành công. Thông tin xác thực được giữ trong secret environment, không xuất hiện trong repository.

Sau khi cảnh báo hoạt động, lịch collector được giảm xuống **10 phút**. Tại thời điểm chốt báo cáo, health check ghi nhận đủ 25/25 điểm và không có failure collector đang hoạt động.

## 12. M5.2 — Preflight nguồn lịch sử và mở rộng dataset

### 12.1. Audit AQ lịch sử cho toàn bộ 25 điểm

Preflight kiểm tra cửa sổ 30 ngày trước `green-aqi-v1`, từ 18/07 đến trước 17/08/2026, tương đương 720 giờ cho mỗi điểm.

| Nguồn | Độ phủ điểm | Pollutant | Mức phân biệt không gian | Nhận xét |
|---|---:|---:|---:|---|
| OpenWeather AQ History | 25/25 | 8/8 | 6 chuỗi PM2.5 khác nhau | Cùng nguồn với v1 |
| Open-Meteo CAMS Global | 25/25 | 7/7 | 5 chuỗi PM2.5; 16 tọa độ mô hình | Dự phòng, lưới khoảng 45 km, không có NH3 global |

Cả hai nguồn đều trả đủ theo API, nhưng số chuỗi PM2.5 độc lập ít hơn 25 vì dữ liệu upstream là dữ liệu lưới mô hình có độ phân giải thô. Dự án chọn OpenWeather để giữ nhất quán nguồn AQ giữa v1 và v2; Open-Meteo CAMS Global chỉ là nguồn dự phòng.

Chi phí tăng thêm cho đợt backfill là **0**, nằm trong quota hiện có. Cấu hình chạy thận trọng gồm OpenWeather batch size 1, delay 1.100 ms; Open-Meteo batch size 2, delay 1.000 ms. Không ghi nhận lỗi `429`.

### 12.2. Kết quả backfill bổ sung

Cả hai lần chạy kiểm chứng đều hoàn thành:

- OpenWeather: 750/750 cửa sổ, 18.000 quan sát, không null, không duplicate;
- Open-Meteo: 750/750 cửa sổ, 18.000 quan sát, không null, không duplicate.

Dataset chính tiếp tục sử dụng OpenWeather AQ để tránh thay đổi định nghĩa nguồn giữa hai nửa thời gian.

### 12.3. `green-aqi-v2`

`green-aqi-v2` mở rộng cửa sổ lên 60 ngày nhưng giữ nguyên schema và quy tắc deterministic của v1.

| Thuộc tính | Giá trị |
|---|---|
| Cửa sổ | 18/07/2026 đến trước 16/09/2026 UTC |
| Số ngày | 60 |
| Số điểm lưới | 25 |
| AQ rows | 36.000 |
| Weather rows | 36.000 |
| AQ missing | 2.400 (6,667%) |
| Weather missing | 0 |
| Duplicate | 0 |
| Nội suy AQ | Không |
| Kiểm tra chạy lại | 4/4 checksum không đổi |

Số giờ thiếu tuyệt đối không tăng so với v1, nên tỷ lệ thiếu giảm từ 13,333% xuống 6,667%. Việc chạy lại pipeline tạo checksum giống hoàn toàn xác nhận tính deterministic của dataset.

## 13. M5.2 — Rolling-origin evaluation

### 13.1. Lý do dùng rolling-origin

Một lần chia train/test có thể tạo kết luận phụ thuộc mạnh vào một giai đoạn ô nhiễm cụ thể. Rolling-origin dùng train window mở rộng theo thời gian và nhiều test window tương lai, mô phỏng sát hơn quá trình cập nhật mô hình vận hành.

Năm mô hình được chạy trên bốn fold: Persistence, XGBoost, LSTM, Static ST-GNN và Residual Dynamic ST-GNN. Tổng cộng có 20 experiment. Metric chỉ được tính trên giao của các khóa dự báo mà cả năm mô hình đều có, bảo đảm so sánh cùng mẫu.

### 13.2. Cấu hình fold

| Fold | Train kết thúc | Validation | Test | Mẫu chung |
|---|---|---|---|---:|
| F1 | 03/08 | 03/08–07/08 | 07/08–14/08 | 4.200 |
| F2 | 14/08 | 14/08–18/08 | 18/08–25/08 | 4.200 |
| F3 | 25/08 | 25/08–29/08 | 29/08–05/09 | 3.575 |
| F4 | 05/09 | 05/09–09/09 | 09/09–16/09 | 4.175 |

Tổng số mẫu gộp trên common-key intersection là 16.150.

### 13.3. Kết quả gộp

| Xếp hạng theo MAE | Mô hình | MAE | RMSE | R² |
|---:|---|---:|---:|---:|
| 1 | Persistence | **0,4752** | 0,9341 | 0,9723 |
| 2 | Residual Dynamic ST-GNN | 0,4877 | **0,8832** | **0,9752** |
| 3 | XGBoost | 0,8056 | 2,7697 | 0,7564 |
| 4 | LSTM | 0,8230 | 1,9705 | 0,8767 |
| 5 | Static ST-GNN | 1,0797 | 2,0044 | 0,8724 |

Residual Dynamic ST-GNN thắng Persistence về MAE tại F2, F3 và F4; đồng thời tốt hơn về RMSE và R² gộp. Tuy nhiên:

- MAE gộp vẫn cao hơn Persistence khoảng 0,0125 µg/m³;
- so sánh theo điểm lưới chỉ thắng tại 3/25 điểm;
- F1 chưa thắng, cho thấy cải thiện chưa ổn định qua mọi chế độ thời gian.

### 13.4. Promotion gate và quyết định

Promotion gate yêu cầu tối thiểu:

1. MAE gộp tốt hơn Persistence;
2. cải thiện có tính ổn định qua các fold;
3. không chỉ tập trung ở một số ít điểm lưới;
4. mọi so sánh dùng cùng prediction keys và không tuning sau khi xem test.

M5.2 không đáp ứng điều kiện 1 và 3. Do đó `promotion_gate = false`. Residual Dynamic ST-GNN chưa được promote, và M6 triển khai dự báo production chưa được mở.

## 14. Bảo đảm khả năng tái lập

### 14.1. Artifact của mỗi thí nghiệm

Tùy mô hình, thư mục experiment lưu:

- cấu hình chạy và seed;
- thông tin dataset và cửa sổ split;
- model hoặc checkpoint;
- prediction dạng Parquet;
- metric tổng thể, theo fold, theo grid hoặc theo pollution band;
- log huấn luyện;
- checksum artifact.

### 14.2. Các kiểm soát chính

- dataset version bất biến;
- checksum SHA-256;
- UTC và cửa sổ `[start, end)`;
- split theo thời gian, không shuffle;
- scaler fit trên train;
- seed 42;
- cùng horizon `+1h`;
- prediction intersection khi so sánh nhiều mô hình;
- không điều chỉnh mô hình dựa trên test rồi báo cáo lại cùng test;
- Docker hóa runtime và version hóa mã nguồn.

## 15. Các vấn đề gặp phải và cách xử lý

### 15.1. Không truy cập được thời tiết lịch sử OpenWeather

Gói API trả `401`. Dự án không cố lách giới hạn hoặc mua gói khi chưa cần thiết; thay vào đó dùng Open-Meteo Archive và ghi rõ provenance trong metadata.

### 15.2. Thiếu AQ có tính đồng bộ

Các khoảng thiếu xuất hiện trên nhiều grid cùng lúc. Pipeline giữ cờ missing, không nội suy, nhờ đó không che giấu giới hạn upstream và không tạo leakage.

### 15.3. Persistence quá mạnh

Đây không phải lỗi thực nghiệm mà là đặc tính của horizon `+1h`. Dự án giữ Persistence làm baseline chính, chuyển mô hình sang residual learning, và từ chối promote khi chưa thắng ổn định.

### 15.4. Độ phân giải không gian upstream

25 tọa độ truy vấn không tương đương 25 chuỗi vật lý độc lập. Preflight chỉ ghi nhận 5–6 chuỗi PM2.5 khác nhau tùy nguồn. Báo cáo kết quả vì vậy dùng thuật ngữ “điểm lưới”, không dùng “trạm”.

### 15.5. Số mẫu hợp lệ khác nhau giữa mô hình

Chuỗi đầu vào, missing và cách tạo lag có thể làm prediction keys khác nhau. M5.2 giải quyết bằng cách lấy giao khóa `(timestamp, grid_point_id, target)` trước khi tính metric.

### 15.6. Feature road/urban chưa sẵn sàng

Ablation M3 được đánh dấu không khả dụng thay vì thêm feature ngoài phiên bản dataset. Đây là giới hạn cần xử lý bằng một dataset version mới nếu nghiên cứu tiếp feature tĩnh đô thị.

## 16. Trạng thái dự án ngay trước M5.3

Tại mốc chốt báo cáo:

- stack nghiên cứu và collector đang hoạt động;
- collector chạy mỗi 10 phút;
- cảnh báo email đã được kiểm thử end-to-end;
- `green-aqi-v1` và `green-aqi-v2` đã đóng băng cùng metadata/checksum;
- backfill 60 ngày đã hoàn thành;
- 20 thí nghiệm rolling-origin M5.2 đã hoàn thành;
- Residual Dynamic ST-GNN có tín hiệu tích cực về RMSE/R² nhưng chưa thắng Persistence theo promotion gate;
- chưa có mô hình học máy nào được promote sang M6;
- bước kế tiếp đã được xác định là tích lũy đủ 90 ngày, khóa trước evaluation protocol mới và đánh giá lại trên dữ liệu tương lai.

Nói cách khác, dự án đã hoàn tất giai đoạn chứng minh pipeline và sàng lọc mô hình, nhưng chưa có đủ bằng chứng để tuyên bố Dynamic ST-GNN vượt baseline đơn giản một cách ổn định.

## 17. Giới hạn nghiên cứu tại thời điểm chốt

1. Dataset mới có 60 ngày; chưa đại diện đầy đủ cho mùa và các chế độ khí tượng dài hạn.
2. Dữ liệu AQ là sản phẩm từ API/lưới mô hình, không phải đo trực tiếp tại 25 cảm biến độc lập.
3. AQ còn thiếu 6,667% trên v2 và không được nội suy.
4. Các điểm truy vấn có mức độc lập không gian hạn chế do độ phân giải upstream.
5. Chỉ mới đánh giá chính thức horizon `+1h`.
6. Road density, land use và urban context chưa được đưa vào dataset version hóa.
7. Band PM2.5 cao có ít mẫu, làm metric theo band kém ổn định.
8. Chưa thực hiện M6 production forecasting và M7 hoàn thiện paper/release.

## 18. Kết luận

Đến trước M5.3, Green-AQI đã hình thành một chuỗi nghiên cứu hoàn chỉnh từ thu thập, backfill, kiểm định chất lượng, đóng băng dataset đến huấn luyện và đánh giá đa mô hình. Điểm mạnh lớn nhất của dự án không chỉ là đã chạy được ST-GNN, mà là mọi kết luận đều được đặt trong một quy trình có provenance, checksum, split thời gian, baseline mạnh và tiêu chí promote định trước.

Các thí nghiệm xác nhận ba tín hiệu khoa học đáng chú ý: khí tượng có ích; đồ thị động theo gió tốt hơn đồ thị tĩnh trong cấu hình hiện tại; và residual learning phù hợp hơn dự báo trực tiếp ở horizon ngắn. Tuy nhiên, bằng chứng đến M5.2 chưa đủ để khẳng định mô hình phức tạp vượt Persistence một cách ổn định. Quyết định chưa triển khai production là phù hợp với kết quả định lượng và bảo vệ tính trung thực của nghiên cứu.

## 19. Chỉ mục bằng chứng và artifact

### Hạ tầng và dữ liệu

- `deploy/README.md`: kiến trúc, vận hành và health check.
- `deploy/compose.research.yml`: topology dịch vụ.
- `deploy/postgres/init/001-research-schema.sql`: schema dữ liệu.
- `config/research-grid.json`: định nghĩa 25 điểm lưới.
- `docs/M2_HISTORICAL_BACKFILL.md`: quy trình và kết quả backfill đầu tiên.
- `datasets/green-aqi-v1/metadata.json`: metadata Dataset v1.
- `datasets/green-aqi-v2/metadata.json`: metadata Dataset v2.

### Mô hình và đánh giá

- `research/ml/README.md`: lệnh và giao thức chạy baseline/ST-GNN.
- `experiments/m4.1-persistence-green-aqi-v1-h1/`: Persistence.
- `experiments/m4.2-xgboost-green-aqi-v1-h1/`: XGBoost.
- `experiments/m4.3-lstm-green-aqi-v1-h1/`: LSTM.
- `experiments/m4.4-static-stgnn-green-aqi-v1-h1/`: Static ST-GNN.
- `experiments/m5-dynamic-stgnn-green-aqi-v1-h1/`: Dynamic ST-GNN.
- `experiments/m5.1-residual-dynamic-stgnn-green-aqi-v1-h1/`: residual model.
- `docs/M5_2_HISTORICAL_SOURCE_PREFLIGHT.md`: audit nguồn và chi phí backfill.
- `docs/M5_2_ROLLING_ORIGIN_EVALUATION.md`: giao thức, kết quả và promotion gate M5.2.

### Tài liệu vận hành

- `deploy/BACKUP.md`: backup và restore.
- `deploy/SECURITY.md`: kiểm soát bảo mật.
- `deploy/scripts/`: health check, backup, restore test và stability check.

---

**Quy ước diễn giải:** mọi số liệu trong báo cáo được lấy từ metadata và experiment artifact đã lưu trong repository. Việc làm tròn trong bảng chỉ phục vụ trình bày; file JSON là nguồn số liệu chính xác để phân tích tiếp theo.
