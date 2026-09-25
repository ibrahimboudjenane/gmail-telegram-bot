"""
file_processor.py
معالجة المرفقات (PDF تُرسل كما هي، Excel/CSV تتحول لصورة)
وتحويل نص الإيميل لصورة منسقة بدعم العربية
"""

import csv
import uuid
from pathlib import Path
from datetime import datetime

from PIL import Image, ImageDraw, ImageFont
import openpyxl
import arabic_reshaper
from bidi.algorithm import get_display

import database as db

BASE_DIR = Path(__file__).parent
TEMP_DIR = BASE_DIR / "temp_files"
FONTS_DIR = BASE_DIR / "fonts"
TEMP_DIR.mkdir(exist_ok=True)


def _ar(text) -> str:
    """يجهز نص عربي للرسم الصحيح (reshape + RTL)"""
    try:
        return get_display(arabic_reshaper.reshape(str(text)))
    except Exception:
        return str(text)


def _get_font(bold=False, size=18):
    cfg = db.load_config()
    text_cfg = cfg.get("text_handling", {})
    name = text_cfg.get("font_bold" if bold else "font_regular",
                         "Thmanyah-Bold.otf" if bold else "Thmanyah-Regular.otf")
    path = FONTS_DIR / name
    try:
        return ImageFont.truetype(str(path), size)
    except Exception:
        # الخط مفقود -> استعمل خط افتراضي (ما غاديش يبين عربي مزيان، بصح ما غاديش يكرش البرنامج)
        return ImageFont.load_default()


def get_temp_path(suffix: str) -> str:
    return str(TEMP_DIR / f"{uuid.uuid4().hex}{suffix}")


def cleanup_file(path):
    try:
        Path(path).unlink(missing_ok=True)
    except Exception:
        pass


# ==================================================
#                  المرفقات (Attachments)
# ==================================================

def process_attachment(filename: str, mime_type: str, data: bytes) -> str:
    """
    يحفظ المرفق، ويحوله لصورة إذا كان Excel/CSV.
    PDF, Word, PowerPoint, صور -> تترسل كما هي بدون تحويل.
    يرجع مسار الملف الجاهز للإرسال.
    """
    ext = Path(filename).suffix.lower()

    raw_path = get_temp_path(ext or ".bin")
    with open(raw_path, "wb") as f:
        f.write(data)

    if ext in (".xlsx", ".xls"):
        img_path = _excel_to_image(raw_path)
        cleanup_file(raw_path)
        return img_path or raw_path

    if ext == ".csv":
        img_path = _csv_to_image(raw_path)
        cleanup_file(raw_path)
        return img_path or raw_path

    # PDF / Word / PowerPoint / صور / أي شيء آخر -> يترسل كما هو
    return raw_path


def _draw_table_image(rows, header=True):
    if not rows:
        return None

    col_count = max(len(r) for r in rows)
    rows = [list(r) + [""] * (col_count - len(r)) for r in rows]

    col_width = 170
    row_height = 38
    padding = 15

    img_width = col_width * col_count + padding * 2
    img_height = row_height * len(rows) + padding * 2

    img = Image.new("RGB", (img_width, img_height), color="white")
    draw = ImageDraw.Draw(img)

    font = _get_font(size=14)
    bold_font = _get_font(bold=True, size=14)

    for r, row in enumerate(rows):
        y = padding + r * row_height
        is_header = header and r == 0
        fill_color = "#2C3E50" if is_header else ("#F2F2F2" if r % 2 == 0 else "#FFFFFF")
        text_color = "white" if is_header else "#000000"
        draw.rectangle(
            [padding, y, img_width - padding, y + row_height],
            fill=fill_color, outline="#D0D0D0",
        )
        for c, cell in enumerate(row):
            x = padding + c * col_width
            text = str(cell) if cell is not None else ""
            if len(text) > 22:
                text = text[:22] + "…"
            draw.text(
                (x + 8, y + 9), _ar(text),
                font=bold_font if is_header else font, fill=text_color,
            )

    output_path = get_temp_path(".png")
    img.save(output_path)
    return output_path


def _excel_to_image(file_path, max_rows=30, max_cols=8):
    wb = openpyxl.load_workbook(file_path, data_only=True)
    ws = wb.active
    rows = []
    for row in ws.iter_rows(
        min_row=1, max_row=min(ws.max_row, max_rows),
        max_col=min(ws.max_column, max_cols), values_only=True,
    ):
        rows.append([("" if c is None else c) for c in row])
    return _draw_table_image(rows)


def _csv_to_image(file_path, max_rows=30, max_cols=8):
    rows = []
    with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
        reader = csv.reader(f)
        for i, row in enumerate(reader):
            if i >= max_rows:
                break
            rows.append(row[:max_cols])
    return _draw_table_image(rows)


# ==================================================
#              النص -> صورة منسقة (Text to Image)
# ==================================================

def _wrap_text(text, font, max_width, draw):
    words = (text or "").split(" ")
    lines = []
    current = ""
    for w in words:
        trial = (current + " " + w).strip()
        bbox = draw.textbbox((0, 0), _ar(trial), font=font)
        if bbox[2] - bbox[0] > max_width and current:
            lines.append(current)
            current = w
        else:
            current = trial
    if current:
        lines.append(current)
    return lines or [""]


def text_to_image(sender_name: str, subject: str, body: str, topic_name: str) -> str:
    """تحويل النص لصورة كبيرة"""
    
    # أبعاد أكبر
    width = 1200  # بدل 900
    padding = 50
    line_h = 50   # بدل 40

    title_font = _get_font(bold=True, size=40)      # بدل 32
    header_font = _get_font(bold=True, size=32)     # بدل 26
    body_font = _get_font(size=26)                  # بدل 22
    small_font = _get_font(size=18)                 # بدل 16

    dummy = Image.new("RGB", (10, 10))
    ddraw = ImageDraw.Draw(dummy)

    # اظهر أول 1000 حرف (كامل تقريباً):
    body_truncated = (body or "(no contetnt)")[:1000]
    
    subject_lines = _wrap_text(subject or "(no title)", header_font, width - padding * 2, ddraw)
    body_lines = _wrap_text(body_truncated, body_font, width - padding * 2, ddraw)

    # حسب الارتفاع بناءً على الأسطر:
    header_h = 180
    content_start = header_h + 50
    height = content_start + len(subject_lines) * line_h + 60 + len(body_lines) * line_h + 100

    img = Image.new("RGB", (width, height), color="#FFFFFF")
    draw = ImageDraw.Draw(img)

    # Header (أسود)
    draw.rectangle([(0, 0), (width, header_h)], fill="#000000")
    draw.text((padding, 25), f"📧 {topic_name}", font=title_font, fill="white")
    _draw_rtl(draw, 110, f"from: {sender_name}", header_font, "#CCCCCC", width, padding)

    # الموضوع
    y = content_start
    _draw_rtl(draw, y, "subject:", header_font, "#000000", width, padding)
    y += line_h
    for line in subject_lines:
        _draw_rtl(draw, y, line, header_font, "#1F3B57", width, padding)
        y += line_h

    # المحتوى
    y += 30
    _draw_rtl(draw, y, "content:", header_font, "#000000", width, padding)
    y += line_h
    for line in body_lines:
        _draw_rtl(draw, y, line, body_font, "#333333", width, padding)
        y += line_h

    # التاريخ
    y += 30
    draw.text((padding, y), datetime.now().strftime("%Y-%m-%d %H:%M"), font=small_font, fill="#999999")

    output_path = get_temp_path(".png")
    img.save(output_path)
    print(f"✅ صورة جاهزة: {output_path} ({width}x{height})")
    return output_path