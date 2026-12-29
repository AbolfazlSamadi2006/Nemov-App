"""Regression tests for the 9 active/expired status, merge, notification, and UI fixes."""

import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

_OWN_TMP_DIR = None
if "NEMOV_TEST_DB_PATH" not in os.environ:
    _OWN_TMP_DIR = tempfile.TemporaryDirectory(prefix="nemov_status9_qa_")
    os.environ["NEMOV_TEST_DB_PATH"] = str(Path(_OWN_TMP_DIR.name) / "test_nemov.db")
os.environ.setdefault("NEMOV_TEST_ISOLATE_DRAFTS", "1")

from PyQt6.QtCore import QCoreApplication, QEvent, Qt
from PyQt6.QtGui import QFont, QFontDatabase, QFontMetrics
from PyQt6.QtWidgets import QApplication
from sqlalchemy import text

import nemov.database.connection as db_conn
from nemov.auth.authentication import CurrentUser
from nemov.models.database_models import Member, NotificationHistory, User
from nemov.services.db_merge_service import merge_sqlite_databases
from nemov.services.member_service import MemberService
from nemov.services.notification_service import NotificationService
from nemov.utils.jalali_date import add_days_shamsi, add_months_shamsi, get_today_shamsi
from nemov.utils.security import hash_password
from nemov.utils.theme_manager import ThemeManager
from nemov.views.dashboard_view import DashboardView
from nemov.views.member_form_dialog import MemberFormDialog
from nemov.views.member_list_view import MemberListView
from nemov.views.sms_view import SmsView


class TestActiveExpiredAndUiFixes(unittest.TestCase):
    """Covers all 9 newly fixed bugs across Jalali dates, services, dialogs, and views."""

    @classmethod
    def setUpClass(cls):
        db_conn.Base.metadata.create_all(bind=db_conn.engine)
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        for fp in (
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Regular.ttf",
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Bold.ttf",
        ):
            if fp.exists():
                fid = QFontDatabase.addApplicationFont(str(fp))
                if fid >= 0:
                    fams = QFontDatabase.applicationFontFamilies(fid)
                    if fams:
                        cls.app.setFont(QFont(fams[0], 10))
                        break

    @classmethod
    def tearDownClass(cls):
        if _OWN_TMP_DIR is not None:
            try:
                db_conn.engine.dispose()
            except Exception:
                pass
            _OWN_TMP_DIR.cleanup()

    def setUp(self):
        self._widgets = []
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        session = db_conn.get_session()
        try:
            session.execute(text("DELETE FROM notification_history"))
            session.execute(text("DELETE FROM health_records"))
            session.execute(text("DELETE FROM members"))
            session.execute(text("DELETE FROM users"))
            session.commit()
            admin = User(
                username="admin_fix9",
                password_hash=hash_password("pw"),
                full_name="مدیر تست",
                role="admin",
            )
            session.add(admin)
            session.commit()
            session.refresh(admin)
            CurrentUser.set(admin)
        finally:
            session.close()

    def tearDown(self):
        for w in reversed(self._widgets):
            try:
                w.close()
                w.deleteLater()
            except Exception:
                pass
        self._widgets = []
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)

    def test_01_add_months_shamsi_leap_year_esfand(self):
        # 1403 is a Jalali leap year (30 Esfand); 1404 is non-leap (29 Esfand)
        self.assertEqual(add_months_shamsi("1403/11/30", 1), "1403/12/30")
        self.assertEqual(add_months_shamsi("1404/11/30", 1), "1404/12/29")
        self.assertEqual(add_months_shamsi("1403/12/30", 12), "1404/12/29")

    def test_02_upcoming_birthday_skips_stale_expired_and_empty_expiry(self):
        today = get_today_shamsi()
        session = db_conn.get_session()
        try:
            # Stale active in DB but expired yesterday
            m_stale_expired = Member(
                first_name="منقضی",
                last_name="قدیمی",
                phone="09120001001",
                birth_date_shamsi=f"1375/{today[5:]}",
                membership_start_shamsi=add_days_shamsi(today, -40),
                membership_expire_shamsi=add_days_shamsi(today, -1),
                status="active",
            )
            # Stale active in DB with empty expiry
            m_empty_exp = Member(
                first_name="بدون",
                last_name="انقضا",
                phone="09120001002",
                birth_date_shamsi=f"1376/{today[5:]}",
                membership_start_shamsi=add_days_shamsi(today, -10),
                membership_expire_shamsi="",
                status="active",
            )
            # Valid active member with birthday today
            m_valid = Member(
                first_name="فعال",
                last_name="تولد",
                phone="09120001003",
                birth_date_shamsi=f"1377/{today[5:]}",
                membership_start_shamsi=today,
                membership_expire_shamsi=add_days_shamsi(today, 15),
                status="active",
            )
            session.add_all([m_stale_expired, m_empty_exp, m_valid])
            session.commit()
            valid_id = m_valid.id
        finally:
            session.close()

        bdays = MemberService.get_upcoming_birthday_members(days_ahead=1, include_today=True)
        self.assertEqual([m.id for m, _d in bdays], [valid_id])

    def test_03_notification_service_normalizes_expiry_key_no_duplicates(self):
        today = get_today_shamsi()
        session = db_conn.get_session()
        try:
            # Build unpadded date string from today (e.g. "1405/10/9" or "1405/1/5")
            y, mo, da = [int(x) for x in today.split("/")]
            unpadded_today = f"{y}/{mo}/{da}"
            m = Member(
                first_name="سارا",
                last_name="اعلان",
                phone="09120002001",
                membership_start_shamsi=add_days_shamsi(today, -30),
                membership_expire_shamsi=unpadded_today,
                status="active",
            )
            session.add(m)
            session.commit()
            mid = m.id
        finally:
            session.close()

        NotificationService.sync_and_get_unread_sidebar_notifications()

        # Update DB row to zero-padded form and sync again -> must NOT duplicate
        session = db_conn.get_session()
        try:
            m_row = session.query(Member).filter_by(id=mid).first()
            m_row.membership_expire_shamsi = today
            session.commit()
        finally:
            session.close()

        NotificationService.sync_and_get_unread_sidebar_notifications()

        session = db_conn.get_session()
        try:
            recs = [
                r for r in session.query(NotificationHistory).filter_by(member_id=mid).all()
                if (r.notif_key or "").startswith(f"exp_{mid}_")
            ]
            self.assertEqual(len(recs), 1)
            self.assertEqual(recs[0].notif_key, f"exp_{mid}_{today}_{today}_0")
        finally:
            session.close()

    def test_04_sms_view_resolve_member_status_empty_expiry_is_expired(self):
        dummy_self = SimpleNamespace()
        m_stale = SimpleNamespace(status="active", membership_expire_shamsi="")
        m_blank = SimpleNamespace(status="active", membership_expire_shamsi="   ")
        m_arch = SimpleNamespace(status="archived", membership_expire_shamsi="")
        self.assertEqual(SmsView._resolve_member_status(dummy_self, m_stale), "expired")
        self.assertEqual(SmsView._resolve_member_status(dummy_self, m_blank), "expired")
        self.assertEqual(SmsView._resolve_member_status(dummy_self, m_arch), "archived")

    def test_05_member_form_sidebar_live_info_empty_expiry_shows_expired(self):
        with (
            patch("nemov.services.draft_service.DraftService.list_drafts", return_value=[]),
            patch("nemov.services.draft_service.DraftService.save_draft"),
            patch("nemov.services.draft_service.DraftService.delete_draft"),
        ):
            dlg = MemberFormDialog()
            self._widgets.append(dlg)
            dlg.picker_expire.setText("")
            idx_act = dlg.combo_status.findData("active")
            dlg.combo_status.setCurrentIndex(idx_act)
            dlg._update_sidebar_live_info()
            self.assertEqual(dlg.lbl_sidebar_status.text(), "منقضی شده")

    def test_06_db_merge_service_compares_normalized_dates_chronologically(self):
        tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_merge_dates_"))
        try:
            local_db = tmp_dir / "local.db"
            remote_db = tmp_dir / "remote.db"
            out_db = tmp_dir / "merged.db"

            def _init_member_db(path: Path, exp: str, status: str):
                db_url = f"sqlite:///{path.as_posix()}"
                from sqlalchemy import create_engine
                eng = create_engine(db_url)
                db_conn.Base.metadata.create_all(bind=eng)
                eng.dispose()
                con = sqlite3.connect(str(path))
                con.execute(
                    "INSERT INTO members (first_name, last_name, phone, membership_start_shamsi, membership_expire_shamsi, status) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    ("مهدی", "مرج", "09123334455", "1405/01/01", exp, status),
                )
                con.commit()
                con.close()

            # Lexicographically "1405/2/05" > "1405/10/01" — chronological winner MUST be "1405/10/01"
            _init_member_db(local_db, "1405/2/05", "expired")
            _init_member_db(remote_db, "1405/10/01", "active")

            merge_sqlite_databases(local_db, remote_db, out_db)

            con = sqlite3.connect(str(out_db))
            row = con.execute("SELECT membership_expire_shamsi, status FROM members WHERE phone='09123334455'").fetchone()
            con.close()
            self.assertEqual(row[0], "1405/10/01")
            self.assertEqual(row[1], "active")
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def test_07_member_list_and_dashboard_persian_digits_col_width_and_light_disabled_delete(self):
        today = get_today_shamsi()
        session = db_conn.get_session()
        try:
            session.add(Member(
                first_name="کامران",
                last_name="انقضا",
                phone="09120007001",
                membership_start_shamsi=add_days_shamsi(today, -27),
                membership_expire_shamsi=add_days_shamsi(today, 3),
                status="active",
            ))
            session.add(Member(
                first_name="آرش",
                last_name="فعال",
                phone="09120007002",
                membership_start_shamsi=today,
                membership_expire_shamsi=add_days_shamsi(today, 20),
                status="active",
            ))
            session.commit()
        finally:
            session.close()

        mlv = MemberListView()
        self._widgets.append(mlv)
        mlv.resize(1180, 600)
        mlv.show()
        self.app.processEvents()

        # Status column wide enough so "در آستانه انقضا (۳ روز) 🟡" does not elide
        col6_w = mlv.table.columnWidth(6)
        self.assertGreaterEqual(col6_w, 160)
        fm = QFontMetrics(mlv.table.font())
        exp_text = "در آستانه انقضا (۳ روز) 🟡"
        self.assertEqual(fm.elidedText(exp_text, Qt.TextElideMode.ElideRight, col6_w - 8), exp_text)

        texts = [mlv.table.item(r, 6).text() for r in range(mlv.table.rowCount())]
        self.assertTrue(any("۳ روز" in t for t in texts), texts)
        self.assertTrue(any("۲۰ روز" in t for t in texts), texts)

        # Light theme: btn_bulk_delete disabled style matches btn_bulk_archive (#CBD5E1 / #64748B)
        ThemeManager.apply_theme("olympic_white", self.app, animate=False)
        mlv._apply_theme_style()
        del_qss = mlv.btn_bulk_delete.styleSheet()
        self.assertIn("#CBD5E1", del_qss)
        self.assertIn("#64748B", del_qss)
        self.assertNotIn("border: dashed", del_qss)

        # DashboardView also uses Persian digits
        dv = DashboardView()
        self._widgets.append(dv)
        dv_texts = [dv.table.item(r, 5).text() for r in range(dv.table.rowCount())]
        self.assertTrue(any("۳ روز" in t for t in dv_texts), dv_texts)
        self.assertTrue(any("۲۰ روز" in t for t in dv_texts), dv_texts)


if __name__ == "__main__":
    unittest.main()
