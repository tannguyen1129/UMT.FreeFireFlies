# Phase 2 · Dữ liệu Green-AQI V3

Ngày 17/12/2026, nhánh research/green-aqi-v3. Đã kiểm thử ngoại tuyến và kiểm tra trực tiếp VM2 qua VM1. **Chưa có mẫu vận hành đủ bằng chứng để huấn luyện theo cutoff nghiêm ngặt.** Không thay đổi kết quả V1/V2, collector, DB production hay mô hình.

## Kết quả trên dữ liệu thực

| Nguồn | Đã đọc | Đã lưu trong SQLite | Đủ điều kiện đầu vào |
|---|---:|---:|---:|
| F v6-first-release | 16.850 | 16.850 | 0 |
| R v6-future | 16.875 | 15.675 | 0 |

F thiếu giờ lấy và ghi nhận của từng phiên bản. R có 1.200 giá trị trống được tính vào coverage, không điền hay thay thế F. Không có dự báo thời tiết đáp ứng đồng thời điều kiện phát hành, lấy và ghi nhận trong bộ dữ liệu này. Kết quả 0 chỉ áp dụng cho hai snapshot nhập ở đây. Không suy rộng rằng các dự báo cũ đều sai.

Đã kiểm kê 701 tệp owm-forecasts và 729 tệp owm-revisions. Nhóm đầu là air_pollution/forecast. Nhóm sau ghi 12 mục lỗi API. Cả hai nhóm chỉ được kiểm kê và băm theo danh sách tệp, không nhập như dự báo khí tượng. Nhãn F và R đã cho chênh lệch tuyệt đối trung bình 3,32007 µg/m³ trên cùng 15.625 khóa 2h trong Phase 1. Độ lệch này khiến việc thay F bằng R thiếu cơ sở.

[Manifest nguồn](manifests/sources.json) ghi phạm vi UTC, số grid, missing, SHA-256 và kiểm tra cutoff. [Manifest kho](manifests/legacy.json) ghi schema, đơn vị, chính sách, số hàng, hash logic tính theo ID sắp xếp. Kho tại data/v3-phase2/legacy.sqlite tính từ gốc dự án, bên ngoài Git. Replay cùng dữ liệu giữ 32.525 sự kiện và cùng hash. Nếu lệch manifest, dừng giao dịch nhập. Không cập nhật manifest cũ khi đổi nguồn.

## Thiết kế và quy tắc

- pipeline/events.py tách F hiện thời, R lịch sử và weather_forecast. Mỗi sự kiện lưu grid, nguồn, valid, issued, fetched, ingested, vintage, SHA-256, cờ chất lượng, đơn vị và giá trị. Khóa phiên bản gồm grid, nguồn, vintage, valid, issued, fetched. Gửi lại đúng nội dung giữ nguyên ID, xung đột cùng khóa bị từ chối. SQLite chặn UPDATE và DELETE qua trigger. Đây là kho nghiên cứu một tiến trình ghi, chưa phải cơ chế chống sửa ở cấp quản trị.
- pipeline/collect.py nhận phản hồi JSON từ collector đáng tin cậy, lưu bytes và các hàng hợp lệ trong cùng giao dịch. Giờ fetched là lúc nhận xong do bên gọi cung cấp. Giờ ingested do bộ nhập ghi khi xử lý batch, không đại diện thời điểm commit đã được quan sát từ máy khác. Nếu nhập lại payload cũ, không lùi giờ ingested. Với Parquet cũ, raw_payload_hash là hash tệp nguồn và có cờ parquet_only. Không khôi phục giả payload API.
- pipeline/features.py dùng chung một hàm build cho replay và phục vụ. Mặc định cutoff bằng origin UTC, tính cả mốc bằng nhau. Không chấp nhận cutoff muộn hơn. Các mốc phải có múi giờ. Riêng chuỗi giờ Open-Meteo không ghi offset chỉ được diễn giải theo UTC nếu metadata chỉ định UTC/GMT và offset 0.
- AQ dùng bản F không cờ lỗi có valid gần nhất trong [slot − 45 phút, slot]. Cùng valid ưu tiên issue rồi lần lấy mới nhất đủ điều kiện. Không lấy R. Dữ liệu phải có fetched và ingested ≤ cutoff. Weather dùng đúng valid của slot, bắt buộc issued ≤ fetched ≤ ingested ≤ cutoff và issued ≤ valid. Không suy issue từ giờ lấy. Mức tối đa 24 giờ từ issue đến thời điểm sớm hơn giữa slot và cutoff là lựa chọn kỹ thuật tạm thời, cần khóa trước nghiên cứu xác nhận.
- Mỗi điểm có chuỗi 24 giờ × 14 đặc trưng theo thứ tự STGNN cũ. Weather tương lai tách riêng 1–3h × 7 trường. Không nối nhãn tương lai vào history. Nếu thiếu bất kỳ slot bắt buộc nào, báo Missing và không phát tệp đặc trưng. Không nội suy, không tự dùng reanalysis. Mỗi slot có ID sự kiện truy được về nguồn. Export đọc trong một giao dịch, lưu hash grid và hash đặc trưng, từ chối ghi đè.
- Khi tích hợp, collector phải xác nhận endpoint, grid, đơn vị gốc AQ và issue theo từng bản chạy. Cờ giờ phát hành trống chặn sử dụng weather. Không gán chung một giờ phát hành cho tập forecast pha trộn nhiều lần chạy. Cần kiểm chứng độ trễ commit và đồng bộ đồng hồ trên VM2 trước vận hành.

## Đối chiếu ba hướng huấn luyện

| Phương án | Khả thi hiện tại | Quyết định |
|---|---|---|
| R lịch sử | V5 dùng được cho hồi cứu với giới hạn revision và phân phối khác. Weather R V6 thiếu toàn bộ | Chỉ làm đối chứng phát triển, không diễn giải như vận hành |
| F lưu khi chạy | Hai snapshot hiện tại không chứng minh availability. Thiếu chuỗi forecast khí tượng có issue | Ưu tiên khi thu đủ cửa sổ liên tục và kiểm tra provenance |
| Tiền huấn luyện R rồi tinh chỉnh F | Có thể dùng R làm dữ liệu ban đầu, chưa có tập F nghiêm ngặt để tinh chỉnh | Hoãn đến khi có F độc lập và chia thời gian trước so sánh |

Chưa huấn luyện hoặc xếp hạng ba phương án. Chỉ so sánh trên cùng khóa, cùng cutoff và schema sau khi các tập đủ điều kiện. Không dùng cửa sổ xác nhận tương lai để tinh chỉnh.

## Bằng chứng kiểm thử và giới hạn vận hành

17 test pipeline gồm ingestion nguyên tử, duplicate, conflict, immutability, revision, NaN, đơn vị, múi giờ, độ mới, issue, sai thứ tự, missing, schema, hash, manifest và replay. Áp quy tắc trên giờ đo thực của 275 lượt trễ tại 150 origin, 118 vị trí đúng giờ thuộc 5 khóa, giao 3 lượt. Dữ liệu số và một số mốc bổ sung trong unit test là fixture cách ly, không tính vào dữ liệu nghiên cứu. 118 lượt thiếu retrieval bị chặn trong kiểm thử, chưa đủ chứng cứ kết luận leakage V2.

Đã khôi phục thử SQLite bằng backup API, integrity_check trả ok và manifest khớp. Trích riêng bản sao PostgreSQL, MongoDB và hai Parquet từ snapshot.tar vào thư mục tạm, bốn hash khớp. Chưa phục hồi vào máy chủ PostgreSQL/MongoDB. Đã xác minh hai chu kỳ thu trên VM2 sau khi được cung cấp đường quản trị. Không sửa production.

## Kiểm tra trực tiếp qua VM1 ngày 17/12/2026

Lúc 00:15:21 giờ Việt Nam, VM2 chạy Green-AQI tại d9bbe04. Chỉ đọc endpoint nội bộ, log collector và truy vấn PostgreSQL trong giao dịch READ ONLY. [Bằng chứng VM2](manifests/vm2.json) ghi giờ UTC.

- Chu kỳ thực tế 10 phút. Hai lượt gần nhất lúc 00:00 và 00:10 đều thu thành công 25/25 điểm cho mỗi nguồn AQ và thời tiết. Không thiếu điểm, không có điểm quá hạn tại lúc kiểm tra. Đây là ảnh chụp trạng thái, không bảo đảm dịch vụ chạy liên tục sau đó.
- Với 24 origin kết thúc lúc 00:00 ngày 17/12 giờ Việt Nam, 600/600 cửa sổ điểm–origin có đủ 24 slot AQ theo giờ ingestion. Truy vấn chọn dạng payload có list, valid thuộc 45 phút trước hoặc đúng slot, ingested không muộn hơn slot. Đây là chẩn đoán trên trạng thái DB cuối, không xác nhận fetched_at, phiên bản lúc đọc hay thời điểm commit.
- Nguồn weather_observations trong 24 giờ là OpenWeather. Không thấy bảng tên chứa forecast trong schema public. Hai tệp OWM forecast gần nhất vẫn thuộc dự báo AQ. Chưa có bằng chứng kho forecast khí tượng đáp ứng điều kiện phát hành.
- [Quét cửa sổ V2](manifests/coverage.json) trên legacy.sqlite cho 0/16.800 cửa sổ từng điểm đạt chuẩn nghiêm ngặt, 0/672 origin đủ toàn lưới. Khác thời kỳ và điều kiện so với 600 cửa sổ VM2 nên không so tỷ lệ trực tiếp.

## Thử nhận dự báo khí tượng

Đã gọi một lần endpoint Open-Meteo forecast từ workspace cho 25 điểm bằng 7 biến cùng đơn vị của runner, dự báo hai ngày UTC. Kiểm tra thứ tự và tọa độ phản hồi với dung sai thử nghiệm 0,25 độ theo từng trục. Giữ giờ tương lai sau lúc nhận. [Manifest](manifests/weather_probe.json) ghi SHA-256 của phản hồi và danh sách trường. Kho data/v3-phase2/weather.sqlite lưu 750 dòng, 30 giờ mỗi điểm. Không có issue time trong phản hồi kiểm tra. generationtime_ms không được dùng làm giờ phát hành. Cả 750 dòng bị chặn ở lớp feature.

## Cập nhật triển khai ngày 17/12

Collector song song đã được bật sau khi xác minh đường truy cập và được duyệt tiếp tục. Nguồn Single Runs ICON có bằng chứng thời điểm công bố trên Open-Meteo. Giữ riêng probe ban đầu không đủ giờ phát hành. VM2 đã nhận batch đầu gồm 600 dòng forecast tương lai, AQ 25 điểm mỗi lượt. Cửa sổ thật đang tích lũy. Không mở Phase 3. Xem [vận hành và khôi phục](SHADOW_OPERATIONS.md) và [bằng chứng khởi động](manifests/shadow_start.json).
