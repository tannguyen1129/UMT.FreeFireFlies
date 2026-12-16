# Môi trường

Bản sao Linux tại /home/sontan29/project/green-aqi. /opt/green-aqi/src/UMT.FreeFireFlies vắng mặt. docker ps chỉ thấy phase2-rag-db-1. Không có căn cứ xác nhận hoạt động hiện thời của VM2, lịch thu liên tục hay dữ liệu sau snapshot. Không khởi động collector thứ hai. Cần kiểm tra trên VM2 được cấp quyền bằng trạng thái container/timer, log thành công và độ trễ bản ghi mới qua ít nhất hai chu kỳ cho cả AQ và dự báo khí tượng.

Theo dump UTC ngày 16/12, ingested_at cuối của air_quality_observations lúc 16:00:41 và weather_observations lúc 16:00:39. Tệp owm-forecasts cuối 15:55:02, owm-revisions 15:07:02. Weather observations và các tệp OWM không chứng minh đã lưu đúng dự báo Open-Meteo của runner. COPY gồm aq_grid_points, hai bảng quan sát, backfill_checkpoints, traffic_observations và spatial_ref_sys. Nối grid_point_id với id lấy code. Chỉ đọc gzip, không kết nối DB.

Audit chạy CPython 3.12.3, uv, requirements.txt lấy phiên bản từ requirements-prospective.txt. Runtime gốc còn cần psycopg 3.2.3, Torch CPU 2.5.1 và mount /experiments, /datasets, /forecasts, /app/protocols. Hướng dẫn chạy ở HANDOFF.md.
