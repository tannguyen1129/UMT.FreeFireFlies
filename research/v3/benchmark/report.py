"""Render the dated Vietnamese development report from benchmark tables."""

import csv
import json
from pathlib import Path

from reportlab.lib.colors import HexColor
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

out = Path(__file__).resolve().parent / "results"
d = json.loads((out / "benchmark_results.json").read_text())
rows = {(r["panel"], r["model"], r["h"]): r for r in d["metrics"]}
ab = {(r["panel"], r["model"], r["ref"], r["h"]): r for r in d["ablation"]}
for face, suffix in [("body", ""), ("bold", "-Bold")]:
    pdfmetrics.registerFont(
        TTFont(face, "/usr/share/fonts/truetype/dejavu/DejaVuSans" + suffix + ".ttf")
    )
c = Canvas(str(out / "Green-AQI-Phase-3.pdf"), pagesize=(595, 842), invariant=1)
c.setTitle("Green-AQI V3 | Phase 3 | Báo cáo benchmark")
ink = "#122F39"
teal = "#007766"
gray = "#48646D"
red = "#A74C27"
light = "#E6F4EF"


def text(x, y, s, size=10, b=False, col=ink, right=False):
    font = "bold" if b else "body"
    w = pdfmetrics.stringWidth(s, font, size)
    assert x - w >= 0 if right else x + w <= 590, (s, w)
    c.setFillColor(HexColor(col))
    c.setFont(font, size)
    (c.drawRightString if right else c.drawString)(x, 842 - y, s)


def box(x, y, w, h, color):
    c.setFillColor(HexColor(color))
    c.rect(x, 842 - y - h, w, h, fill=1, stroke=0)


def paragraph(y, s, size=10, width=510, x=42, limit=4):
    lines = simpleSplit(s, "body", size, width)
    assert len(lines) <= limit, lines
    for i, line in enumerate(lines):
        text(x, y + i * (size + 5), line, size, col=gray)


def page(i, title, subtitle):
    box(0, 0, 595, 7, teal)
    text(42, 40, "GREEN-AQI    /    PHASE 3", 10, True, teal)
    text(552, 40, "17.12.2026     •     TP.HCM", 9, True, gray, True)
    text(42, 85, title, 21, True)
    paragraph(110, subtitle, 10, limit=3)
    box(42, 792, 510, 1, "#C4DBD8")
    text(42, 815, "DỮ LIỆU PHÁT TRIỂN     /     PM2.5     /     µg/m³", 8, True, gray)
    text(552, 815, f"{i:02}    /    03", 9, True, teal, True)


def fmt(x):
    return f"{x:.4f}".replace(".", ",")


def table(y, labels, data, pos, high=()):
    for i, line in enumerate([labels, *data]):
        top = y + i * 24
        box(
            42,
            top,
            510,
            24,
            ink if not i else light if i in high else "#F2F6F6" if i % 2 else "#FFFFFF",
        )
        for j, value in enumerate(line):
            text(
                pos[j],
                top + 16,
                value,
                9,
                not i or i in high,
                "#FFFFFF" if not i else teal if i in high else ink,
                j > 0,
            )


names = [
    "Persistence",
    "Chu kỳ 24 giờ",
    "Ridge",
    "LightGBM",
    "GRU",
    "STGNN tĩnh",
    "STGNN theo gió",
    "Selector V2*",
]
page(
    1,
    "Mô hình nào dự báo tốt nhất?",
    "Ba chân trời 1–3 giờ, 25 điểm lưới và 113.400 khóa đánh giá cho mỗi phương pháp. Điểm thấp hơn biểu thị sai số tuyệt đối trung bình (MAE) nhỏ hơn.",
)
box(42, 154, 510, 83, light)
text(55, 178, "Giữ Persistence làm đường cơ sở cho V3", 14, True, teal)
paragraph(
    199,
    "Ridge dẫn đầu trên dữ liệu lịch sử 2025. Trên dữ liệu dựng lại năm 2026, không mô hình mới nào giảm MAE gộp so với Persistence. Chưa chọn mô hình để triển khai.",
    10,
    480,
    55,
    2,
)
text(42, 268, "MAE gộp theo nguồn và MAE từng chân trời năm 2026", 12, True)
table(
    282,
    ["Mô hình", "R 2025", "F 2026", "F · 1h", "F · 2h", "F · 3h"],
    [
        [
            f"M{i}  {label}",
            *[
                fmt(rows[a, "M" + str(i), h]["mae"])
                for a, h in [("R", 0), ("F", 0), ("F", 1), ("F", 2), ("F", 3)]
            ],
        ]
        for i, label in enumerate(names)
    ],
    [51, 251, 330, 397, 468, 542],
    (1, 3),
)
paragraph(
    521,
    "* M7 dùng dự báo V2 đã phát trên F và trọng số đóng băng học sau giai đoạn R. Chỉ xem M7 là tham chiếu. Trên F, M0 dựng lại khác Persistence đã phát ở 10/12.600 cặp điểm–giờ.",
    9.5,
)
text(42, 586, "So sánh đúng cặp dự báo đã phát", 12, True)
paragraph(
    609,
    "Trong 21 ngày đánh giá F, MAE của V2 là 2,3476 so với 2,3671 của Persistence đã phát. Chênh lệch −0,0195 có khoảng bootstrap 95% [−0,0478; +0,0034]. Khoảng này chứa 0. V2 giảm MAE ở hai trong ba tuần.",
    10,
)
paragraph(
    688,
    "Bộ F dùng nhãn công bố lần đầu. Bộ R dùng chuỗi lịch sử đã sửa. Hai bộ khác mùa dữ liệu, độ dài huấn luyện và biến thời tiết. Không thể quy riêng việc đảo thứ hạng cho thay đổi phiên bản nhãn.",
    10,
)
text(42, 766, "Kết luận V2 trên 28 ngày vẫn là supported = false.", 10, True, teal)
c.showPage()
page(
    2,
    "Đóng góp của từng thành phần",
    "Mỗi dòng so sánh mô hình đứng trước với mô hình đứng sau. Chênh lệch MAE âm có lợi cho mô hình đứng trước. Hai cột R và F gộp ba chân trời với trọng số bằng nhau.",
)
pairs = [
    ("M5", "M4", "Đồ thị tĩnh − GRU"),
    ("M6", "M5", "Theo gió − tĩnh"),
    ("M6", "M6_direct", "Phần dư − trực tiếp"),
    ("M6", "M0", "Theo gió − Persistence"),
    ("M6_gate", "M6", "Có ngưỡng − theo gió"),
    ("M6_gate", "M0", "Có ngưỡng − Persistence"),
]


def contrast(k, r, label):
    a = ab["F", k, r, 0]
    return [
        label,
        fmt(ab["R", k, r, 0]["delta_mae"]),
        fmt(a["delta_mae"]),
        f"[{fmt(a['low'])}; {fmt(a['high'])}]",
        f"{a['weeks_won']}/3",
    ]


table(
    160,
    ["Cặp so sánh", "Δ R", "Δ F", "Khoảng 95% trên F", "Thắng tuần"],
    [contrast(*p) for p in pairs],
    [50, 260, 325, 466, 543],
    (3, 6),
)
text(42, 362, "Thêm thông tin gió chưa cho lợi ích ổn định", 12, True)
paragraph(
    385,
    "Trên F, đồ thị theo gió giảm 0,00155 so với đồ thị tĩnh. Trên R, sai số tăng 0,00275. Cả hai khoảng 95% đều chứa 0. Dự báo phần dư cải thiện rõ so với dự báo trực tiếp trong ngân sách sáu epoch, nhưng M6 vẫn thua Persistence trên F.",
)
text(42, 463, "Khi nào M6 nên quay về Persistence?", 12, True)
paragraph(
    486,
    "Thử quy tắc V2 cố định trên M6 mới. Giữ Persistence ở 1h và khi PM2.5 tại gốc dưới 35 µg/m³. Quy tắc giảm MAE của M6 trên F từ 2,5412 xuống 2,3680. So với M0, chênh lệch +0,0027 chưa cho thấy lợi ích.",
)
text(42, 563, "MAE trên F theo tuần bắt đầu lúc 00:00 UTC", 12, True)
with (out / "weekly.csv").open() as f:
    wk = {
        (r["week"], r["model"]): float(r["mae"])
        for r in csv.DictReader(f)
        if r["panel"] == "F" and r["h"] == "0"
    }
table(
    579,
    ["Tuần bắt đầu", "M0", "M6", "M6 có ngưỡng", "M7 đã phát"],
    [
        [date, *[fmt(wk[str(i), k]) for k in ("M0", "M6", "M6_gate", "M7")]]
        for i, date in enumerate(["24/11/2026", "01/12/2026", "08/12/2026"], 1)
    ],
    [51, 216, 300, 436, 543],
)
paragraph(
    704,
    "Ở mức PM2.5 tại gốc ≥35, F có 1.235/12.600 cặp điểm–giờ. MAE của M0, M3 và M6 lần lượt là 5,2282, 5,1168 và 5,2721. Đây là kết quả mô tả nhóm đã quan sát, chưa đủ để đặt ngưỡng mới.",
    10,
)
c.showPage()
page(
    3,
    "Thiết kế và giới hạn bằng chứng",
    "Mỗi lượt mở rộng tập huấn luyện theo thời gian. Cả ba nhãn của ví dụ huấn luyện cuối cùng phải nằm trước gốc đánh giá đầu tiên. Các mốc dưới đây dùng UTC.",
)
table(
    149,
    ["Bộ / lượt", "Gốc đánh giá đầu", "Giờ huấn luyện", "Giờ đánh giá"],
    [
        [f"{a}   /   {q['fold']}", q["start"][:16], str(q["train"]), str(q["valid"])]
        for a in ("F", "R")
        for q in d["panels"][a]["folds"]
    ],
    [51, 286, 424, 543],
)
for y, title, body in [
    (
        349,
        "Dữ liệu và thời điểm khả dụng",
        "F dùng 24 giờ AQ và gió OpenWeather dựng từ snapshot PostgreSQL. Giới hạn tuổi AQ 45 phút, gió 2 giờ. Giờ ghi DB chỉ là đại diện cho khả năng truy xuất. R dùng thời tiết lịch sử. Cả hai là phép thử phát triển, chưa kiểm chứng luồng ICON V3.",
    ),
    (
        457,
        "Kiểm soát so sánh",
        "M0–M6 dùng cùng khóa và cùng tập thông tin khả dụng trong từng bộ. Ridge và LightGBM dùng 24 độ trễ PM cùng biến tại gốc. GRU có 16 chiều ẩn, học sáu epoch. M5 và M6 dùng cùng bốn láng giềng gần nhất trước khi đối xứng hóa. Seed 42, không dò siêu tham số.",
    ),
    (
        572,
        "Độ bất định",
        "Bootstrap 3.000 lần theo khối vòng 24 giờ. Mỗi giờ giữ nguyên 25 điểm và các chân trời. Khoảng 95% chỉ dùng thăm dò, không hiệu chỉnh nhiều phép so sánh. Các chuỗi trùng lặp khiến số điểm độc lập thấp hơn 25.",
    ),
    (
        679,
        "Điều kiện trước khi lựa chọn mô hình",
        "Xác minh cửa sổ 24 giờ thật trên VM2. Sau đó tích lũy đủ lịch sử để kiểm tra cuốn chiếu trên nguồn vận hành. Giữ riêng dữ liệu tương lai cho xác nhận. Không dùng bảng xếp hạng này để thay dự báo đã phát.",
    ),
]:
    text(42, y, title, 12, True, teal)
    paragraph(y + 22, body, 10)
c.showPage()
c.save()
