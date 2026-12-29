import os
import uuid
from io import BytesIO
from datetime import datetime, timedelta
import qrcode
import requests
from PIL import Image, ImageDraw
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import landscape, letter
from reportlab.lib.units import inch, cm
from reportlab.lib.utils import ImageReader
from reportlab.lib import colors
from dotenv import load_dotenv
# Load .env from backend folder root
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(BASE_DIR, ".env"))

DEFAULT_FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:5173")

def generate_certificate_code() -> str:
    """Generate a unique verification code."""
    date_str = datetime.now().strftime("%Y%m%d")
    short_uuid = str(uuid.uuid4()).split('-')[0].upper()
    return f"SVARP-{date_str}-{short_uuid}"

CERTIFICATE_LOGOS_DIR = os.path.join(BASE_DIR, "app", "static", "certificate_logos")
if not os.path.exists(CERTIFICATE_LOGOS_DIR):
    alt_dir = os.path.join(os.path.dirname(BASE_DIR), "Certificate Logos")
    if os.path.exists(alt_dir):
        CERTIFICATE_LOGOS_DIR = alt_dir

def get_certificate_logos():
    """Load accreditation logo ImageReaders in sequential order 1..9."""
    readers = []
    if os.path.exists(CERTIFICATE_LOGOS_DIR):
        for i in range(1, 10):
            p = os.path.join(CERTIFICATE_LOGOS_DIR, f"{i}.png")
            if os.path.exists(p):
                try:
                    readers.append(ImageReader(p))
                except Exception:
                    pass
    return readers

PRIMARY_GREEN = "#48823c"
ACCENT_SLATE = "#1f3b45"
AVATAR_BORDER_GREEN = "#8fc483"


def _compute_expiry_date(issued_dt: datetime) -> datetime:
    """Compute a 2-year certificate validity expiry date (issued + 2 years - 1 day)."""
    try:
        two_years_later = issued_dt.replace(year=issued_dt.year + 2)
    except ValueError:
        # Handle Feb 29 on leap years
        two_years_later = issued_dt.replace(year=issued_dt.year + 2, day=28)
    return two_years_later - timedelta(days=1)


def generate_qr_code_bytes(cert_code: str, frontend_url: str = DEFAULT_FRONTEND_URL) -> bytes:
    verify_url = f"{frontend_url}/global-academy/verify/{cert_code}"
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_H,
        box_size=10,
        border=2,
    )
    qr.add_data(verify_url)
    qr.make(fit=True)

    qr_img = qr.make_image(fill_color="black", back_color="white").convert("RGBA")

    # Overlay SVARP logo in the center of the QR code
    logo_path = os.path.join(BASE_DIR, "app", "static", "svarp-logo.png")
    if os.path.exists(logo_path):
        try:
            logo = Image.open(logo_path).convert("RGBA")
            qr_w, qr_h = qr_img.size
            logo_max = int(qr_w * 0.24)
            logo = logo.resize((logo_max, logo_max), Image.Resampling.LANCZOS)

            pad = max(4, int(qr_w * 0.02))
            bg_size = logo_max + pad * 2
            bg = Image.new("RGBA", (bg_size, bg_size), (255, 255, 255, 0))
            mask_draw = ImageDraw.Draw(bg)
            mask_draw.ellipse([0, 0, bg_size - 1, bg_size - 1], fill=(255, 255, 255, 255))

            pos_bg = ((qr_w - bg_size) // 2, (qr_h - bg_size) // 2)
            pos_logo = ((qr_w - logo_max) // 2, (qr_h - logo_max) // 2)
            qr_img.paste(bg, pos_bg, bg)
            qr_img.paste(logo, pos_logo, logo)
        except Exception:
            pass

    qr_buffer = BytesIO()
    qr_img.convert("RGB").save(qr_buffer, format="PNG")
    qr_buffer.seek(0)
    return qr_buffer.getvalue()

def draw_syllabus_page_template(c, width, height, course_title, cert_code, current_date, page_num):
    # 1. Background (Pure White)
    c.setFillColor(colors.white)
    c.rect(0, 0, width, height, fill=1, stroke=0)
    
    # 1b. Subtle border
    c.setStrokeColor(colors.HexColor("#f3f4f6"))
    c.setLineWidth(2)
    c.rect(10, 10, width - 20, height - 20, fill=0, stroke=1)
    
    # 2. Top Accent Bar (Forest Green)
    c.setFillColor(colors.HexColor(PRIMARY_GREEN))
    c.rect(0, height - 14, width, 14, fill=1, stroke=0)
    
    # 3. Header Section
    c.setFillColor(colors.HexColor(ACCENT_SLATE))
    c.setFont("Helvetica-Bold", 22)
    c.drawString(60, height - 60, "Official Course Curriculum Syllabus")
    
    c.setFont("Helvetica-Bold", 12)
    c.setFillColor(colors.HexColor(PRIMARY_GREEN))
    c.drawString(60, height - 80, f"Course Title: {course_title}")
    
    c.setFillColor(colors.HexColor("#9ca3af"))
    c.setFont("Helvetica", 9)
    c.drawString(60, height - 95, f"Verified Certificate ID: {cert_code}  |  Completion Date: {current_date}")
    
    # Page Number (Top Right)
    c.setFont("Helvetica-Bold", 10)
    c.setFillColor(colors.HexColor(ACCENT_SLATE))
    c.drawRightString(width - 60, height - 60, f"Page {page_num}")
    
    # Divider Line
    c.setStrokeColor(colors.HexColor("#e5e7eb"))
    c.setLineWidth(1)
    c.line(60, height - 105, width - 60, height - 105)

def generate_certificate_bytes(
    student_name: str,
    course_title: str,
    cert_code: str,
    profile_picture_url: str = None,
    frontend_url: str = DEFAULT_FRONTEND_URL,
    progress: int = 100,
    modules: list = None,
    signatory_name: str = "Mr. Vikash Kumar",
    issued_date: datetime = None,
) -> bytes:
    """
    Generates a premium SVARP FOUNDATION PDF certificate dynamically.
    Also appends subsequent pages with the course syllabus if modules list is provided.
    """
    # Use landscape for a traditional certificate layout
    page_size = landscape(letter)
    width, height = page_size
    
    pdf_buffer = BytesIO()
    c = canvas.Canvas(pdf_buffer, pagesize=page_size)
    
    # ─── PAGE 1: CERTIFICATE OF ACHIEVEMENT ──────────────────────────────────
    
    # 1. Background (Pure White)
    c.setFillColor(colors.white)
    c.rect(0, 0, width, height, fill=1, stroke=0)
    
    # 1b. Subtle border
    c.setStrokeColor(colors.HexColor("#f3f4f6"))
    c.setLineWidth(2)
    c.rect(10, 10, width - 20, height - 20, fill=0, stroke=1)
    
    # 2. Top Accent Bar (Forest Green)
    c.setFillColor(colors.HexColor(PRIMARY_GREEN))
    c.rect(0, height - 15, width, 15, fill=1, stroke=0)
    
    # 3. Accreditation Logos Pill Band
    logo_readers = get_certificate_logos()
    if logo_readers:
        banner_h = 46
        banner_y = height - 76
        banner_w = width - 104
        banner_x = 52
        c.setFillColor(colors.HexColor("#fbfcfd"))
        c.setStrokeColor(colors.HexColor("#e5e7eb"))
        c.setLineWidth(0.8)
        c.roundRect(banner_x, banner_y, banner_w, banner_h, banner_h / 2.0, fill=1, stroke=1)
        
        logo_size = 34
        num_logos = len(logo_readers)
        inner_pad = 24
        spacing = (banner_w - (inner_pad * 2) - (num_logos * logo_size)) / max(num_logos - 1, 1)
        start_x = banner_x + inner_pad
        logo_y = banner_y + (banner_h - logo_size) / 2.0
        
        for idx, reader in enumerate(logo_readers):
            lx = start_x + idx * (logo_size + spacing)
            c.drawImage(reader, lx, logo_y, width=logo_size, height=logo_size, mask='auto')
    
    # 4. Top-Left Circular Profile / Dummy Avatar
    profile_reader = None
    if profile_picture_url:
        try:
            response = requests.get(profile_picture_url, timeout=1.5)
            if response.status_code == 200:
                profile_reader = ImageReader(BytesIO(response.content))
        except Exception:
            profile_reader = None

    if not profile_reader:
        local_dummy_path = os.path.join(BASE_DIR, "app", "static", "user-dummy.png")
        if os.path.exists(local_dummy_path):
            try:
                profile_reader = ImageReader(local_dummy_path)
            except Exception:
                profile_reader = None

    img_size = 2.6 * cm
    img_x = 54
    img_y = height - 184
    avatar_cx = img_x + img_size / 2.0
    avatar_cy = img_y + img_size / 2.0

    c.saveState()
    p = c.beginPath()
    p.circle(avatar_cx, avatar_cy, img_size / 2.0)
    c.clipPath(p, stroke=0, fill=0)

    if profile_reader:
        c.drawImage(profile_reader, img_x, img_y, width=img_size, height=img_size)
    else:
        # Vector fallback user dummy avatar if static placeholder image is missing
        c.setFillColor(colors.HexColor("#f1f5f9"))
        c.circle(avatar_cx, avatar_cy, img_size / 2.0, fill=1, stroke=0)
        c.setFillColor(colors.HexColor("#94a3b8"))
        c.circle(avatar_cx, avatar_cy + img_size * 0.12, img_size * 0.165, fill=1, stroke=0)
        c.ellipse(
            avatar_cx - img_size * 0.33,
            avatar_cy - img_size * 0.68,
            avatar_cx + img_size * 0.33,
            avatar_cy - img_size * 0.12,
            fill=1,
            stroke=0,
        )
    c.restoreState()

    c.setStrokeColor(colors.HexColor(AVATAR_BORDER_GREEN))
    c.setLineWidth(2.5)
    c.circle(avatar_cx, avatar_cy, img_size / 2.0, stroke=1, fill=0)

    # 5. Top-Center Organization Header ("SVARP FOUNDATION" + Underline)
    c.setFillColor(colors.HexColor(PRIMARY_GREEN))
    c.setFont("Helvetica-Bold", 24)
    c.drawCentredString(width / 2.0, height - 148, "SVARP FOUNDATION")
    c.setStrokeColor(colors.HexColor(PRIMARY_GREEN))
    c.setLineWidth(2)
    c.line(width / 2.0 - 146, height - 160, width / 2.0 + 146, height - 160)

    # 6. Top-Right QR Code Card (with centered SVARP logo)
    qr_bytes = generate_qr_code_bytes(cert_code, frontend_url)
    qr_image_reader = ImageReader(BytesIO(qr_bytes))
    
    qr_size = 1.05 * inch
    qr_pad = 8
    qr_box_x = width - qr_size - 70
    qr_box_y = height - 193
    c.saveState()
    c.setFillColor(colors.white)
    c.setStrokeColor(colors.HexColor("#e5e7eb"))
    c.setLineWidth(0.8)
    c.roundRect(qr_box_x, qr_box_y, qr_size + qr_pad * 2, qr_size + qr_pad * 2, 8, fill=1, stroke=1)
    c.drawImage(qr_image_reader, qr_box_x + qr_pad, qr_box_y + qr_pad, width=qr_size, height=qr_size)
    c.restoreState()
    
    # 7. Main Center Content Layout
    
    # 7a. "This is to certify that"
    c.setFillColor(colors.HexColor("#6b7280"))
    c.setFont("Helvetica-Oblique", 14)
    c.drawCentredString(width / 2.0, height - 230, "This is to certify that")
    
    # 7b. Learner Name (Bold Italic)
    c.setFillColor(colors.HexColor(ACCENT_SLATE))
    name_len = len(student_name or "")
    name_font_size = 36 if name_len <= 24 else (30 if name_len <= 34 else 24)
    c.setFont("Helvetica-BoldOblique", name_font_size)
    c.drawCentredString(width / 2.0, height - 268, student_name)
    
    # 7c. "has successfully completed the course"
    c.setFillColor(colors.HexColor("#6b7280"))
    c.setFont("Helvetica", 12.5)
    c.drawCentredString(width / 2.0, height - 304, "has successfully completed the course")
    
    # 7d. Course Title (Forest Green with dynamic multi-line wrapping)
    c.setFillColor(colors.HexColor(PRIMARY_GREEN))
    import textwrap

    title_len = len(course_title)
    if title_len > 50:
        font_size = 18
        leading = 22
        wrap_chars = 44
    elif title_len > 32:
        font_size = 22
        leading = 26
        wrap_chars = 36
    else:
        font_size = 26
        leading = 30
        wrap_chars = 30

    c.setFont("Helvetica-Bold", font_size)
    title_lines = textwrap.wrap(course_title, width=wrap_chars) or [course_title]
    
    current_title_y = height - 336
    last_line_y = current_title_y
    for line in title_lines:
        c.drawCentredString(width / 2.0, current_title_y, line)
        last_line_y = current_title_y
        current_title_y -= leading

    # 8. Honour Badge (Dark Slate Pill if progress >= 75)
    if progress >= 75:
        badge_y = last_line_y - 34
        c.setFillColor(colors.HexColor(ACCENT_SLATE))
        c.roundRect(width / 2.0 - 74, badge_y, 148, 22, 11, fill=1, stroke=0)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 8.5)
        c.drawCentredString(width / 2.0, badge_y + 7.5, "PASS WITH HONOUR")
        date_y = badge_y - 36
    else:
        date_y = last_line_y - 38

    # 9. Issue Date, Expiry Date & Certificate ID (Centered)
    effective_date = issued_date if isinstance(issued_date, datetime) else datetime.now()
    current_date = effective_date.strftime("%B %d, %Y")
    expiry_date_str = _compute_expiry_date(effective_date).strftime("%B %d, %Y")

    c.setFillColor(colors.HexColor(ACCENT_SLATE))
    c.setFont("Helvetica-Bold", 9.5)
    c.drawCentredString(
        width / 2.0,
        date_y,
        f"ISSUE DATE: {current_date}  |  EXPIRY DATE: {expiry_date_str}",
    )

    c.setFillColor(colors.HexColor("#6b7280"))
    c.setFont("Helvetica-Bold", 9)
    c.drawCentredString(width / 2.0, date_y - 24, f"ID: {cert_code}")
    
    # 10. Signatory (Bottom Right)
    signatory = signatory_name.strip() if (signatory_name and signatory_name.strip()) else ""
    if signatory:
        c.setFillColor(colors.HexColor(ACCENT_SLATE))
        c.setFont("Helvetica-BoldOblique", 18)
        c.drawCentredString(width - 146, 72, signatory)
    
    c.setStrokeColor(colors.HexColor("#94a3b8"))
    c.setLineWidth(0.8)
    c.line(width - 240, 64, width - 52, 64)
    
    c.setFillColor(colors.HexColor(ACCENT_SLATE))
    c.setFont("Helvetica-Bold", 8)
    c.drawCentredString(width - 146, 50, "AUTHORIZED SIGNATORY")
    
    c.showPage()
    
    # ─── PAGE 2+: COURSE SYLLABUS & CURRICULUM ────────────────────────────────
    if modules:
        page_num = 2
        draw_syllabus_page_template(c, width, height, course_title, cert_code, current_date, page_num)
        
        y_pos = height - 135
        col = 1
        col_width = (width - 160) / 2
        
        for idx, mod in enumerate(modules):
            lessons = mod.get("lessons", [])
            # Height needed: 15pt (header) + 13pt per lesson + 12pt space after module
            height_needed = 15 + len(lessons) * 13 + 12
            
            # Check if this module fits in the current column
            if y_pos - height_needed < 50:
                if col == 1:
                    col = 2
                    y_pos = height - 135
                else:
                    c.showPage()
                    page_num += 1
                    draw_syllabus_page_template(c, width, height, course_title, cert_code, current_date, page_num)
                    col = 1
                    y_pos = height - 135
            
            x_pos = 60 + col_width + 40 if col == 2 else 60
            
            # Module Header
            title = mod.get('title', 'Untitled Module')
            import re
            if re.match(r'^Module\s+\d+[:\s]', title, re.IGNORECASE):
                module_header = title
            else:
                module_header = f"Module {idx+1}: {title}"
                
            c.setFillColor(colors.HexColor("#1f3b45"))
            c.setFont("Helvetica-Bold", 11)
            c.drawString(x_pos, y_pos, module_header)
            y_pos -= 15
            
            # Lessons list
            c.setFont("Helvetica", 9)
            c.setFillColor(colors.HexColor("#4b5563"))
            for l_idx, lesson in enumerate(lessons):
                lesson_text = f"  • Lesson {idx+1}.{l_idx+1}: {lesson.get('title', 'Untitled Lesson')}"
                
                # Limit length of title to fit nicely inside the column
                max_chars = int(col_width / 5.5)
                if len(lesson_text) > max_chars:
                    lesson_text = lesson_text[:max_chars-3] + "..."
                    
                c.drawString(x_pos, y_pos, lesson_text)
                y_pos -= 13
            
            y_pos -= 12 # Space between modules
            
        c.showPage()
        
    c.save()
    
    pdf_buffer.seek(0)
    return pdf_buffer.getvalue()
