import os
import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QColor, QEnterEvent, QFont, QFontDatabase
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (
    QApplication,
    QGraphicsDropShadowEffect,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from nemov.auth.authentication import CurrentUser
from nemov.utils.button_effects import AppButtonEffectsFilter, install_app_button_effects
from nemov.utils.theme_manager import ThemeManager
from nemov.views.components.undo_redo_rocker import ThemedAddButton, UndoRedoRockerWidget

QA_DIR = Path(
    r"C:\Users\user\.gemini\antigravity\brain\38286b00-c4a5-4e2e-b521-f8e3e469d089"
)


def _rel_lum(hex_col: str) -> float:
    c = QColor(hex_col)

    def _lin(v: float) -> float:
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    return 0.2126 * _lin(c.redF()) + 0.7152 * _lin(c.greenF()) + 0.0722 * _lin(c.blueF())


def _contrast_ratio(hex1: str, hex2: str) -> float:
    l1, l2 = _rel_lum(hex1), _rel_lum(hex2)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


class TestAppWideButtonEffects(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        for fp in (
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Regular.ttf",
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Bold.ttf",
        ):
            if fp.exists():
                QFontDatabase.addApplicationFont(str(fp))
        cls.app.setFont(QFont("Vazirmatn", 11))

    def setUp(self):
        self._widgets = []
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.app.processEvents()

    def tearDown(self):
        for w in reversed(self._widgets):
            try:
                w.close()
                w.deleteLater()
            except Exception:
                pass
        self._widgets = []
        self.app.processEvents()
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.app.processEvents()

    def test_01_all_22_themes_qss_compile_and_button_contrast(self):
        self.assertEqual(len(ThemeManager.PALETTES), 22)
        for key, pal in ThemeManager.PALETTES.items():
            qss = ThemeManager.generate_qss(key)
            # Zero uninterpolated Python format placeholders (note QSS uses single braces after interpolation)
            self.assertNotIn("{palette", qss, f"Unresolved token in {key}")
            self.assertIn("QPushButton#primary_button:hover", qss)
            self.assertIn("QPushButton#danger_button:hover", qss)
            self.assertIn("QPushButton#chip_button:hover", qss)

            # Extract primary_button normal & hover stops + color
            m_pri = re.search(
                r"QPushButton#primary_button\s*\{\s*background:\s*qlineargradient\([^;]*stop:0\s+(#[0-9A-Fa-f]{6}),\s*stop:1\s+(#[0-9A-Fa-f]{6})\);\s*color:\s*(#[0-9A-Fa-f]{6});",
                qss,
            )
            self.assertIsNotNone(m_pri, f"Missing primary gradient in {key}")
            p_top, p_bot, p_fg = m_pri.groups()
            self.assertGreaterEqual(_contrast_ratio(p_top, p_fg), 4.0, f"Low primary top contrast in {key}")
            self.assertGreaterEqual(_contrast_ratio(p_bot, p_fg), 4.0, f"Low primary bot contrast in {key}")

            # Danger button normal & hover contrast
            r_bg, r_fg, _r_bd, _ = ThemeManager.get_tone_colors("rose", pal)
            self.assertGreaterEqual(_contrast_ratio(r_bg, r_fg), 4.5, f"Low danger rest contrast in {key}")
            self.assertGreaterEqual(_contrast_ratio("#DC2626", "#FFFFFF"), 4.8)

            # Secondary & Back button contrast
            self.assertGreaterEqual(
                _contrast_ratio(pal.btn_sec_bg, pal.btn_sec_text), 4.5, f"Low secondary contrast in {key}"
            )
            self.assertGreaterEqual(
                _contrast_ratio(pal.btn_sec_hover, pal.text_primary), 4.5, f"Low secondary hover contrast in {key}"
            )

            # ThemedAddButton contrast on live theme apply
            ThemeManager.apply_theme(key, self.app, animate=False)
            add_btn = ThemedAddButton("افزودن", height=38)
            self._widgets.append(add_btn)
            m_add = re.search(r"stop:0\s+(#[0-9A-Fa-f]{6}).*?color:\s*(#[0-9A-Fa-f]{6});", add_btn.styleSheet(), re.S)
            self.assertIsNotNone(m_add)
            self.assertGreaterEqual(_contrast_ratio(m_add.group(1), m_add.group(2)), 4.0, f"Low add contrast in {key}")
            add_btn.close()

    def test_02_themed_add_shimmer_and_global_hover_glow_filter(self):
        install_app_button_effects(self.app)

        host = QWidget()
        self._widgets.append(host)
        lay = QHBoxLayout(host)

        btn_pri = QPushButton("ثبت تغییرات")
        btn_pri.setObjectName("primary_button")
        btn_pri.setFixedSize(140, 38)

        btn_dng = QPushButton("حذف")
        btn_dng.setObjectName("danger_button")
        btn_dng.setFixedSize(110, 38)

        btn_add = ThemedAddButton("افزودن حرکت", height=38)
        btn_add.setFixedWidth(140)

        tbl = QTableWidget(1, 1)
        tbl_btn = QPushButton("حذف ردیف")
        tbl_btn.setObjectName("danger_button")
        tbl_btn.setFixedSize(90, 32)
        tbl.setCellWidget(0, 0, tbl_btn)

        lay.addWidget(btn_pri)
        lay.addWidget(btn_dng)
        lay.addWidget(btn_add)
        lay.addWidget(tbl)
        host.show()
        self.app.processEvents()

        # Enter/Leave on standalone primary_button activates then disables glow effect
        enter_ev = QEnterEvent(QPointF(10, 10), QPointF(10, 10), QPointF(10, 10))
        QApplication.sendEvent(btn_pri, enter_ev)
        eff_p = btn_pri.graphicsEffect()
        self.assertIsInstance(eff_p, QGraphicsDropShadowEffect)
        self.assertTrue(eff_p.isEnabled())

        QApplication.sendEvent(btn_pri, QEvent(QEvent.Type.Leave))
        self.assertFalse(eff_p.isEnabled())

        # Danger button gets red hover glow
        QApplication.sendEvent(btn_dng, QEnterEvent(QPointF(10, 10), QPointF(10, 10), QPointF(10, 10)))
        eff_d = btn_dng.graphicsEffect()
        self.assertIsInstance(eff_d, QGraphicsDropShadowEffect)
        self.assertTrue(eff_d.isEnabled())
        self.assertEqual(eff_d.color().red(), 239)

        # Table cell button is skipped to keep scrolling fast
        QApplication.sendEvent(tbl_btn, QEnterEvent(QPointF(10, 10), QPointF(10, 10), QPointF(10, 10)))
        self.assertIsNone(tbl_btn.graphicsEffect())

        # ThemedAddButton shimmer animation runs on enterEvent
        QApplication.sendEvent(btn_add, QEnterEvent(QPointF(10, 10), QPointF(10, 10), QPointF(10, 10)))
        QTest.qWait(140)
        self.assertGreater(btn_add.shine_pos, -0.35)
        host.close()

    def test_03_member_form_duration_chips_contrast_and_visual_qa_four_themes(self):
        from nemov.views.member_form_dialog import MemberFormDialog

        QA_DIR.mkdir(parents=True, exist_ok=True)
        coach = SimpleNamespace(
            id=1, username="c1", full_name="مربی", display_name="مربی", phone="09120001122", role="admin", is_admin=True
        )
        with (
            patch.object(CurrentUser, "get", return_value=coach),
            patch("nemov.services.branding_service.BrandingService.get_active_club_name", return_value="نمو"),
        ):
            dlg = MemberFormDialog()
            self._widgets.append(dlg)
            dlg.show()
            dlg._select_duration_months(3)
            self.app.processEvents()
            self.assertTrue(dlg.btn_dur_3m.property("selected_duration"))
            self.assertIn("border-radius: 14px", dlg.btn_dur_3m.styleSheet())
            ThemeManager.apply_theme("royal_gold", self.app, animate=False)
            dlg._update_duration_pills_style()
            self.assertIn("#0F172A", dlg.btn_dur_3m.styleSheet())
            dlg.close()

        # Render full button showcase in 4 distinct themes (Dark Red, Dark Gold, Light Blue, Light Mint)
        qa_themes = [
            ("crimson_fury", "qa_all_buttons_crimson_dark.png"),
            ("royal_gold", "qa_all_buttons_gold_dark.png"),
            ("olympic_white", "qa_all_buttons_olympic_light.png"),
            ("fresh_mint", "qa_all_buttons_mint_light.png"),
        ]
        panel = QWidget()
        self._widgets.append(panel)
        panel.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        panel.setFixedSize(760, 190)
        v = QVBoxLayout(panel)
        v.setContentsMargins(18, 16, 18, 16)
        v.setSpacing(14)

        lbl_head = QLabel("بررسی هماهنگی دکمه‌ها با تم فعال")
        lbl_head.setObjectName("h2")
        v.addWidget(lbl_head)

        row1 = QHBoxLayout()
        row1.setSpacing(10)
        b_back = QPushButton("⬅️ بازگشت به صفحه قبل")
        b_back.setObjectName("back_button")
        b_sec = QPushButton("💾 ذخیره الگو")
        b_sec.setObjectName("secondary_button")
        b_add = ThemedAddButton("افزودن حرکت", height=38)
        b_pri = QPushButton("✅ تخصیص و صدور برنامه")
        b_pri.setObjectName("primary_button")
        for b in (b_back, b_sec, b_add, b_pri):
            b.setFixedHeight(38)
            row1.addWidget(b)
        v.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(10)
        rocker = UndoRedoRockerWidget(height=38, width=160)
        rocker.undo_proxy.setEnabled(True)
        b_chip_sel = QPushButton("۳ ماهه")
        b_chip_sel.setObjectName("chip_button")
        b_chip_sel.setProperty("selected", True)
        b_chip_unsel = QPushButton("۶ ماهه")
        b_chip_unsel.setObjectName("chip_button")
        b_dng = QPushButton("🗑️ حذف مورد")
        b_dng.setObjectName("danger_button")
        for b in (rocker, b_chip_sel, b_chip_unsel, b_dng):
            b.setFixedHeight(38)
            row2.addWidget(b)
        row2.addStretch(1)
        v.addLayout(row2)

        panel.show()
        for tkey, fname in qa_themes:
            ThemeManager.apply_theme(tkey, self.app, animate=False)
            self.app.processEvents()
            panel.grab().save(str(QA_DIR / fname))
        panel.close()

    def test_05_rtl_button_text_and_emoji_do_not_flip_on_hover_glow(self):
        app_src = (PROJECT_ROOT / "nemov" / "app.py").read_text(encoding="utf-8")
        self.assertIn("self.app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)", app_src)

        flt = install_app_button_effects(self.app)
        self.assertIsNotNone(flt)
        self.assertEqual(self.app.layoutDirection(), Qt.LayoutDirection.RightToLeft)

        host = QWidget()
        self._widgets.append(host)
        host.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        lay = QVBoxLayout(host)

        # Mismatched button direction must be skipped defensively by _is_eligible
        btn_ltr = QPushButton("⚡ تست جهت")
        btn_ltr.setObjectName("primary_button")
        btn_ltr.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        btn_ltr.setFixedSize(220, 42)
        lay.addWidget(btn_ltr)

        sample_labels = [
            "⚡ شارژ بسته پیامکی",
            "📄 گزارش PDF",
            "🚪  خروج",
            "📊  داشبورد",
            "📝 برنامه تمرینی",
        ]
        pairs = []
        for label in sample_labels:
            row = QHBoxLayout()
            b_ref = QPushButton(label)
            b_ref.setObjectName("primary_button")
            b_ref.setFixedSize(240, 42)
            eff_ref = QGraphicsDropShadowEffect(b_ref)
            eff_ref.setProperty("_nemov_btn_glow", True)
            eff_ref.setBlurRadius(14.0)
            eff_ref.setOffset(0.0, 2.0)
            eff_ref.setEnabled(False)
            b_ref.setGraphicsEffect(eff_ref)

            b_glow = QPushButton(label)
            b_glow.setObjectName("primary_button")
            b_glow.setFixedSize(240, 42)
            row.addWidget(b_ref)
            row.addWidget(b_glow)
            lay.addLayout(row)
            pairs.append((label, b_ref, b_glow))

        host.show()
        self.app.processEvents()

        self.assertFalse(flt._is_eligible(btn_ltr))
        QApplication.sendEvent(btn_ltr, QEnterEvent(QPointF(10, 10), QPointF(10, 10), QPointF(10, 10)))
        self.assertIsNone(btn_ltr.graphicsEffect())

        for label, b_ref, b_glow in pairs:
            self.assertTrue(flt._is_eligible(b_glow), f"{label} should be eligible under RTL")
            QApplication.sendEvent(b_glow, QEnterEvent(QPointF(10, 10), QPointF(10, 10), QPointF(10, 10)))
            self.app.processEvents()
            eff = b_glow.graphicsEffect()
            self.assertIsNotNone(eff, f"Glow effect missing on {label}")
            self.assertTrue(eff.isEnabled(), f"Glow effect not enabled on {label}")

            # Grab interior region (excluding 6px outer border/shadow edge) to verify zero BiDi horizontal flip
            img_ref = b_ref.grab().toImage().copy(12, 8, b_ref.width() - 24, b_ref.height() - 16)
            img_glow = b_glow.grab().toImage().copy(12, 8, b_glow.width() - 24, b_glow.height() - 16)
            self.assertEqual(img_ref.size(), img_glow.size())

            diff_pixels = 0
            w, h = img_ref.width(), img_ref.height()
            for y in range(h):
                for x in range(w):
                    c1 = img_ref.pixelColor(x, y)
                    c2 = img_glow.pixelColor(x, y)
                    if (
                        abs(c1.red() - c2.red()) > 6
                        or abs(c1.green() - c2.green()) > 6
                        or abs(c1.blue() - c2.blue()) > 6
                    ):
                        diff_pixels += 1
            diff_ratio = diff_pixels / float(max(1, w * h))
            self.assertLess(
                diff_ratio,
                0.01,
                f"Interior BiDi layout shifted/flipped on hover glow for '{label}' (diff={diff_ratio:.4f})",
            )

            QApplication.sendEvent(b_glow, QEvent(QEvent.Type.Leave))
            self.assertFalse(eff.isEnabled())

        host.close()

    def test_06_sidebar_nav_and_chip_start_from_right_edge_under_rtl(self):
        from nemov.views.components.sidebar import Sidebar

        self.app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        sb = Sidebar()
        self._widgets.append(sb)
        sb.setFixedSize(230, 760)
        sb.show()
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        sb._apply_theme_style()
        self.app.processEvents()

        # Under QApplication RightToLeft, QSS logical-start (`left`) aligns buttons to visual right edge
        self.assertIn("text-align: left;", sb.styleSheet())
        self.assertIn("text-align: left;", sb.btn_sub_status.styleSheet())

        # Verify nav button ("📊  داشبورد") bright pixels are concentrated in the RIGHT half
        btn_dash = sb.buttons["dashboard"]
        img = btn_dash.grab().toImage()
        w, h = img.width(), img.height()
        weighted_x_sum = 0.0
        bright_count = 0
        for y in range(4, h - 4):
            for x in range(6, w - 6):
                c = img.pixelColor(x, y)
                # Text/icon is significantly brighter than deep crimson background
                if (c.red() + c.green() + c.blue()) > 420:
                    weighted_x_sum += x
                    bright_count += 1
        self.assertGreater(bright_count, 20)
        mean_x = weighted_x_sum / bright_count
        self.assertGreater(
            mean_x,
            w * 0.55,
            f"Expected sidebar dashboard label in right half (mean_x={mean_x:.1f}, width={w})",
        )

        # Collapsed mode still centers icons
        sb._visual_collapsed = True
        sb._apply_theme_style()
        self.assertIn("text-align: center;", sb.styleSheet())
        sb.close()

    def test_07_buttons_inside_ancestor_graphics_effect_do_not_vanish_on_hover(self):
        flt = install_app_button_effects(self.app)
        self.assertIsNotNone(flt)

        host = QWidget()
        self._widgets.append(host)
        host.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        host.setStyleSheet("background-color: #121212;")

        inner = QWidget(host)
        opacity_eff = QGraphicsOpacityEffect(inner)
        opacity_eff.setOpacity(1.0)
        inner.setGraphicsEffect(opacity_eff)

        row = QHBoxLayout(inner)
        row.setContentsMargins(10, 10, 10, 10)
        row.setSpacing(8)
        btns = {}
        for label, bg in (("+300", "#064E3B"), ("+500", "#064E3B"), ("-300", "#450A0A"), ("-500", "#450A0A")):
            b = QPushButton(label)
            b.setFixedSize(40, 28)
            b.setStyleSheet(
                f"QPushButton {{ background-color: {bg}; color: #FFFFFF; border: 1px solid #10B981; border-radius: 4px; padding: 0px; }}"
            )
            row.addWidget(b)
            btns[label] = b

        host_lay = QVBoxLayout(host)
        host_lay.addWidget(inner)
        host.resize(240, 64)
        host.show()
        self.app.processEvents()

        for label, b in btns.items():
            self.assertFalse(flt._is_eligible(b), f"{label} inside ancestor graphicsEffect must be skipped")
            QApplication.sendEvent(b, QEnterEvent(QPointF(10, 10), QPointF(10, 10), QPointF(10, 10)))
            self.app.processEvents()
            self.assertIsNone(b.graphicsEffect(), f"Nested graphicsEffect must not attach to {label}")

        # Verify +500 button remains visibly rendered (non-background pixels inside its rect)
        b_p500 = btns["+500"]
        pos = b_p500.mapTo(host, QPointF(0, 0).toPoint())
        img = host.grab().toImage().copy(pos.x() + 2, pos.y() + 2, b_p500.width() - 4, b_p500.height() - 4)
        visible_pixels = 0
        for y in range(img.height()):
            for x in range(img.width()):
                c = img.pixelColor(x, y)
                if abs(c.red() - 18) > 10 or abs(c.green() - 18) > 10 or abs(c.blue() - 18) > 10:
                    visible_pixels += 1
        self.assertGreater(
            visible_pixels,
            img.width() * img.height() * 0.6,
            f"Hovered +500 button vanished inside ancestor graphicsEffect (visible={visible_pixels})",
        )
        host.close()


if __name__ == "__main__":
    unittest.main()
