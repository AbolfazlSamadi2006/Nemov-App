import os
import re
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

_REPO_ROOT = str(Path(__file__).resolve().parents[1])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker

from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtGui import QEnterEvent, QFont, QFontDatabase, QWheelEvent
from PyQt6.QtWidgets import QAbstractItemView, QApplication, QCheckBox, QDialog, QMessageBox

import nemov.database.connection as db_conn
from nemov.models.database_models import Base, Member, SmsLog
from nemov.services.sms_service import (
    DEFAULT_DUPLICATE_WINDOW_HOURS,
    DUPLICATE_WINDOW_HOURS,
    SMS_TYPE_LABELS_FA,
    SmsService,
)
from nemov.utils.theme_manager import ThemeManager
from nemov.views.components.duplicate_sms_dialog import DuplicateSmsWarningDialog, _normalize_phone
from nemov.views.sms_view import SmsView, _SmoothScrollTableWidget

ARTIFACT_DIR = Path(
    "C:/Users/user/.gemini/antigravity/brain/38286b00-c4a5-4e2e-b521-f8e3e469d089"
)


def _get_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    repo_root = Path(__file__).resolve().parents[1]
    fonts_dir = repo_root / "resources" / "fonts"
    if fonts_dir.exists():
        for font_file in sorted(fonts_dir.glob("*.ttf")):
            QFontDatabase.addApplicationFont(str(font_file))
    if "Vazirmatn" in QFontDatabase.families():
        app.setFont(QFont("Vazirmatn", 10))
    return app


def _make_temp_db():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    engine = create_engine(f"sqlite:///{tmp.name}", future=True)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    return tmp.name, engine, Session


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class TestSmsDedupUnitAndStatic(unittest.TestCase):
    def test_01_window_hours_and_labels(self):
        self.assertEqual(DUPLICATE_WINDOW_HOURS["tuition"], 168)
        self.assertEqual(DEFAULT_DUPLICATE_WINDOW_HOURS, 24)
        self.assertEqual(SmsService.get_duplicate_window_hours("tuition"), 168)
        self.assertEqual(SmsService.get_duplicate_window_hours("expiration_reminder"), 168)
        for key in ("birthday", "welcome", "holiday", "hours", "custom"):
            self.assertEqual(SmsService.get_duplicate_window_hours(key), 24)
            self.assertTrue(bool(SmsService.get_message_type_label_fa(key)))
        self.assertEqual(SmsService.get_message_type_label_fa("tuition"), "یادآوری شهریه")
        self.assertEqual(SmsService.get_message_type_label_fa("welcome"), "خوش‌آمدگویی")
        self.assertEqual(SmsService.canonicalize_message_type("expiration_reminder"), "tuition")
        self.assertEqual(SmsService.canonicalize_message_type("registration"), "welcome")
        self.assertIn("tuition", SMS_TYPE_LABELS_FA)

    def test_02_phone_normalization(self):
        cases = {
            "۰۹۱۲-۳۴۵ ۶۷۸۹": "09123456789",
            "٠٩١٢٣٤٥٦٧٨٩": "09123456789",
            "+98 912 345 6789": "09123456789",
            "00989123456789": "09123456789",
            "9123456789": "09123456789",
        }
        for raw, expected in cases.items():
            self.assertEqual(
                SmsService.normalize_phone_number(raw),
                expected,
                f"Failed normalizing {raw!r}",
            )

    def test_03_static_rule10_and_ci_safety(self):
        repo_root = Path(__file__).resolve().parents[1]
        hex8_re = re.compile(r"#[0-9A-Fa-f]{8}\b")
        lambda_theme_re = re.compile(r"theme_changed\.connect\(\s*lambda\b")
        dashed_re = re.compile(r"border(?:-[a-z]+)?\s*:\s*[^;\n]*\bdashed\b", re.IGNORECASE)

        dup_path = repo_root / "nemov" / "views" / "components" / "duplicate_sms_dialog.py"
        dup_src = dup_path.read_text(encoding="utf-8")
        self.assertEqual(hex8_re.findall(dup_src), [])
        self.assertIsNone(lambda_theme_re.search(dup_src))
        self.assertEqual(dashed_re.findall(dup_src), [])
        for ph in re.findall(r"setPlaceholderText\(\s*['\"]([^'\"]*)['\"]\s*\)", dup_src):
            self.assertFalse(ph.endswith("..."), f"Trailing '...' in {ph}")

        sms_path = repo_root / "nemov" / "views" / "sms_view.py"
        sms_src = sms_path.read_text(encoding="utf-8")
        self.assertEqual(hex8_re.findall(sms_src), [])
        self.assertIsNone(lambda_theme_re.search(sms_src))
        # Check the ENTIRE sms_view.py and duplicate_sms_dialog.py have zero dashed borders
        self.assertEqual(dashed_re.findall(sms_src), [])
        self.assertNotIn("جستجوی نام یا شماره ورزشکار...", sms_src)

        # Verify _normalize_phone delegates to SmsService.normalize_phone_number
        with patch.object(SmsService, "normalize_phone_number", return_value="09998887766") as mock_norm:
            self.assertEqual(_normalize_phone("۰۹۹۹-۸۸۸-۷۷۶۶"), "09998887766")
            mock_norm.assert_called_once_with("۰۹۹۹-۸۸۸-۷۷۶۶")


class TestSmsLogMigrationAndDedupIntegration(unittest.TestCase):
    def test_01_idempotent_sms_logs_migration(self):
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        engine = None
        try:
            engine = create_engine(f"sqlite:///{tmp.name}", future=True)
            with patch.object(db_conn, "engine", engine):
                db_conn.check_and_migrate_db()
                db_conn.check_and_migrate_db()
            self.assertIn("sms_logs", inspect(engine).get_table_names())
            cols = {c["name"] for c in inspect(engine).get_columns("sms_logs")}
            for expected_col in (
                "id",
                "remote_id",
                "recipient_phone",
                "recipient_name",
                "member_id",
                "message_type",
                "message_body",
                "status",
                "credits_used",
                "sent_at",
                "sent_at_shamsi",
                "source",
                "created_at",
            ):
                self.assertIn(expected_col, cols)
        finally:
            if engine is not None:
                engine.dispose()
            if os.path.exists(tmp.name):
                os.unlink(tmp.name)

    def test_02_record_sync_dedup_offline_and_unified_history(self):
        db_path, engine, Session = _make_temp_db()
        try:
            now = _utc_now_naive()
            with patch.object(db_conn, "SessionLocal", Session), \
                 patch.object(db_conn, "engine", engine):
                # Local tuition send
                lid = SmsService.record_local_sms_log(
                    recipient_phone="۰۹۱۲-۱۱۱-۲۲۳۳",
                    recipient_name="آرش راد",
                    member_id=None,
                    message_type="tuition",
                    message_body="یادآوری تمدید شهریه",
                    status="sent",
                    sent_at=now - timedelta(hours=2),
                )
                self.assertIsNotNone(lid)

                # Simulated cloud history: 1 duplicate matching local (±15m) + 1 brand new remote record
                dup_shamsi, _, _ = SmsService._format_sent_shamsi_parts(
                    now - timedelta(hours=2) + timedelta(minutes=2)
                )
                new_shamsi, _, _ = SmsService._format_sent_shamsi_parts(
                    now - timedelta(minutes=10)
                )
                cloud_items = [
                    {
                        "id": "cld-dup-1",
                        "recipient": "09121112233",
                        "member_name": "آرش راد",
                        "type": "tuition",
                        "status": "sent",
                        "detail": "یادآوری تمدید شهریه",
                        "date_shamsi": dup_shamsi,
                    },
                    {
                        "id": "cld-new-2",
                        "recipient": "09134445566",
                        "member_name": "سارا مرادی",
                        "type": "birthday",
                        "status": "delivered",
                        "detail": "تولدت مبارک",
                        "date_shamsi": new_shamsi,
                    },
                ]
                with patch.object(SmsService, "get_history", return_value=cloud_items):
                    SmsService.sync_cloud_history_to_local(trainer_phone="09120000000")
                    # Second sync must be idempotent (no duplicate rows)
                    SmsService.sync_cloud_history_to_local(trainer_phone="09120000000")

                s = Session()
                rows = s.query(SmsLog).all()
                s.close()
                self.assertEqual(len(rows), 2, f"Expected 2 unified rows, got {len(rows)}")

                # Offline error handled gracefully
                with patch.object(SmsService, "get_history", side_effect=RuntimeError("offline")):
                    history = SmsService.get_unified_history(limit=50, sync_cloud=True)
                self.assertEqual(len(history), 2)
                # Newest first: سارا مرادی (10m ago) before آرش راد (2h ago)
                self.assertEqual(history[0]["recipient_name"], "سارا مرادی")
                self.assertEqual(history[0]["message_type_fa"], "تبریک تولد")
                self.assertTrue(bool(history[0]["sent_at_display"]))
                self.assertEqual(history[1]["recipient_name"], "آرش راد")
                self.assertEqual(history[1]["message_type_fa"], "یادآوری شهریه")
        finally:
            engine.dispose()
            if os.path.exists(db_path):
                os.unlink(db_path)

    def test_03_duplicate_guard_boundaries_and_topic_isolation(self):
        db_path, engine, Session = _make_temp_db()
        try:
            now = _utc_now_naive()
            with patch.object(db_conn, "SessionLocal", Session), \
                 patch.object(db_conn, "engine", engine):
                # Tuition at 167h ago (flagged) vs 169h ago (allowed)
                SmsService.record_local_sms_log("09120000001", "کاربر ۱", message_type="tuition", sent_at=now - timedelta(hours=167))
                SmsService.record_local_sms_log("09120000002", "کاربر ۲", message_type="tuition", sent_at=now - timedelta(hours=169))
                # Birthday at 23h ago (flagged) vs 25h ago (allowed)
                SmsService.record_local_sms_log("09120000003", "کاربر ۳", message_type="birthday", sent_at=now - timedelta(hours=23))
                SmsService.record_local_sms_log("09120000004", "کاربر ۴", message_type="birthday", sent_at=now - timedelta(hours=25))
                # Failed tuition send 1h ago MUST NOT trigger duplicate warning
                SmsService.record_local_sms_log("09120000005", "کاربر ۵", message_type="tuition", status="failed", sent_at=now - timedelta(hours=1))

                rec_tuition = [
                    {"name": "کاربر ۱", "phone": "۰۹۱۲-۰۰۰-۰۰۰۱"},
                    {"name": "کاربر ۲", "phone": "09120000002"},
                    {"name": "کاربر ۵", "phone": "09120000005"},
                ]
                dups_t = SmsService.find_recent_duplicate_recipients(rec_tuition, "tuition", now=now)
                self.assertEqual([d["normalized_phone"] for d in dups_t], ["09120000001"])

                # Topic isolation: birthday immediately after tuition -> 0 duplicates
                dups_cross = SmsService.find_recent_duplicate_recipients(
                    [{"name": "کاربر ۱", "phone": "09120000001"}],
                    "birthday",
                    now=now,
                )
                self.assertEqual(dups_cross, [])

                rec_bday = [
                    {"name": "کاربر ۳", "phone": "09120000003"},
                    {"name": "کاربر ۴", "phone": "09120000004"},
                ]
                dups_b = SmsService.find_recent_duplicate_recipients(rec_bday, "birthday", now=now)
                self.assertEqual([d["normalized_phone"] for d in dups_b], ["09120000003"])
        finally:
            engine.dispose()
            if os.path.exists(db_path):
                os.unlink(db_path)


class TestSmsViewAndDuplicateDialogFlowVisualQA(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _get_qapp()
        ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)

    def _seed_members_db(self):
        db_path, engine, Session = _make_temp_db()
        s = Session()
        members = [
            Member(
                first_name="آرش",
                last_name="راد",
                phone="09121110001",
                gender="male",
                status="active",
                membership_start_shamsi="1405/08/01",
                membership_expire_shamsi="1406/12/20",
            ),
            Member(
                first_name="سارا",
                last_name="مرادی",
                phone="09121110002",
                gender="female",
                status="active",
                # Past expiry with Persian digits!
                membership_start_shamsi="1402/01/01",
                membership_expire_shamsi="۱۴۰۳/۰۱/۰۵",
            ),
            Member(
                first_name="پویا",
                last_name="کریمی",
                phone="09121110003",
                gender="male",
                status="active",
                # Past expiry with single-digit month/day!
                membership_start_shamsi="1403/1/1",
                membership_expire_shamsi="1404/9/5",
            ),
            Member(
                first_name="نازنین",
                last_name="فرهادی",
                phone="09121110004",
                gender="female",
                status="archived",
                membership_start_shamsi="1405/01/01",
                membership_expire_shamsi="1406/12/29",
            ),
        ]
        s.add_all(members)
        s.commit()
        s.close()
        return db_path, engine, Session

    def test_01_status_bug_filter_dropdown_proxy_smooth_scroll_and_renders(self):
        db_path, engine, Session = self._seed_members_db()
        try:
            with patch.object(db_conn, "SessionLocal", Session), \
                 patch.object(db_conn, "engine", engine), \
                 patch("nemov.database.connection.get_session", side_effect=Session), \
                 patch("nemov.services.member_service.get_session", side_effect=Session), \
                 patch.object(SmsService, "get_balance", return_value={"success": True, "remaining": 200, "used": 10}), \
                 patch.object(SmsService, "get_wallet_balance", return_value={"success": True, "balance_toman": 50000}), \
                 patch.object(SmsService, "get_history", return_value=[]):
                ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
                sv = SmsView()
                sv.resize(1240, 760)
                sv.show()
                self.app.processEvents()

                # Verify smooth pixel scroll widget on BOTH tables
                for tbl in (sv.table_members, sv.table_history):
                    self.assertIsInstance(tbl, _SmoothScrollTableWidget)
                    self.assertEqual(tbl.verticalScrollMode(), QAbstractItemView.ScrollMode.ScrollPerPixel)
                    self.assertEqual(tbl.horizontalScrollMode(), QAbstractItemView.ScrollMode.ScrollPerPixel)
                    ev = QWheelEvent(
                        QPointF(20, 20),
                        QPointF(20, 20),
                        QPoint(0, -120),
                        QPoint(0, -120),
                        Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.NoModifier,
                        Qt.ScrollPhase.NoScrollPhase,
                        False,
                    )
                    QApplication.sendEvent(tbl.viewport(), ev)
                    self.app.processEvents()

                # Verify member status bugfix in col 3 (text + UserRole)
                status_by_name = {}
                for row in range(sv.table_members.rowCount()):
                    name = sv.table_members.item(row, 1).text().strip()
                    st_it = sv.table_members.item(row, 3)
                    status_by_name[name] = (st_it.text().strip(), st_it.data(Qt.ItemDataRole.UserRole))

                self.assertEqual(status_by_name["آرش راد"], ("فعال", "active"))
                self.assertEqual(status_by_name["سارا مرادی"], ("منقضی", "expired"))
                self.assertEqual(status_by_name["پویا کریمی"], ("منقضی", "expired"))
                self.assertEqual(status_by_name["نازنین فرهادی"], ("بایگانی", "archived"))

                # Legacy proxy radios stay hidden
                for rb in (sv.rb_all, sv.rb_active, sv.rb_expired, sv.rb_custom):
                    self.assertFalse(rb.isVisible())

                # Filter dropdown behavior
                sv.combo_member_filter.setCurrentIndex(sv.combo_member_filter.findData("expired"))
                self.app.processEvents()
                self.assertTrue(sv.rb_expired.isChecked())
                self.assertEqual(len(sv.get_selected_recipients()), 2)

                sv.combo_member_filter.setCurrentIndex(sv.combo_member_filter.findData("active"))
                self.app.processEvents()
                self.assertTrue(sv.rb_active.isChecked())
                self.assertEqual([r["name"] for r in sv.get_selected_recipients()], ["آرش راد"])

                # Selecting 'custom' directly unchecks all
                sv.combo_member_filter.setCurrentIndex(sv.combo_member_filter.findData("custom"))
                self.app.processEvents()
                self.assertTrue(sv.rb_custom.isChecked())
                self.assertEqual(len(sv.get_selected_recipients()), 0)

                # Selecting 'all' then toggling one checkbox switches silently to 'custom' WITHOUT clearing others
                sv.combo_member_filter.setCurrentIndex(sv.combo_member_filter.findData("all"))
                self.app.processEvents()
                before_cnt = len(sv.get_selected_recipients())
                self.assertGreaterEqual(before_cnt, 3)
                first_cb = sv.table_members.cellWidget(0, 0).findChild(QCheckBox)
                first_cb.click()
                self.app.processEvents()
                self.assertEqual(sv.combo_member_filter.currentData(), "custom")
                self.assertTrue(sv.rb_custom.isChecked())
                self.assertEqual(len(sv.get_selected_recipients()), before_cnt - 1)

                # Re-select 'expired' for clean screenshot showing varied pills
                sv.combo_member_filter.setCurrentIndex(sv.combo_member_filter.findData("expired"))
                self.app.processEvents()
                self.assertEqual(sv.btn_deselect_all.text().strip(), "لغو انتخاب همه")

                p_dark = ARTIFACT_DIR / "qa_sms_view_filter_dark.png"
                img_dark = sv.grab().toImage()
                img_dark.save(str(p_dark))
                self.assertTrue(p_dark.exists() and p_dark.stat().st_size > 10000)

                # Render unified history tab showing LTR-isolated '1405/10/04 - 14:35'
                with patch.object(sv, "load_history", lambda: None):
                    sv.tabs.setCurrentIndex(2)
                self.app.processEvents()
                sv.populate_history_table(
                    [
                        {
                            "sent_at_display": "1405/10/04 - 14:35",
                            "recipient_name": "آرش راد",
                            "recipient_phone": "09121110001",
                            "message_type_fa": "یادآوری شهریه",
                            "message_body": "یادآوری تمدید دوره عضویت شما",
                            "status": "sent",
                        },
                        {
                            "sent_at_display": "1405/10/02 - 09:12",
                            "recipient_name": "سارا مرادی",
                            "recipient_phone": "09121110002",
                            "message_type_fa": "تبریک تولد",
                            "message_body": "زادروزتان خجسته باد",
                            "status": "delivered",
                        },
                        {
                            "sent_at_display": "1405/09/30 - 19:48",
                            "recipient_name": "پویا کریمی",
                            "recipient_phone": "09121110003",
                            "message_type_fa": "تعطیلی / مناسبت",
                            "message_body": "باشگاه فردا تعطیل است",
                            "status": "failed",
                        },
                    ]
                )
                self.app.processEvents()
                self.assertIn("1405/10/04 - 14:35", sv.table_history.item(0, 1).text())
                self.assertTrue(sv.table_history.item(0, 1).text().startswith("\u200e"))
                p_hist = ARTIFACT_DIR / "qa_sms_history_dark.png"
                img_hist = sv.grab().toImage()
                img_hist.save(str(p_hist))
                self.assertTrue(p_hist.exists() and p_hist.stat().st_size > 10000)

                # Switch back to tab 0 for Light filter render
                sv.tabs.setCurrentIndex(0)
                ThemeManager.apply_theme("olympic_white", self.app, animate=False)
                self.app.processEvents()
                p_light = ARTIFACT_DIR / "qa_sms_view_filter_light.png"
                img_light = sv.grab().toImage()
                img_light.save(str(p_light))
                self.assertTrue(p_light.exists() and p_light.stat().st_size > 10000)
                self.assertNotEqual(
                    img_dark.bits().asstring(img_dark.sizeInBytes()),
                    img_light.bits().asstring(img_light.sizeInBytes()),
                )

                sv.close()
                sv.deleteLater()
                self.app.processEvents()
                ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        finally:
            engine.dispose()
            if os.path.exists(db_path):
                os.unlink(db_path)

    def test_02_duplicate_dialog_flow_and_renders(self):
        dups = [
            {
                "name": "آرش راد",
                "phone": "09121110001",
                "normalized_phone": "09121110001",
                "last_sent_display": "1405/10/03 - 14:35",
                "message_type_fa": "یادآوری شهریه",
                "window_hours": 168,
            },
            {
                "name": "سارا مرادی",
                "phone": "09121110002",
                "normalized_phone": "09121110002",
                "last_sent_display": "1405/10/02 - 09:12",
                "message_type_fa": "یادآوری شهریه",
                "window_hours": 168,
            },
            {
                "name": "پویا کریمی",
                "phone": "09121110003",
                "normalized_phone": "09121110003",
                "last_sent_display": "1405/09/30 - 19:48",
                "message_type_fa": "یادآوری شهریه",
                "window_hours": 168,
            },
        ]
        all_rec = [
            {"name": "آرش راد", "phone": "09121110001"},
            {"name": "سارا مرادی", "phone": "09121110002"},
            {"name": "پویا کریمی", "phone": "09121110003"},
            {"name": "میلاد حسینی", "phone": "09121110099"},
        ]

        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        dlg = DuplicateSmsWarningDialog(dups, total_selected=4, message_type="tuition")
        dlg.show()
        self.app.processEvents()

        # Default unchecked -> only 1 non-duplicate remains
        self.assertEqual(dlg.get_final_send_count(), 1)
        self.assertTrue(dlg.btn_confirm.isEnabled())
        self.assertIn("۱", dlg.btn_confirm.text())
        self.assertEqual(len(dlg.get_included_duplicate_phones()), 0)
        self.assertEqual(len(dlg.get_excluded_duplicate_phones()), 3)
        self.assertEqual([r["name"] for r in dlg.filter_recipients(all_rec)], ["میلاد حسینی"])
        for chk in dlg.row_checkboxes:
            self.assertGreaterEqual(chk.width(), 22)
            self.assertGreaterEqual(chk.height(), 22)

        # Capture full Light PNG (all unchecked)
        ThemeManager.apply_theme("olympic_white", self.app, animate=False)
        self.app.processEvents()
        p_light = ARTIFACT_DIR / "qa_sms_duplicate_dialog_light.png"
        img_light = dlg.grab().toImage()
        img_light.save(str(p_light))
        self.assertTrue(p_light.exists() and p_light.stat().st_size > 10000)

        # Check row 1 so Dark PNG & zoomed checkbox crop verify BOTH unchecked and checked states
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        dlg.row_checkboxes[1].setChecked(True)
        QApplication.sendEvent(dlg.btn_confirm, QEnterEvent(QPointF(10, 10), QPointF(10, 10), QPointF(10, 10)))
        self.app.processEvents()
        self.assertEqual(dlg.get_final_send_count(), 2)
        p_dark = ARTIFACT_DIR / "qa_sms_duplicate_dialog_dark.png"
        img_dark = dlg.grab().toImage()
        img_dark.save(str(p_dark))
        self.assertTrue(p_dark.exists() and p_dark.stat().st_size > 10000)
        self.assertNotEqual(
            img_dark.bits().asstring(img_dark.sizeInBytes()),
            img_light.bits().asstring(img_light.sizeInBytes()),
        )

        # Zoomed crop of column 0 (checkbox column + right table border) scaled 3x for crisp inspection
        tbl_rect = dlg.table.geometry()
        dpr = img_dark.devicePixelRatio() or 1.0
        col0_w = max(120, dlg.table.columnWidth(0) + 28)
        crop_x = int(max(0, (tbl_rect.right() - col0_w)) * dpr)
        crop_y = int(max(0, tbl_rect.top()) * dpr)
        crop_w = int(min(col0_w + 18, dlg.width() - (crop_x / dpr)) * dpr)
        crop_h = int(min(dlg.table.horizontalHeader().height() + 40 * 3 + 24, dlg.height() - (crop_y / dpr)) * dpr)
        zoom_img = img_dark.copy(crop_x, crop_y, crop_w, crop_h)
        zoom_img = zoom_img.scaled(
            zoom_img.width() * 3,
            zoom_img.height() * 3,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.FastTransformation,
        )
        p_zoom = ARTIFACT_DIR / "qa_sms_duplicate_checkbox_zoom_dark.png"
        zoom_img.save(str(p_zoom))
        self.assertTrue(p_zoom.exists() and p_zoom.stat().st_size > 2000)

        # Reset row 1 unchecked before quick-button checks
        dlg.row_checkboxes[1].setChecked(False)
        self.app.processEvents()

        # Check all / uncheck all quick buttons
        dlg.btn_check_all.click()
        self.app.processEvents()
        self.assertEqual(dlg.get_final_send_count(), 4)
        dlg.btn_uncheck_all.click()
        self.app.processEvents()
        self.assertEqual(dlg.get_final_send_count(), 1)

        # Clean close + post-close theme switch safety
        dlg.close()
        dlg.deleteLater()
        self.app.processEvents()
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)

        # Edge case: 0 non-duplicates + all unchecked -> CTA disabled!
        dlg_zero = DuplicateSmsWarningDialog(dups, total_selected=3, message_type="tuition")
        dlg_zero.show()
        self.app.processEvents()
        self.assertEqual(dlg_zero.get_final_send_count(), 0)
        self.assertFalse(dlg_zero.btn_confirm.isEnabled())
        dlg_zero.close()
        dlg_zero.deleteLater()
        self.app.processEvents()

    def test_03_execute_broadcast_send_calls_dedup_before_balance_check(self):
        db_path, engine, Session = self._seed_members_db()
        try:
            call_order = []

            def _fake_find_dups(recipients, msg_type):
                call_order.append(("find_dups", len(recipients), msg_type))
                return [
                    {
                        "name": "آرش راد",
                        "phone": "09121110001",
                        "normalized_phone": "09121110001",
                        "last_sent_display": "1405/10/03 - 14:35",
                        "message_type_fa": "یادآوری شهریه",
                        "window_hours": 168,
                    }
                ]

            def _fake_warning(*_args, **_kwargs):
                call_order.append(("balance_warning",))
                return QMessageBox.StandardButton.Ok

            with patch.object(db_conn, "SessionLocal", Session), \
                 patch.object(db_conn, "engine", engine), \
                 patch("nemov.database.connection.get_session", side_effect=Session), \
                 patch("nemov.services.member_service.get_session", side_effect=Session), \
                 patch.object(SmsService, "get_balance", return_value={"success": True, "remaining": 0, "used": 0}), \
                 patch.object(SmsService, "get_wallet_balance", return_value={"success": True, "balance_toman": 0}), \
                 patch.object(SmsService, "get_history", return_value=[]), \
                 patch.object(SmsService, "find_recent_duplicate_recipients", side_effect=_fake_find_dups), \
                 patch.object(DuplicateSmsWarningDialog, "exec", return_value=QDialog.DialogCode.Rejected), \
                 patch.object(QMessageBox, "warning", side_effect=_fake_warning), \
                 patch.object(QMessageBox, "information", return_value=QMessageBox.StandardButton.Ok):
                sv = SmsView()
                sv._balance_data = {"remaining": 0}
                sv.combo_templates.setCurrentIndex(sv.combo_templates.findData("tuition"))
                sv.combo_member_filter.setCurrentIndex(sv.combo_member_filter.findData("active"))
                self.app.processEvents()

                # Dedup runs FIRST and dialog Rejected aborts cleanly BEFORE balance warning!
                sv.execute_broadcast_send()
                self.assertEqual(call_order, [("find_dups", 1, "tuition")])

                sv.close()
                sv.deleteLater()
                self.app.processEvents()
        finally:
            engine.dispose()
            if os.path.exists(db_path):
                os.unlink(db_path)


if __name__ == "__main__":
    unittest.main()
