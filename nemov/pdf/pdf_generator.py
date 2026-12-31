import os
import re
import zipfile
import logging
from pathlib import Path
import arabic_reshaper
from bidi.algorithm import get_display

from reportlab.lib.pagesizes import A4
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib import colors
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

import config
from nemov.utils.jalali_date import get_today_shamsi

logger = logging.getLogger(__name__)

EMOJI_PATTERN = re.compile(
    "["
    "\U00010000-\U0010FFFF"
    "\u2600-\u27BF"
    "\u2300-\u23FF"
    "\u2B50-\u2B55"
    "\uFE00-\uFE0F"
    "\u200D"
    "]+",
    flags=re.UNICODE
)

_ASCII_TO_PERSIAN_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")

def clean_for_pdf(text: str) -> str:
    """Removes unsupported unicode emojis, converts ASCII digits to Persian numerals for B Koodak/B Titr, and collapses redundant spaces."""
    if not text:
        return ""
    cleaned = EMOJI_PATTERN.sub("", str(text))
    cleaned = re.sub(r":\s*:", ":", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    cleaned = cleaned.translate(_ASCII_TO_PERSIAN_DIGITS)
    return cleaned

def reshape_text(text: str) -> str:
    """Helper to reshape Persian text and apply BiDi algorithm for ReportLab rendering."""
    if not text:
        return ""
    try:
        cleaned = clean_for_pdf(text)
        reshaped = arabic_reshaper.reshape(cleaned)
        return get_display(reshaped, base_dir='R')
    except Exception:
        return str(text)

def reshape_multiline_text(text: str, max_width: float = 120, font_name: str = None, font_size: float = 8.5) -> str:
    """
    Wraps and reshapes Persian text line-by-line so that multi-line text
    is rendered by ReportLab in the correct top-to-bottom reading order.
    """
    if not text:
        return ""
    cleaned = clean_for_pdf(text)
    if not cleaned:
        return ""
    font = font_name or FONT_NAME
    words = cleaned.split()
    if not words:
        return ""

    lines = []
    curr_words = []
    for w in words:
        trial = " ".join(curr_words + [w])
        reshaped_trial = arabic_reshaper.reshape(trial)
        try:
            w_width = pdfmetrics.stringWidth(reshaped_trial, font, font_size)
        except Exception:
            w_width = len(trial) * (font_size * 0.55)

        if w_width <= max_width or not curr_words:
            curr_words.append(w)
        else:
            lines.append(" ".join(curr_words))
            curr_words = [w]

    if curr_words:
        lines.append(" ".join(curr_words))

    reshaped_lines = [get_display(arabic_reshaper.reshape(line), base_dir='R') for line in lines]
    return "<br/>".join(reshaped_lines)

# Register TTF Fonts for Persian PDF rendering (B Koodak for body, B Titr for titles/headers)
FONT_NAME = "Helvetica"
FONT_BOLD_NAME = "Helvetica-Bold"
TITLE_FONT_NAME = "Helvetica-Bold"
FALLBACK_FONT_NAME = "Helvetica-Bold"
_TITLE_FONT_CHARS = set()

def _find_font_file(filenames):
    import sys
    search_dirs = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        search_dirs.append(exe_dir / "_internal" / "resources" / "fonts")
        search_dirs.append(exe_dir / "resources" / "fonts")
        if hasattr(sys, "_MEIPASS"):
            search_dirs.append(Path(sys._MEIPASS) / "resources" / "fonts")
    search_dirs.extend([
        config.BASE_DIR / "resources" / "fonts",
        config.BASE_DIR / "_internal" / "resources" / "fonts",
        Path(__file__).resolve().parent.parent.parent / "resources" / "fonts",
        Path(__file__).resolve().parent.parent.parent / "_internal" / "resources" / "fonts",
        Path(os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Windows\Fonts")),
        Path("C:/Windows/Fonts"),
    ])
    for d in search_dirs:
        for fname in filenames:
            p = d / fname
            if p.exists():
                return p
    return None

def setup_fonts():
    global FONT_NAME, FONT_BOLD_NAME, TITLE_FONT_NAME, FALLBACK_FONT_NAME, _TITLE_FONT_CHARS

    # 0. Register Segoe UI fallback for any symbols missing from B Titr / B Koodak
    fb_path = _find_font_file(["segoeuib.ttf", "segoeui.ttf", "Vazirmatn-Regular.ttf", "tahoma.ttf"])
    if fb_path:
        try:
            pdfmetrics.registerFont(TTFont("SegoeUI-Fallback", str(fb_path)))
            FALLBACK_FONT_NAME = "SegoeUI-Fallback"
        except Exception:
            FALLBACK_FONT_NAME = "Helvetica-Bold"

    # 1. Body Font: B Koodak (with Segoe UI / Vazirmatn fallback)
    body_path = _find_font_file(["BKoodakBd.ttf", "KOODAKB.TTF", "BKoodakO.ttf", "segoeui.ttf", "Vazirmatn-Regular.ttf"])
    if body_path:
        try:
            pdfmetrics.registerFont(TTFont("BKoodak", str(body_path)))
            FONT_NAME = "BKoodak"
            FONT_BOLD_NAME = "BKoodak"
            pdfmetrics.registerFontFamily("BKoodak", normal="BKoodak", bold="BKoodak")
            logger.info(f"PDF body font registered: {FONT_NAME} from {body_path}")
        except Exception as e:
            logger.warning(f"Could not register B Koodak font {body_path}: {e}")
            FONT_NAME = FALLBACK_FONT_NAME
            FONT_BOLD_NAME = FALLBACK_FONT_NAME

    # 2. Title & Table Header Font: B Titr
    titr_path = _find_font_file(["BTitrBd.ttf", "TITRB.TTF", "F_TITR.TTF"])
    if titr_path:
        try:
            titr_font = TTFont("BTitr", str(titr_path))
            pdfmetrics.registerFont(titr_font)
            pdfmetrics.registerFontFamily("BTitr", normal="BTitr", bold="BTitr")
            TITLE_FONT_NAME = "BTitr"
            _TITLE_FONT_CHARS = set(titr_font.face.charWidths.keys()) - {ord("("), ord(")"), ord("["), ord("]")}
            logger.info(f"PDF title font registered: {TITLE_FONT_NAME} from {titr_path}")
        except Exception as e:
            logger.warning(f"Could not register B Titr font {titr_path}: {e}")
            TITLE_FONT_NAME = FONT_BOLD_NAME
            _TITLE_FONT_CHARS = set()
    else:
        TITLE_FONT_NAME = FONT_BOLD_NAME
        _TITLE_FONT_CHARS = set()

def reshape_title_text(text: str) -> str:
    """Reshapes Persian title/header text for B Titr and wraps unsupported Latin/symbol glyphs in fallback font."""
    import html
    disp = reshape_text(text)
    if not disp or not _TITLE_FONT_CHARS or TITLE_FONT_NAME != "BTitr":
        return html.escape(disp, quote=False) if disp else disp
    out = []
    in_fallback = False
    for ch in disp:
        supported = (ord(ch) in _TITLE_FONT_CHARS) or ch.isspace()
        if not supported and not in_fallback:
            out.append(f"<font name='{FALLBACK_FONT_NAME}'>")
            in_fallback = True
        elif supported and in_fallback:
            out.append("</font>")
            in_fallback = False
        out.append(html.escape(ch, quote=False))
    if in_fallback:
        out.append("</font>")
    return "".join(out)

setup_fonts()

class PDFGenerator:
    @staticmethod
    def _create_header_footer(canvas_obj, doc):
        canvas_obj.saveState()
        
        # 1. Large Diagonal Watermark covering the full page diagonal with Club Name
        import math
        canvas_obj.saveState()
        page_w = doc.width + doc.leftMargin + doc.rightMargin
        page_h = doc.height + doc.topMargin + doc.bottomMargin
        page_diag = math.hypot(page_w, page_h)

        # Retrieve dynamic club name from branding settings with Nemov fallback
        raw_club_name = ""
        try:
            from nemov.services.branding_service import BrandingService
            club_info = BrandingService.get_club_info()
            raw_club_name = (club_info.get("club_name") or "").strip()
        except Exception:
            pass

        if not raw_club_name:
            raw_club_name = getattr(config, 'APP_DEFAULT_CLUB_NAME', 'نرم‌افزار مدیریت ورزشی نِمُو')

        # Determine font and reshape if Persian/Arabic
        is_persian = any('\u0600' <= ch <= '\u06FF' for ch in raw_club_name)
        if is_persian:
            font_name = FONT_BOLD_NAME
            watermark_text = reshape_text(raw_club_name)
            base_size = 65
            y_offset = -20
        else:
            font_name = "Helvetica-Bold"
            watermark_text = raw_club_name
            base_size = 90
            y_offset = -30

        # Dynamically scale font size if text is long to prevent clipping beyond margins
        font_size = base_size
        try:
            max_allowed_width = page_diag * 0.75
            text_width = canvas_obj.stringWidth(watermark_text, font_name, font_size)
            if text_width > max_allowed_width and text_width > 0:
                font_size = max(24, int(font_size * (max_allowed_width / text_width)))
        except Exception:
            pass

        canvas_obj.setFont(font_name, font_size)
        canvas_obj.setFillColor(colors.Color(0.82, 0.82, 0.82, alpha=0.25))
        canvas_obj.translate(page_w / 2.0, page_h / 2.0)
        diag_angle = math.degrees(math.atan2(page_h, page_w))
        canvas_obj.rotate(diag_angle)
        canvas_obj.drawCentredString(0, y_offset, watermark_text)
        canvas_obj.restoreState()

        # 2. Draw top bar flush to page top edge using active theme primary accent color
        page_w, page_h = doc.pagesize
        bar_h = 16
        accent_hex, _header_text_hex, _title_hex = PDFGenerator._get_pdf_theme_colors()
        canvas_obj.setFillColor(colors.HexColor(accent_hex))
        canvas_obj.rect(0, page_h - bar_h, page_w, bar_h, fill=1, stroke=0)
        
        # 3. Footer: Dividing line, Gym Address (Right) & Date (Left)
        canvas_obj.setStrokeColor(colors.HexColor("#E0E0E0"))
        canvas_obj.setLineWidth(0.6)
        canvas_obj.line(doc.leftMargin, 28, doc.width + doc.leftMargin, 28)

        canvas_obj.setFillColor(colors.HexColor("#555555"))
        canvas_obj.setFont(FONT_NAME, 8)
        
        # Address on RIGHT
        gym_address = getattr(config, 'GYM_ADDRESS', 'نرم‌افزار مدیریت ورزشی نِمو')
        canvas_obj.drawRightString(doc.width + doc.leftMargin, 16, reshape_text(gym_address))

        # Print Date on LEFT
        footer_date = reshape_text(f"تاریخ چاپ: {get_today_shamsi()}")
        canvas_obj.drawString(doc.leftMargin, 16, footer_date)

        # 4. Centered Official Nemov Footer Signature at y=7
        canvas_obj.setFillColor(colors.HexColor("#777777"))
        canvas_obj.setFont(FONT_NAME, 7)
        official_sig = "طراحی و ارائه‌شده توسط نرم‌افزار مدیریت ورزشی نِمُو (Nemov)"
        canvas_obj.drawCentredString((doc.width + doc.leftMargin + doc.rightMargin) / 2.0, 7, reshape_text(official_sig))

        canvas_obj.restoreState()

    @staticmethod
    def _get_pdf_theme_colors() -> tuple[str, str, str]:
        """Returns (accent_hex, header_text_hex, title_hex) synchronized with active theme."""
        fallback = getattr(config, 'COLOR_PRIMARY_ACCENT', '#8B0000') or '#8B0000'
        accent_hex = fallback
        try:
            from nemov.utils.theme_manager import ThemeManager
            palette = ThemeManager.get_current_palette()
            if palette and getattr(palette, "primary", None):
                accent_hex = palette.primary
        except Exception:
            pass

        def _parse_rgb(hex_str: str) -> tuple[int, int, int]:
            s = str(hex_str or fallback).strip().lstrip("#")
            if len(s) != 6:
                s = "8B0000"
            try:
                return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
            except ValueError:
                return 139, 0, 0

        def _rel_lum(r: int, g: int, b: int) -> float:
            def _lin(ch: int) -> float:
                v = ch / 255.0
                return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
            return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)

        def _contrast_vs_lum(l1: float, l2: float) -> float:
            return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)

        r, g, b = _parse_rgb(accent_hex)
        accent_hex = f"#{r:02X}{g:02X}{b:02X}"
        lum_acc = _rel_lum(r, g, b)
        lum_dark = _rel_lum(15, 23, 42)
        cr_dark = _contrast_vs_lum(lum_acc, lum_dark)
        cr_white = _contrast_vs_lum(lum_acc, 1.0)
        header_text_hex = "#0F172A" if cr_dark >= cr_white else "#FFFFFF"

        # Ensure titles/headings remain crisp (>= 4.5:1) against white PDF paper
        tr, tg, tb = r, g, b
        factor = 1.0
        while _contrast_vs_lum(_rel_lum(tr, tg, tb), 1.0) < 4.5 and factor > 0.15:
            factor -= 0.06
            tr = max(0, int(round(r * factor)))
            tg = max(0, int(round(g * factor)))
            tb = max(0, int(round(b * factor)))
        title_hex = f"#{tr:02X}{tg:02X}{tb:02X}"
        return accent_hex, header_text_hex, title_hex

    @staticmethod
    def _get_trainer_info(member):
        from nemov.auth.authentication import CurrentUser
        from nemov.models.database_models import User
        from nemov.database.connection import get_session

        trainer_name = "مربی ورزشی"
        trainer_phone = "-"
        trainer_user = None

        try:
            user_id = getattr(member, 'user_id', None) if member else None

            # 1. Look up assigned trainer by user_id from fresh session
            if user_id:
                try:
                    with get_session() as db:
                        u = db.query(User).filter(User.id == user_id).first()
                        if u:
                            trainer_user = u
                except Exception:
                    pass

            # 2. If no trainer found or trainer is admin, check current logged-in user
            curr_user = CurrentUser.get()
            if curr_user:
                if not trainer_user:
                    trainer_user = curr_user
                elif getattr(trainer_user, 'role', '') == 'admin' and getattr(curr_user, 'role', '') == 'trainer':
                    trainer_user = curr_user
                elif not getattr(trainer_user, 'phone', None) and getattr(curr_user, 'phone', None):
                    trainer_user = curr_user

            # 3. Fallback to any active trainer with phone if still missing
            if not trainer_user or not getattr(trainer_user, 'phone', None):
                try:
                    with get_session() as db:
                        candidate = db.query(User).filter(
                            User.role == 'trainer',
                            User.phone.isnot(None),
                            User.phone != ''
                        ).first()
                        if candidate:
                            if not trainer_user or getattr(trainer_user, 'role', '') == 'admin':
                                trainer_user = candidate
                            elif not getattr(trainer_user, 'phone', None):
                                trainer_phone = candidate.phone
                except Exception:
                    pass

            if trainer_user:
                fn = getattr(trainer_user, 'first_name', '') or ''
                ln = getattr(trainer_user, 'last_name', '') or ''
                name = getattr(trainer_user, 'display_name', '') or getattr(trainer_user, 'full_name', '') or f"{fn} {ln}".strip()
                if name:
                    trainer_name = name
                phone = getattr(trainer_user, 'phone', None)
                if phone:
                    trainer_phone = str(phone)
        except Exception as e:
            logger.warning(f"Error resolving trainer info for PDF: {e}")

        return trainer_name, trainer_phone

    @staticmethod
    def generate_workout_pdf(member, workout_plan, output_filepath: str):
        """Generates printable PDF for Member's Workout Plan."""
        setup_fonts()
        if hasattr(member, 'days') and not hasattr(workout_plan, 'days'):
            member, workout_plan = workout_plan, member
        if hasattr(workout_plan, 'id') and workout_plan.id:
            from nemov.services.workout_service import WorkoutService
            joined_p = WorkoutService.get_plan_by_id(workout_plan.id)
            if joined_p:
                workout_plan = joined_p

        doc = SimpleDocTemplate(
            output_filepath,
            pagesize=A4,
            leftMargin=30,
            rightMargin=30,
            topMargin=40,
            bottomMargin=40
        )
        elements = []

        accent_hex, header_text_hex, title_hex = PDFGenerator._get_pdf_theme_colors()

        styles = getSampleStyleSheet()
        title_style = ParagraphStyle(
            'TitleStyle',
            parent=styles['Heading1'],
            fontName=TITLE_FONT_NAME,
            fontSize=18,
            leading=22,
            alignment=1, # Center
            textColor=colors.HexColor(title_hex)
        )
        subtitle_style = ParagraphStyle(
            'SubTitleStyle',
            parent=styles['Normal'],
            fontName=FONT_NAME,
            fontSize=10,
            leading=15,
            alignment=2, # Right
            textColor=colors.HexColor("#333333")
        )
        cell_style = ParagraphStyle(
            'CellStyle',
            parent=styles['Normal'],
            fontName=FONT_NAME,
            fontSize=9.5,
            leading=14,
            alignment=2 # Right
        )
        cell_header_style = ParagraphStyle(
            'HeaderStyle',
            parent=styles['Normal'],
            fontName=TITLE_FONT_NAME,
            fontSize=8.5,
            leading=13,
            alignment=1, # Center
            textColor=colors.HexColor(header_text_hex)
        )

        # Title with Dynamic Club Logo
        from nemov.services.branding_service import BrandingService
        club_name = BrandingService.get_active_club_name()
        logo_path = BrandingService.get_pdf_logo_path()
        header_title = Paragraph(reshape_title_text(f"برنامه تمرینی {club_name}"), title_style)
        
        logo_img = None
        if logo_path and os.path.exists(logo_path):
            try:
                from reportlab.platypus import Image as RLImage
                logo_img = RLImage(logo_path, width=48, height=48, kind="proportional")
                logo_img.hAlign = 'LEFT'
            except Exception:
                logo_img = None
                
        if logo_img:
            header_table = Table([[logo_img, header_title]], colWidths=[55, 465])
            header_table.setStyle(TableStyle([
                ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
                ('ALIGN', (0,0), (0,0), 'LEFT'),
                ('ALIGN', (1,0), (1,0), 'CENTER'),
                ('PADDING', (0,0), (-1,-1), 0),
            ]))
            elements.append(header_table)
        else:
            elements.append(header_title)
        elements.append(Spacer(1, 10))

        goal_map = {
            "hypertrophy": "هایپرتروفی (عضله‌سازی)",
            "fat_loss": "چربی‌سوزی و کاهش وزن",
            "strength": "افزایش قدرت بی‌هوازی",
            "corrective": "حرکات اصلاحی و بهبود قامت",
            "general_fitness": "آمادگی جسمانی عمومی",
            "endurance": "استقامت عضلانی"
        }
        goal_fa = goal_map.get(workout_plan.goal, workout_plan.goal or "-")
        trainer_name, trainer_phone = PDFGenerator._get_trainer_info(member)

        # Member & Trainer Info Box Table
        info_data = [
            [
                Paragraph(reshape_text(f"هدف تمرین: {goal_fa}"), subtitle_style),
                Paragraph(reshape_text(f"نام ورزشکار: {member.full_name}"), subtitle_style)
            ],
            [
                Paragraph(reshape_text(f"تعداد روزهای تمرین: {workout_plan.days_per_week} روز در هفته"), subtitle_style),
                Paragraph(reshape_text(f"مربی: {trainer_name}"), subtitle_style)
            ],
            [
                Paragraph(reshape_text(f"تاریخ انقضای عضویت: {member.membership_expire_shamsi}"), subtitle_style),
                Paragraph(reshape_text(f"شماره تماس مربی: {trainer_phone}"), subtitle_style)
            ]
        ]
        info_table = Table(info_data, colWidths=[267.5, 267.5])
        info_table.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,-1), colors.HexColor("#F5F5F5")),
            ('BOX', (0,0), (-1,-1), 1, colors.HexColor("#DDDDDD")),
            ('PADDING', (0,0), (-1,-1), 6),
        ]))
        elements.append(info_table)
        elements.append(Spacer(1, 15))

        # Days and Exercises
        from nemov.utils.workout_helpers import compute_set_group_roles, format_workout_day_header
        set_type_colors = {
            "superset": "#047857",
            "triset": "#6D28D9",
            "dropset": "#B45309",
            "rest_pause": "#0369A1",
            "pyramid": "#BE123C",
            "single": "#475569",
        }
        set_row_tints = {
            "superset": "#ECFDF5",
            "triset": "#F5F3FF",
        }
        cell_center_style = ParagraphStyle(
            'CellCenterStyle',
            parent=cell_style,
            alignment=1  # Center
        )
        set_type_style = ParagraphStyle(
            'SetTypeStyle',
            parent=cell_style,
            fontSize=8.5,
            leading=12,
            alignment=1  # Center
        )
        note_row_style = ParagraphStyle(
            'NoteRowStyle',
            parent=cell_style,
            fontSize=8.5,
            leading=13,
            alignment=2  # Right
        )
        note_title_html = f"<font name='{TITLE_FONT_NAME}' color='{title_hex}' size='8.5'><b>{reshape_title_text('یادداشت مربی:')}</b></font>"

        for day in workout_plan.days:
            day_header_text = format_workout_day_header(day.day_number, day.day_title)
            day_title = Paragraph(
                reshape_title_text(f"◄ {day_header_text}"),
                ParagraphStyle('DayTitle', fontName=TITLE_FONT_NAME, fontSize=12, leading=16, alignment=2, textColor=colors.HexColor(title_hex))
            )
            elements.append(day_title)
            elements.append(Spacer(1, 5))

            table_data = [[
                Paragraph(reshape_title_text("ریتم"), cell_header_style),
                Paragraph(reshape_title_text("زمان استراحت"), cell_header_style),
                Paragraph(reshape_title_text("وزنه (kg)"), cell_header_style),
                Paragraph(reshape_title_text("تکرار"), cell_header_style),
                Paragraph(reshape_title_text("ست"), cell_header_style),
                Paragraph(reshape_title_text("سیستم ست"), cell_header_style),
                Paragraph(reshape_title_text("نام حرکت ورزشی"), cell_header_style),
                Paragraph(reshape_title_text("ردیف"), cell_header_style),
            ]]
            extra_styles = []

            day_exercises = list(day.workout_exercises or [])
            roles = compute_set_group_roles(day_exercises)
            current_row = 1

            for idx, we in enumerate(day_exercises, start=1):
                role_info = roles[idx - 1]
                st_kind = role_info["kind"]
                st_color = set_type_colors.get(st_kind, "#475569")
                st_label_html = reshape_text(role_info["pdf_label"])
                if st_kind in ("superset", "triset") and role_info["role"] == "paired":
                    st_cell_html = f"<font color='{st_color}' size='8'>{st_label_html}</font>"
                else:
                    st_cell_html = f"<font color='{st_color}' size='8.5'><b>{st_label_html}</b></font>"

                ex_name = (we.exercise.name_fa if we.exercise else None) or getattr(we, "custom_exercise_name", None) or "-"
                ex_name_reshaped = reshape_multiline_text(ex_name, max_width=173, font_name=FONT_NAME, font_size=9.5)

                # Video target URL
                target_url = None
                if we.exercise:
                    target_url = we.exercise.video_cloud_url or we.exercise.video_url
                    if target_url and target_url.strip():
                        target_url = target_url.strip()
                        if not (target_url.startswith("http://") or target_url.startswith("https://")):
                            target_url = "https://" + target_url
                        if "workers.dev" in target_url:
                            import re
                            target_url = re.sub(r"https?://[^/]+\.workers\.dev", config.DEFAULT_CLOUD_BACKUP_URL.rstrip("/"), target_url)
                        if ("nemovapp.ir" in target_url or "gymassistantapp.ir" in target_url or "workers.dev" in target_url) and "title=" not in target_url and ex_name and ex_name != "-":
                            from urllib.parse import quote
                            sep = "&" if "?" in target_url else "?"
                            target_url = f"{target_url}{sep}title={quote(ex_name)}"

                # Hyperlink exercise name if video URL exists (clean black text with very thin non-obscuring black underline)
                if target_url:
                    escaped_url = target_url.replace("&", "&amp;")
                    name_html = f"<a href='{escaped_url}'><font color='#000000'><u offset='-4.0' width='0.35' color='#000000'>{ex_name_reshaped}</u></font></a>"
                    name_display = Paragraph(name_html, cell_style)
                else:
                    name_display = Paragraph(ex_name_reshaped, cell_style)

                table_data.append([
                    Paragraph(reshape_text(str(we.tempo or "-")), cell_center_style),
                    Paragraph(reshape_text(f"{we.rest_seconds} ثانیه"), cell_center_style),
                    Paragraph(reshape_text(str(we.weight_suggestion or "-")), cell_center_style),
                    Paragraph(reshape_text(str(we.reps)), cell_center_style),
                    Paragraph(reshape_text(str(we.sets)), cell_center_style),
                    Paragraph(st_cell_html, set_type_style),
                    name_display,
                    Paragraph(reshape_text(str(idx)), cell_center_style),
                ])

                tint_hex = set_row_tints.get(st_kind)
                if tint_hex:
                    extra_styles.append(('BACKGROUND', (0, current_row), (7, current_row), colors.HexColor(tint_hex)))
                current_row += 1

                # Show only manual trainer notes in PDF (never auto-fill exercise bank description)
                raw_notes = we.trainer_notes.strip() if (we.trainer_notes and we.trainer_notes.strip()) else ""
                if raw_notes:
                    note_body = reshape_multiline_text(raw_notes, max_width=500, font_name=FONT_NAME, font_size=8.5)
                    note_para = Paragraph(
                        f"{note_title_html}<br/><font color='#334155' size='8.5'>{note_body}</font>",
                        note_row_style,
                    )
                    table_data.append([note_para, "", "", "", "", "", "", ""])
                    extra_styles.extend([
                        ('SPAN', (0, current_row), (7, current_row)),
                        ('BACKGROUND', (0, current_row), (7, current_row), colors.HexColor("#F8FAFC")),
                        ('LINEAFTER', (7, current_row), (7, current_row), 3, colors.HexColor(accent_hex)),
                        ('TOPPADDING', (0, current_row), (7, current_row), 5),
                        ('BOTTOMPADDING', (0, current_row), (7, current_row), 5),
                        ('LEFTPADDING', (0, current_row), (7, current_row), 8),
                        ('RIGHTPADDING', (0, current_row), (7, current_row), 10),
                        ('ALIGN', (0, current_row), (7, current_row), 'RIGHT'),
                    ])
                    current_row += 1

            t = Table(table_data, colWidths=[52, 66, 50, 46, 30, 72, 181, 38])
            base_styles = [
                ('BACKGROUND', (0,0), (-1,0), colors.HexColor(accent_hex)),
                ('TEXTCOLOR', (0,0), (-1,0), colors.HexColor(header_text_hex)),
                ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor("#CCCCCC")),
                ('PADDING', (0,0), (-1,-1), 4),
                ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
                ('ALIGN', (0,0), (-1,-1), 'CENTER'),
            ]
            t.setStyle(TableStyle(base_styles + extra_styles))
            elements.append(t)
            elements.append(Spacer(1, 12))

        # Bottom Helpful Guidance Note Section
        footer_tip_title = reshape_title_text("💡 راهنمای مشاهده فیلم آموزش حرکات:")
        raw_tip_desc = "ورزشکار گرامی، جهت مشاهده ویدیوی نحوه اجرای هر حرکت، کافی است در جدول بالا بر روی نام حرکت کلیک یا لمس فرمایید تا فیلم آموزشی آن به صورت آنلاین در مرورگر باز شود."
        footer_tip_desc = reshape_multiline_text(raw_tip_desc, max_width=500, font_name=FONT_NAME, font_size=8)
        tip_paragraph = Paragraph(
            f"<font name='{TITLE_FONT_NAME}' color='{title_hex}' size='9.5'>{footer_tip_title}</font><br/>"
            f"<font color='#444444' size='8'>{footer_tip_desc}</font>",
            ParagraphStyle('TipStyle', fontName=FONT_NAME, fontSize=8, leading=13, alignment=2)
        )
        tip_table = Table([[tip_paragraph]], colWidths=[535])
        tip_table.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,-1), colors.HexColor("#F8F9FA")),
            ('BOX', (0,0), (-1,-1), 1, colors.HexColor("#E2E8F0")),
            ('LINELEFT', (0,0), (-1,-1), 3, colors.HexColor(accent_hex)),
            ('PADDING', (0,0), (-1,-1), 7),
        ]))
        elements.append(Spacer(1, 6))
        elements.append(tip_table)

        doc.build(elements, onFirstPage=PDFGenerator._create_header_footer, onLaterPages=PDFGenerator._create_header_footer)
        try:
            from nemov.utils.logger import log_info
            mem_name = getattr(member, "full_name", str(member))
            log_info(f"ایجاد پی‌دی‌اف برنامه تمرینی ورزشکار '{mem_name}' با موفقیت انجام شد: {output_filepath}")
        except Exception:
            pass
        return output_filepath

    @staticmethod
    def generate_nutrition_pdf(member, nutrition_plan, output_filepath: str):
        """Generates printable PDF for Member's Nutrition Plan."""
        setup_fonts()
        if hasattr(member, 'meals') and not hasattr(nutrition_plan, 'meals'):
            member, nutrition_plan = nutrition_plan, member
        if hasattr(nutrition_plan, 'id') and nutrition_plan.id:
            from nemov.services.nutrition_service import NutritionService
            joined_p = NutritionService.get_plan_by_id(nutrition_plan.id)
            if joined_p:
                nutrition_plan = joined_p

        doc = SimpleDocTemplate(
            output_filepath,
            pagesize=A4,
            leftMargin=30,
            rightMargin=30,
            topMargin=40,
            bottomMargin=40
        )
        elements = []
        accent_hex, header_text_hex, title_hex = PDFGenerator._get_pdf_theme_colors()

        styles = getSampleStyleSheet()

        title_style = ParagraphStyle(
            'TitleStyle',
            parent=styles['Heading1'],
            fontName=TITLE_FONT_NAME,
            fontSize=18,
            leading=22,
            alignment=1,
            textColor=colors.HexColor(title_hex)
        )
        subtitle_style = ParagraphStyle(
            'SubTitleStyle',
            parent=styles['Normal'],
            fontName=FONT_NAME,
            fontSize=10,
            leading=15,
            alignment=2
        )
        cell_style = ParagraphStyle('CellStyle', parent=styles['Normal'], fontName=FONT_NAME, fontSize=10, leading=14, alignment=2)
        cell_header_style = ParagraphStyle('HeaderStyle', parent=styles['Normal'], fontName=TITLE_FONT_NAME, fontSize=10, leading=14, alignment=1, textColor=colors.HexColor(header_text_hex))

        from nemov.services.branding_service import BrandingService
        club_name = BrandingService.get_active_club_name()
        logo_path = BrandingService.get_pdf_logo_path()
        header_title = Paragraph(reshape_title_text(f"برنامه غذایی و رژیمی {club_name}"), title_style)
        
        logo_img = None
        if logo_path and os.path.exists(logo_path):
            try:
                from reportlab.platypus import Image as RLImage
                logo_img = RLImage(logo_path, width=48, height=48, kind="proportional")
                logo_img.hAlign = 'LEFT'
            except Exception:
                logo_img = None
                
        if logo_img:
            header_table = Table([[logo_img, header_title]], colWidths=[55, 465])
            header_table.setStyle(TableStyle([
                ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
                ('ALIGN', (0,0), (0,0), 'LEFT'),
                ('ALIGN', (1,0), (1,0), 'CENTER'),
                ('PADDING', (0,0), (-1,-1), 0),
            ]))
            elements.append(header_table)
        else:
            elements.append(header_title)
        elements.append(Spacer(1, 10))

        nutrition_goals = {
            "muscle_gain": "عضله‌سازی (Muscle Gain)",
            "weight_loss": "کاهش وزن و چربی‌سوزی (Weight Loss)",
            "weight_gain": "افزایش وزن (Weight Gain)",
            "maintenance": "تثبیت وزن (Maintenance)"
        }
        n_goal_fa = nutrition_goals.get(nutrition_plan.goal, nutrition_plan.goal or "-")
        trainer_name, trainer_phone = PDFGenerator._get_trainer_info(member)

        # Target Macros / Details Box
        if nutrition_plan.target_calories and nutrition_plan.target_calories > 0:
            m_line1 = reshape_text(f"کالری: {int(nutrition_plan.target_calories)} کالری | پروتئین: {int(nutrition_plan.target_protein)} گرم")
            m_line2 = reshape_text(f"کربوهیدرات: {int(nutrition_plan.target_carbs)} گرم | چربی: {int(nutrition_plan.target_fat)} گرم")
            third_row = [
                Paragraph(f"{m_line1}<br/>{m_line2}", subtitle_style),
                Paragraph(reshape_text(f"شماره تماس مربی: {trainer_phone}"), subtitle_style)
            ]
        else:
            third_row = [
                Paragraph(reshape_text(f"تاریخ صدور برنامه: {get_today_shamsi()}"), subtitle_style),
                Paragraph(reshape_text(f"شماره تماس مربی: {trainer_phone}"), subtitle_style)
            ]

        info_data = [
            [
                Paragraph(reshape_text(f"عنوان رژیم: {nutrition_plan.title}"), subtitle_style),
                Paragraph(reshape_text(f"نام ورزشکار: {member.full_name}"), subtitle_style)
            ],
            [
                Paragraph(reshape_text(f"هدف رژیم: {n_goal_fa}"), subtitle_style),
                Paragraph(reshape_text(f"مربی: {trainer_name}"), subtitle_style)
            ],
            third_row
        ]
        info_styles = [
            ('BACKGROUND', (0,0), (-1,-1), colors.HexColor("#F5F5F5")),
            ('BOX', (0,0), (-1,-1), 1, colors.HexColor("#DDDDDD")),
            ('PADDING', (0,0), (-1,-1), 6),
        ]

        raw_water = getattr(nutrition_plan, "water_target_liters", None)
        water_liters = 0.0
        try:
            water_liters = float(raw_water) if raw_water is not None else 0.0
        except (ValueError, TypeError):
            water_liters = 0.0
        if water_liters > 0:
            water_str = str(int(round(water_liters))) if abs(water_liters - round(water_liters)) < 1e-6 else f"{water_liters:.1f}".rstrip("0").rstrip(".")
            w_row_idx = len(info_data)
            info_data.append([
                Paragraph(reshape_text(f"هدف آب روزانه: {water_str} لیتر"), subtitle_style),
                ""
            ])
            info_styles.extend([
                ('SPAN', (0, w_row_idx), (1, w_row_idx)),
                ('LINEABOVE', (0, w_row_idx), (1, w_row_idx), 0.5, colors.HexColor("#E2E8F0")),
                ('BACKGROUND', (0, w_row_idx), (1, w_row_idx), colors.HexColor("#F0F9FF")),
            ])

        plan_notes_raw = (getattr(nutrition_plan, "notes", None) or "").strip()
        if plan_notes_raw:
            n_row_idx = len(info_data)
            plan_notes_body = reshape_multiline_text(plan_notes_raw, max_width=490, font_name=FONT_NAME, font_size=9)
            plan_notes_label = f"<font name='{TITLE_FONT_NAME}' color='{title_hex}' size='9'><b>{reshape_title_text('یادداشت کلی رژیم:')}</b></font>"
            info_data.append([
                Paragraph(f"{plan_notes_label}<br/><font color='#334155' size='9'>{plan_notes_body}</font>", subtitle_style),
                ""
            ])
            info_styles.extend([
                ('SPAN', (0, n_row_idx), (1, n_row_idx)),
                ('LINEABOVE', (0, n_row_idx), (1, n_row_idx), 0.5, colors.HexColor("#E2E8F0")),
                ('BACKGROUND', (0, n_row_idx), (1, n_row_idx), colors.HexColor("#FFFBEB")),
            ])

        info_table = Table(info_data, colWidths=[260, 260])
        info_table.setStyle(TableStyle(info_styles))
        elements.append(info_table)
        elements.append(Spacer(1, 15))

        meal_names_map = {
            "breakfast": "صبحانه",
            "morning_snack": "میان‌وعده صبح",
            "lunch": "ناهار",
            "afternoon_snack": "عصرانه",
            "dinner": "شام",
            "evening_snack": "قبل از خواب"
        }
        meal_note_style = ParagraphStyle(
            'MealNoteStyle',
            parent=cell_style,
            fontSize=8.5,
            leading=13,
            alignment=2
        )
        meal_note_title_html = f"<font name='{TITLE_FONT_NAME}' color='#B45309' size='8.5'><b>{reshape_title_text('یادداشت مربی برای این وعده:')}</b></font>"

        for meal in nutrition_plan.meals:
            meal_note_raw = (getattr(meal, "notes", None) or "").strip()
            if not meal.items and not meal_note_raw:
                continue
            clean_m = clean_for_pdf(meal.meal_name)
            fa_meal_name = meal_names_map.get(clean_m, clean_m)
            if ":" in fa_meal_name:
                parts = fa_meal_name.split(":", 1)
                formatted_meal_name = f"{parts[0].strip()}: {parts[1].strip()}"
            else:
                formatted_meal_name = fa_meal_name

            meal_header = Paragraph(
                reshape_title_text(f"◄ وعده {formatted_meal_name}"),
                ParagraphStyle('MealTitle', fontName=TITLE_FONT_NAME, fontSize=12, leading=16, alignment=2, textColor=colors.HexColor(title_hex))
            )
            elements.append(meal_header)
            elements.append(Spacer(1, 5))

            if meal_note_raw:
                meal_note_body = reshape_multiline_text(meal_note_raw, max_width=495, font_name=FONT_NAME, font_size=8.5)
                meal_note_para = Paragraph(
                    f"{meal_note_title_html}<br/><font color='#78350F' size='8.5'>{meal_note_body}</font>",
                    meal_note_style
                )
                meal_note_table = Table([[meal_note_para]], colWidths=[520])
                meal_note_table.setStyle(TableStyle([
                    ('BACKGROUND', (0,0), (0,0), colors.HexColor("#FFFBEB")),
                    ('BOX', (0,0), (0,0), 0.6, colors.HexColor("#FDE68A")),
                    ('LINEAFTER', (0,0), (0,0), 3, colors.HexColor("#F59E0B")),
                    ('TOPPADDING', (0,0), (0,0), 5),
                    ('BOTTOMPADDING', (0,0), (0,0), 5),
                    ('LEFTPADDING', (0,0), (0,0), 8),
                    ('RIGHTPADDING', (0,0), (0,0), 10),
                    ('ALIGN', (0,0), (0,0), 'RIGHT'),
                ]))
                elements.append(meal_note_table)
                elements.append(Spacer(1, 5))

            if not meal.items:
                elements.append(Spacer(1, 10))
                continue

            table_data = [[
                Paragraph(reshape_title_text("توضیحات مربی"), cell_header_style),
                Paragraph(reshape_title_text("مقدار / واحد"), cell_header_style),
                Paragraph(reshape_title_text("نام ماده غذایی"), cell_header_style),
                Paragraph(reshape_title_text("ردیف"), cell_header_style),
            ]]

            for idx, item in enumerate(meal.items, start=1):
                food_name = (item.food.name_fa if item.food else None) or getattr(item, "custom_food_name", None) or "-"
                raw_amt = item.amount
                try:
                    amt_disp = str(int(float(raw_amt))) if float(raw_amt).is_integer() else str(raw_amt)
                except Exception:
                    amt_disp = str(raw_amt)
                unit_disp = (item.unit or (item.food.unit if item.food else "") or "").strip()
                if unit_disp and unit_disp[0].isdigit():
                    if "(" in unit_disp or ")" in unit_disp:
                        qty_html = f"{reshape_text(f'{amt_disp} واحد')}<br/>{reshape_text(unit_disp)}"
                    else:
                        qty_html = reshape_text(f"{amt_disp} واحد ({unit_disp})")
                else:
                    qty_html = reshape_text(f"{amt_disp} {unit_disp}".strip())
                table_data.append([
                    Paragraph(reshape_text(item.notes or "-"), cell_style),
                    Paragraph(qty_html, cell_style),
                    Paragraph(reshape_text(food_name), cell_style),
                    Paragraph(reshape_text(str(idx)), cell_style),
                ])

            t = Table(table_data, colWidths=[180, 120, 180, 40])
            t.setStyle(TableStyle([
                ('BACKGROUND', (0,0), (-1,0), colors.HexColor(accent_hex)),
                ('TEXTCOLOR', (0,0), (-1,0), colors.HexColor(header_text_hex)),
                ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor("#CCCCCC")),
                ('PADDING', (0,0), (-1,-1), 6),
                ('ALIGN', (0,0), (-1,-1), 'CENTER'),
            ]))
            elements.append(t)
            elements.append(Spacer(1, 15))

        doc.build(elements, onFirstPage=PDFGenerator._create_header_footer, onLaterPages=PDFGenerator._create_header_footer)
        try:
            from nemov.utils.logger import log_info
            mem_name = getattr(member, "full_name", str(member))
            log_info(f"ایجاد پی‌دی‌اف برنامه غذایی ورزشکار '{mem_name}' با موفقیت انجام شد: {output_filepath}")
        except Exception:
            pass
        return output_filepath

    @staticmethod
    def generate_financial_pdf(output_filepath: str = None, summary: dict = None, transactions: list = None, filter_info: dict = None, output_path: str = None, **kwargs):
        """
        Generates an official A4 Landscape Financial Statement PDF for Nemov.
        Supports both output_filepath and output_path keyword arguments.
        """
        setup_fonts()
        final_output = output_filepath or output_path or kwargs.get("output_path") or kwargs.get("output_filepath")
        if not final_output:
            raise ValueError("output_filepath is required for generate_financial_pdf")
        output_path = Path(final_output)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        from reportlab.lib.pagesizes import A4, landscape
        doc = SimpleDocTemplate(
            str(output_path),
            pagesize=landscape(A4),
            rightMargin=25,
            leftMargin=25,
            topMargin=35,
            bottomMargin=35
        )

        accent_hex, header_text_hex, title_hex = PDFGenerator._get_pdf_theme_colors()

        styles = getSampleStyleSheet()
        title_style = ParagraphStyle(
            'FinTitle',
            fontName=TITLE_FONT_NAME,
            fontSize=16,
            leading=22,
            alignment=1,  # Center
            textColor=colors.HexColor(title_hex)
        )
        subtitle_style = ParagraphStyle(
            'FinSub',
            fontName=FONT_NAME,
            fontSize=10,
            leading=14,
            alignment=1,
            textColor=colors.HexColor("#555555")
        )
        cell_header_style = ParagraphStyle(
            'FinCellHeader',
            fontName=TITLE_FONT_NAME,
            fontSize=9.5,
            leading=13,
            alignment=1,
            textColor=colors.HexColor(header_text_hex)
        )
        cell_style = ParagraphStyle(
            'FinCell',
            fontName=FONT_NAME,
            fontSize=9.5,
            leading=13,
            alignment=1,
            textColor=colors.HexColor("#222222")
        )

        elements = []

        # 1. Title & Subtitle with Dynamic Club Logo
        from nemov.services.branding_service import BrandingService
        club_name = BrandingService.get_active_club_name()
        logo_path = BrandingService.get_pdf_logo_path()
        header_title = Paragraph(reshape_title_text(f"گزارش تراز و صورت مالی {club_name}"), title_style)
        
        logo_img = None
        if logo_path and os.path.exists(logo_path):
            try:
                from reportlab.platypus import Image as RLImage
                logo_img = RLImage(logo_path, width=48, height=48, kind="proportional")
                logo_img.hAlign = 'LEFT'
            except Exception:
                logo_img = None
                
        if logo_img:
            header_table = Table([[logo_img, header_title]], colWidths=[55, 465])
            header_table.setStyle(TableStyle([
                ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
                ('ALIGN', (0,0), (0,0), 'LEFT'),
                ('ALIGN', (1,0), (1,0), 'CENTER'),
                ('PADDING', (0,0), (-1,-1), 0),
            ]))
            elements.append(header_table)
        else:
            elements.append(header_title)
        elements.append(Spacer(1, 4))

        time_lbl = (filter_info or {}).get("time_label", "کل دوره")
        trainer_lbl = (filter_info or {}).get("trainer_label", "همه مربیان (کل باشگاه)")
        sub_text = f"بازه زمانی: {time_lbl}   |   مربی انتخابی: {trainer_lbl}"
        elements.append(Paragraph(reshape_text(sub_text), subtitle_style))
        elements.append(Spacer(1, 14))

        # 2. Top Summary Stat Cards Table
        tot_inc = summary.get("total_income", 0.0)
        tot_exp = summary.get("total_expense", 0.0)
        profit = summary.get("net_profit", 0.0)
        profit_color = "#16A34A" if profit >= 0 else "#DC2626"
        profit_prefix = "+" if profit > 0 else ""

        summary_box_data = [
            [
                Paragraph(reshape_title_text("سود / تراز خالص"), ParagraphStyle('S1', fontName=TITLE_FONT_NAME, fontSize=11, leading=14, alignment=1, textColor=colors.HexColor(profit_color))),
                Paragraph(reshape_title_text("مجموع هزینه‌ها (مخارج)"), ParagraphStyle('S2', fontName=TITLE_FONT_NAME, fontSize=11, leading=14, alignment=1, textColor=colors.HexColor("#DC2626"))),
                Paragraph(reshape_title_text("مجموع درآمدها (شهریه)"), ParagraphStyle('S3', fontName=TITLE_FONT_NAME, fontSize=11, leading=14, alignment=1, textColor=colors.HexColor("#16A34A"))),
            ],
            [
                Paragraph(reshape_text(f"{profit_prefix}{int(profit):,} تومان"), ParagraphStyle('V1', fontName=FONT_NAME, fontSize=13, leading=16, alignment=1, textColor=colors.HexColor(profit_color))),
                Paragraph(reshape_text(f"{int(tot_exp):,} تومان"), ParagraphStyle('V2', fontName=FONT_NAME, fontSize=13, leading=16, alignment=1, textColor=colors.HexColor("#DC2626"))),
                Paragraph(reshape_text(f"{int(tot_inc):,} تومان"), ParagraphStyle('V3', fontName=FONT_NAME, fontSize=13, leading=16, alignment=1, textColor=colors.HexColor("#16A34A"))),
            ]
        ]
        sum_table = Table(summary_box_data, colWidths=[263, 263, 264])
        sum_table.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,-1), colors.HexColor("#F8F9FA")),
            ('BOX', (0,0), (-1,-1), 1, colors.HexColor("#D1D5DB")),
            ('INNERGRID', (0,0), (-1,-1), 0.5, colors.HexColor("#E5E7EB")),
            ('PADDING', (0,0), (-1,-1), 7),
            ('ALIGN', (0,0), (-1,-1), 'CENTER'),
        ]))
        elements.append(sum_table)
        elements.append(Spacer(1, 16))

        # 3. Transactions Table
        # Columns in RTL (Right-to-Left visually):
        # Index 7: ردیف, Index 6: نوع, Index 5: عنوان / طرف حساب, Index 4: دسته‌بندی, Index 3: تاریخ, Index 2: مبلغ (تومان), Index 1: مربی, Index 0: توضیحات
        table_data = [[
            Paragraph(reshape_title_text("توضیحات"), cell_header_style),
            Paragraph(reshape_title_text("مربی مربوطه"), cell_header_style),
            Paragraph(reshape_title_text("مبلغ (تومان)"), cell_header_style),
            Paragraph(reshape_title_text("تاریخ"), cell_header_style),
            Paragraph(reshape_title_text("دسته‌بندی"), cell_header_style),
            Paragraph(reshape_title_text("عنوان / طرف حساب"), cell_header_style),
            Paragraph(reshape_title_text("نوع"), cell_header_style),
            Paragraph(reshape_title_text("ردیف"), cell_header_style),
        ]]

        for idx, t in enumerate(transactions, start=1):
            is_income = t.get("type") == "income"
            type_str = "درآمد (شهریه)" if is_income else "هزینه باشگاه"
            amount_val = int(t.get("amount", 0))
            amt_prefix = "+" if is_income else "-"
            amt_str = f"{amt_prefix}{amount_val:,}"

            c_bg = colors.HexColor("#FFFFFF") if idx % 2 != 0 else colors.HexColor("#F9FAFB")
            amt_color = colors.HexColor("#16A34A") if is_income else colors.HexColor("#DC2626")

            desc_raw = t.get("description", "-") or "-"
            desc_reshaped = reshape_multiline_text(desc_raw, max_width=145, font_name=FONT_NAME, font_size=8.5)

            row = [
                Paragraph(desc_reshaped, cell_style),
                Paragraph(reshape_text(t.get("trainer_name", "-") or "-"), cell_style),
                Paragraph(reshape_text(amt_str), ParagraphStyle('AmtStyle', fontName=FONT_NAME, fontSize=8.5, leading=11, alignment=1, textColor=amt_color)),
                Paragraph(reshape_text(t.get("date_shamsi", "-") or "-"), cell_style),
                Paragraph(reshape_text(t.get("category", "-") or "-"), cell_style),
                Paragraph(reshape_text(t.get("title", "-") or "-"), cell_style),
                Paragraph(reshape_text(type_str), cell_style),
                Paragraph(reshape_text(str(idx)), cell_style),
            ]
            table_data.append(row)

        if len(transactions) == 0:
            table_data.append([
                Paragraph(reshape_text("هیچ تراکنشی در این بازه زمانی یافت نشد."), cell_style),
                Paragraph("", cell_style), Paragraph("", cell_style), Paragraph("", cell_style),
                Paragraph("", cell_style), Paragraph("", cell_style), Paragraph("", cell_style),
                Paragraph("", cell_style)
            ])
        else:
            tot_amt_str = f"{profit_prefix}{int(profit):,}"
            tot_amt_style = ParagraphStyle(
                'FinTotAmt',
                fontName=FONT_BOLD_NAME,
                fontSize=9.5,
                leading=13,
                alignment=1,
                textColor=colors.HexColor(profit_color)
            )
            tot_lbl_style = ParagraphStyle(
                'FinTotLbl',
                fontName=TITLE_FONT_NAME,
                fontSize=9.5,
                leading=13,
                alignment=1,
                textColor=colors.HexColor("#1E293B")
            )
            table_data.append([
                Paragraph("", cell_style),
                Paragraph("", cell_style),  # مربی مربوطه: خالی (بدون کلمه تومان)
                Paragraph(reshape_text(tot_amt_str), tot_amt_style),
                Paragraph(reshape_title_text("تراز و سود خالص نهایی تراکنش‌های جدول:"), tot_lbl_style),
                Paragraph("", cell_style),
                Paragraph("", cell_style),
                Paragraph("", cell_style),
                Paragraph("", cell_style),
            ])

        tx_table = Table(table_data, colWidths=[155, 95, 95, 75, 105, 150, 80, 35])
        t_styles = [
            ('BACKGROUND', (0,0), (-1,0), colors.HexColor(accent_hex)),
            ('TEXTCOLOR', (0,0), (-1,0), colors.HexColor(header_text_hex)),
            ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor("#D1D5DB")),
            ('PADDING', (0,0), (-1,-1), 5),
            ('ALIGN', (0,0), (-1,-1), 'CENTER'),
            ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
        ]
        if len(transactions) > 0:
            t_styles.extend([
                ('SPAN', (3, -1), (7, -1)),
                ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor("#F1F5F9")),
                ('LINEABOVE', (0, -1), (-1, -1), 1, colors.HexColor("#94A3B8")),
                ('LINEBELOW', (0, -1), (-1, -1), 1.5, colors.HexColor("#64748B")),
            ])
        tx_table.setStyle(TableStyle(t_styles))
        elements.append(tx_table)

        doc.build(elements, onFirstPage=PDFGenerator._create_header_footer, onLaterPages=PDFGenerator._create_header_footer)
        return output_filepath

