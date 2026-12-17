"""Build the Phase 4 development report using local result tables."""

import csv
import json
from pathlib import Path

from reportlab.lib.colors import HexColor
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

here = Path(__file__).resolve().parent
out = here / "results"
with (out / "metrics.csv").open() as handle:
    rows = {(r["panel"], r["model"], int(r["h"])): r for r in csv.DictReader(handle)}
checks = json.loads((out / "selection_checks.json").read_text())
selected = json.loads((out / "candidate.json").read_text())["model"]
assert selected == "V3-B1-M3" and sum(all(v.values()) for v in checks.values()) == 4
for font, extra in [("reg", ""), ("bold", "-Bold")]:
    pdfmetrics.registerFont(
        TTFont(font, "/usr/share/fonts/truetype/dejavu/DejaVuSans" + extra + ".ttf")
    )
c = Canvas(
    str(here / "Bao-cao-Green-AQI-Phase-4.pdf"), pagesize=(595, 842), invariant=1
)
c.setTitle("Green-AQI V3 • Phase 4 • Dự báo phần dư thích ứng")
ink = "#122f39"
teal = "#006E60"
mute = "#405F69"
light = "#E3F4ED"


def box(x, y, w, h, color):
    c.setFillColor(HexColor(color))
    c.rect(x, 842 - y - h, w, h, fill=1, stroke=0)


def text(x, y, s, size=10, b=False, color=ink, right=False):
    font = "bold" if b else "reg"
    w = pdfmetrics.stringWidth(s, font, size)
    assert x - w >= 0 if right else x + w <= 575, s
    c.setFillColor(HexColor(color))
    c.setFont(font, size)
    (c.drawRightString if right else c.drawString)(x, 842 - y, s)


def para(y, s, lines=4, x=42, width=510):
    parts = simpleSplit(s, "reg", 10, width)
    assert len(parts) <= lines, parts
    for i, p in enumerate(parts):
        text(x, y + i * 15, p, color=mute)


def page(n, title):
    box(0, 0, 595, 7, teal)
    text(42, 39, "GREEN-AQI   /   PHASE 4", 10, True, teal)
    text(553, 39, "17.12.2026     •     TP.HCM", 9, True, mute, True)
    text(42, 82, title, 21, True)
    box(42, 793, 510, 1, "#BCD2CF")
    text(42, 814, "KẾT QUẢ PHÁT TRIỂN    /    PM2.5    /    µg/m³", 8, True, mute)
    text(553, 814, f"{n:02}    /    02", 9, True, teal, True)


def table(y, items, pos, highlight=()):
    for i, row in enumerate(items):
        box(
            42,
            y + i * 23,
            511,
            23,
            ink
            if i == 0
            else light
            if i in highlight
            else "#F2F6F6"
            if i % 2
            else "#FFFFFF",
        )
        for j, s in enumerate(row):
            text(
                pos[j],
                y + i * 23 + 15,
                s,
                9,
                i == 0 or i in highlight,
                "#FFFFFF" if not i else teal if i in highlight else ink,
                j > 0,
            )


def num(r, key="mae", n=4):
    return f"{float(r[key]):.{n}f}".replace(".", ",")


def metric(k, h=0, p="F"):
    return rows[p, k, h]


fallback = "V3-Fallback"
best = "V3-B2-M3"
page(1, "Dùng bao nhiêu phần hiệu chỉnh?")
para(
    109,
    "Đã đánh giá 12 cách kết hợp Persistence với GRU, LightGBM và STGNN theo gió. Bốn cấu hình đạt tiêu chí phát triển. Giữ nguyên Persistence cho dự báo 1 giờ.",
    2,
)
box(42, 151, 511, 101, light)
text(56, 177, "Ứng viên được chọn   /   LightGBM theo chân trời", 13, True, teal)
para(
    199,
    "Ưu tiên phương pháp đơn giản nhất đạt yêu cầu theo kế hoạch đã ghi trước khi chạy. B1 giảm MAE gộp 2–3 giờ từ 2,3436 xuống 2,3200 trên 14 ngày F. Cấu hình B2 theo ngữ cảnh có MAE thấp nhất, 2,2485.",
    3,
    56,
    481,
)
text(42, 284, "Kết quả trên nhãn công bố lần đầu, 01–14/12/2026 UTC", 12, True)
items = [["Chân trời", "Persistence", "B1 được chọn", "B2 tốt nhất", "B1 giảm"]]
for h, label in [(1, "1 giờ"), (2, "2 giờ"), (3, "3 giờ"), (0, "Gộp 2–3 giờ")]:
    items.append(
        [
            label,
            num(metric(fallback, h)),
            num(metric(selected, h)),
            num(metric(best, h)),
            num(metric(selected, h), "gain_pct", 2).replace("-0,00", "0,00") + "%",
        ]
    )
table(302, items, [51, 221, 338, 449, 541], (4,))
text(42, 454, "Hai kết quả cần phân biệt", 12, True)
para(
    479,
    "Đánh giá cuốn chiếu cho B1 mức giảm 1,01%. Chênh lệch MAE so với Persistence là −0,02360 với khoảng bootstrap 95% [−0,03553; −0,01237]. B1 thắng cả hai tuần. Ở 3 giờ, tuần đầu dùng hoàn toàn Persistence nên một tuần hòa.",
    4,
)
para(
    553,
    "Sau đánh giá, mô hình được huấn luyện lại. Bộ trọng số phát triển hiện tại là 0 cho 1 giờ, 0,20 cho 2 giờ và 0,15 cho 3 giờ. Các trọng số này chưa được đánh giá độc lập. Mức giảm 1,01% thuộc về quy trình cuốn chiếu.",
    4,
)
text(42, 632, "Giới hạn khi diễn giải", 12, True)
para(
    658,
    "Dữ liệu F dựng lại từ PostgreSQL và dự báo ngoài mẫu Phase 3. Trong 265 cặp điểm–giờ có PM2.5 ban đầu ≥35, có 241 cặp thuộc tuần đầu. Các điểm có thể cùng chuỗi và các tuần chưa đại diện đủ mùa. Không dùng kết quả này để khẳng định V3 đã vượt Persistence.",
    4,
)
text(42, 766, "Chưa khóa giao thức. Chưa bắt đầu đợt xác nhận 30 ngày.", 10, True, teal)
c.showPage()
page(2, "So sánh các cách hiệu chỉnh")
para(
    108,
    "MAE gộp hai chân trời 2 và 3 giờ. F gồm 16.800 khóa từ 14 ngày năm 2026. R gồm 42.000 khóa từ 35 ngày lịch sử năm 2025. Cột giảm lấy Persistence trên F làm mốc.",
    3,
)
ids = [fallback, "V3-A1", "V3-A2", "V3-A3"] + [
    f"V3-{k}-{m}" for k in ["B1", "B2", "C"] for m in ["M4", "M3", "M6"]
]
labels = {"M0": "Persistence", "M3": "LightGBM", "M4": "GRU", "M6": "STGNN gió"}
items = [["Mã", "Mô hình", "MAE F", "MAE R", "Giảm F", "Đạt"]]
for k in ids:
    r = metric(k)
    items.append(
        [
            k,
            labels[r["base"]],
            num(r),
            num(metric(k, p="R")),
            num(r, "gain_pct", 2).replace("-0,00", "0,00") + "%",
            "Mốc" if k == fallback else "Có" if all(checks[k].values()) else "Không",
        ]
    )
table(154, items, [51, 224, 310, 391, 468, 541], (6, 9))
text(42, 511, "Quy tắc hiệu chỉnh", 12, True)
para(
    536,
    "A dùng một trọng số chung. B1 học trọng số riêng cho 2 và 3 giờ. B2 xét thêm mức PM2.5 và hướng thay đổi gần nhất. C chỉ dùng toàn bộ hiệu chỉnh khi mức giảm lỗi kỳ vọng vượt ngưỡng. Nếu thiếu dự báo ứng viên, hệ thống giữ Persistence.",
    4,
)
text(42, 611, "Độ nhạy của kết quả", 12, True)
para(
    636,
    "Nếu giữ nguyên trọng số từ tuần huấn luyện đầu, MAE F của B1 là 2,3299, tương ứng giảm 0,58%. Kết quả khi cập nhật hàng tuần chỉ vừa vượt ngưỡng sàng lọc 1%. Cần đánh giá bộ trọng số cố định trên dữ liệu mới trước khi ra quyết định vận hành.",
    4,
)
para(
    715,
    "Mỗi lượt bỏ ba gốc cuối khỏi tập học. Bootstrap khối vòng 24 và 48 giờ, 3.000 lần. Các khoảng trong báo cáo mang tính thăm dò, chưa hiệu chỉnh cho việc thử nhiều cấu hình.",
    3,
)
c.showPage()
c.save()
