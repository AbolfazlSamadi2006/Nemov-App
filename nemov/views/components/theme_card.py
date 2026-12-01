#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Theme Palette Card Widget for Nemov Sports Management Desktop.
Presents a compact visual card showing palette Persian/English names,
4 circular color swatches, active selection indicator, and click signal.
"""

from typing import Dict, Any, List
from PyQt6.QtCore import Qt, pyqtSignal, QRectF, QPointF, QSize
from PyQt6.QtGui import QPainter, QColor, QPen, QPainterPath, QPixmap, QIcon
from PyQt6.QtWidgets import (
    QFrame, QVBoxLayout, QHBoxLayout, QLabel, QWidget, QSizePolicy, QPushButton
)

# 17 Official Palettes Definition
PALETTES_METADATA: List[Dict[str, Any]] = [
    # 12 Dark Themes
    {
        "id": "crimson_fury",
        "name_fa": "قرمز (پیش‌فرض)",
        "name_en": "Crimson",
        "is_dark": True,
        "colors": ["#121212", "#1E1E1E", "#8B0000", "#A91D22"],
        "accent": "#8B0000",
    },
    {
        "id": "royal_gold",
        "name_fa": "طلایی",
        "name_en": "Gold",
        "is_dark": True,
        "colors": ["#14130F", "#23201A", "#D4AF37", "#DFBE5B"],
        "accent": "#D4AF37",
    },
    {
        "id": "neon_pulse",
        "name_fa": "سبز روشن",
        "name_en": "Bright Green",
        "is_dark": True,
        "colors": ["#0F1715", "#1B2B27", "#10B981", "#34D399"],
        "accent": "#10B981",
    },
    {
        "id": "electric_cyan",
        "name_fa": "فیروزه‌ای",
        "name_en": "Cyan",
        "is_dark": True,
        "colors": ["#0E1720", "#1B2E42", "#06B6D4", "#22D3EE"],
        "accent": "#06B6D4",
    },
    {
        "id": "cyber_amethyst",
        "name_fa": "بنفش",
        "name_en": "Purple",
        "is_dark": True,
        "colors": ["#13101C", "#241E36", "#8B5CF6", "#A78BFA"],
        "accent": "#8B5CF6",
    },
    {
        "id": "solar_blaze",
        "name_fa": "نارنجی",
        "name_en": "Orange",
        "is_dark": True,
        "colors": ["#16120E", "#2C221B", "#F97316", "#FB923C"],
        "accent": "#F97316",
    },
    {
        "id": "stealth_silver",
        "name_fa": "طوسی نقره‌ای",
        "name_en": "Silver",
        "is_dark": True,
        "colors": ["#141619", "#262B31", "#94A3B8", "#CBD5E1"],
        "accent": "#94A3B8",
    },
    {
        "id": "arctic_ice",
        "name_fa": "آبی روشن",
        "name_en": "Light Blue",
        "is_dark": True,
        "colors": ["#0C1622", "#192C44", "#38BDF8", "#7DD3FC"],
        "accent": "#38BDF8",
    },
    {
        "id": "magenta_force",
        "name_fa": "صورتی",
        "name_en": "Pink",
        "is_dark": True,
        "colors": ["#180F16", "#301D2C", "#EC4899", "#F472B6"],
        "accent": "#EC4899",
    },
    {
        "id": "bronze_titan",
        "name_fa": "برنزی",
        "name_en": "Bronze",
        "is_dark": True,
        "colors": ["#15120E", "#2B231B", "#CD7F32", "#D98C42"],
        "accent": "#CD7F32",
    },
    {
        "id": "national_pride",
        "name_fa": "سبز پررنگ",
        "name_en": "Dark Green",
        "is_dark": True,
        "colors": ["#0F1713", "#1B2E26", "#15803D", "#DC2626"],
        "accent": "#15803D",
    },
    {
        "id": "oled_obsidian",
        "name_fa": "مشکی خالص",
        "name_en": "Pure Black",
        "is_dark": True,
        "colors": ["#000000", "#141414", "#E11D48", "#F43F5E"],
        "accent": "#E11D48",
    },
    # 10 Light Themes (WCAG AA Verified)
    {
        "id": "olympic_white",
        "name_fa": "سفید آبی",
        "name_en": "White Blue",
        "is_dark": False,
        "colors": ["#F8FAFC", "#FFFFFF", "#2563EB", "#3B82F6"],
        "accent": "#2563EB",
    },
    {
        "id": "clinical_cyan",
        "name_fa": "فیروزه‌ای روشن",
        "name_en": "Light Cyan",
        "is_dark": False,
        "colors": ["#F0FDFA", "#FFFFFF", "#0E7490", "#0891B2"],
        "accent": "#0E7490",
    },
    {
        "id": "fresh_mint",
        "name_fa": "سبز کم‌رنگ",
        "name_en": "Mint Green",
        "is_dark": False,
        "colors": ["#F0FDF4", "#FFFFFF", "#047857", "#059669"],
        "accent": "#047857",
    },
    {
        "id": "champagne_gold",
        "name_fa": "کرم طلایی",
        "name_en": "Champagne Gold",
        "is_dark": False,
        "colors": ["#F8F7F4", "#FFFFFF", "#9A5B00", "#B46900"],
        "accent": "#9A5B00",
    },
    {
        "id": "soft_orchid",
        "name_fa": "یاسی",
        "name_en": "Lavender",
        "is_dark": False,
        "colors": ["#FAF5FF", "#FFFFFF", "#7C3AED", "#8B5CF6"],
        "accent": "#7C3AED",
    },
    {
        "id": "crimson_light",
        "name_fa": "سفید قرمز",
        "name_en": "Light Crimson",
        "is_dark": False,
        "colors": ["#F8FAFC", "#FFFFFF", "#B91C1C", "#DC2626"],
        "accent": "#B91C1C",
    },
    {
        "id": "solar_light",
        "name_fa": "سفید نارنجی",
        "name_en": "Light Orange",
        "is_dark": False,
        "colors": ["#FAF9F7", "#FFFFFF", "#C2410C", "#EA580C"],
        "accent": "#C2410C",
    },
    {
        "id": "rose_light",
        "name_fa": "سفید صورتی",
        "name_en": "Light Rose",
        "is_dark": False,
        "colors": ["#FAF8FA", "#FFFFFF", "#BE185D", "#DB2777"],
        "accent": "#BE185D",
    },
    {
        "id": "slate_light",
        "name_fa": "سفید خاکستری",
        "name_en": "Light Slate",
        "is_dark": False,
        "colors": ["#F8FAFC", "#FFFFFF", "#334155", "#475569"],
        "accent": "#334155",
    },
    {
        "id": "bronze_light",
        "name_fa": "سفید برنزی",
        "name_en": "Light Bronze",
        "is_dark": False,
        "colors": ["#FAF8F5", "#FFFFFF", "#92400E", "#B45309"],
        "accent": "#92400E",
    },
]


class _MiniAppPreviewWidget(QWidget):
    """Paints a crisp miniature RTL Nemov desktop UI preview using the palette's real colors."""

    def __init__(self, theme_id: str, palette_data: Dict[str, Any], parent: QWidget = None):
        super().__init__(parent)
        self.theme_id = theme_id
        self.palette_data = palette_data
        self.setFixedHeight(68)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def _resolve_colors(self) -> Dict[str, str]:
        fallback = self.palette_data.get("colors", ["#121212", "#1E1E1E", "#8B0000", "#A91D22"])
        is_dark = bool(self.palette_data.get("is_dark", True))
        try:
            from nemov.utils.theme_manager import ThemeManager
            pal = ThemeManager.PALETTES.get(self.theme_id)
            if pal is not None:
                return {
                    "bg_base": pal.bg_base,
                    "bg_sidebar": pal.bg_sidebar,
                    "bg_card": pal.bg_card,
                    "primary": pal.primary,
                    "border": pal.border_light if pal.is_dark else pal.border,
                    "text_primary": pal.text_primary,
                    "text_muted": pal.text_muted,
                }
        except Exception:
            pass
        return {
            "bg_base": fallback[0] if len(fallback) > 0 else ("#121212" if is_dark else "#F8FAFC"),
            "bg_sidebar": fallback[0] if len(fallback) > 0 else ("#161616" if is_dark else "#F1F5F9"),
            "bg_card": fallback[1] if len(fallback) > 1 else ("#1E1E1E" if is_dark else "#FFFFFF"),
            "primary": fallback[2] if len(fallback) > 2 else self.palette_data.get("accent", "#8B0000"),
            "border": "#333333" if is_dark else "#CBD5E1",
            "text_primary": "#FFFFFF" if is_dark else "#0F172A",
            "text_muted": "#888888" if is_dark else "#64748B",
        }

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        if w < 20 or h < 20:
            painter.end()
            return

        c = self._resolve_colors()
        bg_base = QColor(c["bg_base"])
        bg_sidebar = QColor(c["bg_sidebar"])
        bg_card = QColor(c["bg_card"])
        primary = QColor(c["primary"])
        border = QColor(c["border"])
        text_primary = QColor(c["text_primary"])
        text_muted = QColor(c["text_muted"])

        outer = QRectF(0.5, 0.5, w - 1.0, h - 1.0)
        clip = QPainterPath()
        clip.addRoundedRect(outer, 7.0, 7.0)
        painter.setClipPath(clip)

        # Base canvas
        painter.fillRect(outer, bg_base)

        # Right-docked RTL miniature sidebar (~27% width)
        sb_w = max(36.0, round(w * 0.27))
        sb_x = w - sb_w
        painter.fillRect(QRectF(sb_x, 0.0, sb_w, h), bg_sidebar)
        painter.setPen(QPen(border, 1.0))
        painter.drawLine(int(sb_x), 0, int(sb_x), int(h))

        # Sidebar logo accent dot + title line + active nav pill + 3 muted nav bars
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(primary)
        painter.drawEllipse(QRectF(w - 14.0, 7.0, 7.0, 7.0))
        title_line = QColor(text_primary)
        title_line.setAlpha(150)
        painter.setBrush(title_line)
        painter.drawRoundedRect(QRectF(sb_x + 6.0, 9.0, max(8.0, sb_w - 23.0), 3.0), 1.5, 1.5)

        # Active nav pill
        painter.setBrush(primary)
        painter.drawRoundedRect(QRectF(sb_x + 5.0, 20.0, sb_w - 10.0, 8.0), 3.0, 3.0)

        # Inactive nav rows
        muted_bar = QColor(text_muted)
        muted_bar.setAlpha(115)
        painter.setBrush(muted_bar)
        for row_y in (33.0, 43.0, 53.0):
            painter.drawRoundedRect(QRectF(sb_x + 8.0, row_y, sb_w - 13.0, 4.0), 2.0, 2.0)

        # Left main content area
        pad = 6.0
        main_w = max(20.0, sb_x - pad * 2)

        # Mini header bar
        hdr_rect = QRectF(pad, 6.0, main_w, 13.0)
        painter.setBrush(bg_card)
        painter.setPen(QPen(border, 0.8))
        painter.drawRoundedRect(hdr_rect, 3.5, 3.5)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(title_line)
        painter.drawRoundedRect(QRectF(pad + main_w - min(38.0, main_w * 0.42) - 4.0, 10.5, min(38.0, main_w * 0.42), 3.5), 1.5, 1.5)
        painter.setBrush(primary)
        painter.drawRoundedRect(QRectF(pad + 4.0, 9.5, 18.0, 5.5), 2.5, 2.5)

        # Two mini KPI/content cards side-by-side
        gap = 5.0
        card_w = (main_w - gap) / 2.0
        card_y = 24.0
        card_h = 25.0
        for i in range(2):
            cx = pad + i * (card_w + gap)
            crect = QRectF(cx, card_y, card_w, card_h)
            painter.setBrush(bg_card)
            painter.setPen(QPen(border, 0.8))
            painter.drawRoundedRect(crect, 4.0, 4.0)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(title_line)
            painter.drawRoundedRect(QRectF(cx + card_w * 0.32, card_y + 6.0, card_w * 0.56, 3.5), 1.5, 1.5)
            painter.setBrush(muted_bar)
            painter.drawRoundedRect(QRectF(cx + card_w * 0.20, card_y + 13.0, card_w * 0.68, 3.0), 1.5, 1.5)

        # Bottom mini CTA button + muted status bar
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(primary)
        painter.drawRoundedRect(QRectF(pad, 54.0, min(32.0, main_w * 0.34), 8.0), 3.5, 3.5)
        painter.setBrush(muted_bar)
        painter.drawRoundedRect(QRectF(pad + main_w * 0.52, 56.5, main_w * 0.46, 3.5), 1.5, 1.5)

        # Crisp outer border stroke
        painter.setClipping(False)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(border, 1.0))
        painter.drawRoundedRect(outer, 7.0, 7.0)
        painter.end()


class ThemePaletteCard(QFrame):
    """Interactive visual card widget representing a single color theme palette."""

    clicked = pyqtSignal(str)
    pair_picker_requested = pyqtSignal(str)

    def __init__(self, palette_data: Dict[str, Any], is_selected: bool = False, parent: QWidget = None):
        super().__init__(parent)
        self.palette_data = palette_data
        self.theme_id = palette_data.get("id", "")
        self.name_fa = palette_data.get("name_fa", "")
        self.name_en = palette_data.get("name_en", "")
        self.colors = palette_data.get("colors", ["#121212", "#1E1E1E", "#8B0000", "#A91D22"])
        self.accent_color = palette_data.get("accent", "#8B0000")
        self.is_dark = palette_data.get("is_dark", True)
        self.is_selected = is_selected
        self.is_logo_matched = False

        from PyQt6.QtWidgets import QSizePolicy
        self.setMinimumSize(190, 140)
        self.setMaximumSize(280, 140)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setObjectName(f"themeCard_{self.theme_id}")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        self._init_ui()
        self._update_appearance()

        # Connect to dynamic ThemeManager signal for live adaptation
        try:
            from nemov.utils.theme_manager import ThemeManager
            ThemeManager.theme_changed.connect(self._on_global_theme_changed)
        except Exception:
            pass

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(4)

        # Header Row: Persian Name + Badge
        header_layout = QHBoxLayout()
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(6)

        self.lbl_title = QLabel(self.name_fa)
        self.lbl_title.setWordWrap(False)

        self.badge_selected = QLabel("✓")
        self.badge_selected.setFixedSize(18, 18)
        self.badge_selected.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge_selected.setVisible(self.is_selected)

        header_layout.addWidget(self.lbl_title, 1)
        header_layout.addWidget(self.badge_selected)
        layout.addLayout(header_layout)

        # Subtitle Row: optional Logo Match pill + English Name + optional Day Pair Picker
        sub_row = QHBoxLayout()
        sub_row.setContentsMargins(0, 0, 0, 0)
        sub_row.setSpacing(4)

        self.lbl_logo_match = QLabel("✨ هماهنگ با لوگوی شما")
        self.lbl_logo_match.setObjectName(f"themeLogoMatch_{self.theme_id}")
        self.lbl_logo_match.setVisible(False)
        sub_row.addWidget(self.lbl_logo_match, 0)

        self.lbl_subtitle = QLabel(self.name_en)
        self.lbl_subtitle.setMinimumWidth(0)
        sub_row.addWidget(self.lbl_subtitle, 1)

        self.btn_pair_picker = None
        if self.is_dark:
            self.btn_pair_picker = QPushButton()
            self.btn_pair_picker.setObjectName(f"themePairBtn_{self.theme_id}")
            self.btn_pair_picker.setFixedSize(20, 18)
            self.btn_pair_picker.setIconSize(QSize(12, 12))
            self.btn_pair_picker.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_pair_picker.setToolTip("انتخاب یا بازنشانی جفت لایت برای دکمه روز/شب")
            self.btn_pair_picker.clicked.connect(lambda: self.pair_picker_requested.emit(self.theme_id))
            sub_row.addWidget(self.btn_pair_picker, 0)

        layout.addLayout(sub_row)

        # Miniature Nemov UI Preview
        self.mini_preview = _MiniAppPreviewWidget(self.theme_id, self.palette_data, self)
        self.mini_preview.setToolTip(f"{self.name_fa} ({self.name_en})")
        layout.addWidget(self.mini_preview)

    @staticmethod
    def _make_mini_sun_icon(color_hex: str, size: int = 12) -> QIcon:
        import math
        dpr = 2
        pm = QPixmap(size * dpr, size * dpr)
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor(color_hex), 1.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        cx = cy = size / 2.0
        painter.drawEllipse(QPointF(cx, cy), size * 0.20, size * 0.20)
        for i in range(8):
            ang = i * (math.pi / 4.0)
            painter.drawLine(
                QPointF(cx + math.cos(ang) * size * 0.31, cy + math.sin(ang) * size * 0.31),
                QPointF(cx + math.cos(ang) * size * 0.43, cy + math.sin(ang) * size * 0.43),
            )
        painter.end()
        return QIcon(pm)

    def _on_global_theme_changed(self, theme_key: str = ""):
        """Slot called whenever the global theme changes to live-adapt card styles."""
        self._update_appearance()

    def refresh_theme(self):
        """Forces refreshing the card appearance based on the active theme."""
        self._update_appearance()

    def _update_appearance(self):
        """Updates frame border, background, typography, and swatches based on active app theme and selection."""
        try:
            from nemov.utils.theme_manager import ThemeManager
            current_palette = ThemeManager.get_current_palette()
            is_app_dark = current_palette.is_dark if current_palette else True
        except Exception:
            is_app_dark = True
            current_palette = None

        obj_name = self.objectName()

        if is_app_dark:
            # ---------------------------------------------------------
            # Active App Theme is DARK: Render Dark Surface Card
            # ---------------------------------------------------------
            if hasattr(self, "lbl_title"):
                self.lbl_title.setStyleSheet("font-size: 11px; font-weight: bold; color: #FFFFFF; background: transparent;")
            if hasattr(self, "lbl_subtitle"):
                self.lbl_subtitle.setStyleSheet("font-size: 10px; color: #8E8E93; font-family: Segoe UI, sans-serif; background: transparent;")
            if getattr(self, "btn_pair_picker", None) is not None:
                self.btn_pair_picker.setIcon(self._make_mini_sun_icon("#FBBF24"))
                self.btn_pair_picker.setStyleSheet("""
                    QPushButton {
                        background-color: rgba(255, 255, 255, 0.08);
                        color: #FBBF24;
                        border: 1px solid rgba(255, 255, 255, 0.16);
                        border-radius: 5px;
                        font-size: 10px;
                        padding: 0px;
                    }
                    QPushButton:hover {
                        background-color: rgba(251, 191, 36, 0.20);
                        border: 1px solid #FBBF24;
                    }
                """)

            if self.is_selected:
                self.setStyleSheet(f"""
                    QFrame#{obj_name} {{
                        background-color: #242428;
                        border: 2px solid {self.accent_color};
                        border-radius: 10px;
                    }}
                """)
                if hasattr(self, "badge_selected"):
                    self.badge_selected.setStyleSheet(f"""
                        QLabel {{
                            background-color: {self.accent_color};
                            color: #FFFFFF;
                            font-family: 'Segoe UI', Arial, sans-serif;
                            font-size: 11px;
                            font-weight: bold;
                            border-radius: 9px;
                        }}
                    """)
                    self.badge_selected.setVisible(True)
            else:
                self.setStyleSheet(f"""
                    QFrame#{obj_name} {{
                        background-color: #18181A;
                        border: 1px solid #38383C;
                        border-radius: 10px;
                    }}
                    QFrame#{obj_name}:hover {{
                        background-color: #222226;
                        border: 1px solid #5A5A60;
                    }}
                """)
                if hasattr(self, "badge_selected"):
                    self.badge_selected.setVisible(False)

            if hasattr(self, "lbl_logo_match"):
                self.lbl_logo_match.setStyleSheet("""
                    QLabel {
                        background-color: rgba(16, 185, 129, 0.16);
                        color: #34D399;
                        border: 1px solid rgba(52, 211, 153, 0.45);
                        border-radius: 6px;
                        padding: 1px 6px;
                        font-size: 9px;
                        font-weight: bold;
                    }
                """)
                self.lbl_logo_match.setVisible(self.is_logo_matched)
            if hasattr(self, "swatch_widgets"):
                for swatch, color_hex in self.swatch_widgets:
                    swatch.setStyleSheet(f"""
                        QLabel {{
                            background-color: {color_hex};
                            border-radius: 11px;
                            border: 1px solid rgba(255, 255, 255, 0.25);
                        }}
                    """)
        else:
            # ---------------------------------------------------------
            # Active App Theme is LIGHT: Render Light Surface Card
            # Harmonized with the active light theme's palette & colors!
            # ---------------------------------------------------------
            card_bg = "#FFFFFF"
            hover_bg = current_palette.bg_base if (current_palette and hasattr(current_palette, "bg_base")) else "#F0FDF4"
            border_color = current_palette.border_light if (current_palette and hasattr(current_palette, "border_light")) else "#CBD5E1"
            title_color = current_palette.text_primary if (current_palette and hasattr(current_palette, "text_primary")) else "#0F172A"
            subtitle_color = current_palette.text_muted if (current_palette and hasattr(current_palette, "text_muted")) else "#64748B"
            app_accent = current_palette.primary if (current_palette and hasattr(current_palette, "primary")) else self.accent_color

            if hasattr(self, "lbl_title"):
                self.lbl_title.setStyleSheet(f"font-size: 11px; font-weight: bold; color: {title_color}; background: transparent;")
            if hasattr(self, "lbl_subtitle"):
                self.lbl_subtitle.setStyleSheet(f"font-size: 10px; color: {subtitle_color}; font-family: Segoe UI, sans-serif; background: transparent;")
            if getattr(self, "btn_pair_picker", None) is not None:
                self.btn_pair_picker.setIcon(self._make_mini_sun_icon(app_accent))
                self.btn_pair_picker.setStyleSheet(f"""
                    QPushButton {{
                        background-color: rgba(0, 0, 0, 0.05);
                        color: {app_accent};
                        border: 1px solid {border_color};
                        border-radius: 5px;
                        font-size: 10px;
                        padding: 0px;
                    }}
                    QPushButton:hover {{
                        background-color: {hover_bg};
                        border: 1px solid {app_accent};
                    }}
                """)

            if self.is_selected:
                self.setStyleSheet(f"""
                    QFrame#{obj_name} {{
                        background-color: {hover_bg};
                        border: 2.5px solid {self.accent_color};
                        border-radius: 10px;
                    }}
                """)
                if hasattr(self, "badge_selected"):
                    self.badge_selected.setStyleSheet(f"""
                        QLabel {{
                            background-color: {self.accent_color};
                            color: #FFFFFF;
                            font-family: 'Segoe UI', Arial, sans-serif;
                            font-size: 11px;
                            font-weight: bold;
                            border-radius: 9px;
                        }}
                    """)
                    self.badge_selected.setVisible(True)
            else:
                self.setStyleSheet(f"""
                    QFrame#{obj_name} {{
                        background-color: {card_bg};
                        border: 1px solid {border_color};
                        border-radius: 10px;
                    }}
                    QFrame#{obj_name}:hover {{
                        background-color: {hover_bg};
                        border: 1.5px solid {app_accent};
                    }}
                """)
                if hasattr(self, "badge_selected"):
                    self.badge_selected.setVisible(False)

            # Swatch outlines for light mode: crisp subtle border so light colors pop
            if hasattr(self, "swatch_widgets"):
                for swatch, color_hex in self.swatch_widgets:
                    swatch.setStyleSheet(f"""
                        QLabel {{
                            background-color: {color_hex};
                            border-radius: 11px;
                            border: 1px solid rgba(0, 0, 0, 0.18);
                        }}
                    """)

            if hasattr(self, "lbl_logo_match"):
                self.lbl_logo_match.setStyleSheet("""
                    QLabel {
                        background-color: #ECFDF5;
                        color: #047857;
                        border: 1px solid #6EE7B7;
                        border-radius: 6px;
                        padding: 1px 6px;
                        font-size: 9px;
                        font-weight: bold;
                    }
                """)
                self.lbl_logo_match.setVisible(self.is_logo_matched)

    def set_selected(self, selected: bool):
        """Sets the selected state and refreshes appearance."""
        self.is_selected = selected
        self._update_appearance()

    def set_logo_match(self, matched: bool):
        """Marks whether this card matches the uploaded custom club logo's dominant color."""
        self.is_logo_matched = bool(matched)
        if hasattr(self, "lbl_logo_match"):
            self.lbl_logo_match.setVisible(self.is_logo_matched)
        self._update_appearance()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.theme_id)
        super().mousePressEvent(event)
