# Phân loại nguyên nhân

Chưa xác nhận lỗi tính điểm cần đính chính V1/V2. ISSUE_REGISTER.csv gán mức ưu tiên theo rủi ro đối với V3, không sửa phân loại gate đã khóa.

- Khoảng cách Persistence xuất hiện ngay trên hiệu số quan sát. Hai năm đầu có biến động lớn. Chưa giải thích được nguồn vật lý hoặc thay đổi pipeline nhà cung cấp.
- R khác F trên cùng khóa và thiếu theo cụm giờ. So sánh không ghép cặp bị ảnh hưởng bởi cả thay đổi nhãn lẫn thay đổi thành phần mẫu.
- Kiểm tra valid time không bảo đảm đã nhận dữ liệu tại origin. Dùng chung khóa upsert khiến snapshot cuối không cho biết chuỗi phiên bản. 118 lượt chỉ đại diện năm khóa. Không có chứng cứ đủ để quy cả 118 cho backfill tại lúc chạy.
- Không đạt xác nhận vì cả hai CI chính chứa 0. Mức kích hoạt thấp, phụ thuộc thời gian và lợi ích tập trung làm hạn chế ngoại suy. Chưa có đối chứng nhân quả cho việc thay kiến trúc hoặc ngưỡng sẽ cải thiện kết quả.
