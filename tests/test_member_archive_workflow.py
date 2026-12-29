"""Comprehensive workflow & regression tests for Member Archive & Active/Expired Status Fixes."""

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Ensure isolated DB & drafts even if invoked directly via python -m unittest
_OWN_TMP_DIR = None
if "NEMOV_TEST_DB_PATH" not in os.environ:
    _OWN_TMP_DIR = tempfile.TemporaryDirectory(prefix="nemov_archive_qa_")
    os.environ["NEMOV_TEST_DB_PATH"] = str(Path(_OWN_TMP_DIR.name) / "test_nemov.db")
os.environ.setdefault("NEMOV_TEST_ISOLATE_DRAFTS", "1")

from PyQt6.QtCore import QCoreApplication, QEvent, Qt
from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtWidgets import QApplication, QCheckBox, QDialog, QMessageBox, QPushButton, QWidget
from sqlalchemy import text

import nemov.database.connection as db_conn
from nemov.auth.authentication import CurrentUser
from nemov.models.database_models import Member, TuitionPayment, User
from nemov.services.accounting_service import AccountingService
from nemov.services.member_service import MemberService
from nemov.utils.jalali_date import add_days_shamsi, add_months_shamsi, get_today_shamsi
from nemov.utils.security import hash_password
from nemov.utils.theme_manager import ThemeManager

_FA_TRANS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def _to_en_digits_to_fa(s: str) -> str:
    return s.translate(_FA_TRANS)


class TestMemberArchiveWorkflow(unittest.TestCase):
    """End-to-end tests covering MemberService, MemberFormDialog, TuitionPaymentDialog, AccountingService, and MemberListView."""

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

        with db_conn.SessionLocal() as s:
            admin = s.query(User).filter(User.username == "archive_qa_admin").first()
            if not admin:
                admin = User(
                    username="archive_qa_admin",
                    password_hash=hash_password("QaPass123!"),
                    recovery_code=hash_password("123456"),
                    role="admin",
                    first_name="ادمین",
                    last_name="تست",
                    full_name="ادمین تست",
                    phone="09120009999",
                    is_active=True,
                )
                s.add(admin)
                s.commit()
                s.refresh(admin)
            cls.admin_id = admin.id

    @classmethod
    def tearDownClass(cls):
        CurrentUser.clear() if hasattr(CurrentUser, "clear") else None
        if _OWN_TMP_DIR is not None:
            try:
                db_conn.SessionLocal.remove()
                db_conn.engine.dispose()
            except Exception:
                pass
            shutil.rmtree(_OWN_TMP_DIR.name, ignore_errors=True)

    def setUp(self):
        self._widgets = []
        self._clear_tables()
        with db_conn.SessionLocal() as s:
            admin = s.get(User, self.admin_id)
            CurrentUser.set(admin)
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)

    def tearDown(self):
        for w in reversed(self._widgets):
            try:
                w.close()
                w.deleteLater()
            except Exception:
                pass
        self._widgets.clear()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()
        self._clear_tables()

    def _clear_tables(self):
        with db_conn.SessionLocal() as s:
            s.query(TuitionPayment).delete()
            s.query(Member).delete()
            s.commit()

    def _create_member(
        self,
        first_name="ورزشکار",
        last_name="تست",
        phone="09121112233",
        start=None,
        expire=None,
        status="active",
        tuition_fee=1500000,
    ):
        today = get_today_shamsi()
        data = {
            "first_name": first_name,
            "last_name": last_name,
            "phone": phone,
            "gender": "male",
            "membership_type": "12_sessions",
            "membership_start_shamsi": add_days_shamsi(today, -10) if start is None else start,
            "membership_expire_shamsi": add_days_shamsi(today, 20) if expire is None else expire,
            "tuition_fee": tuition_fee,
            "status": status,
            "user_id": self.admin_id,
        }
        return MemberService.create_member(data)

    def _raw_update_dates(self, member_id: int, start=None, expire=None, status=None):
        sets = []
        params = {"mid": member_id}
        if start is not None:
            sets.append("membership_start_shamsi = :st")
            params["st"] = start
        if expire is not None:
            sets.append("membership_expire_shamsi = :ex")
            params["ex"] = expire
        if status is not None:
            sets.append("status = :status")
            params["status"] = status
        with db_conn.SessionLocal() as s:
            s.execute(text(f"UPDATE members SET {', '.join(sets)} WHERE id = :mid"), params)
            s.commit()

    # ==================================================================
    # 1. MemberService archive/unarchive & active/expired edge cases
    # ==================================================================
    def test_01_service_archive_and_unarchive_persistence(self):
        today = get_today_shamsi()
        m_future = self._create_member("سعید", "فعال", "09121110001", expire=add_days_shamsi(today, 15))
        m_past = self._create_member("رضا", "منقضی", "09121110002", start=add_days_shamsi(today, -40), expire=add_days_shamsi(today, -5))

        # Archive active member -> persists across get_all_members & get_member_by_id
        archived = MemberService.archive_member(m_future.id)
        self.assertEqual(archived.status, "archived")
        self.assertEqual(MemberService.get_member_by_id(m_future.id).status, "archived")
        all_arch = MemberService.get_all_members(status_filter="archived")
        self.assertEqual([m.id for m in all_arch], [m_future.id])

        # Unarchive future expiry -> restores "active"
        restored_active = MemberService.unarchive_member(m_future.id)
        self.assertEqual(restored_active.status, "active")
        self.assertEqual(MemberService.get_member_by_id(m_future.id).status, "active")

        # Archive expired member -> unarchive restores "expired"
        MemberService.archive_member(m_past.id)
        self.assertEqual(MemberService.get_member_by_id(m_past.id).status, "archived")
        restored_expired = MemberService.unarchive_member(m_past.id)
        self.assertEqual(restored_expired.status, "expired")
        self.assertEqual(MemberService.get_member_by_id(m_past.id).status, "expired")

    def test_02_service_unarchive_blank_start_fills_start_and_unsticks(self):
        today = get_today_shamsi()
        m1 = self._create_member("امیر", "بدون‌شروع", "09121110003", expire=add_days_shamsi(today, 10), status="archived")
        self._raw_update_dates(m1.id, start="", status="archived")

        restored = MemberService.unarchive_member(m1.id)
        self.assertNotEqual(restored.status, "archived")
        self.assertEqual(restored.status, "active")
        self.assertTrue(bool((restored.membership_start_shamsi or "").strip()))

        # Both start and expire blank -> fills both with reg_date/today and resolves cleanly to "active"
        m2 = self._create_member("مهدی", "بدون‌تاریخ", "09121110004", status="archived")
        self._raw_update_dates(m2.id, start="   ", expire="", status="archived")

        restored2 = MemberService.unarchive_member(m2.id)
        self.assertNotEqual(restored2.status, "archived")
        self.assertTrue(bool((restored2.membership_start_shamsi or "").strip()))
        self.assertTrue(bool((restored2.membership_expire_shamsi or "").strip()))
        self.assertEqual(restored2.status, "active")

    def test_03_service_active_expired_boundaries_and_persian_digits(self):
        today = get_today_shamsi()

        # Empty / whitespace expire with non-empty start MUST resolve to "expired" (never "active")
        m_empty_exp = self._create_member("پویا", "بی‌انقضا", "09121110010", start=add_days_shamsi(today, -5), expire=add_days_shamsi(today, 10))
        self._raw_update_dates(m_empty_exp.id, expire="", status="active")
        self.assertEqual(MemberService.get_member_by_id(m_empty_exp.id).status, "expired")
        fetched = {m.id: m.status for m in MemberService.get_all_members()}
        self.assertEqual(fetched[m_empty_exp.id], "expired")
        # Whitespace-only expiry + update_member
        self._raw_update_dates(m_empty_exp.id, expire="   ", status="active")
        self.assertEqual(MemberService.update_member(m_empty_exp.id, {"job": "مربی"}).status, "expired")

        # Boundary dates
        m_today = self._create_member("روز", "صفر", "09121110011", start=add_days_shamsi(today, -30), expire=today)
        m_yest = self._create_member("روز", "منفییک", "09121110012", start=add_days_shamsi(today, -31), expire=add_days_shamsi(today, -1))
        m_p5 = self._create_member("روز", "پنج", "09121110013", start=add_days_shamsi(today, -25), expire=add_days_shamsi(today, 5))
        m_p6 = self._create_member("روز", "شش", "09121110014", start=add_days_shamsi(today, -24), expire=add_days_shamsi(today, 6))
        m_fa = self._create_member(
            "ارقام",
            "فارسی",
            "۰۹۱۲۱۱۱۰۰۱۵",
            start=_to_en_digits_to_fa(add_days_shamsi(today, -10)),
            expire=_to_en_digits_to_fa(add_days_shamsi(today, 3)),
        )
        m_no_start = self._create_member("بدون", "شروع", "09121110016", start="", expire="")
        m_past_start_empty_exp = self._create_member(
            "شروع",
            "گذشته",
            "09121110017",
            start=add_days_shamsi(today, -5),
            expire="",
        )
        # Note (#262 spec): create_member sets exp_date = raw_exp or start_date.
        # Past start + empty exp -> expired; today/future start + empty exp -> exp_date == start_date -> active.
        m_today_start_empty_exp = self._create_member(
            "شروع",
            "امروز",
            "09121110018",
            start=today,
            expire="",
        )

        self.assertEqual(m_today.status, "active")
        self.assertEqual(m_yest.status, "expired")
        self.assertEqual(m_p5.status, "active")
        self.assertEqual(m_p6.status, "active")
        self.assertEqual(m_fa.status, "active")
        self.assertEqual(m_fa.phone, "09121110015")
        self.assertEqual(m_no_start.status, "archived")
        self.assertTrue(bool(m_no_start.membership_start_shamsi))
        self.assertTrue(bool(m_no_start.membership_expire_shamsi))
        self.assertEqual(m_past_start_empty_exp.status, "expired")
        self.assertEqual(m_today_start_empty_exp.status, "active")

        # Filter sets
        exp_soon_ids = {m.id for m in MemberService.get_all_members(status_filter="expiring_soon")}
        self.assertIn(m_today.id, exp_soon_ids)
        self.assertIn(m_p5.id, exp_soon_ids)
        self.assertIn(m_fa.id, exp_soon_ids)
        self.assertNotIn(m_yest.id, exp_soon_ids)
        self.assertNotIn(m_p6.id, exp_soon_ids)
        self.assertNotIn(m_no_start.id, exp_soon_ids)

        expired_ids = {m.id for m in MemberService.get_all_members(status_filter="expired")}
        self.assertEqual(expired_ids, {m_empty_exp.id, m_yest.id, m_past_start_empty_exp.id})

        archived_ids = {m.id for m in MemberService.get_all_members(status_filter="archived")}
        self.assertEqual(archived_ids, {m_no_start.id})

        active_ids = {m.id for m in MemberService.get_all_members(status_filter="active")}
        self.assertEqual(active_ids, {m_today.id, m_p5.id, m_p6.id, m_fa.id, m_today_start_empty_exp.id})

        all_ids = {m.id for m in MemberService.get_all_members(status_filter="all")}
        self.assertEqual(all_ids, active_ids | expired_ids | archived_ids)

    # ==================================================================
    # 2. MemberFormDialog status preservation & clearing rules
    # ==================================================================
    def test_04_member_form_preserves_archived_and_handles_empty_dates(self):
        from nemov.views.member_form_dialog import MemberFormDialog

        today = get_today_shamsi()
        with patch.object(MemberFormDialog, "_init_draft_persistence", return_value=None):
            dlg = MemberFormDialog()
        self._widgets.append(dlg)

        # Select archived manually -> changing start, expire, duration pills, or membership type MUST keep "archived"
        idx_arch = dlg.combo_status.findData("archived")
        dlg.combo_status.setCurrentIndex(idx_arch)
        dlg.picker_start.setText(add_days_shamsi(today, -2))
        self.assertEqual(dlg.combo_status.currentData(), "archived")
        dlg.picker_expire.setText(add_days_shamsi(today, 25))
        self.assertEqual(dlg.combo_status.currentData(), "archived")
        for btn in (dlg.btn_dur_1m, dlg.btn_dur_3m, dlg.btn_dur_6m):
            btn.click()
            self.assertEqual(dlg.combo_status.currentData(), "archived")
        dlg.combo_membership.setCurrentIndex(3)
        self.assertEqual(dlg.combo_status.currentData(), "archived")

        # Switch back to active, clear start -> becomes archived
        dlg.combo_status.setCurrentIndex(dlg.combo_status.findData("active"))
        dlg.picker_start.setText("")
        self.assertEqual(dlg.combo_status.currentData(), "archived")

        # Set non-empty start + future expire and switch to active, then clear expire -> becomes "expired" (NOT "active")
        dlg.picker_start.setText(today)
        dlg.combo_status.setCurrentIndex(dlg.combo_status.findData("active"))
        dlg.picker_expire.setText(add_days_shamsi(today, 20))
        self.assertEqual(dlg.combo_status.currentData(), "active")
        dlg.picker_expire.setText("")
        self.assertEqual(dlg.combo_status.currentData(), "expired")
        self.assertIn("منقضی", dlg.lbl_sidebar_status.text())

        # Empty start date & archived member edited -> switching status to "active" saves cleanly without locking to archived
        m_arch = self._create_member("فرهاد", "آرشیوی", "09122220001", expire=add_days_shamsi(today, 12), status="archived")
        self._raw_update_dates(m_arch.id, start="", status="archived")
        m_arch_obj = MemberService.get_member_by_id(m_arch.id)
        m_arch_obj.membership_start_shamsi = ""

        with patch.object(MemberFormDialog, "_init_draft_persistence", return_value=None):
            dlg_edit = MemberFormDialog(member_data=m_arch_obj)
        self._widgets.append(dlg_edit)
        dlg_edit.picker_start.setText("")
        dlg_edit.combo_status.setCurrentIndex(dlg_edit.combo_status.findData("active"))
        with patch("nemov.views.member_form_dialog.QMessageBox.information"), \
             patch("nemov.views.member_form_dialog.QMessageBox.warning"), \
             patch("nemov.views.member_form_dialog.QMessageBox.critical"):
            dlg_edit.save()
        reloaded = MemberService.get_member_by_id(m_arch.id)
        self.assertEqual(reloaded.status, "active")
        self.assertTrue(bool((reloaded.membership_start_shamsi or "").strip()))

    # ==================================================================
    # 3. TuitionPaymentDialog & AccountingService
    # ==================================================================
    def test_05_tuition_dialog_extend_checked_vs_unchecked_and_payment_types(self):
        from nemov.views.components.tuition_payment_dialog import TuitionPaymentDialog

        today = get_today_shamsi()
        past_exp = add_days_shamsi(today, -15)

        for idx, pay_type in enumerate(("شهریه دوره ماهانه", "شهریه تک جلسه")):
            # Case A: chk_extend=True on archived expired member -> extends expiry & unarchives to "active"
            m_ext = self._create_member(
                "تمدید",
                f"نوع{idx}",
                f"0912333000{idx}",
                start=add_days_shamsi(today, -45),
                expire=past_exp,
                status="archived",
            )
            dlg = TuitionPaymentDialog(member_id=m_ext.id)
            self._widgets.append(dlg)
            dlg.combo_type.setCurrentText(pay_type)
            dlg.chk_extend.setChecked(True)
            dlg.txt_amount.setText("1,800,000")
            dlg.date_picker.setText(today)
            with patch("nemov.views.components.tuition_payment_dialog.QMessageBox.information"), \
                 patch("nemov.views.components.tuition_payment_dialog.QMessageBox.warning"), \
                 patch("nemov.views.components.tuition_payment_dialog.QMessageBox.critical"):
                dlg.save_payment()
            after_ext = MemberService.get_member_by_id(m_ext.id)
            self.assertEqual(after_ext.status, "active", f"{pay_type} with chk_extend=True must unarchive")
            self.assertEqual(after_ext.membership_expire_shamsi, add_months_shamsi(today, 1))

            # Case B: chk_extend=False on expired AND archived members -> does NOT extend or flip status
            for st_idx, orig_status in enumerate(("expired", "archived")):
                m_no = self._create_member(
                    "بدون",
                    f"{orig_status}{idx}",
                    f"091233301{idx}{st_idx}",
                    start=add_days_shamsi(today, -45),
                    expire=past_exp,
                    status=orig_status,
                )
                dlg_no = TuitionPaymentDialog(member_id=m_no.id)
                self._widgets.append(dlg_no)
                dlg_no.combo_type.setCurrentText(pay_type)
                dlg_no.chk_extend.setChecked(False)
                dlg_no.txt_amount.setText("900,000")
                dlg_no.date_picker.setText(today)
                with patch("nemov.views.components.tuition_payment_dialog.QMessageBox.information"), \
                     patch("nemov.views.components.tuition_payment_dialog.QMessageBox.warning"), \
                     patch("nemov.views.components.tuition_payment_dialog.QMessageBox.critical"):
                    dlg_no.save_payment()
                after_no = MemberService.get_member_by_id(m_no.id)
                self.assertEqual(after_no.membership_expire_shamsi, past_exp)
                self.assertEqual(after_no.status, orig_status, f"{pay_type} with chk_extend=False must keep {orig_status}")

        # Case C: chk_extend=True on archived member with blank start date fills start and unarchives
        m_blank = self._create_member("آرش", "بی‌شروع", "09123330200", expire=past_exp, status="archived")
        self._raw_update_dates(m_blank.id, start="", status="archived")
        dlg_b = TuitionPaymentDialog(member_id=m_blank.id)
        self._widgets.append(dlg_b)
        dlg_b.combo_type.setCurrentText("شهریه دوره ماهانه")
        dlg_b.chk_extend.setChecked(True)
        dlg_b.txt_amount.setText("1,500,000")
        dlg_b.date_picker.setText(today)
        with patch("nemov.views.components.tuition_payment_dialog.QMessageBox.information"), \
             patch("nemov.views.components.tuition_payment_dialog.QMessageBox.warning"), \
             patch("nemov.views.components.tuition_payment_dialog.QMessageBox.critical"):
            dlg_b.save_payment()
        after_b = MemberService.get_member_by_id(m_blank.id)
        self.assertEqual(after_b.status, "active")
        self.assertEqual(after_b.membership_start_shamsi, today)

    def test_06_accounting_service_auto_extend_default_and_backdated_payment(self):
        today = get_today_shamsi()
        past_exp = add_days_shamsi(today, -10)

        # Default auto_extend=True preserves +1 month renewal and activates
        m1 = self._create_member("علی", "تمدید", "09124440001", start=add_days_shamsi(today, -40), expire=past_exp, status="expired")
        AccountingService.add_tuition_payment(m1.id, 1200000, today, user_id=self.admin_id, payment_type="شهریه دوره ماهانه")
        m1_after = MemberService.get_member_by_id(m1.id)
        self.assertEqual(m1_after.membership_expire_shamsi, add_months_shamsi(today, 1))
        self.assertEqual(m1_after.status, "active")

        # Backdated payment whose +1 month expiry is still in the past -> status MUST be "expired" (not "active")
        old_pay_date = add_days_shamsi(today, -90)
        m2 = self._create_member("حسین", "گذشته", "09124440002", start=add_days_shamsi(today, -120), expire=add_days_shamsi(today, -95), status="archived")
        AccountingService.add_tuition_payment(m2.id, 1000000, old_pay_date, user_id=self.admin_id, payment_type="شهریه دوره ماهانه")
        m2_after = MemberService.get_member_by_id(m2.id)
        self.assertEqual(m2_after.membership_expire_shamsi, add_months_shamsi(old_pay_date, 1))
        self.assertEqual(m2_after.status, "expired")

        # Explicit auto_extend=False does NOT modify expiry or status
        m3 = self._create_member("مرتضی", "آرشیو", "09124440003", start=add_days_shamsi(today, -40), expire=past_exp, status="archived")
        AccountingService.add_tuition_payment(
            m3.id, 1000000, today, user_id=self.admin_id, payment_type="شهریه دوره ماهانه", auto_extend=False
        )
        m3_after = MemberService.get_member_by_id(m3.id)
        self.assertEqual(m3_after.membership_expire_shamsi, past_exp)
        self.assertEqual(m3_after.status, "archived")

    # ==================================================================
    # 4. MemberListView bulk archive/unarchive, filters, actions & theme
    # ==================================================================
    def _set_row_checked(self, view, member_id: int, checked: bool = True):
        for r in range(view.table.rowCount()):
            cw = view.table.cellWidget(r, 0)
            if cw:
                chk = cw.findChild(QCheckBox)
                if chk and chk.property("item_id") == member_id:
                    chk.setChecked(checked)
                    return
        self.fail(f"Row for member_id={member_id} not found")

    def test_07_member_list_bulk_archive_unarchive_mixed_and_filters(self):
        from nemov.views.member_list_view import MemberListView

        today = get_today_shamsi()
        m_act = self._create_member("بهرام", "فعال", "09125550001", expire=add_days_shamsi(today, 20))
        m_soon = self._create_member("پدرام", "انقضا", "09125550002", expire=add_days_shamsi(today, 3))
        m_exp = self._create_member("کامران", "منقضی", "09125550003", start=add_days_shamsi(today, -40), expire=add_days_shamsi(today, -5))
        m_arch = self._create_member("شهاب", "آرشیو", "09125550004", expire=add_days_shamsi(today, 15), status="archived")

        host = QWidget()
        host.view_dashboard = MagicMock()
        view = MemberListView(host)
        self._widgets.append(host)
        host.resize(1180, 700)
        view.resize(1180, 700)
        host.show()
        self.app.processEvents()

        # Starts disabled in "all", includes archived member, and keeps 4 row action buttons
        self.assertFalse(view.btn_bulk_archive.isEnabled())
        self.assertEqual(view.btn_bulk_archive.text(), "📦 آرشیو انتخاب‌شده‌ها")
        self.assertEqual(view.table.rowCount(), 4)
        for r in range(view.table.rowCount()):
            btns = view.table.cellWidget(r, 7).findChildren(QPushButton)
            self.assertEqual(len(btns), 4)
            self.assertEqual([b.text().split()[-1] for b in btns], ["شهریه", "پرونده", "ویرایش", "حذف"])

        # Filter checks
        expected_filters = {
            "all": {m_act.id, m_soon.id, m_exp.id, m_arch.id},
            "active": {m_act.id, m_soon.id},
            "expiring_soon": {m_soon.id},
            "expired": {m_exp.id},
            "archived": {m_arch.id},
        }
        for fkey, exp_ids in expected_filters.items():
            view.combo_status.setCurrentIndex(view.combo_status.findData(fkey))
            self.app.processEvents()
            got_ids = {
                view.table.cellWidget(r, 0).findChild(QCheckBox).property("item_id")
                for r in range(view.table.rowCount())
            }
            self.assertEqual(got_ids, exp_ids, f"Filter {fkey!r} mismatch")
            if fkey == "archived":
                self.assertEqual(view.btn_bulk_archive.text(), "♻️ خروج از آرشیو")
                self.assertFalse(view.btn_bulk_archive.isEnabled())
            else:
                self.assertEqual(view.btn_bulk_archive.text(), "📦 آرشیو انتخاب‌شده‌ها")
                self.assertFalse(view.btn_bulk_archive.isEnabled())

        # Back to "all": mixed selection (1 active + 1 archived) -> archive button with count ۲
        view.combo_status.setCurrentIndex(view.combo_status.findData("all"))
        self.app.processEvents()
        self._set_row_checked(view, m_act.id, True)
        self._set_row_checked(view, m_arch.id, True)
        self.assertTrue(view.btn_bulk_archive.isEnabled())
        self.assertEqual(view.btn_bulk_archive.text(), "📦 آرشیو انتخاب‌شده‌ها (۲)")

        # Select ONLY archived row inside "all" -> switches to unarchive button (۱)
        self._set_row_checked(view, m_act.id, False)
        self.assertTrue(view.btn_bulk_archive.isEnabled())
        self.assertEqual(view.btn_bulk_archive.text(), "♻️ خروج از آرشیو (۱)")

        # Confirm No -> does NOT unarchive
        with patch("nemov.views.member_list_view.QMessageBox.question", return_value=QMessageBox.StandardButton.No):
            view.bulk_toggle_archive_members()
        self.assertEqual(MemberService.get_member_by_id(m_arch.id).status, "archived")
        host.view_dashboard.refresh_dashboard.assert_not_called()

        # Confirm Yes -> unarchives and refreshes dashboard
        with patch("nemov.views.member_list_view.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            view.bulk_toggle_archive_members()
        self.assertEqual(MemberService.get_member_by_id(m_arch.id).status, "active")
        host.view_dashboard.refresh_dashboard.assert_called_once()
        host.view_dashboard.reset_mock()

        # Select active + expired rows -> archives both & refreshes dashboard
        self._set_row_checked(view, m_act.id, True)
        self._set_row_checked(view, m_exp.id, True)
        self.assertEqual(view.btn_bulk_archive.text(), "📦 آرشیو انتخاب‌شده‌ها (۲)")
        with patch("nemov.views.member_list_view.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            view.bulk_toggle_archive_members()
        self.assertEqual(MemberService.get_member_by_id(m_act.id).status, "archived")
        self.assertEqual(MemberService.get_member_by_id(m_exp.id).status, "archived")
        host.view_dashboard.refresh_dashboard.assert_called_once()
        host.view_dashboard.reset_mock()

        # Switch to "archived" filter, select all -> unarchives restoring m_act="active" and m_exp="expired"
        view.combo_status.setCurrentIndex(view.combo_status.findData("archived"))
        self.app.processEvents()
        view.chk_select_all.setChecked(True)
        self.assertEqual(view.btn_bulk_archive.text(), "♻️ خروج از آرشیو (۲)")
        with patch("nemov.views.member_list_view.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            view.bulk_toggle_archive_members()
        self.assertEqual(MemberService.get_member_by_id(m_act.id).status, "active")
        self.assertEqual(MemberService.get_member_by_id(m_exp.id).status, "expired")
        self.assertEqual(view.table.rowCount(), 0)
        host.view_dashboard.refresh_dashboard.assert_called_once()

    def test_08_member_list_dialog_dashboard_refresh_and_theme_hygiene(self):
        import re
        from nemov.views.member_list_view import MemberListView

        m = self._create_member("نیما", "رفرش", "09125550099")
        host = QWidget()
        host.view_dashboard = MagicMock()
        view = MemberListView(host)
        self._widgets.append(host)
        host.resize(1180, 700)
        host.show()
        self.app.processEvents()

        # open_add_dialog / open_edit_dialog refresh dashboard only on Accepted
        fake_dlg = MagicMock()
        fake_dlg.exec.return_value = QDialog.DialogCode.Rejected
        with patch("nemov.views.member_list_view.MemberFormDialog", return_value=fake_dlg):
            view.open_add_dialog()
            view.open_edit_dialog(m)
        host.view_dashboard.refresh_dashboard.assert_not_called()

        fake_dlg.exec.return_value = QDialog.DialogCode.Accepted
        with patch("nemov.views.member_list_view.MemberFormDialog", return_value=fake_dlg):
            view.open_add_dialog()
            view.open_edit_dialog(m)
        self.assertEqual(host.view_dashboard.refresh_dashboard.call_count, 2)

        # Theme switch styling check in Dark & Light modes for both archive/unarchive modes
        for theme_key, expected_disabled_bg in (("crimson_fury", "#4B5563"), ("olympic_white", "#CBD5E1")):
            for mode in ("archive", "unarchive"):
                view._apply_bulk_archive_btn_style(mode)
                ThemeManager.apply_theme(theme_key, self.app, animate=False)
                self.app.processEvents()
                qss = view.btn_bulk_archive.styleSheet()
                self.assertNotIn("dashed", qss.lower())
                self.assertIsNone(re.search(r"#[0-9a-fA-F]{8}\b", qss), f"8-digit hex found in {qss}")
                self.assertIn(expected_disabled_bg, qss)
                self.assertIn("#059669" if mode == "unarchive" else "#475569", qss)


if __name__ == "__main__":
    unittest.main()
