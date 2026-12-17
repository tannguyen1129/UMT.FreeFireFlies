# Thẻ mô hình · Green-AQI V3-B1-M3

**Mục đích** Dự báo 1–3 giờ cho 25 điểm lưới TP.HCM, đơn vị µg/m³. Bản phát triển cục bộ ngày 17/12/2026, chưa triển khai. Nhãn là ước lượng OpenWeather, chưa kiểm chuẩn độc lập với trạm.

**Sản phẩm** [Cấu hình](results/candidate.json), [manifest](results/bundle.json), hai cây tăng cường dạng văn bản m3_h2.txt và m3_h3.txt. Manifest ghi SHA-256 của trọng số, cấu hình, selector qua candidate.json và mã nạp. Đóng băng bản chụp để tái lập, protocol_locked=false.

**Mô hình** 1h dùng PM hiện tại P. 2h và 3h dùng LightGBM L1, mỗi chân trời 80 vòng, 15 lá, tối thiểu 60 mẫu mỗi lá, tốc độ học 0,05, seed 42, CPU một luồng. Dự báo nền M = max(0, P + phần dư). Kết quả cuối là P + α(M − P), α lần lượt 0 / 0,20 / 0,15. Không tự học sau khi tải.

**Dữ liệu** Fit lại hai mô hình trên 646 gốc × 25 điểm từ 17/11/2026 23h UTC, nhãn cuối 14/12/2026 23h UTC. Nguồn F của Phase 3. Chuẩn hóa chỉ theo dữ liệu huấn luyện. Dùng 24 giá trị PM gần nhất, tốc độ và hướng gió tại gốc, sin/cos giờ UTC và thứ, vĩ độ, kinh độ. Không dùng forecast tương lai trong công thức M3. Không dùng dữ liệu chính thức V3.

**Giao diện** Từ thư mục adaptive, tạo Candidate(Path("results")) trong bundle.py và truyền record do pipeline.features.build tạo trong luồng đã kiểm tra. forecast trả mảng dự báo và α kích thước 25 × 3. Bắt buộc cutoff bằng origin, thứ tự điểm và cột đúng, đủ lịch sử và đúng tọa độ. Adapter không tự chứng minh giờ khả dụng cho record bên ngoài. Thiếu PM hiện tại hoặc sai schema phải báo lỗi. Với record đủ hình dạng nhưng kênh ứng viên không hợp lệ tại một điểm, trả Persistence cho điểm đó. Nếu builder không tạo được record, tầng điều phối phải xử lý Missing riêng. Chưa gắn vào hệ thống phát dự báo.

**Giới hạn** Kiểm tra ngoài mẫu phản ánh quy trình cuốn chiếu, chưa đo bản refit trên tương lai. Kho F được dựng lại, giờ ghi DB đại diện cho khả năng truy xuất. Gió huấn luyện OpenWeather khác ICON. 241/265 cặp nồng độ cao trong F thuộc tuần đầu. Cần kiểm tra drift, độ trễ, tính sẵn sàng, idempotency và replay trên 24 giờ thật trước khi xem xét khóa mô hình. Không dùng làm căn cứ duy nhất cho quyết định sức khỏe.
