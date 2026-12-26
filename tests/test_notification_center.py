"""5-Layer QA suite for Item #2 (Nemov Notification Center):
1. Unit (NotificationBellButton badge hiding/caps, NotificationPopover empty/cards, NotificationToastManager 3-stack + overflow + pause/resume + animations)
2. Integration (Sidebar.refresh_notifications simultaneous bell + toast emission, mark-all-read reset, hidden legacy unified_notif_card)
3. Functional / Flow (PyQt6 headless bell toggle, item navigation, overflow click, mark-all-read, history button)
4. Regression (runs alongside wallet, SMS Zibal recharge & branding tests)
5. Visual QA (7 offscreen Dark & Light PNGs rendered with Vazirmatn fonts for inspection)
"""

from __future__ import annotations

import os
from pathlib import Path
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEasingCurve, QEvent, QPoint, QPointF, QTimer
from PyQt6.QtGui import QEnterEvent, QFont, QFontDatabase
from PyQt6.QtWidgets import QApplication, QLabel, QPushButton, QWidget

import config
from nemov.utils.theme_manager import ThemeManager
from nemov.views.components.notification_center import (
    NotificationBellButton,
    NotificationPopover,
    NotificationToastCard,
    NotificationToastManager,
)
from nemov.views.components.sidebar import Sidebar


QA_DIR = "C:/Users/user/.gemini/antigravity/brain/38286b00-c4a5-4e2e-b521-f8e3e469d089"


def _sample_items() -> list[dict]:
    return [
        {
            "id": "exp:1",
            "category": "expiration",
            "badge_text": "شهریه",
            "text": "اعتبار شهریه آرش کریمی ۲ روز دیگر به پایان می‌رسد.",
            "section_title": "پرونده عضو",
            "action_label": "رفتن به بخش",
            "target_id": 101,
        },
        {
            "id": "bday:2",
            "category": "birthday",
            "badge_text": "تولد",
            "text": "امروز تولد سارا رضایی است — پیامک تبریک ارسال کنید.",
            "section_title": "پرونده عضو",
            "action_label": "رفتن به بخش",
            "target_id": 202,
        },
        {
            "id": "draft:3",
            "category": "draft",
            "badge_text": "پیش‌نویس",
            "text": "پیش‌نویس برنامه تمرینی مهراد هنوز ذخیره نهایی نشده است.",
            "section_title": "برنامه‌ریزی",
            "action_label": "ادامه برنامه",
            "target_id": "draft_abc",
        },
        {
            "id": "upd:4",
            "category": "update",
            "badge_text": "آپدیت جدید",
            "text": "نسخه ۳.۴.۹ نِمو با بهبودهای جدید آماده نصب است.",
            "section_title": "درباره و به‌روزرسانی",
            "action_label": "رفتن به بخش",
            "target_id": "v3.4.9",
        },
        {
            "id": "exp:5",
            "category": "expiration",
            "badge_text": "شهریه",
            "text": "اعتبار شهریه رضا محمدی امروز به پایان رسیده است.",
            "section_title": "پرونده عضو",
            "action_label": "رفتن به بخش",
            "target_id": 303,
        },
    ]


class NotificationCenterQATest(unittest.TestCase):
    """5-layer QA for NotificationBellButton, NotificationPopover, NotificationToastManager & Sidebar."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        fonts_dir = config.BASE_DIR / "resources" / "fonts"
        for font_name in ("Vazirmatn-Regular.ttf", "Vazirmatn-Bold.ttf", "segoeui.ttf"):
            fp = fonts_dir / font_name
            if fp.exists():
                QFontDatabase.addApplicationFont(str(fp))
        cls.app.setFont(QFont("Vazirmatn", 10))
        Path(QA_DIR).mkdir(parents=True, exist_ok=True)

    def setUp(self):
        self._svg_patch = patch.object(ThemeManager, "update_svg_arrows", return_value=None)
        self._svg_patch.start()
        ThemeManager.apply_theme("crimson_fury", self.app)

    def tearDown(self):
        self._svg_patch.stop()
        ThemeManager.apply_theme("crimson_fury", self.app)

    def test_01_bell_badge_hiding_persian_digits_and_99_plus_cap(self):
        bell = NotificationBellButton(size=30)
        self.assertEqual(bell.unread_count, 0)
        self.assertEqual(bell.badge_text(), "")
        self.assertNotIn("0", bell.badge_text())
        self.assertNotIn("۰", bell.badge_text())

        bell.set_unread_count(5)
        self.assertEqual(bell.unread_count, 5)
        self.assertEqual(bell.badge_text(), "۵")

        bell.set_unread_count(99)
        self.assertEqual(bell.badge_text(), "۹۹")

        bell.set_unread_count(100)
        self.assertEqual(bell.badge_text(), "۹۹+")

        bell.set_unread_count(250)
        self.assertEqual(bell.badge_text(), "۹۹+")

        bell.set_unread_count(-3)
        self.assertEqual(bell.unread_count, 0)
        self.assertEqual(bell.badge_text(), "")

        bell.set_open_state(True)
        self.assertTrue(bell.open_state)
        bell.set_open_state(False)
        self.assertFalse(bell.open_state)
        bell.deleteLater()

    def test_02_popover_empty_state_cards_and_signals(self):
        pop = NotificationPopover()
        try:
            # Empty state
            pop.set_items([])
            all_empty_txt = " ".join(lbl.text() for lbl in pop.findChildren(QLabel))
            self.assertIn("هیچ اعلان خوانده‌نشده‌ای وجود ندارد", all_empty_txt)
            self.assertTrue(pop.lbl_unread_pill.isHidden())

            # Populate with all 4 categories
            items = _sample_items()[:4]
            pop.set_items(items)
            self.assertFalse(pop.lbl_unread_pill.isHidden())
            all_txt = " ".join(lbl.text() for lbl in pop.findChildren(QLabel))
            for expected in ("شهریه", "تولد", "پیش‌نویس", "آپدیت جدید", "آرش کریمی", "سارا رضایی", "مهراد", "۳.۴.۹"):
                self.assertIn(expected, all_txt)

            # Action buttons emit exact signals
            clicked_items, mark_calls, hist_calls = [], [], []
            pop.item_clicked.connect(clicked_items.append)
            pop.mark_all_read_requested.connect(lambda: mark_calls.append(True))
            pop.history_requested.connect(lambda: hist_calls.append(True))

            nav_btns = [b for b in pop.findChildren(QPushButton) if b.text().strip() in ("رفتن به بخش", "ادامه برنامه")]
            self.assertGreaterEqual(len(nav_btns), 4)
            nav_btns[0].click()
            self.assertEqual(len(clicked_items), 1)
            self.assertEqual(clicked_items[0]["id"], "exp:1")

            pop.btn_mark_all_read.click()
            self.assertEqual(len(mark_calls), 1)

            pop.btn_history.click()
            self.assertEqual(len(hist_calls), 1)
        finally:
            pop.close()

    def test_03_toast_manager_stack_3_overflow_hover_pause_and_animations(self):
        host = QWidget()
        host.resize(1100, 680)
        host.show()
        self.app.processEvents()
        mgr = NotificationToastManager(host)
        try:
            items = _sample_items()
            overflow_clicks = []
            clicked = []
            mgr.overflow_clicked.connect(lambda: overflow_clicks.append(True))
            mgr.item_clicked.connect(clicked.append)

            mgr.push_notifications(items, animate=True)
            self.app.processEvents()

            # Max 3 visible cards + overflow pill for remaining 2
            self.assertEqual(len(mgr.visible_cards), 3)
            self.assertEqual(mgr.overflow_count, 2)
            self.assertTrue(mgr.overflow_pill.isVisible())
            self.assertEqual(mgr.overflow_pill.text(), "تعداد ۲ اعلان دیگر به زنگوله اضافه شد")

            # Verify 3000ms lifetime + OutBack bubble pop-in animation on newest card
            card = mgr.visible_cards[-1]
            self.assertEqual(card.remaining_ms, 3000)
            self.assertIsNotNone(card.enter_anim)
            self.assertEqual(card.enter_pos_anim.easingCurve().type(), QEasingCurve.Type.OutBack)

            # Hover pause / resume
            ev_enter = QEnterEvent(QPointF(10, 10), QPointF(10, 10), QPointF(10, 10))
            card.enterEvent(ev_enter)
            self.assertTrue(card.is_paused)
            card.leaveEvent(QEvent(QEvent.Type.Leave))
            self.assertFalse(card.is_paused)

            # Overflow click signal
            mgr.overflow_pill.click()
            self.assertEqual(len(overflow_clicks), 1)

            # Dismiss uses InCubic fade-out animation
            card.dismiss(animate=True)
            self.assertIsNotNone(card.exit_anim)
            self.assertEqual(card.exit_anim.easingCurve().type(), QEasingCurve.Type.InCubic)

            mgr.clear_all(animate=False)
            self.assertEqual(len(mgr.visible_cards), 0)
            self.assertFalse(mgr.overflow_pill.isVisible())
        finally:
            mgr.clear_all(animate=False)
            host.close()

    def test_04_sidebar_simultaneous_bell_toast_mark_all_read_and_collapsed_mode(self):
        from types import SimpleNamespace

        m1 = SimpleNamespace(id=101, full_name="آرش کریمی")
        m2 = SimpleNamespace(id=202, full_name="سارا رضایی")
        fake_bday = [(m2, 0, "nb_1")]
        fake_exp = [(m1, 1, "ne_1")]
        fake_drafts = [{"draft_id": "d_1", "title": "مهراد", "section_title": "برنامه‌ریزی", "summary": "پیش‌نویس تمرین", "updated_shamsi": "1405/10/04"}]

        state = {"bday": list(fake_bday), "exp": list(fake_exp), "drafts": list(fake_drafts)}

        def _fake_mark_all():
            state["bday"].clear()
            state["exp"].clear()

        def _fake_mark_all_drafts(**_kw):
            marked = len(state["drafts"])
            state["drafts"].clear()
            return marked

        def _fake_list_drafts(**_kw):
            return list(state["drafts"])

        with patch("nemov.services.notification_service.NotificationService.sync_and_get_unread_sidebar_notifications", side_effect=lambda: (list(state["bday"]), list(state["exp"]))), \
             patch("nemov.services.notification_service.NotificationService.mark_all_as_read", side_effect=_fake_mark_all) as mock_mark_all, \
             patch("nemov.services.draft_service.DraftService.list_drafts", side_effect=_fake_list_drafts), \
             patch("nemov.services.draft_service.DraftService.mark_all_notifications_read", side_effect=_fake_mark_all_drafts) as mock_mark_drafts, \
             patch("nemov.services.draft_service.DraftService.get_open_dialog_draft_ids", return_value=set()), \
             patch("nemov.services.update_service.UpdateService.is_notification_pending", return_value=False), \
             patch("nemov.services.update_service.UpdateService.mark_notification_seen", return_value=None):
            sb = Sidebar()
            try:
                sb.resize(250, 720)
                sb.show()
                self.app.processEvents()

                # Legacy unified_notif_card stays hidden in expanded mode
                self.assertTrue(sb.unified_notif_card.isHidden())

                arrived_batches = []
                marked_read_emitted = []
                sb.new_notifications_arrived.connect(arrived_batches.append)
                sb.notifications_marked_read.connect(lambda: marked_read_emitted.append(True))

                sb.refresh_notifications()
                # Bell count AND toast emission happen SIMULTANEOUSLY in the same refresh call!
                self.assertEqual(sb.btn_notif_bell.unread_count, 3)
                self.assertEqual(sb.btn_collapsed_notif_bell.unread_count, 3)
                self.assertEqual(len(arrived_batches), 1)
                self.assertEqual(len(arrived_batches[0]), 3)

                # Toggle bell open -> close without reopening (while expanded)
                sb.btn_notif_bell.click()
                self.app.processEvents()
                self.assertTrue(sb._notif_popover.isVisible())
                self.assertTrue(sb.btn_notif_bell.open_state)

                sb.btn_notif_bell.click()
                # Wait up to 400ms for smooth 150ms InCubic fade-out to finish hiding popover
                import time as _t
                deadline = _t.monotonic() + 0.45
                while _t.monotonic() < deadline and sb.btn_notif_bell.open_state:
                    self.app.processEvents()
                    _t.sleep(0.015)
                self.assertFalse(sb.btn_notif_bell.open_state)
                self.assertFalse(sb._notif_popover.isVisible())

                # Collapsed mode keeps legacy unified_notif_card hidden and collapsed bell badge intact
                sb.set_collapsed(True)
                self.app.processEvents()
                self.assertTrue(sb.unified_notif_card.isHidden())
                self.assertEqual(sb.btn_collapsed_notif_bell.unread_count, 3)

                # Mark all read clears badge, marks service + drafts, resets popover & emits signal
                sb.on_mark_all_notifications_read()
                self.assertEqual(mock_mark_all.call_count, 1)
                self.assertEqual(mock_mark_drafts.call_count, 1)
                self.assertEqual(sb.btn_notif_bell.unread_count, 0)
                self.assertEqual(sb.btn_collapsed_notif_bell.unread_count, 0)
                self.assertEqual(len(marked_read_emitted), 1)
            finally:
                if hasattr(sb, "_notif_popover") and sb._notif_popover is not None:
                    sb._notif_popover.close()
                sb.close()

    def test_05_visual_qa_dark_and_light_screenshots(self):
        from PyQt6.QtGui import QPainter

        sample_4 = _sample_items()[:4]
        sample_5 = _sample_items()

        for theme_key, suffix in (("crimson_fury", "dark"), ("olympic_white", "light")):
            ThemeManager.apply_theme(theme_key, self.app)

            # 1) Sidebar bell ZERO (confirm NO badge / NO zero!)
            with patch("nemov.services.notification_service.NotificationService.sync_and_get_unread_sidebar_notifications", return_value=([], [])), \
                 patch("nemov.services.draft_service.DraftService.list_drafts", return_value=[]), \
                 patch("nemov.services.draft_service.DraftService.get_open_dialog_draft_ids", return_value=set()), \
                 patch("nemov.services.update_service.UpdateService.is_notification_pending", return_value=False):
                sb = Sidebar()
                try:
                    sb.resize(250, 700)
                    sb.btn_notif_bell.set_unread_count(0)
                    sb.btn_collapsed_notif_bell.set_unread_count(0)
                    sb._notif_popover.set_items([])
                    sb.show()
                    self.app.processEvents()
                    sb.grab().save(f"{QA_DIR}/notif_qa_sidebar_bell_zero_{suffix}.png")

                    # 2) Sidebar bell WITH badge + open compact popover side-by-side composite
                    sb.btn_notif_bell.set_unread_count(4)
                    sb.btn_collapsed_notif_bell.set_unread_count(4)
                    sb.btn_notif_bell.set_open_state(True)
                    sb._notif_popover.apply_theme(ThemeManager.get_current_palette())
                    sb._notif_popover.set_items(sample_4)
                    sb._notif_popover.adjustSize()
                    sb._notif_popover.show()
                    self.app.processEvents()

                    pw = sb._notif_popover.width()
                    ph = max(sb.height(), sb._notif_popover.height() + 60)
                    canvas_w = pw + sb.width() + 28
                    bg = ThemeManager.get_current_palette().bg_base
                    canvas = QWidget()
                    canvas.resize(canvas_w, ph)
                    canvas.setStyleSheet(f"background-color: {bg};")
                    canvas.show()
                    self.app.processEvents()
                    out_px = canvas.grab()
                    painter = QPainter(out_px)
                    painter.drawPixmap(canvas_w - sb.width() - 8, 8, sb.grab())
                    painter.drawPixmap(12, 48, sb._notif_popover.grab())
                    painter.end()
                    out_px.save(f"{QA_DIR}/notif_qa_sidebar_bell_and_popover_{suffix}.png")
                    sb._notif_popover.hide()
                    canvas.close()

                    # 3) Collapsed sidebar bell with badge (dark only per spec)
                    if suffix == "dark":
                        sb.btn_notif_bell.set_open_state(False)
                        sb.set_collapsed(True)
                        sb.resize(74, 700)
                        self.app.processEvents()
                        sb.grab().save(f"{QA_DIR}/notif_qa_sidebar_collapsed_dark.png")
                finally:
                    sb._notif_popover.close()
                    sb.close()

            # 4) Bottom-left 3 stacked toasts + overflow pill +2
            host = QWidget()
            host.resize(620, 440)
            pal = ThemeManager.get_current_palette()
            host.setStyleSheet(f"background-color: {pal.bg_base};")
            host.show()
            mgr = NotificationToastManager(host)
            try:
                mgr.push_notifications(sample_5, animate=False)
                self.app.processEvents()
                # Freeze progress bars near 70% for crisp visual inspection
                for card in mgr.visible_cards:
                    card._tick_timer.stop()
                    card.progress_bar.setValue(700)
                self.app.processEvents()
                host.grab().save(f"{QA_DIR}/notif_qa_toasts_stack_{suffix}.png")
            finally:
                mgr.clear_all(animate=False)
                host.close()

    def test_06_mark_all_read_clears_draft_only_popover_without_orphan_windows(self):
        import shutil
        import tempfile
        from types import SimpleNamespace
        from PyQt6.QtGui import QPainter
        from nemov.auth.authentication import CurrentUser
        from nemov.services.draft_service import DraftService

        tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_notif_draft_fix_"))
        orig_data = config.DATA_DIR
        orig_appdata = config.APPDATA_DATA_DIR
        config.DATA_DIR = tmp_dir / "data"
        config.APPDATA_DATA_DIR = tmp_dir / "appdata"
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        config.APPDATA_DATA_DIR.mkdir(parents=True, exist_ok=True)
        trainer = SimpleNamespace(id=777, username="qa_coach", full_name="مربی تست", phone="09123334455", role="trainer")

        try:
            with patch.object(CurrentUser, "get", return_value=trainer), \
                 patch("nemov.services.notification_service.NotificationService.sync_and_get_unread_sidebar_notifications", return_value=([], [])), \
                 patch("nemov.services.notification_service.NotificationService.mark_all_as_read", return_value=0), \
                 patch("nemov.services.update_service.UpdateService.is_notification_pending", return_value=False), \
                 patch("nemov.services.update_service.UpdateService.mark_notification_seen", return_value=None):
                DraftService.save_draft(
                    draft_id="d_only_1",
                    section="assessment",
                    section_title="ارزیابی فیزیکی و سایز",
                    title="ارزیابی فیزیکی (ابوالفضل صمدی)",
                    summary="تاریخ: 1405/10/04 • وزن: 77.0kg",
                    payload={"weight_kg": 77.0},
                )

                for theme_key, suffix in (("crimson_fury", "dark"), ("olympic_white", "light")):
                    ThemeManager.apply_theme(theme_key, self.app)
                    # Reset draft to unread for each theme pass
                    DraftService.save_draft(
                        draft_id="d_only_1",
                        section="assessment",
                        section_title="ارزیابی فیزیکی و سایز",
                        title="ارزیابی فیزیکی (ابوالفضل صمدی)",
                        summary="تاریخ: 1405/10/04 • وزن: 77.0kg",
                        payload={"weight_kg": 77.0},
                    )
                    sb = Sidebar()
                    try:
                        sb.resize(250, 420)
                        sb.show()
                        self.app.processEvents()

                        sb.refresh_notifications()
                        self.assertEqual(sb.btn_notif_bell.unread_count, 1)
                        self.assertEqual(sb.btn_notif_bell.badge_text(), "۱")

                        sb.btn_notif_bell.click()
                        self.app.processEvents()
                        pop = sb._notif_popover
                        self.assertTrue(pop.isVisible())
                        self.assertTrue(pop.btn_mark_all_read.isVisible())

                        # Capture BEFORE mark-all-read Visual QA (use QPixmap so Popup is never dismissed)
                        def _capture_side_by_side(out_name: str):
                            from PyQt6.QtGui import QColor, QPixmap
                            self.app.processEvents()
                            pw = pop.width()
                            ph = max(320, pop.height() + 56)
                            canvas_w = pw + sb.width() + 28
                            bg = ThemeManager.get_current_palette().bg_base
                            px = QPixmap(canvas_w, ph)
                            px.fill(QColor(bg))
                            painter = QPainter(px)
                            painter.drawPixmap(canvas_w - sb.width() - 8, 8, sb.grab())
                            painter.drawPixmap(12, 42, pop.grab())
                            painter.end()
                            px.save(f"{QA_DIR}/{out_name}")

                        _capture_side_by_side(f"notif_fix_before_{suffix}.png")

                        baseline_top = set(self.app.topLevelWidgets())
                        arrived_after_mark = []
                        sb.new_notifications_arrived.connect(arrived_after_mark.append)

                        # Real button click on «همه خوانده شد»
                        pop.btn_mark_all_read.click()

                        # Check immediately (BEFORE processEvents) for orphan/detached top-level cards
                        new_tops_before = [
                            w for w in self.app.topLevelWidgets()
                            if w not in baseline_top or w.objectName() == "notifItemCard"
                        ]
                        orphan_cards_before = [w for w in new_tops_before if w.objectName() == "notifItemCard" or (w.isWindow() and w is not sb and w is not pop)]
                        self.assertEqual(orphan_cards_before, [], f"Orphan top-level widgets before processEvents: {orphan_cards_before}")

                        self.app.processEvents()

                        # Check again AFTER processEvents
                        orphan_cards_after = [
                            w for w in self.app.topLevelWidgets()
                            if w.objectName() == "notifItemCard"
                        ]
                        self.assertEqual(orphan_cards_after, [], f"Orphan notifItemCard windows after processEvents: {orphan_cards_after}")

                        # Bell, badge, popover & draft persistence assertions
                        self.assertEqual(sb.btn_notif_bell.unread_count, 0)
                        self.assertEqual(sb.btn_notif_bell.badge_text(), "")
                        self.assertTrue(pop.lbl_unread_pill.isHidden())
                        self.assertTrue(pop.btn_mark_all_read.isHidden())
                        self.assertTrue(pop.lbl_empty.isVisible())
                        self.assertEqual(arrived_after_mark, [])
                        self.assertEqual(len(DraftService.list_drafts()), 1)
                        self.assertEqual(len(DraftService.list_drafts(include_read=False)), 0)

                        # Capture AFTER mark-all-read Visual QA
                        _capture_side_by_side(f"notif_fix_after_{suffix}.png")

                        # Re-saving the same draft resets notification_read=False so it resurfaces
                        DraftService.save_draft(
                            draft_id="d_only_1",
                            section="assessment",
                            section_title="ارزیابی فیزیکی و سایز",
                            title="ارزیابی فیزیکی (ابوالفضل صمدی)",
                            summary="تاریخ: 1405/10/04 • وزن: 78.0kg",
                            payload={"weight_kg": 78.0},
                        )
                        sb.refresh_notifications()
                        self.assertEqual(sb.btn_notif_bell.unread_count, 1)
                        self.assertEqual(len(DraftService.list_drafts(include_read=False)), 1)
                    finally:
                        if hasattr(sb, "_notif_popover") and sb._notif_popover is not None:
                            sb._notif_popover.close()
                        sb.close()
        finally:
            config.DATA_DIR = orig_data
            config.APPDATA_DATA_DIR = orig_appdata
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def test_07_sidebar_model3_header_and_bottom_theme_geometry_and_visual_qa(self):
        from PyQt6.QtCore import QRect, QSize, Qt

        def _global_rect_in(parent: QWidget, child: QWidget) -> QRect:
            return QRect(child.mapTo(parent, QPoint(0, 0)), child.size())

        for club_name in ("صمدی", "باشگاه بدنسازی آرسام"):
            with patch("nemov.services.branding_service.BrandingService.get_club_info", return_value={"club_name": club_name}), \
                 patch("nemov.services.notification_service.NotificationService.sync_and_get_unread_sidebar_notifications", return_value=([], [])), \
                 patch("nemov.services.update_service.UpdateService.is_notification_pending", return_value=False):
                ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
                sb = Sidebar()
                try:
                    sb.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
                    sb.resize(230, 740)
                    sb.show()
                    sb.btn_notif_bell.set_unread_count(1)
                    self.app.processEvents()

                    # Header toggle_slot contains ONLY ghost bell + ghost collapse button
                    toggle_slot = sb.findChild(QWidget, "sidebarToggleSlot")
                    self.assertIsNotNone(toggle_slot)
                    visible_slot_btns = [b for b in toggle_slot.findChildren(QPushButton) if b.isVisible()]
                    self.assertEqual(len(visible_slot_btns), 2)
                    self.assertIn(sb.btn_notif_bell, visible_slot_btns)
                    self.assertIn(sb.btn_toggle_sidebar, visible_slot_btns)
                    self.assertTrue(sb.btn_notif_bell._ghost)
                    self.assertEqual(sb.btn_toggle_sidebar.objectName(), "sidebarGhostToggleBtn")
                    self.assertEqual(sb.btn_toggle_sidebar.iconSize(), QSize(18, 18))
                    self.assertEqual(sb.logo_lbl.size(), QSize(38, 38))

                    # btn_theme_toggle moved to bottom_grid beside btn_logout and btn_dev
                    self.assertNotIsInstance(sb.btn_theme_toggle.parentWidget(), type(None))
                    self.assertIsNot(sb.btn_theme_toggle.parentWidget(), toggle_slot)
                    self.assertEqual(sb.bottom_grid.indexOf(sb.btn_theme_toggle), 2)
                    self.assertTrue(sb.btn_theme_toggle.isVisible())
                    self.assertEqual(sb.btn_theme_toggle.iconSize(), QSize(16, 16))

                    # Zero badge overlap with collapse button or title label
                    badge = sb.btn_notif_bell._badge_overlay
                    self.assertIsNotNone(badge)
                    self.assertTrue(badge.isVisible())
                    r_badge = badge.geometry()
                    r_collapse = _global_rect_in(sb, sb.btn_toggle_sidebar)
                    r_title = _global_rect_in(sb, sb.title_lbl)
                    self.assertFalse(
                        r_badge.intersects(r_collapse),
                        f"Badge overlaps collapse button for {club_name!r}: {r_badge} vs {r_collapse}",
                    )
                    self.assertFalse(
                        r_badge.intersects(r_title),
                        f"Badge overlaps title label for {club_name!r}: {r_badge} vs {r_title}",
                    )

                    # Collapsed <-> expanded cycle hides/restores bottom btn_theme_toggle
                    sb.set_collapsed(True, animate=False)
                    self.app.processEvents()
                    self.assertFalse(sb.btn_theme_toggle.isVisible())
                    self.assertTrue(sb.btn_collapsed_theme_toggle.isVisible())
                    if club_name == "صمدی":
                        sb.btn_collapsed_notif_bell.set_unread_count(1)
                        self.app.processEvents()
                        sb.grab().save(f"{QA_DIR}/sidebar_model3_qa_collapsed_dark.png")

                    sb.set_collapsed(False, animate=False)
                    self.app.processEvents()
                    self.assertTrue(sb.btn_theme_toggle.isVisible())
                    self.assertEqual(sb.btn_theme_toggle.size(), QSize(getattr(sb, "_bot_h", 36), getattr(sb, "_bot_h", 36)))

                    if club_name == "صمدی":
                        # Save Dark expanded QA PNG
                        sb.btn_notif_bell.set_unread_count(1)
                        self.app.processEvents()
                        sb.grab().save(f"{QA_DIR}/sidebar_model3_qa_dark.png")

                        # Clicking bottom btn_theme_toggle switches Dark -> Light
                        import time
                        sb.btn_theme_toggle.click()
                        deadline = time.monotonic() + 0.30
                        while time.monotonic() < deadline:
                            self.app.processEvents()
                            time.sleep(0.015)
                        self.assertFalse(ThemeManager.get_current_palette().is_dark)
                        sb.btn_notif_bell.set_unread_count(1)
                        self.app.processEvents()
                        sb.grab().save(f"{QA_DIR}/sidebar_model3_qa_light.png")

                        # Switch back to Dark
                        sb.btn_theme_toggle.click()
                        deadline = time.monotonic() + 0.30
                        while time.monotonic() < deadline:
                            self.app.processEvents()
                            time.sleep(0.015)
                        self.assertTrue(ThemeManager.get_current_palette().is_dark)
                finally:
                    if hasattr(sb, "_notif_popover") and sb._notif_popover is not None:
                        sb._notif_popover.close()
                    sb.close()
                    ThemeManager.apply_theme("crimson_fury", self.app, animate=False)


if __name__ == "__main__":
    unittest.main()
