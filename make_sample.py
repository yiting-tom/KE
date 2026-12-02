"""產生測試用 sample.pptx：文字框/清單、圖片、表格、原生圖表、群組流程圖、備註。
第 1-5 頁各放一種，第 6 頁全部混在同一頁。"""
from io import BytesIO

from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.util import Inches, Pt

A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
prs = Presentation()
blank = prs.slide_layouts[6]


def title(slide, text):
    tb = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(9), Inches(0.8))
    tb.text_frame.text = text
    tb.text_frame.paragraphs[0].font.size = Pt(28)


def textbox(slide, x, y, w, h, text):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tb.text_frame.text = text
    tb.text_frame.word_wrap = True
    return tb.text_frame


def wafer_png():
    img = Image.new("RGB", (400, 400), "white")
    d = ImageDraw.Draw(img)
    d.ellipse((20, 20, 380, 380), outline="black", width=4)
    for x, y in [(120, 150), (250, 200), (200, 300), (300, 120)]:
        d.ellipse((x - 8, y - 8, x + 8, y + 8), fill="red")
    buf = BytesIO()
    img.save(buf, "PNG")
    buf.seek(0)
    return buf


def table(slide, x, y, w, h, rows, merge_last=False):
    tbl = slide.shapes.add_table(len(rows), len(rows[0]), Inches(x), Inches(y),
                                 Inches(w), Inches(h)).table
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            tbl.cell(r, c).text = v
    if merge_last:
        tbl.cell(len(rows) - 1, 0).merge(tbl.cell(len(rows) - 1, len(rows[0]) - 1))


def chart(slide, x, y, w, h):
    cd = CategoryChartData()
    cd.categories = ["Q1", "Q2", "Q3", "Q4"]
    cd.add_series("FAB12", (0.12, 0.10, 0.09, 0.08))
    cd.add_series("FAB18", (0.11, 0.09, 0.07, 0.06))
    ch = slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(x), Inches(y),
                                Inches(w), Inches(h), cd).chart
    ch.has_title = True
    ch.chart_title.text_frame.text = "缺陷密度 (defects/cm²)"


def flowchart(slide, x, y, box_w, gap, steps):
    grp = slide.shapes.add_group_shape()
    boxes = []
    for i, t in enumerate(steps):
        b = grp.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x + i * (box_w + gap)),
                                 Inches(y), Inches(box_w), Inches(0.7))
        b.text_frame.text = t
        boxes.append(b)
    for a, b in zip(boxes, boxes[1:]):
        # 直接給實際座標：python-pptx 在 add 當下重算群組範圍，給 0,0 會讓群組 top 變 0
        my = a.top + a.height // 2
        cx = grp.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, a.left + a.width, my, b.left, my)
        cx.begin_connect(a, 3)
        cx.end_connect(b, 1)
        cx.line._get_or_add_ln().append(cx.line._ln.makeelement(f"{A_NS}tailEnd", {"type": "triangle"}))


ROWS = [["廠區", "Q1", "Q2", "Q3"], ["FAB12", "90.1%", "91.0%", "92.3%"],
        ["FAB15", "89.5%", "90.2%", "91.8%"], ["FAB18", "91.2%", "92.0%", "93.1%"],
        ["備註：Q3 為預估值", "", "", ""]]
STEPS = ["光阻塗佈", "曝光", "顯影", "蝕刻"]

# 1. 文字框 + 多層清單 + 備註
s = prs.slides.add_slide(prs.slide_layouts[1])
s.shapes.title.text = "N3 製程良率檢討"
body = s.placeholders[1].text_frame
body.text = "本季良率 92.5%，較上季 +1.8%"
for lvl, t in [(1, "主要改善：CMP 均勻度"), (1, "缺陷密度下降 15%"), (0, "下季目標 94%")]:
    p = body.add_paragraph()
    p.text, p.level = t, lvl
s.notes_slide.notes_text_frame.text = "講者備註：良率數據來自 FAB18 內部報表。"

# 2. 圖片 + 文字框（左右排版）
s = prs.slides.add_slide(blank)
title(s, "晶圓缺陷分布圖")
s.shapes.add_picture(wafer_png(), Inches(0.5), Inches(1.3), Inches(4), Inches(4))
textbox(s, 5, 1.5, 4.5, 3, "紅點為缺陷位置，集中於晶圓中心偏右區域。")

# 3. 表格（含合併儲存格）
s = prs.slides.add_slide(blank)
title(s, "各廠區良率比較")
table(s, 0.5, 1.3, 9, 3, ROWS, merge_last=True)

# 4. 原生圖表
s = prs.slides.add_slide(blank)
title(s, "季度缺陷密度趨勢")
chart(s, 0.5, 1.3, 9, 5)

# 5. 群組流程圖（方框 + 箭頭）
s = prs.slides.add_slide(blank)
title(s, "微影製程流程")
flowchart(s, 0.5, 3, 1.8, 0.6, STEPS)

# 6. 全部混在一頁：左上清單、右上表格、左中圖片+說明、右中圖表、下方流程圖
s = prs.slides.add_slide(blank)
title(s, "N3 季度總覽")
tf = textbox(s, 0.3, 1.1, 4.5, 1.5, "本季重點")
for lvl, t in [(1, "良率 92.5%（+1.8%）"), (1, "缺陷密度降至 0.06")]:
    p = tf.add_paragraph()
    p.text, p.level = t, lvl
table(s, 5.0, 1.1, 4.7, 1.5, ROWS[:4])
s.shapes.add_picture(wafer_png(), Inches(0.3), Inches(2.8), Inches(2.3), Inches(2.3))
textbox(s, 2.7, 2.8, 2.1, 2.3, "左圖：FAB18 晶圓缺陷分布，紅點為缺陷。")
chart(s, 5.0, 2.8, 4.7, 2.5)
flowchart(s, 0.6, 5.8, 1.7, 0.7, STEPS)
s.notes_slide.notes_text_frame.text = "講者備註：本頁為季度總覽。"

# 7. 版面帶意義的情況：圖片疊在儲存格上、儲存格背景圖、文字框排成的三欄比較（偽表格）
def shape_png(color, kind):
    img = Image.new("RGB", (200, 200), "white")
    d = ImageDraw.Draw(img)
    (d.rectangle if kind == "square" else d.ellipse)((30, 30, 170, 170), fill=color)
    buf = BytesIO()
    img.save(buf, "PNG")
    buf.seek(0)
    return buf


s = prs.slides.add_slide(blank)
title(s, "設備與方案比較")
x0, y0, col_w, row_h = 0.5, 1.1, [2.0, 1.4, 5.6], 0.9
tshape = s.shapes.add_table(3, 3, Inches(x0), Inches(y0), Inches(sum(col_w)), Inches(row_h * 3))
tbl = tshape.table
for c, w in enumerate(col_w):
    tbl.columns[c].width = Inches(w)
for r in range(3):
    tbl.rows[r].height = Inches(row_h)
for r, row in enumerate([["設備", "照片", "說明"], ["蝕刻機 E1", "", "藍色方形為 E1 外觀"],
                         ["曝光機 L2", "", "綠色圓形為 L2 外觀（儲存格背景圖）"]]):
    for c, v in enumerate(row):
        tbl.cell(r, c).text = v
# (a) 圖片疊在 (1,1) 儲存格上：獨立的 picture shape，只是位置剛好在格子裡
s.shapes.add_picture(shape_png("blue", "square"), Inches(x0 + col_w[0] + 0.25),
                     Inches(y0 + row_h + 0.05), Inches(0.8), Inches(0.8))
# (b) 圖片當 (2,1) 儲存格的背景填滿：記錄在 a:tcPr/a:blipFill
_, rid = s.part.get_or_add_image_part(shape_png("green", "circle"))
blip_fill = tbl.cell(2, 1)._tc.get_or_add_tcPr().makeelement(f"{A_NS}blipFill", {})
blip = blip_fill.makeelement(f"{A_NS}blip", {
    "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed": rid})
stretch = blip_fill.makeelement(f"{A_NS}stretch", {})
stretch.append(stretch.makeelement(f"{A_NS}fillRect", {}))
blip_fill.extend([blip, stretch])
tbl.cell(2, 1)._tc.get_or_add_tcPr().append(blip_fill)
# (c) 偽表格：三欄文字框，每欄 標題 + 兩行內容，沒有 table
for i, (name, pro, con) in enumerate([("方案 A：升級現有機台", "優點：成本低", "缺點：產能僅 +5%"),
                                      ("方案 B：新購機台", "優點：產能 +30%", "缺點：交期 9 個月"),
                                      ("方案 C：委外代工", "優點：立即可用", "缺點：良率風險高")]):
    x = 0.5 + i * 3.1
    textbox(s, x, 4.2, 2.9, 0.5, name)
    textbox(s, x, 4.9, 2.9, 0.5, pro)
    textbox(s, x, 5.5, 2.9, 0.5, con)

# 8. 各類型的「圖片」：圖表圖、流程圖圖、文字截圖、小 logo（測 VLM 分類與各類型提示詞）
from PIL import ImageFont  # noqa: E402

FONT = "/System/Library/Fonts/STHeiti Medium.ttc"  # macOS 內建中文字型


def png(img):
    buf = BytesIO()
    img.save(buf, "PNG")
    buf.seek(0)
    return buf


def chart_png():
    img = Image.new("RGB", (600, 400), "white")
    d, f = ImageDraw.Draw(img), ImageFont.truetype(FONT, 20)
    d.text((170, 10), "各季產出（千片）", fill="black", font=f)
    d.line((60, 350, 580, 350), fill="black", width=2)
    d.line((60, 50, 60, 350), fill="black", width=2)
    for i, (q, v) in enumerate([("Q1", 120), ("Q2", 150), ("Q3", 180), ("Q4", 210)]):
        x = 100 + i * 120
        d.rectangle((x, 350 - v, x + 60, 350), fill="steelblue")
        d.text((x + 15, 355), q, fill="black", font=f)
        d.text((x + 10, 350 - v - 25), str(v), fill="black", font=f)
    return png(img)


def flow_png():
    img = Image.new("RGB", (700, 200), "white")
    d, f = ImageDraw.Draw(img), ImageFont.truetype(FONT, 22)
    for i, t in enumerate(["清洗", "沉積", "CMP"]):
        x = 20 + i * 240
        d.rounded_rectangle((x, 60, x + 160, 140), 12, outline="black", width=3)
        d.text((x + 50, 85), t, fill="black", font=f)
        if i < 2:
            d.line((x + 160, 100, x + 230, 100), fill="black", width=3)
            d.polygon([(x + 230, 100), (x + 215, 90), (x + 215, 110)], fill="black")
    return png(img)


def text_png():
    img = Image.new("RGB", (600, 220), (245, 245, 245))
    d, f = ImageDraw.Draw(img), ImageFont.truetype(FONT, 20)
    for i, line in enumerate(["異常通報 #2026-118", "機台：EUV-03", "現象：overlay 偏移 3.2nm",
                              "處置：重新校正 reticle stage", "狀態：已結案"]):
        d.text((20, 15 + i * 38), line, fill="black", font=f)
    return png(img)


def logo_png():
    img = Image.new("RGB", (120, 120), "white")
    d = ImageDraw.Draw(img)
    d.ellipse((10, 10, 110, 110), fill="darkred")
    d.text((38, 45), "KE", fill="white", font=ImageFont.truetype(FONT, 28))
    return png(img)


s = prs.slides.add_slide(blank)
title(s, "圖片類型測試")
s.shapes.add_picture(chart_png(), Inches(0.3), Inches(1.2), Inches(4.5), Inches(3))
s.shapes.add_picture(text_png(), Inches(5.0), Inches(1.2), Inches(4.5), Inches(1.65))
s.shapes.add_picture(flow_png(), Inches(0.3), Inches(4.6), Inches(6), Inches(1.7))
s.shapes.add_picture(logo_png(), Inches(9.0), Inches(6.7), Inches(0.6), Inches(0.6))


# 9. 補測：表格圖片、折線圖（多系列）、整張投影片截圖
def table_png():
    rows = [["廠區", "製程", "良率", "缺陷密度"], ["FAB12", "N3", "92.1%", "0.08"],
            ["FAB14", "N5", "95.4%", "0.05"], ["FAB15", "N7", "97.8%", "0.03"], ["FAB18", "N3", "93.6%", "0.07"]]
    img = Image.new("RGB", (640, 260), "white")
    d, f = ImageDraw.Draw(img), ImageFont.truetype(FONT, 20)
    for r, row in enumerate(rows):
        y = 10 + r * 48
        if r == 0:
            d.rectangle((10, y, 630, y + 48), fill=(220, 230, 242))
        for c, t in enumerate(row):
            d.rectangle((10 + c * 155, y, 165 + c * 155, y + 48), outline="black", width=2)
            d.text((25 + c * 155, y + 12), t, fill="black", font=f)
    return png(img)


def plot_png():
    img = Image.new("RGB", (640, 420), "white")
    d, f, sm = ImageDraw.Draw(img), ImageFont.truetype(FONT, 20), ImageFont.truetype(FONT, 16)
    d.text((200, 8), "N3 / N5 良率趨勢（%）", fill="black", font=f)
    x0, y0, x1, y1 = 70, 360, 600, 60  # 軸範圍：Y 85~100
    d.line((x0, y0, x1, y0), fill="black", width=2)
    d.line((x0, y1, x0, y0), fill="black", width=2)
    ys = lambda v: y0 - (v - 85) / 15 * (y0 - y1)
    for v in (85, 90, 95, 100):
        d.line((x0, ys(v), x1, ys(v)), fill=(225, 225, 225))
        d.text((25, ys(v) - 10), str(v), fill="black", font=sm)
    months = ["1月", "2月", "3月", "4月", "5月", "6月"]
    series = [("N3", "firebrick", [86.5, 88.0, 89.2, 90.8, 91.5, 92.1]),
              ("N5", "steelblue", [94.0, 94.3, 94.8, 95.0, 95.2, 95.4])]
    xs = lambda i: x0 + 40 + i * 95
    for i, m in enumerate(months):
        d.text((xs(i) - 12, y0 + 8), m, fill="black", font=sm)
    for k, (name, col, vals) in enumerate(series):
        pts = [(xs(i), ys(v)) for i, v in enumerate(vals)]
        d.line(pts, fill=col, width=3)
        for x, y in pts:
            d.ellipse((x - 5, y - 5, x + 5, y + 5), fill=col)
        d.line((470, 80 + k * 26, 500, 80 + k * 26), fill=col, width=3)
        d.text((508, 70 + k * 26), name, fill="black", font=sm)
    return png(img)


def slide_png():
    img = Image.new("RGB", (1280, 720), "white")
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, 1280, 90), fill=(31, 56, 100))
    d.text((40, 22), "Q3 製程週報", fill="white", font=ImageFont.truetype(FONT, 40))
    f = ImageFont.truetype(FONT, 26)
    for i, t in enumerate(["• N3 良率 92.1%，較上季 +1.4%", "• EUV-03 overlay 異常已結案", "• 下季目標：缺陷密度 < 0.06"]):
        d.text((50, 140 + i * 60), t, fill="black", font=f)
    img.paste(Image.open(chart_png()).resize((540, 360)), (690, 140))
    img.paste(Image.open(table_png()).resize((560, 228)), (50, 400))
    d.text((1150, 680), "TSMC 內部", fill="gray", font=ImageFont.truetype(FONT, 18))
    return png(img)


s = prs.slides.add_slide(blank)
title(s, "圖片類型測試（二）")
s.shapes.add_picture(table_png(), Inches(0.3), Inches(1.2), Inches(4.6), Inches(1.87))
s.shapes.add_picture(plot_png(), Inches(5.1), Inches(1.2), Inches(4.6), Inches(3.02))
s.shapes.add_picture(slide_png(), Inches(0.3), Inches(3.4), Inches(4.6), Inches(2.59))

prs.save("sample.pptx")
print("saved sample.pptx")
