import math
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image
from PyQt6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QVariantAnimation
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QWidget

from nemov.utils.theme_manager import ThemeManager


_PERSIAN_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def _to_fa(val: object) -> str:
    return str(val).translate(_PERSIAN_DIGITS)


def _resolve_anatomy_dir() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        meipass_dir = Path(sys._MEIPASS) / "resources" / "images" / "anatomy"
        if meipass_dir.exists():
            return meipass_dir
    try:
        import config
        cfg_dir = Path(config.BASE_DIR) / "resources" / "images" / "anatomy"
        if cfg_dir.exists():
            return cfg_dir
    except Exception:
        pass
    return Path(__file__).resolve().parents[3] / "resources" / "images" / "anatomy"


_PIXMAP_CACHE: Dict[Tuple[str, str], QPixmap] = {}


def _load_anatomy_pixmap(filename: str, clip_side: str = "both") -> QPixmap:
    """
    Loads a .webp anatomy layer via Pillow -> RGBA QImage -> QPixmap with in-memory caching.
    clip_side: 'both' | 'left_half' | 'right_half' (viewer-space half relative to horizontal midpoint).
    """
    key = (filename, clip_side)
    cached = _PIXMAP_CACHE.get(key)
    if cached is not None and not cached.isNull():
        return cached

    path = _resolve_anatomy_dir() / filename
    if not path.exists():
        return QPixmap()

    try:
        with Image.open(path) as im:
            rgba = im.convert("RGBA")
            w, h = rgba.size
            if clip_side in ("left_half", "right_half"):
                half_x = w // 2
                # Zero out alpha on the opposite half cleanly
                alpha = rgba.getchannel("A")
                mask = Image.new("L", (w, h), 0)
                if clip_side == "left_half":
                    mask.paste(alpha.crop((0, 0, half_x, h)), (0, 0))
                else:
                    mask.paste(alpha.crop((half_x, 0, w, h)), (half_x, 0))
                rgba.putalpha(mask)

            raw = rgba.tobytes("raw", "RGBA")
            qimg = QImage(raw, w, h, w * 4, QImage.Format.Format_RGBA8888).copy()
            pm = QPixmap.fromImage(qimg)
            _PIXMAP_CACHE[key] = pm
            return pm
    except Exception:
        return QPixmap()


# Region definitions:
# view: 'front' | 'back'
# layers: tuple of .webp overlay filenames
# clip: 'both' | 'left_half' | 'right_half' (viewer space!)
# Anatomical convention:
#   - FRONT (person facing viewer): viewer's LEFT is anatomical RIGHT; viewer's RIGHT is anatomical LEFT.
#   - BACK  (person facing away):  viewer's LEFT is anatomical LEFT;  viewer's RIGHT is anatomical RIGHT.
# tape: (x1_norm, x2_norm, y_norm) normalized to rendered body rect (0..1)
ANATOMY_REGIONS: Dict[str, Dict] = {
    # --- Central torso & neck ---
    "neck": {
        "view": "front",
        "layers": ("front_neck.webp",),
        "clip": "both",
        "label": "دور گردن",
        "tape": (0.43, 0.57, 0.165),
    },
    "chest": {
        "view": "front",
        "layers": ("front_chest.webp",),
        "clip": "both",
        "label": "دور سینه",
        "tape": (0.31, 0.69, 0.275),
    },
    "abdomen": {
        "view": "front",
        "layers": ("front_rectus_abdominis.webp", "front_oliques.webp"),
        "clip": "both",
        "label": "دور شکم",
        "tape": (0.36, 0.64, 0.395),
    },
    "waist": {
        "view": "front",
        "layers": ("front_oliques.webp", "front_rectus_abdominis.webp"),
        "clip": "both",
        "label": "دور کمر",
        "tape": (0.35, 0.65, 0.435),
    },
    "hip": {
        "view": "back",
        "layers": ("back_gluteus_maximus.webp",),
        "clip": "both",
        "label": "دور لگن",
        "tape": (0.31, 0.69, 0.495),
    },
    # --- Bilateral pairs (5 pairs = 10 regions) ---
    "right_shoulder": {
        "view": "front",
        "layers": ("front_deltoid_anterior.webp", "front_deltoid_lateral.webp"),
        "clip": "left_half",
        "label": "سرشانه راست",
        "tape": (0.19, 0.35, 0.225),
    },
    "left_shoulder": {
        "view": "front",
        "layers": ("front_deltoid_anterior.webp", "front_deltoid_lateral.webp"),
        "clip": "right_half",
        "label": "سرشانه چپ",
        "tape": (0.65, 0.81, 0.225),
    },
    "right_arm": {
        "view": "front",
        "layers": ("front_biceps.webp",),
        "clip": "left_half",
        "label": "بازوی راست",
        "tape": (0.16, 0.31, 0.315),
    },
    "left_arm": {
        "view": "front",
        "layers": ("front_biceps.webp",),
        "clip": "right_half",
        "label": "بازوی چپ",
        "tape": (0.69, 0.84, 0.315),
    },
    "right_forearm": {
        "view": "front",
        "layers": ("front_brachioradialis.webp",),
        "clip": "left_half",
        "label": "ساعد راست",
        "tape": (0.10, 0.24, 0.415),
    },
    "left_forearm": {
        "view": "front",
        "layers": ("front_brachioradialis.webp",),
        "clip": "right_half",
        "label": "ساعد چپ",
        "tape": (0.76, 0.90, 0.415),
    },
    "right_thigh": {
        "view": "front",
        "layers": ("front_quadriceps.webp",),
        "clip": "left_half",
        "label": "ران راست",
        "tape": (0.29, 0.49, 0.595),
    },
    "left_thigh": {
        "view": "front",
        "layers": ("front_quadriceps.webp",),
        "clip": "right_half",
        "label": "ران چپ",
        "tape": (0.51, 0.71, 0.595),
    },
    "right_calf": {
        "view": "back",
        "layers": ("back_gastrocnemius.webp", "back_soleus.webp"),
        "clip": "right_half",
        "label": "ساق پای راست",
        "tape": (0.53, 0.70, 0.755),
    },
    "left_calf": {
        "view": "back",
        "layers": ("back_gastrocnemius.webp", "back_soleus.webp"),
        "clip": "left_half",
        "label": "ساق پای چپ",
        "tape": (0.30, 0.47, 0.755),
    },
}


class BodyAnatomyWidget(QWidget):
    """
    Interactive layered anatomical viewer with smooth 180° horizontal flip animation
    (front <-> back), unilateral left/right clipping, fade-in muscle highlight,
    glowing amber dashed tape line, and pure-Persian floating measurement pill.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setMinimumSize(230, 390)

        self._palette = ThemeManager.get_current_palette()
        self._current_view: str = "front"
        self._target_view: str = "front"
        self._active_region: str = "right_arm"
        self._active_value_cm: Optional[float] = None
        self._flip_progress: float = 1.0
        self._flip_start_view: str = "front"
        self._highlight_opacity: float = 1.0

        # Smooth 180° horizontal flip animation (320ms InOutCubic)
        self._flip_anim = QVariantAnimation(self)
        self._flip_anim.setDuration(320)
        self._flip_anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._flip_anim.setStartValue(0.0)
        self._flip_anim.setEndValue(1.0)
        self._flip_anim.valueChanged.connect(self._on_flip_tick)
        self._flip_anim.finished.connect(self._on_flip_finished)

        # Smooth 160ms highlight fade-in animation
        self._hl_anim = QVariantAnimation(self)
        self._hl_anim.setDuration(160)
        self._hl_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._hl_anim.setStartValue(0.0)
        self._hl_anim.setEndValue(1.0)
        self._hl_anim.valueChanged.connect(self._on_hl_tick)

    @property
    def current_view(self) -> str:
        return self._target_view

    @property
    def active_region(self) -> str:
        return self._active_region

    @property
    def flip_progress(self) -> float:
        return self._flip_progress

    def apply_theme(self, palette=None):
        self._palette = palette or ThemeManager.get_current_palette()
        self.update()

    def set_view(self, view: str, animate: bool = True):
        target = "back" if str(view or "").lower() == "back" else "front"
        if target == self._target_view and self._current_view == target and self._flip_progress >= 1.0:
            return
        self._flip_start_view = self._current_view
        self._target_view = target
        self._flip_anim.stop()
        if not animate:
            self._current_view = target
            self._flip_progress = 1.0
            self.update()
            return
        self._flip_progress = 0.0
        self._flip_anim.start()

    def set_active_region(
        self,
        region_key: str,
        value_cm: Optional[float] = None,
        animate: bool = True,
    ):
        key = str(region_key or "").strip().lower()
        if key not in ANATOMY_REGIONS:
            return
        info = ANATOMY_REGIONS[key]
        changed_region = key != self._active_region
        self._active_region = key
        self._active_value_cm = value_cm

        needed_view = info["view"]
        if not animate:
            self._flip_anim.stop()
            self._current_view = needed_view
            self._target_view = needed_view
            self._flip_progress = 1.0
        elif needed_view != self._target_view:
            self.set_view(needed_view, animate=True)

        if animate and changed_region:
            self._hl_anim.stop()
            self._highlight_opacity = 0.0
            self._hl_anim.start()
        else:
            self._hl_anim.stop()
            self._highlight_opacity = 1.0
        self.update()

    def _on_flip_tick(self, value):
        try:
            t = float(value)
        except (TypeError, ValueError):
            return
        self._flip_progress = t
        if t < 0.5:
            self._current_view = self._flip_start_view
        else:
            self._current_view = self._target_view
        self.update()

    def _on_flip_finished(self):
        self._current_view = self._target_view
        self._flip_progress = 1.0
        self.update()

    def _on_hl_tick(self, value):
        try:
            self._highlight_opacity = max(0.0, min(1.0, float(value)))
        except (TypeError, ValueError):
            self._highlight_opacity = 1.0
        self.update()

    def _compute_body_rect(self) -> QRectF:
        w, h = float(self.width()), float(self.height())
        top_pad = 12.0
        bottom_pad = 46.0
        avail_w = max(80.0, w - 24.0)
        avail_h = max(120.0, h - top_pad - bottom_pad)
        # Aspect ratio matches source webp (301 x 738)
        aspect = 301.0 / 738.0
        if avail_w / avail_h > aspect:
            draw_h = avail_h
            draw_w = draw_h * aspect
        else:
            draw_w = avail_w
            draw_h = draw_w / aspect
        return QRectF((w - draw_w) / 2.0, top_pad + (avail_h - draw_h) / 2.0, draw_w, draw_h)

    def paintEvent(self, event):
        pal = self._palette or ThemeManager.get_current_palette()
        is_dark = bool(pal.is_dark)

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        w, h = float(self.width()), float(self.height())

        # Card surface background
        bg_col = QColor(pal.bg_surface if is_dark else "#F8FAFC")
        bd_col = QColor(pal.border if is_dark else "#CBD5E1")
        p.setBrush(bg_col)
        p.setPen(QPen(bd_col, 1.0))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), 12.0, 12.0)

        # Subtle horizontal measurement gridlines behind body
        grid_col = QColor(255, 255, 255, 13) if is_dark else QColor(15, 23, 42, 14)
        p.setPen(QPen(grid_col, 1.0))
        step = max(24, int(h / 14))
        for gy in range(18, int(h - 46), step):
            p.drawLine(14, gy, int(w - 14), gy)

        # Horizontal flip scale transform around center vertical axis
        if self._flip_progress < 1.0:
            cos_val = abs(math.cos(math.pi * self._flip_progress))
            sx = max(0.03, cos_val)
        else:
            sx = 1.0

        body_rect = self._compute_body_rect()
        cx = body_rect.center().x()

        p.save()
        p.translate(cx, 0.0)
        p.scale(sx, 1.0)
        p.translate(-cx, 0.0)

        # Base silhouette layer
        base_file = "front_grey_body.webp" if self._current_view == "front" else "back_grey_body.webp"
        base_pm = _load_anatomy_pixmap(base_file, "both")
        if not base_pm.isNull():
            p.drawPixmap(body_rect, base_pm, QRectF(0, 0, base_pm.width(), base_pm.height()))

        # Highlight overlay when region belongs to current view (clean layered anatomy, no tape marker)
        info = ANATOMY_REGIONS.get(self._active_region)
        if info and info["view"] == self._current_view:
            p.save()
            p.setOpacity(self._highlight_opacity)
            clip_side = info.get("clip", "both")
            for layer_file in info.get("layers", ()):
                ov_pm = _load_anatomy_pixmap(layer_file, clip_side)
                if not ov_pm.isNull():
                    p.drawPixmap(body_rect, ov_pm, QRectF(0, 0, ov_pm.width(), ov_pm.height()))
            p.restore()

        p.restore()

        # Subtle depth dimming mid-flip
        if self._flip_progress < 1.0:
            shade_alpha = int(round((1.0 - sx) * 55))
            if shade_alpha > 0:
                p.setBrush(QColor(0, 0, 0, shade_alpha))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), 12.0, 12.0)

        # Floating pure-Persian measurement pill at bottom
        if info:
            lbl_name = info["label"]
            if self._active_value_cm is not None and self._active_value_cm > 0:
                val_str = f"{self._active_value_cm:.1f}".rstrip("0").rstrip(".")
                pill_text = f"{lbl_name}: {_to_fa(val_str)} سانتی‌متر"
            else:
                pill_text = f"{lbl_name}: ثبت نشده"

            pill_font = QFont("Vazirmatn")
            pill_font.setPixelSize(11)
            pill_font.setBold(True)
            p.setFont(pill_font)
            fm = QFontMetrics(pill_font)
            tw = fm.horizontalAdvance(pill_text)
            pill_w = min(w - 20.0, max(150.0, tw + 28.0))
            pill_h = 28.0
            pill_rect = QRectF((w - pill_w) / 2.0, h - pill_h - 10.0, pill_w, pill_h)

            pill_bg = QColor(245, 158, 11, 36 if is_dark else 26)
            pill_bd = QColor("#F59E0B" if is_dark else "#D97706")
            pill_fg = QColor("#FCD34D" if is_dark else "#B45309")
            p.setBrush(pill_bg)
            p.setPen(QPen(pill_bd, 1.3))
            p.drawRoundedRect(pill_rect, pill_h / 2.0, pill_h / 2.0)
            p.setPen(pill_fg)
            p.drawText(pill_rect, int(Qt.AlignmentFlag.AlignCenter), pill_text)

        p.end()
