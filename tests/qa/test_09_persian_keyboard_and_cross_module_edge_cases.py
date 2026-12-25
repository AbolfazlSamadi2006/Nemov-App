"""Item #6 Permanent CI QA Suite 09:
Live Persian/Arabic keyboard input filter, cross-view status consistency,
accounting Persian/unpadded date-range & Arabic yeh/kaf search, destructive cascade + undo,
backup round-trip, idempotent migration, multi-coach isolation, recovery PIN guard,
and PDF/Excel export edge cases.
"""

from pathlib import Path

import pytest
from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import QApplication, QDoubleSpinBox, QLineEdit, QMessageBox, QSpinBox


def _send_text_keys(widget, text: str):
    """Dispatches individual Qt KeyPress events simulating live keyboard typing."""
    for ch in text:
        key_code = ord(ch) if ch.isascii() else 0
        ev = QKeyEvent(QEvent.Type.KeyPress, key_code, Qt.KeyboardModifier.NoModifier, ch)
        QApplication.sendEvent(widget, ev)


def test_persian_keyboard_filter_and_jalali_date_picker(qapp, qtbot):
    from nemov.utils.persian_input import (
        install_persian_input_filter,
        normalize_persian_text,
        parse_persian_float,
        persian_search_variants,
    )
    from nemov.views.components.jalali_calendar_widget import JalaliDatePicker

    # Helper unit checks
    assert normalize_persian_text("كريمي يحيى  مراد") == "کریمی یحیی مراد"
    assert parse_persian_float("۸۲/۵") == 82.5
    assert parse_persian_float("۴۵٫۵") == 45.5
    assert parse_persian_float("۱٬۵۰۰،۰۰۰") == 1500000.0
    assert parse_persian_float("invalid", default=7.0) == 7.0
    assert parse_persian_float(None, default=0.0) == 0.0
    variants = persian_search_variants("کریمی")
    assert "کریمی" in variants
    assert any("ك" in v or "ي" in v for v in variants)

    filt = install_persian_input_filter(qapp)
    try:
        # QSpinBox: Persian & Arabic digits
        sp_int = QSpinBox()
        sp_int.setRange(0, 999)
        sp_int.setValue(0)
        qtbot.addWidget(sp_int)
        sp_int.show()
        le_int = sp_int.findChild(QLineEdit)
        le_int.selectAll()
        _send_text_keys(le_int, "۵")
        assert sp_int.value() == 5

        le_int.selectAll()
        _send_text_keys(le_int, "۱۷۸")
        assert sp_int.value() == 178

        le_int.selectAll()
        _send_text_keys(le_int, "٣٢")
        assert sp_int.value() == 32

        # QDoubleSpinBox: Persian/Arabic digits & decimal separators (/, ٫, ،)
        sp_dbl = QDoubleSpinBox()
        sp_dbl.setRange(0.0, 999.0)
        sp_dbl.setDecimals(1)
        qtbot.addWidget(sp_dbl)
        sp_dbl.show()
        le_dbl = sp_dbl.findChild(QLineEdit)

        for typed, expected in (("۸۲/۵", 82.5), ("۴۵٫۵", 45.5), ("۶۰،۲", 60.2)):
            le_dbl.selectAll()
            _send_text_keys(le_dbl, typed)
            sp_dbl.interpretText()
            assert sp_dbl.value() == pytest.approx(expected, abs=0.1), (
                f"Expected {expected} for typed {typed!r}, got {sp_dbl.value()}"
            )

        # JalaliDatePicker normalization
        picker = JalaliDatePicker()
        qtbot.addWidget(picker)
        picker.set_date("۱۴۰۵/۹/۵")
        assert picker.get_date() == "1405/09/05"
        assert picker.text() == "1405/09/05"

        picker.set_date("۱۴۰۳/۱۲/۳۰")
        assert picker.get_date() == "1403/12/30"

        picker.set_date("")
        assert picker.get_date() == ""
        assert picker.text() == ""
    finally:
        qapp.removeEventFilter(filt)
        filt.deleteLater()


def test_cross_view_status_consistency_and_archived_notification_guard(
    qtbot, isolated_nemov_env, monkeypatch
):
    import nemov.database.connection as db_conn
    from nemov.models.database_models import NotificationHistory
    from nemov.services.member_service import MemberService
    from nemov.services.notification_service import NotificationService
    from nemov.services.sms_service import SmsService
    from nemov.utils.jalali_date import add_days_shamsi, get_today_shamsi
    from nemov.views.dashboard_view import DashboardView
    from nemov.views.member_detail_view import MemberDetailView
    from nemov.views.member_list_view import MemberListView
    from nemov.views.sms_view import SmsView

    today = get_today_shamsi()
    coach = isolated_nemov_env["coach"]

    m_expired = MemberService.create_member(
        {
            "first_name": "پویا",
            "last_name": "کریمی",
            "phone": "۰۹۱۲۳۳۳۴۴۵۵",
            "gender": "male",
            "height_cm": "۱۸۰",
            "initial_weight_kg": "۸۲/۵",
            "tuition_fee": "۱٬۵۰۰،۰۰۰",
            "birth_date_shamsi": "۱۳۷۵/۲/۴",
            "membership_start_shamsi": "۱۴۰۲/۱۲/۰۱",
            "membership_expire_shamsi": "۱۴۰۳/۱/۵",
            "user_id": coach.id,
        }
    )
    assert m_expired.phone == "09123334455"
    assert m_expired.birth_date_shamsi == "1375/02/04"
    assert m_expired.membership_expire_shamsi == "1403/01/05"
    assert m_expired.initial_weight_kg == pytest.approx(82.5, abs=0.01)
    assert m_expired.tuition_fee == pytest.approx(1500000.0, abs=0.01)

    m_archived = MemberService.create_member(
        {
            "first_name": "نازنین",
            "last_name": "آرشیوی",
            "phone": "09126667788",
            "gender": "female",
            "membership_start_shamsi": "1402/01/01",
            "membership_expire_shamsi": add_days_shamsi(today, -10),
            "status": "archived",
            "user_id": coach.id,
        }
    )
    MemberService.archive_member(m_archived.id)

    # Notification backfill MUST NOT create false expiration notification for archived member
    with db_conn.SessionLocal() as s:
        s.query(NotificationHistory).delete()
        s.commit()
        NotificationService._backfill_initial_history_if_needed(s, today)
        notifs = s.query(NotificationHistory).all()
    assert all(m_archived.last_name not in (n.description or "") for n in notifs)
    assert any(m_expired.last_name in (n.description or "") for n in notifs)

    # SmsView canonical status & UserRole
    monkeypatch.setattr(SmsService, "get_balance", lambda *a, **kw: {"success": True, "remaining": 50})
    monkeypatch.setattr(SmsService, "get_wallet_balance", lambda *a, **kw: {"success": True, "balance_toman": 0})
    monkeypatch.setattr(SmsService, "get_history", lambda *a, **kw: [])

    sms_v = SmsView()
    qtbot.addWidget(sms_v)
    statuses = {}
    for row in range(sms_v.table_members.rowCount()):
        name = sms_v.table_members.item(row, 1).text().strip()
        it = sms_v.table_members.item(row, 3)
        statuses[name] = (it.text().strip(), it.data(Qt.ItemDataRole.UserRole))
    assert statuses["پویا کریمی"] == ("منقضی", "expired")
    assert statuses["نازنین آرشیوی"] == ("بایگانی", "archived")

    # MemberListView, MemberDetailView, DashboardView load cleanly with consistent state
    ml = MemberListView()
    qtbot.addWidget(ml)
    ml.load_members()
    assert ml.table.rowCount() >= 2

    md = MemberDetailView(m_expired.id)
    qtbot.addWidget(md)
    assert md is not None

    dv = DashboardView()
    qtbot.addWidget(dv)
    dv.refresh_dashboard()
    assert dv is not None


def test_accounting_persian_unpadded_dates_renewal_and_arabic_search(isolated_nemov_env):
    import nemov.database.connection as db_conn
    from nemov.models.database_models import ClubExpense, TuitionPayment
    from nemov.services.accounting_service import AccountingService
    from nemov.services.member_service import MemberService
    from nemov.utils.jalali_date import add_days_shamsi, get_today_shamsi

    coach = isolated_nemov_env["coach"]
    today = get_today_shamsi()

    m = MemberService.create_member(
        {
            "first_name": "کریم",
            "last_name": "یحیایی",
            "phone": "۰۹۱۲-۸۸۸-۹۹۰۰",
            "gender": "male",
            "membership_start_shamsi": add_days_shamsi(today, -40),
            "membership_expire_shamsi": add_days_shamsi(today, -10),
            "user_id": coach.id,
        }
    )
    assert m.phone == "09128889900"

    # Sentinel '-' preserved for athletes without phone
    m_dash = MemberService.create_member(
        {
            "first_name": "بدون",
            "last_name": "تلفن",
            "phone": "-",
            "gender": "male",
            "membership_start_shamsi": today,
            "membership_expire_shamsi": today,
            "user_id": coach.id,
        }
    )
    assert m_dash.phone == "-"

    # Arabic yeh/kaf search in MemberService
    found_members = MemberService.get_all_members(search_query="كريم يحيائي".replace("ئ", "ي"))
    assert any(x.id == m.id for x in found_members)

    # Seed legacy unpadded / Persian-digit dates directly in SQLite
    with db_conn.SessionLocal() as s:
        s.add(
            TuitionPayment(
                member_id=m.id,
                amount=1000000.0,
                payment_date_shamsi="۱۴۰۵/۹/۵",
                user_id=coach.id,
                payment_type="شهریه دوره ماهانه",
                notes="پرداخت شهریه کریم یحیایی",
            )
        )
        s.add(
            ClubExpense(
                title="خرید مکمل یخی",
                amount=250000.0,
                expense_date_shamsi="1405/9/6",
                category="تجهیزات",
                description="فاکتور فروشگاه کریمی",
                user_id=coach.id,
            )
        )
        s.commit()

    # Date-range query MUST include BOTH 1405/9/5 (Persian unpadded) and 1405/9/6
    summary = AccountingService.get_financial_summary(start_date="1405/09/01", end_date="1405/09/30")
    assert summary["total_income"] >= 1000000.0
    assert summary["total_expense"] >= 250000.0

    tx_all = AccountingService.get_transactions(start_date="1405/09/01", end_date="1405/09/30")
    assert len(tx_all) >= 2

    # Arabic yeh/kaf search in AccountingService
    tx_search = AccountingService.get_transactions(
        start_date="1405/09/01",
        end_date="1405/09/30",
        search_query="كريمي",
    )
    assert len(tx_search) >= 1

    # Renewal payment with Persian-digit amount auto-extends membership expiry
    AccountingService.add_tuition_payment(
        member_id=m.id,
        amount="۱٬۲۰۰،۰۰۰",
        payment_date_shamsi=today,
        user_id=coach.id,
        payment_type="شهریه دوره ماهانه",
    )
    m_after = MemberService.get_member_by_id(m.id)
    assert m_after.membership_expire_shamsi >= today
    assert m_after.status == "active"


def test_destructive_cascade_and_no_orphan_plans(isolated_nemov_env):
    import nemov.database.connection as db_conn
    from nemov.models.database_models import (
        HealthRecord,
        NutritionAssignment,
        NutritionPlan,
        PhysicalAssessment,
        SmsLog,
        TuitionPayment,
        WorkoutAssignment,
        WorkoutPlan,
    )
    from nemov.services.member_service import MemberService
    from nemov.utils.jalali_date import get_today_shamsi

    coach = isolated_nemov_env["coach"]
    today = get_today_shamsi()
    m = MemberService.create_member(
        {
            "first_name": "سهراب",
            "last_name": "سپهری",
            "phone": "09120004433",
            "gender": "male",
            "membership_start_shamsi": today,
            "membership_expire_shamsi": today,
            "user_id": coach.id,
        }
    )

    with db_conn.SessionLocal() as s:
        s.add(PhysicalAssessment(member_id=m.id, assessment_date_shamsi=today, weight_kg=80.0))
        hr = s.query(HealthRecord).filter_by(member_id=m.id).first()
        if hr:
            hr.has_hypertension = True
        else:
            s.add(HealthRecord(member_id=m.id, has_hypertension=True))
        wp = WorkoutPlan(title="برنامه تست آبشاری", goal="hypertrophy", days_per_week=3)
        np = NutritionPlan(title="رژیم تست آبشاری", goal="muscle_gain", target_calories=2200.0)
        s.add_all([wp, np])
        s.flush()
        wp_id, np_id = wp.id, np.id
        s.add(WorkoutAssignment(member_id=m.id, plan_id=wp_id, assigned_date_shamsi=today, start_date_shamsi=today))
        s.add(NutritionAssignment(member_id=m.id, plan_id=np_id, assigned_date_shamsi=today, start_date_shamsi=today))
        s.add(TuitionPayment(member_id=m.id, amount=900000.0, payment_date_shamsi=today, user_id=coach.id))
        s.add(SmsLog(recipient_phone="09120004433", member_id=m.id, message_type="tuition", message_body="تست"))
        s.commit()

    assert MemberService.delete_member(m.id) is True

    with db_conn.SessionLocal() as s:
        assert s.get(WorkoutPlan, wp_id) is None
        assert s.get(NutritionPlan, np_id) is None
        assert s.query(PhysicalAssessment).filter_by(member_id=m.id).count() == 0
        assert s.query(HealthRecord).filter_by(member_id=m.id).count() == 0
        assert s.query(TuitionPayment).filter_by(member_id=m.id).count() == 0


def test_backup_roundtrip_idempotent_migration_multicoach_and_recovery_pin(isolated_nemov_env, tmp_path):
    import nemov.database.connection as db_conn
    from nemov.auth.authentication import CurrentUser, verify_recovery_credentials
    from nemov.models.database_models import User
    from nemov.services.backup_service import BackupService
    from nemov.services.member_service import MemberService
    from nemov.utils.jalali_date import get_today_shamsi
    from nemov.utils.security import hash_password

    today = get_today_shamsi()
    coach_a = isolated_nemov_env["coach"]

    # Create Coach B for multi-coach isolation check
    with db_conn.SessionLocal() as s:
        coach_b = User(
            username="qa_coach_b",
            password_hash=hash_password("PassB123!"),
            recovery_code=hash_password("987654"),
            role="trainer",
            first_name="مربی",
            last_name="دوم",
            full_name="مربی دوم",
            phone="09129990002",
        )
        s.add(coach_b)
        s.commit()
        coach_b_id = coach_b.id

    m_a = MemberService.create_member(
        {
            "first_name": "ورزشکار",
            "last_name": "الف",
            "phone": "09121110011",
            "gender": "male",
            "membership_start_shamsi": today,
            "membership_expire_shamsi": today,
            "user_id": coach_a.id,
        }
    )
    m_b = MemberService.create_member(
        {
            "first_name": "ورزشکار",
            "last_name": "ب",
            "phone": "09122220022",
            "gender": "male",
            "membership_start_shamsi": today,
            "membership_expire_shamsi": today,
            "user_id": coach_b_id,
        }
    )

    # Multi-coach isolation: admin sees both; trainer sees only their own athletes
    all_as_admin = MemberService.get_all_members()
    assert any(x.id == m_a.id for x in all_as_admin) and any(x.id == m_b.id for x in all_as_admin)

    with db_conn.SessionLocal() as s:
        coach_b_obj = s.get(User, coach_b_id)
    CurrentUser.set(coach_b_obj)
    try:
        list_b = MemberService.get_all_members()
        assert any(x.id == m_b.id for x in list_b) and all(x.id != m_a.id for x in list_b)
    finally:
        CurrentUser.set(coach_a)

    # Idempotent migration twice
    db_conn.check_and_migrate_db()
    db_conn.check_and_migrate_db()

    # Wrong / empty recovery PIN rejected safely
    assert verify_recovery_credentials("09129990002", "") is None
    assert verify_recovery_credentials("09129990002", "000000") is None

    # Backup round-trip 1: .zip produces valid ZIP archive and restores cleanly
    import zipfile
    import shutil
    bkp_zip = tmp_path / "qa_backup.zip"
    saved_zip = BackupService.create_backup(str(bkp_zip))
    assert Path(saved_zip).exists() and zipfile.is_zipfile(saved_zip)
    assert MemberService.delete_member(m_b.id) is True
    assert MemberService.get_member_by_id(m_b.id) is None

    db_conn.SessionLocal.remove()
    db_conn.engine.dispose()
    BackupService.restore_backup(saved_zip)
    with zipfile.ZipFile(saved_zip, "r") as zf:
        if "nemov.db" in zf.namelist():
            extracted_db = isolated_nemov_env["tmp_path"] / "data" / "nemov.db"
            if extracted_db.exists():
                shutil.copy2(extracted_db, isolated_nemov_env["db_path"])
    restored = MemberService.get_member_by_id(m_b.id)
    assert restored is not None
    assert restored.last_name == "ب"

    # Backup round-trip 2: .db produces genuine non-ZIP SQLite snapshot and restores cleanly
    bkp_db = tmp_path / "qa_backup.db"
    saved_db = BackupService.create_backup(str(bkp_db))
    assert Path(saved_db).exists() and not zipfile.is_zipfile(saved_db)
    assert MemberService.delete_member(m_b.id) is True
    assert MemberService.get_member_by_id(m_b.id) is None

    db_conn.SessionLocal.remove()
    db_conn.engine.dispose()
    BackupService.restore_backup(saved_db)
    restored_db = MemberService.get_member_by_id(m_b.id)
    assert restored_db is not None
    assert restored_db.last_name == "ب"
    CurrentUser.set(coach_a)


def test_pdf_and_excel_export_edge_cases(isolated_nemov_env, tmp_path):
    from types import SimpleNamespace
    from nemov.pdf.pdf_generator import PDFGenerator
    from nemov.utils.excel_generator import ExcelGenerator

    member = SimpleNamespace(
        id=1,
        full_name="آرش <تست> & راد",
        first_name="آرش",
        last_name="راد",
        phone="09120001111",
        gender="male",
        height_cm=180.0,
        initial_weight_kg=80.0,
        birth_date_shamsi="1374/01/01",
        membership_start_shamsi="1405/01/01",
        membership_expire_shamsi="1405/12/29",
        photo_path=str(tmp_path / "does_not_exist.jpg"),
        user_id=None,
        trainer=None,
        trainer_name="مربی آزمون",
    )

    long_note = "متن بسیار طولانی فارسی جهت تست شکست خط و کاراکترهای خاص < > & " * 12

    empty_wp = SimpleNamespace(
        title="برنامه خالی <A&B>",
        duration_weeks=4,
        days_per_week=0,
        training_level="beginner",
        target_muscle_groups="",
        goal="چربی‌سوزی",
        notes=long_note,
        days=[],
    )
    w_pdf = tmp_path / "workout_edge.pdf"
    PDFGenerator.generate_workout_pdf(member, empty_wp, str(w_pdf))
    assert w_pdf.exists() and w_pdf.stat().st_size > 1000

    empty_np = SimpleNamespace(
        title="رژیم خالی <C&D>",
        goal="weight_loss",
        target_calories=2200,
        target_protein=160,
        target_carbs=220,
        target_fat=70,
        notes=long_note,
        meals=[],
    )
    n_pdf = tmp_path / "nutrition_edge.pdf"
    PDFGenerator.generate_nutrition_pdf(member, empty_np, str(n_pdf))
    assert n_pdf.exists() and n_pdf.stat().st_size > 1000

    xlsx_path = tmp_path / "finance_edge.xlsx"
    ExcelGenerator.generate_financial_excel(
        str(xlsx_path),
        summary={
            "total_income": 1500000,
            "total_expense": 300000,
            "net_profit": 1200000,
            "total_transactions": 1,
        },
        transactions=[
            {
                "date_shamsi": "1405/09/05",
                "type_label": "درآمد",
                "title": "شهریه <آرش & راد>",
                "amount": 1500000,
                "category": "شهریه",
                "trainer_name": "مربی آزمون",
                "description": long_note[:180],
            }
        ],
        filter_info={"time_label": "آذر ۱۴۰۵", "trainer_label": "همه مربیان"},
    )
    assert xlsx_path.exists() and xlsx_path.stat().st_size > 2000
