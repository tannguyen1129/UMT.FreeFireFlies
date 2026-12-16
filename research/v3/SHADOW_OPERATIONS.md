# Green-AQI V3 · Vận hành song song từ 17/12/2026

Dịch vụ bổ sung trên VM2 chỉ thu thập và kiểm tra dữ liệu, không phát dự báo. Lịch green-aqi-v3-shadow.timer chạy mỗi 10 phút ở phút 02, 12, 22, 32, 42 và 52 UTC. Bản chạy tại /home/ubuntu/green-aqi-v3/phase2b. Thư mục cha chứa shadow.sqlite, readiness.json và sau khi đạt kiểm tra, first-complete.sqlite. Kiểm tra hash mã và cấu hình ở manifests/shadow_start.json. Không sửa checkout d9bbe04 hoặc các dịch vụ Docker cũ. Có thêm hai unit systemd trên VM2.

## Nguồn và thời gian

1. Truy vấn PostgreSQL READ ONLY giới hạn 5 giây. Chọn hàng AQ có dạng phản hồi current cho từng điểm, tối đa 45 phút, kiểm tra giá trị cùng giờ valid trong payload. ingested_at của hệ thống cũ nằm trong bản trích JSON. fetched_at V3 là lúc nhận xong bản trích từ DB, ingested_at V3 là lúc ghi vào giao dịch SQLite. Không suy ra thời điểm gọi API gốc hoặc thời điểm commit từ hai mốc này. Khóa raw_payload_hash trỏ tới bytes của bản trích, không phải nguyên văn phản hồi HTTP gốc. Một lần lấy mới có thể thấy lại cùng một quan sát.
2. Nguồn weather thử nghiệm là ICON Global theo [Single Runs API](https://open-meteo.com/en/docs/single-runs-api) của Open-Meteo. Đọc [metadata ICON](https://api.open-meteo.com/data/dwd_icon/static/meta.json) và lưu bằng chứng cùng request và response. init là giờ khởi tạo của lần chạy. source_issued_at trong kho này là last_run_availability_time, tức thời điểm dữ liệu được công bố trên API của nhà cung cấp trung gian theo [Model Updates](https://open-meteo.com/en/docs/model-updates). Chưa xác định giờ DWD phát hành trực tiếp. Chờ ít nhất 10 phút sau công bố, yêu cầu đích danh model và run, kiểm tra tọa độ, thứ tự, đơn vị và mốc giờ. Mỗi lần chạy giữ 24 giờ tương lai, 25 điểm, 7 biến. Không thay weather V2.
3. Dùng tiêu chí tối đa 24 giờ từ công bố đến min(slot, cutoff) và cutoff tại origin. Mọi hàng phải được nhận và ghi trước hoặc đúng origin. Kho không lùi mốc về trước thời gian triển khai. Báo cáo 0 lúc khởi tạo là đúng vì origin đầu tiên được kiểm tra đã qua trước khi bắt đầu thu.

## Cửa sổ sẵn sàng

Sau mỗi chu kỳ, verify_shadow đọc lại kho, kiểm tra metadata, hash payload, giờ công bố, giờ nhận và độ phủ. Khi có đủ 600 vị trí AQ, 600 weather lịch sử, 75 weather tương lai, bộ kiểm tra chạy lại build, đối chiếu hash và 1.275 ID. Lần đầu đạt, chương trình tạo bản sao SQLite riêng, kiểm tra integrity_check, replay trên bản sao và giữ tệp không ghi đè. Thời điểm sớm nhất dự kiến là lượt 00:02 ngày 18/12 giờ Việt Nam, nếu đủ liên tục từ slot 01:00 ngày 17/12. Báo cáo readiness chỉ có giá trị khi mới và service thành công. Nếu thiếu slot, tiếp tục thu và kiểm tra ở cửa sổ tiếp theo.

Đạt kiểm tra một cửa sổ chỉ chứng minh pipeline hoạt động. Không đủ cơ sở kết luận có đủ mẫu huấn luyện, thay đổi giao thức hay tự mở Phase 3. Việc huấn luyện cần tập độc lập, xác định trước split thời gian và kiểm tra ảnh hưởng đổi nguồn forecast.

## Kiểm tra chỉ đọc trên VM2

```bash
systemctl list-timers green-aqi-v3-shadow.timer --no-pager
systemctl show green-aqi-v3-shadow.service -p Result -p ExecMainStatus
cat ~/green-aqi-v3/readiness.json
journalctl -u green-aqi-v3-shadow.service -n 10 --no-pager
```

Service dùng tài khoản ubuntu hiện có với quyền Docker. Không lưu API key. Giới hạn 256 MiB, 50% CPU, thời gian chạy 110 giây, ngừng ghi khi dung lượng trống dưới 5 GiB. Không tự xóa bản ghi. Khi cần dừng theo quyết định vận hành, chỉ dừng timer V3 bằng sudo systemctl disable --now green-aqi-v3-shadow.timer và để lượt đang chạy hoàn tất. Không dừng collector gốc. Bản sao tự động cùng ổ, chưa có sao lưu ngoài máy cho V3.

## Diễn tập khôi phục

Hai SHA-256 của backup 16/12 lúc 02:02:15 UTC khớp. Lần đầu vướng dependency PostGIS trong database mặc định. Đã dùng database mới từ template0 trong container tạm, không thay extension production. Kết quả PostgreSQL có 25 điểm, 501.596 hàng AQ, 489.648 hàng thời tiết. MongoDB phục hồi 52 tài liệu và không lỗi. Container bị cô lập mạng, không mount volume production và đã tự hủy. Xem deployment/restore-drill.sh. Đây là kiểm tra khả năng phục hồi, chưa đo RTO hoặc đối chiếu từng hàng với DB đang ghi.
