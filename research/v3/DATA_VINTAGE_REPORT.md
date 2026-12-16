# So sánh nhãn F và R

Cố định từng dự báo theo grid, origin, horizon và nối đúng target UTC. F là nhãn theo quy tắc trước giờ của SQL, R là snapshot lịch sử. Mỗi dòng dưới dùng cùng khóa cho cả hai nhãn, MAE theo thứ tự F/R.

| h | Giao | Thiếu R | Trung bình abs(F−R) | Persistence | Dynamic | V2 |
|---|---:|---:|---:|---:|---:|---:|
|1|15600|1200|3,32531|1,29413 / 3,68728|1,62220 / 3,99982|1,29413 / 3,68728|
|2|15625|1175|3,32007|2,37619 / 4,13060|2,89884 / 4,72814|2,36047 / 4,05934|
|3|15650|1150|3,31508|3,30550 / 4,58710|3,96124 / 5,34575|3,26663 / 4,46923|

Trong audit_summary.json, prospective → h → models → tên → F và R chứa n, MAE, RMSE, bias (dự báo trừ nhãn), R². FR_abs có phân vị và FR_bias là R−F, trung bình khoảng −2,57. R thiếu 17/11 01h–18/11 00h và 24/11 01h–25/11 00h UTC, kể cả hai đầu. Các horizon bắt đầu ở giờ khác nhau. Persistence trên phần bị loại có MAE F 1,00105 / 1,77349 / 2,39066, thấp hơn phần giữ lại. Vì vậy so mẫu đầy đủ với mẫu còn lại sẽ gộp cả hiệu ứng chọn mẫu.

Có 30/16.775 khóa origin so được mà Persistence phát ra khác F tại origin. Giờ đầu không có F. F_to_F và R_to_R tính lại persistence với cả đầu vào và đích từ cùng snapshot khi đủ cặp, mỗi phép có tập riêng. R_to_R cho 1,07220 / 1,95477 / 2,67191. Đây không phải kết quả chấm dự báo cố định. Chưa thể tách hiệu ứng phiên bản đầu vào của Dynamic từ dữ liệu lưu.

origin_differences.csv cho thấy 307 khóa có giờ nguồn khác nhau, trong đó F chọn giờ nguồn muộn hơn ở 304 khóa. 277 trường hợp vẫn cùng giá trị. Cả 30 chênh lệch số đều đi kèm khác biệt giờ nguồn. Không được dùng snapshot F để thay thế đầu vào đã phát.
