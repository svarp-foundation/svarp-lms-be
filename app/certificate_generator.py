import os
import uuid
from io import BytesIO
from datetime import datetime
import qrcode
import requests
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

def generate_qr_code_bytes(cert_code: str, frontend_url: str = DEFAULT_FRONTEND_URL) -> bytes:
    verify_url = f"{frontend_url}/global-academy/verify/{cert_code}"
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_L,
        box_size=10,
        border=4,
    )
    qr.add_data(verify_url)
    qr.make(fit=True)

    img = qr.make_image(fill_color="black", back_color="white")
    qr_buffer = BytesIO()
    img.save(qr_buffer, format="PNG")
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
    
    # 2. Top Accent Bar (Primary Green)
    c.setFillColor(colors.HexColor("#9bcf9b")) 
    c.rect(0, height - 12, width, 12, fill=1, stroke=0)
    
    # 3. Header Section
    c.setFillColor(colors.HexColor("#1f3b45")) # ACCENT_COLOR
    c.setFont("Helvetica-Bold", 22)
    c.drawString(60, height - 60, "Official Course Curriculum Syllabus")
    
    c.setFont("Helvetica-Bold", 12)
    c.setFillColor(colors.HexColor("#9bcf9b")) # Primary Green
    c.drawString(60, height - 80, f"Course Title: {course_title}")
    
    c.setFillColor(colors.HexColor("#9ca3af"))
    c.setFont("Helvetica", 9)
    c.drawString(60, height - 95, f"Verified Certificate ID: {cert_code}  |  Completion Date: {current_date}")
    
    # Page Number (Top Right)
    c.setFont("Helvetica-Bold", 10)
    c.setFillColor(colors.HexColor("#1f3b45"))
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
    Generates a premium DESIGNER PDF certificate dynamically, matching the frontend's layout perfectly.
    Also appends subsequent pages with the course syllabus if modules list is provided.
    """
    # Use landscape for a more traditional certificate feel
    page_size = landscape(letter)
    width, height = page_size
    
    pdf_buffer = BytesIO()
    c = canvas.Canvas(pdf_buffer, pagesize=page_size)
    
    # ─── PAGE 1: CERTIFICATE OF ACHIEVEMENT ──────────────────────────────────
    
    # 1. Background (Pure White as in Frontend container)
    c.setFillColor(colors.white)
    c.rect(0, 0, width, height, fill=1, stroke=0)
    
    # 1b. Subtle border (like the border-2 border-gray-100 in frontend)
    c.setStrokeColor(colors.HexColor("#f3f4f6")) # gray-100
    c.setLineWidth(2)
    c.rect(10, 10, width - 20, height - 20, fill=0, stroke=1)
    
    # 2. Top Accent Bar (Primary Green)
    c.setFillColor(colors.HexColor("#9bcf9b")) 
    c.rect(0, height - 12, width, 12, fill=1, stroke=0)
    
    # 3. Dynamic Watermark Background (Award Icon Placeholder)
    c.setStrokeColor(colors.HexColor("#9bcf9b"))
    c.setLineWidth(0.5)
    c.setFillAlpha(0.05)
    c.saveState()
    c.translate(width/2, height/2)
    c.rotate(12)
    c.restoreState()
    c.setFillAlpha(1.0) # Reset alpha
    
    # 4. Accreditation Logos Header Card Band
    logo_readers = get_certificate_logos()
    if logo_readers:
        banner_y = height - 68
        banner_h = 50
        banner_w = width - 80
        c.setFillColor(colors.HexColor("#fbfcfd"))
        c.setStrokeColor(colors.HexColor("#f1f5f9"))
        c.setLineWidth(1)
        c.roundRect(40, banner_y, banner_w, banner_h, 6, fill=1, stroke=1)
        
        logo_size = 40
        num_logos = len(logo_readers)
        spacing = (banner_w - 40 - (num_logos * logo_size)) / max(num_logos - 1, 1)
        start_x = 60
        logo_y = banner_y + (banner_h - logo_size) / 2
        
        for idx, reader in enumerate(logo_readers):
            lx = start_x + idx * (logo_size + spacing)
            c.drawImage(reader, lx, logo_y, width=logo_size, height=logo_size, mask='auto')
    
    # 5. QR Code (Top Right)
    verify_url = f"{frontend_url}/global-academy/verify/{cert_code}"
    qr_bytes = generate_qr_code_bytes(cert_code, frontend_url)
    qr_image_reader = ImageReader(BytesIO(qr_bytes))
    
    qr_size = 1.15 * inch
    qr_box_y = height - qr_size - 140
    c.saveState()
    c.setStrokeColor(colors.HexColor("#f3f4f6"))
    c.roundRect(width - qr_size - 60, qr_box_y, qr_size + 16, qr_size + 16, 10, fill=0, stroke=1)
    c.drawImage(qr_image_reader, width - qr_size - 52, qr_box_y + 8, width=qr_size, height=qr_size)
    c.restoreState()
    
    # 6. Header Section (Left)
    c.setFillColor(colors.HexColor("#1f3b45")) # ACCENT_COLOR
    c.setFont("Helvetica-Bold", 30)
    c.drawString(60, height - 110, "Certificate of Achievement")
    
    c.setFont("Helvetica-Bold", 10)
    c.setFillColor(colors.HexColor("#6b7280")) # gray-500
    c.drawString(60, height - 128, "SVARP GLOBAL ACADEMY")
    
    # 7. Main Content Layout
    
    # 7a. "This is to certify that"
    c.setFillColor(colors.HexColor("#6b7280"))
    c.setFont("Helvetica-Oblique", 16)
    c.drawCentredString(width / 2.0, height / 2.0 + 75, "This is to certify that")
    
    # 7b. Learner Name
    c.setFillColor(colors.HexColor("#1f3b45"))
    c.setFont("Helvetica-Bold", 38)
    c.drawCentredString(width / 2.0, height / 2.0 + 30, student_name)
    
    # 7c. Profile Image (Circular)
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

    img_y = height / 2.0 - 75
    img_size = 3.2 * cm
    
    c.saveState()
    # Draw circular clipper
    p = c.beginPath()
    p.circle(width/2, img_y + img_size/2, img_size/2)
    c.clipPath(p, stroke=0, fill=0)
    
    if profile_reader:
        c.drawImage(profile_reader, width/2 - img_size/2, img_y, width=img_size, height=img_size)
    else:
        # Vector fallback user dummy avatar if static placeholder image is missing
        center_x = width / 2.0
        center_y = img_y + img_size / 2.0
        c.setFillColor(colors.HexColor("#f1f5f9"))
        c.circle(center_x, center_y, img_size / 2.0, fill=1, stroke=0)
        c.setFillColor(colors.HexColor("#94a3b8"))
        c.circle(center_x, center_y + img_size * 0.12, img_size * 0.165, fill=1, stroke=0)
        c.ellipse(
            center_x - img_size * 0.33,
            center_y - img_size * 0.68,
            center_x + img_size * 0.33,
            center_y - img_size * 0.12,
            fill=1,
            stroke=0,
        )
    
    c.restoreState()
    
    # Circle Border (4px border-primary/20)
    c.setStrokeColor(colors.HexColor("#9bcf9b")) 
    c.setLineWidth(3)
    c.circle(width/2, img_y + img_size/2, img_size/2, stroke=1, fill=0)
    
    # 7d. "has successfully completed"
    c.setFillColor(colors.HexColor("#6b7280"))
    c.setFont("Helvetica", 13)
    c.drawCentredString(width / 2.0, img_y - 25, "has successfully completed the course")
    
    # 7e. Course Title (With dynamic multi-line wrapping and font scaling)
    c.setFillColor(colors.HexColor("#9bcf9b"))
    import textwrap

    title_len = len(course_title)
    if title_len > 50:
        font_size = 18
        leading = 22
        wrap_chars = 42
    elif title_len > 35:
        font_size = 22
        leading = 26
        wrap_chars = 36
    else:
        font_size = 28
        leading = 32
        wrap_chars = 30

    c.setFont("Helvetica-Bold", font_size)
    title_lines = textwrap.wrap(course_title, width=wrap_chars)
    
    current_title_y = img_y - 55
    for line in title_lines:
        c.drawCentredString(width / 2.0, current_title_y, line)
        current_title_y -= leading

    # 8. Honour Badge (if progress >= 75)
    if progress >= 75:
        c.setFillColor(colors.HexColor("#9bcf9b"))
        c.setStrokeColor(colors.white)
        c.setLineWidth(1)
        badge_y = current_title_y - 15
        c.roundRect(width/2 - 80, badge_y, 160, 22, 11, fill=1, stroke=1)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 9)
        c.drawCentredString(width/2, badge_y + 6, "PASS WITH HONOUR")
    
    # 8. Footer Section
    # ID and Date (Bottom Left)
    c.setFillColor(colors.HexColor("#9ca3af")) # gray-400
    c.setFont("Helvetica-Bold", 9)
    effective_date = issued_date if isinstance(issued_date, datetime) else datetime.now()
    current_date = effective_date.strftime("%B %d, %Y")
    
    c.drawString(60, 60, f"ID: {cert_code}")
    c.drawString(60, 45, f"DATE: {current_date}")
    
    # Signatory (Bottom Right)
    signatory = signatory_name.strip() if (signatory_name and signatory_name.strip()) else "Mr. Vikash Kumar"
    c.setFillColor(colors.HexColor("#1f3b45"))
    c.setFont("Helvetica-BoldOblique", 24)
    c.drawCentredString(width - 150, 70, signatory)
    
    c.setStrokeColor(colors.HexColor("#d1d5db")) # gray-300
    c.setLineWidth(0.5)
    c.line(width - 250, 65, width - 50, 65)
    
    c.setFont("Helvetica-Bold", 8)
    c.drawCentredString(width - 150, 50, "AUTHORIZED SIGNATORY")
    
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
