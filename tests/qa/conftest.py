import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pytest
from PyQt6.QtWidgets import QApplication, QMessageBox
from sqlalchemy import create_engine
from sqlalchemy.orm import scoped_session, sessionmaker

import config


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    return app


@pytest.fixture()
def isolated_nemov_env(tmp_path, monkeypatch, qapp):
    """
    Provides an isolated SQLite DB, isolated filesystem directories,
    offline network stubs, and clean seed data per test.
    """
    import nemov.database.connection as db_conn
    from nemov.auth.authentication import CurrentUser
    from nemov.models.database_models import (
        Base,
        Exercise,
        FoodItem,
        Member,
        SystemSetting,
        User,
    )
    from nemov.utils.hardware_security import HardwareSecurity
    from nemov.utils.jalali_date import add_days_shamsi, get_today_shamsi
    from nemov.utils.security import hash_password
    from nemov.utils import rate_limiter

    data_dir = tmp_path / "data"
    appdata_dir = tmp_path / "appdata"
    uploads_dir = data_dir / "uploads"
    profile_photos_dir = uploads_dir / "profile-photos"
    progress_photos_dir = uploads_dir / "progress-photos"
    exercise_media_dir = uploads_dir / "exercise-media"
    pdf_exports_dir = data_dir / "pdf"
    backups_dir = data_dir / "backups"
    branding_dir = data_dir / "branding"
    exports_dir = tmp_path / "exports"

    for folder in (
        data_dir,
        appdata_dir,
        appdata_dir / "branding",
        uploads_dir,
        profile_photos_dir,
        progress_photos_dir,
        exercise_media_dir,
        pdf_exports_dir,
        backups_dir,
        branding_dir,
        exports_dir,
    ):
        folder.mkdir(parents=True, exist_ok=True)

    db_path = tmp_path / "nemov_qa.db"

    monkeypatch.setattr(config, "DB_PATH", db_path)
    monkeypatch.setattr(config, "DATA_DIR", data_dir)
    monkeypatch.setattr(config, "APPDATA_DATA_DIR", appdata_dir)
    monkeypatch.setattr(config, "UPLOADS_DIR", uploads_dir)
    monkeypatch.setattr(config, "PROFILE_PHOTOS_DIR", profile_photos_dir)
    monkeypatch.setattr(config, "PROGRESS_PHOTOS_DIR", progress_photos_dir)
    monkeypatch.setattr(config, "EXERCISE_MEDIA_DIR", exercise_media_dir)
    monkeypatch.setattr(config, "PDF_EXPORTS_DIR", pdf_exports_dir)
    monkeypatch.setattr(config, "BACKUPS_DIR", backups_dir)
    monkeypatch.setattr(config, "BRANDING_DIR", branding_dir)

    orig_engine = db_conn.engine
    orig_user = getattr(CurrentUser, "_user", None)

    test_engine = create_engine(
        f"sqlite:///{db_path}",
        echo=False,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(test_engine)
    db_conn.engine = test_engine
    db_conn.SessionLocal.remove()
    db_conn.SessionLocal.configure(bind=test_engine)
    import nemov.services.notification_service as notif_svc
    monkeypatch.setattr(notif_svc, "engine", test_engine)
    db_conn.check_and_migrate_db()

    today = get_today_shamsi()
    expire = add_days_shamsi(today, 30)

    session = db_conn.get_session()
    try:
        session.add(SystemSetting(key="app_license_active", value="true"))
        coach = User(
            username="qa_coach",
            password_hash=hash_password("QaPass123!"),
            role="admin",
            first_name="مربی",
            last_name="آزمون",
            full_name="مربی آزمون",
            phone="09123456789",
        )
        m_male = Member(
            first_name="آرش",
            last_name="نیک‌زاد",
            phone="09121112233",
            gender="male",
            height_cm=178.0,
            initial_weight_kg=78.0,
            membership_type="ماهانه",
            membership_start_shamsi=today,
            membership_expire_shamsi=expire,
            status="active",
        )
        m_female = Member(
            first_name="سارا",
            last_name="فرهادی",
            phone="09124445566",
            gender="female",
            height_cm=165.0,
            initial_weight_kg=60.0,
            membership_type="سه ماهه",
            membership_start_shamsi=today,
            membership_expire_shamsi=add_days_shamsi(today, 90),
            status="active",
        )
        ex1 = Exercise(name_fa="پرس سینه هالتر", primary_muscle="chest", equipment="هالتر")
        ex2 = Exercise(name_fa="زیربغل هالتر خم", primary_muscle="back", equipment="هالتر")
        ex3 = Exercise(name_fa="اسکوات اسمیت", primary_muscle="legs_front", equipment="دستگاه")
        food1 = FoodItem(
            name_fa="سینه مرغ پخته",
            category="protein",
            unit="۱۰۰ گرم",
            calories=165,
            protein_g=31.0,
            carbs_g=0.0,
            fat_g=3.6,
        )
        food2 = FoodItem(
            name_fa="برنج کته",
            category="carbs",
            unit="۱۰۰ گرم",
            calories=130,
            protein_g=2.7,
            carbs_g=28.0,
            fat_g=0.3,
        )
        food3 = FoodItem(
            name_fa="بادام خام",
            category="fat",
            unit="۳۰ گرم",
            calories=173,
            protein_g=6.3,
            carbs_g=6.5,
            fat_g=15.0,
        )
        session.add_all([coach, m_male, m_female, ex1, ex2, ex3, food1, food2, food3])
        session.commit()
        for obj in (coach, m_male, m_female, ex1, ex2, ex3, food1, food2, food3):
            session.refresh(obj)
    finally:
        session.close()

    # Offline & OS-isolation patches
    monkeypatch.setattr(rate_limiter, "_STATE_FILE", tmp_path / "qa_rate_limit.json")
    monkeypatch.setattr(HardwareSecurity, "save_machine_license_persistent", lambda *a, **kw: None)
    monkeypatch.setattr(HardwareSecurity, "clear_machine_license_persistent", lambda *a, **kw: None)
    monkeypatch.setattr("nemov.auth.authentication.is_app_license_active", lambda *a, **kw: True)
    monkeypatch.setattr("nemov.views.login_view.is_app_license_active", lambda *a, **kw: True)

    from nemov.views.main_window import MainWindow
    from nemov.views.sms_view import SmsView

    monkeypatch.setattr(MainWindow, "_start_background_update_check", lambda self: None)
    monkeypatch.setattr(MainWindow, "_on_periodic_update_check", lambda self: None)
    monkeypatch.setattr(MainWindow, "_trigger_license_heartbeat", lambda self, *a, **kw: None)
    monkeypatch.setattr(MainWindow, "_trigger_startup_cloud_sync", lambda self: None)
    monkeypatch.setattr(SmsView, "refresh_balance", lambda self, *a, **kw: None)
    monkeypatch.setattr(SmsView, "load_history", lambda self, *a, **kw: None)

    monkeypatch.setattr(QMessageBox, "information", lambda *a, **kw: QMessageBox.StandardButton.Ok)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **kw: QMessageBox.StandardButton.Ok)
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **kw: QMessageBox.StandardButton.Ok)

    CurrentUser.set(coach)

    yield {
        "tmp_path": tmp_path,
        "db_path": db_path,
        "coach": coach,
        "members": [m_male, m_female],
        "exercises": [ex1, ex2, ex3],
        "foods": [food1, food2, food3],
    }

    try:
        from nemov.services.autosave_service import AutoSaveManager

        mgr = getattr(AutoSaveManager, "_instance", None)
        if mgr is not None and hasattr(mgr, "stop"):
            mgr.stop()
    except Exception:
        pass

    try:
        from nemov.utils.theme_manager import ThemeManager

        ThemeManager.apply_theme("crimson_fury", animate=False)
    except Exception:
        pass

    try:
        db_conn.SessionLocal.remove()
        db_conn.SessionLocal.configure(bind=orig_engine)
        test_engine.dispose()
    except Exception:
        pass

    db_conn.engine = orig_engine
    CurrentUser._user = orig_user


@pytest.fixture()
def main_window(qtbot, isolated_nemov_env):
    from nemov.views.main_window import MainWindow

    win = MainWindow()
    if hasattr(win, "_login_update_timer") and win._login_update_timer:
        win._login_update_timer.stop()
    if hasattr(win, "_bg_update_timer") and win._bg_update_timer:
        win._bg_update_timer.stop()
    qtbot.addWidget(win)
    win.resize(1280, 800)
    win.show()
    qtbot.wait(30)
    yield win
    win.close()
