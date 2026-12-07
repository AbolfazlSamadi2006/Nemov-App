"""Phase 5 unit, real HTTP E2E cloud sync, Smart Merge, tier gating & visual QA tests."""

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import importlib
from pathlib import Path
import shutil
import socket
import sqlite3
import sys
import tempfile
import threading
import time
import unittest

from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtWidgets import QApplication
from sqlalchemy import create_engine
from sqlalchemy.orm import scoped_session, sessionmaker
import uvicorn

import config
from nemov.auth.authentication import CurrentUser
import nemov.database.connection as db_conn
from nemov.models.database_models import (
    Base,
    ClubExpense,
    Exercise,
    FoodItem,
    HealthRecord,
    MealItem,
    MealPlan,
    Member,
    NutritionAssignment,
    NutritionPlan,
    TuitionPayment,
    User,
    WorkoutAssignment,
    WorkoutDay,
    WorkoutExercise,
    WorkoutPlan,
)
from nemov.services.backup_service import upload_cloud_backup_detailed
from nemov.services.cloud_sync_service import (
    can_use_cloud_history,
    can_use_cloud_media,
    can_use_cloud_sync_latest,
    list_cloud_backup_history,
    restore_cloud_backup_revision,
    sync_all_pending_exercise_media,
    sync_database_with_cloud,
    upload_exercise_image_to_cloud,
)
from nemov.services.db_merge_service import merge_sqlite_databases
from nemov.services.license_service import LicenseService, get_machine_hwid_and_hash
from nemov.utils.theme_manager import ThemeManager
from nemov.views.backup_view import BackupView
from nemov.views.components.cloud_history_dialog import CloudHistoryDialog
from nemov_license_server.app.config import DEFAULT_PLAN_SEEDS
from nemov_license_server.app.crypto import Ed25519KeyManager

ARTIFACT_SCRATCH_DIR = Path(
    r"C:\Users\user\.gemini\antigravity\brain\4b6897a3-c508-4ec6-8c8a-20cd600f30a6\scratch"
)


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _create_empty_schema_db(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    eng = create_engine(f"sqlite:///{db_path}", echo=False, connect_args={"check_same_thread": False})
    try:
        Base.metadata.create_all(bind=eng)
    finally:
        eng.dispose()


class CloudSmartSyncPhase5Test(unittest.TestCase):
    """Comprehensive tests for Smart Merge, db_revision concurrency, Gold history & gating."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        fonts_dir = config.BASE_DIR / "resources" / "fonts"
        for font_name in ["Vazirmatn-Regular.ttf", "Vazirmatn-Bold.ttf", "segoeui.ttf"]:
            fp = fonts_dir / font_name
            if fp.exists():
                QFontDatabase.addApplicationFont(str(fp))
        cls.app.setFont(QFont("Vazirmatn", 10))
        ARTIFACT_SCRATCH_DIR.mkdir(parents=True, exist_ok=True)

    def setUp(self):
        LicenseService.reset_instance()
        CurrentUser.logout()
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_phase5_"))
        self.key_mgr = Ed25519KeyManager.generate()
        self._orig_cfg = {
            "DATA_DIR": config.DATA_DIR,
            "DB_PATH": config.DB_PATH,
            "APPDATA_DATA_DIR": config.APPDATA_DATA_DIR,
            "BACKUPS_DIR": config.BACKUPS_DIR,
            "DATABASE_URI": config.DATABASE_URI,
            "DEFAULT_CLOUD_BACKUP_URL": config.DEFAULT_CLOUD_BACKUP_URL,
            "engine": db_conn.engine,
            "SessionLocal": db_conn.SessionLocal,
        }
        self._cloud_server = None
        self._cloud_thread = None
        self._cloud_dir_added = None
        self._saved_modules = {}

    def tearDown(self):
        LicenseService.reset_instance()
        CurrentUser.logout()
        if self._cloud_server is not None:
            try:
                self._cloud_server.should_exit = True
                if self._cloud_thread is not None:
                    self._cloud_thread.join(timeout=3.0)
            except Exception:
                pass
        os.environ.pop("NEMOV_LOCAL_SQLITE", None)
        os.environ.pop("S3_LOCAL_FALLBACK_DIR", None)
        if self._cloud_dir_added and self._cloud_dir_added in sys.path:
            sys.path.remove(self._cloud_dir_added)
        for mod_name in ("main", "db", "s3_storage", "templates_renderer"):
            sys.modules.pop(mod_name, None)

        config.DATA_DIR = self._orig_cfg["DATA_DIR"]
        config.DB_PATH = self._orig_cfg["DB_PATH"]
        config.APPDATA_DATA_DIR = self._orig_cfg["APPDATA_DATA_DIR"]
        config.BACKUPS_DIR = self._orig_cfg["BACKUPS_DIR"]
        config.DATABASE_URI = self._orig_cfg["DATABASE_URI"]
        config.DEFAULT_CLOUD_BACKUP_URL = self._orig_cfg["DEFAULT_CLOUD_BACKUP_URL"]
        db_conn.engine = self._orig_cfg["engine"]
        db_conn.SessionLocal = self._orig_cfg["SessionLocal"]
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _start_cloud_server(self) -> tuple[str, Path]:
        srv_root = config.BASE_DIR / "nemov_cloud_server" / "runflare_app"
        self._cloud_dir_added = str(srv_root)
        if self._cloud_dir_added not in sys.path:
            sys.path.insert(0, self._cloud_dir_added)

        srv_sqlite = self.tmp_dir / "cloud_server" / "server.db"
        s3_dir = self.tmp_dir / "cloud_server" / "s3"
        os.environ["NEMOV_LOCAL_SQLITE"] = str(srv_sqlite)
        os.environ["S3_LOCAL_FALLBACK_DIR"] = str(s3_dir)

        for mod_name in ("main", "db", "s3_storage", "templates_renderer"):
            sys.modules.pop(mod_name, None)

        cloud_main = importlib.import_module("main")
        cloud_main.db.safe_init_and_seed()

        port = _find_free_port()
        srv = uvicorn.Server(
            uvicorn.Config(cloud_main.app, host="127.0.0.1", port=port, log_level="error")
        )
        t = threading.Thread(target=srv.run, daemon=True)
        t.start()
        for _ in range(50):
            if getattr(srv, "started", False):
                break
            time.sleep(0.05)

        self._cloud_server = srv
        self._cloud_thread = t
        return f"http://127.0.0.1:{port}", s3_dir

    @contextmanager
    def _use_client_slot(self, slot_name: str, ensure_db: bool = True):
        data_dir = self.tmp_dir / f"client_{slot_name}" / "data"
        appdata_dir = self.tmp_dir / f"client_{slot_name}" / "appdata"
        backups_dir = data_dir / "backups"
        db_path = data_dir / "nemov.db"
        data_dir.mkdir(parents=True, exist_ok=True)
        appdata_dir.mkdir(parents=True, exist_ok=True)
        backups_dir.mkdir(parents=True, exist_ok=True)

        if ensure_db and not db_path.exists():
            _create_empty_schema_db(db_path)

        eng = create_engine(f"sqlite:///{db_path}", echo=False, connect_args={"check_same_thread": False})
        sess_local = scoped_session(sessionmaker(autocommit=False, autoflush=False, bind=eng, expire_on_commit=False))

        config.DATA_DIR = data_dir
        config.DB_PATH = db_path
        config.APPDATA_DATA_DIR = appdata_dir
        config.BACKUPS_DIR = backups_dir
        config.DATABASE_URI = f"sqlite:///{db_path}"
        db_conn.engine = eng
        db_conn.SessionLocal = sess_local
        try:
            yield db_path, sess_local
        finally:
            try:
                sess_local.remove()
            except Exception:
                pass
            try:
                eng.dispose()
            except Exception:
                pass

    def _install_signed_plan_token(
        self,
        slot: str,
        plan_code: str,
        expired: bool = False,
        phone: str = "09120001122",
    ) -> LicenseService:
        _, local_hash = get_machine_hwid_and_hash()
        now = datetime.now(timezone.utc)
        if expired:
            exp = now - timedelta(days=5)
            grace = now - timedelta(days=4)
            st_str = "expired"
        else:
            exp = now + timedelta(days=30)
            grace = exp + timedelta(days=1)
            st_str = "active"
        seed = next(p for p in DEFAULT_PLAN_SEEDS if p["code"] == plan_code)
        tok = self.key_mgr.sign_license_payload(
            {
                "v": 1,
                "account_id": 101,
                "phone": phone,
                "plan_code": plan_code,
                "plan_title_fa": seed["title_fa"],
                "star_color": seed["star_color"],
                "max_devices": seed["max_devices"],
                "features": dict(seed["features"]),
                "state": st_str,
                "expires_at": exp.isoformat(),
                "grace_until": grace.isoformat(),
                "hwid_hash": local_hash,
                "issued_at": now.isoformat(),
                "nonce": "phase5test",
            }
        )
        svc = LicenseService(
            server_url="https://license.nemovapp.ir",
            public_key_b64=self.key_mgr.public_key_b64,
            enforcement_mode="strict",
            state_paths=[self.tmp_dir / f"lic_{slot}_a.json", self.tmp_dir / f"lic_{slot}_b.json"],
        )
        svc._state["session_token"] = "phase5_test_session"
        svc._state["phone"] = phone
        svc._state["license_token"] = tok
        svc._state["public_key_b64"] = self.key_mgr.public_key_b64
        svc._save_state()
        LicenseService._instance = svc
        return svc

    def test_01_smart_merge_preserves_both_offline_edits(self):
        """Smart Merge must combine divergent offline edits from two PCs cleanly with intact FKs."""
        db_a = self.tmp_dir / "merge_a.db"
        db_b = self.tmp_dir / "merge_b.db"
        db_out = self.tmp_dir / "merge_out.db"
        _create_empty_schema_db(db_a)
        _create_empty_schema_db(db_b)

        # Populate PC-A offline DB
        eng_a = create_engine(f"sqlite:///{db_a}")
        with sessionmaker(bind=eng_a)() as sa:
            ua = User(username="coach_main", password_hash="x", full_name="مربی اصلی", role="trainer")
            sa.add(ua)
            sa.flush()
            shared_a = Member(
                user_id=ua.id,
                first_name="رضا",
                last_name="حسینی",
                phone="09121001001",
                membership_start_shamsi="1405/01/01",
                membership_expire_shamsi="1405/02/01",
                notes="یادداشت کامپیوتر اول",
            )
            only_a = Member(
                user_id=ua.id,
                first_name="علی",
                last_name="رضایی",
                phone="09122002002",
                membership_start_shamsi="1405/01/05",
                membership_expire_shamsi="1405/02/05",
            )
            ex_a = Exercise(name_fa="اسکات اختصاصی نِمو", primary_muscle="legs", is_custom=True)
            sa.add_all([shared_a, only_a, ex_a])
            sa.flush()
            sa.add(TuitionPayment(member_id=only_a.id, user_id=ua.id, amount=1500000, payment_date_shamsi="1405/01/06"))
            sa.commit()
        eng_a.dispose()

        # Populate PC-B offline DB independently with divergent updates & additions
        eng_b = create_engine(f"sqlite:///{db_b}")
        with sessionmaker(bind=eng_b)() as sb:
            ub = User(username="coach_main", password_hash="x", full_name="مربی اصلی", role="trainer")
            sb.add(ub)
            sb.flush()
            shared_b = Member(
                user_id=ub.id,
                first_name="رضا",
                last_name="حسینی",
                phone="09121001001",
                membership_start_shamsi="1405/01/01",
                membership_expire_shamsi="1405/04/01",
                notes="تمدید از کامپیوتر دوم",
            )
            only_b = Member(
                user_id=ub.id,
                first_name="سارا",
                last_name="احمدی",
                phone="09123003003",
                membership_start_shamsi="1405/01/10",
                membership_expire_shamsi="1405/02/10",
            )
            ex_b = Exercise(name_fa="پرس سینه جفت دمبل نِمو", primary_muscle="chest", is_custom=True)
            food_b = FoodItem(name_fa="فیله مرغ گریل نِمو", category="meat", calories=165, protein_g=31, carbs_g=0, fat_g=3.6)
            sb.add_all([shared_b, only_b, ex_b, food_b])
            sb.flush()

            sb.add(HealthRecord(member_id=shared_b.id, knee_injury="درد خفیف زانو"))
            wp = WorkoutPlan(title="برنامه اختصاصی سارا", goal="hypertrophy", days_per_week=3, created_by_user_id=ub.id)
            np = NutritionPlan(title="رژیم سارا", goal="muscle_gain", target_calories=2100, created_by_user_id=ub.id)
            sb.add_all([wp, np])
            sb.flush()

            wd = WorkoutDay(plan_id=wp.id, day_number=1, day_title="روز اول: سینه")
            mp = MealPlan(plan_id=np.id, meal_name="lunch", order_index=1)
            sb.add_all([wd, mp])
            sb.flush()

            sb.add(WorkoutExercise(day_id=wd.id, exercise_id=ex_b.id, sets=4, reps="10"))
            sb.add(MealItem(meal_id=mp.id, food_id=food_b.id, amount=200))
            sb.add(WorkoutAssignment(member_id=only_b.id, plan_id=wp.id, assigned_by_user_id=ub.id, assigned_date_shamsi="1405/01/10", start_date_shamsi="1405/01/10"))
            sb.add(NutritionAssignment(member_id=only_b.id, plan_id=np.id, assigned_by_user_id=ub.id, assigned_date_shamsi="1405/01/10", start_date_shamsi="1405/01/10"))
            sb.add(ClubExpense(user_id=ub.id, title="خرید مکمل باشگاه", category="تجهیزات", amount=950000, expense_date_shamsi="1405/01/12"))
            sb.commit()
        eng_b.dispose()

        report = merge_sqlite_databases(db_a, db_b, db_out)
        self.assertGreaterEqual(report.added_members, 1)
        self.assertEqual(report.updated_members, 1)
        self.assertEqual(report.added_workout_plans, 1)
        self.assertEqual(report.added_nutrition_plans, 1)
        self.assertEqual(report.added_club_expenses, 1)
        self.assertEqual(report.added_health_records, 1)

        with closing(sqlite3.connect(str(db_out))) as conn:
            conn.row_factory = sqlite3.Row
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            members = conn.execute("SELECT * FROM members ORDER BY id").fetchall()
            self.assertEqual(len(members), 3)
            names = {f"{m['first_name']} {m['last_name']}" for m in members}
            self.assertEqual(names, {"رضا حسینی", "علی رضایی", "سارا احمدی"})

            shared_merged = next(m for m in members if m["first_name"] == "رضا")
            self.assertEqual(shared_merged["membership_expire_shamsi"], "1405/04/01")
            self.assertIn("یادداشت کامپیوتر اول", shared_merged["notes"])
            self.assertIn("تمدید از کامپیوتر دوم", shared_merged["notes"])

            sara = next(m for m in members if m["first_name"] == "سارا")
            wa = conn.execute("SELECT COUNT(*) FROM workout_assignments WHERE member_id = ?", (sara["id"],)).fetchone()[0]
            na = conn.execute("SELECT COUNT(*) FROM nutrition_assignments WHERE member_id = ?", (sara["id"],)).fetchone()[0]
            self.assertEqual(wa, 1)
            self.assertEqual(na, 1)
            we_cnt = conn.execute("SELECT COUNT(*) FROM workout_exercises").fetchone()[0]
            mi_cnt = conn.execute("SELECT COUNT(*) FROM meal_items").fetchone()[0]
            self.assertEqual(we_cnt, 1)
            self.assertEqual(mi_cnt, 1)

    def test_02_e2e_db_revision_auto_pull_push_and_conflict_merge(self):
        """Real HTTP E2E with Bronze plan: Push rev 1 -> PC-B Auto-Pull -> Conflict 409 & Smart Merge rev 3."""
        cloud_url, _s3_dir = self._start_cloud_server()
        config.DEFAULT_CLOUD_BACKUP_URL = cloud_url
        phone = "09128887766"
        self._install_signed_plan_token("shared", "bronze", phone=phone)

        # 1) PC-A adds Member 1 and pushes rev 1 (Bronze latest-sync, no Gold history)
        with self._use_client_slot("pc_a") as (db_a, sess_a):
            with sess_a() as s:
                s.add(Member(first_name="مهدی", last_name="کاظمی", phone="09121112233", membership_start_shamsi="1405/01/01", membership_expire_shamsi="1405/02/01"))
                s.commit()
            res_p1 = sync_database_with_cloud(phone, "مربی", server_url=cloud_url, mode="push", device_name="ClubPC")
            self.assertTrue(res_p1["ok"], res_p1)
            self.assertEqual(res_p1["action"], "pushed")
            self.assertEqual(res_p1["db_revision"], 1)
            self.assertFalse(res_p1["history_saved"])

        # 2) PC-B starts completely fresh and runs startup Auto-Pull -> gets rev 1 automatically
        with self._use_client_slot("pc_b") as (db_b, _sess_b):
            res_pull = sync_database_with_cloud(phone, "مربی", server_url=cloud_url, mode="pull", device_name="HomeLaptop")
            self.assertTrue(res_pull["ok"], res_pull)
            self.assertEqual(res_pull["action"], "pulled")
            self.assertEqual(res_pull["db_revision"], 1)
            self.assertTrue(res_pull["db_reloaded"])
            with closing(sqlite3.connect(str(db_b))) as c:
                cnt = c.execute("SELECT COUNT(*) FROM members WHERE first_name='مهدی'").fetchone()[0]
                self.assertEqual(cnt, 1)

            # 3) PC-B edits offline and pushes rev 2
            with closing(sqlite3.connect(str(db_b))) as c:
                c.execute(
                    "INSERT INTO members (first_name, last_name, phone, membership_start_shamsi, membership_expire_shamsi, status) VALUES ('نگار', 'محمدی', '09124445566', '1405/01/02', '1405/02/02', 'active')"
                )
                c.commit()
            res_p2 = sync_database_with_cloud(phone, "مربی", server_url=cloud_url, mode="push", device_name="HomeLaptop")
            self.assertTrue(res_p2["ok"], res_p2)
            self.assertEqual(res_p2["db_revision"], 2)

        # 4) PC-A edits DIFFERENT member offline while still at base_revision=1 -> 409 check + Smart Merge -> rev 3
        with self._use_client_slot("pc_a", ensure_db=False) as (db_a, _sess_a):
            with closing(sqlite3.connect(str(db_a))) as c:
                c.execute(
                    "INSERT INTO members (first_name, last_name, phone, membership_start_shamsi, membership_expire_shamsi, status) VALUES ('کاوه', 'نوری', '09127778899', '1405/01/03', '1405/02/03', 'active')"
                )
                c.commit()

            # Direct low-level check that server rejects stale base_revision=1 with 409 SYNC_CONFLICT
            ok_raw, info_raw = upload_cloud_backup_detailed(
                trainer_phone=phone,
                trainer_name="مربی",
                server_url=cloud_url,
                base_revision=1,
                device_name="ClubPC",
            )
            self.assertFalse(ok_raw)
            self.assertEqual(info_raw.get("status_code"), 409)
            self.assertEqual(info_raw.get("code"), "SYNC_CONFLICT")
            self.assertEqual(info_raw.get("server_revision"), 2)

            # High-level Smart Sync automatically merges both sides and pushes rev 3
            res_merge = sync_database_with_cloud(phone, "مربی", server_url=cloud_url, mode="push", device_name="ClubPC")
            self.assertTrue(res_merge["ok"], res_merge)
            self.assertEqual(res_merge["action"], "merged_and_pushed")
            self.assertEqual(res_merge["db_revision"], 3)
            self.assertTrue(res_merge["db_reloaded"])
            with closing(sqlite3.connect(str(db_a))) as c:
                names = {r[0] for r in c.execute("SELECT first_name FROM members").fetchall()}
                self.assertEqual(names, {"مهدی", "نگار", "کاوه"})

        # 5) PC-B reopens without local edits -> Auto-Pulls rev 3 containing کاوه too
        with self._use_client_slot("pc_b", ensure_db=False) as (db_b, _sess_b):
            res_sync_b = sync_database_with_cloud(phone, "مربی", server_url=cloud_url, mode="pull", device_name="HomeLaptop")
            self.assertTrue(res_sync_b["ok"], res_sync_b)
            self.assertEqual(res_sync_b["action"], "pulled")
            self.assertEqual(res_sync_b["db_revision"], 3)
            with closing(sqlite3.connect(str(db_b))) as c:
                names = {r[0] for r in c.execute("SELECT first_name FROM members").fetchall()}
                self.assertEqual(names, {"مهدی", "نگار", "کاوه"})

    def test_03_tier_gating_bronze_silver_gold_readonly(self):
        """Bronze/Silver allow cloud_sync_latest while Gold unlocks history & media; Read-Only blocks pushes."""
        phone = "09125554433"

        # Bronze
        self._install_signed_plan_token("bronze", "bronze", phone=phone)
        self.assertTrue(can_use_cloud_sync_latest())
        self.assertFalse(can_use_cloud_history())
        self.assertFalse(can_use_cloud_media())
        ok_m, msg_m, _ = upload_exercise_image_to_cloud("nonexistent.jpg")
        self.assertFalse(ok_m)
        self.assertIn("طلایی", msg_m)
        s_ok, s_fail, s_errs = sync_all_pending_exercise_media()
        self.assertEqual((s_ok, s_fail), (0, 1))
        self.assertIn("طلایی", s_errs[0])
        h_ok, _items, h_err = list_cloud_backup_history(phone)
        self.assertFalse(h_ok)
        self.assertIn("طلایی", h_err)
        r_ok, r_err = restore_cloud_backup_revision(phone, 1)
        self.assertFalse(r_ok)
        self.assertIn("طلایی", r_err)

        # Silver
        self._install_signed_plan_token("silver", "silver", phone=phone)
        self.assertTrue(can_use_cloud_sync_latest())
        self.assertFalse(can_use_cloud_history())
        self.assertFalse(can_use_cloud_media())

        # Gold
        self._install_signed_plan_token("gold", "gold", phone=phone)
        self.assertTrue(can_use_cloud_sync_latest())
        self.assertTrue(can_use_cloud_history())
        self.assertTrue(can_use_cloud_media())

        # Expired Read-Only
        self._install_signed_plan_token("expired", "gold", expired=True, phone=phone)
        self.assertFalse(can_use_cloud_sync_latest())
        with self._use_client_slot("ro"):
            ro_res = sync_database_with_cloud(phone, "مربی", server_url="http://127.0.0.1:1", mode="push")
            self.assertFalse(ro_res["ok"])
            self.assertEqual(ro_res.get("code"), "READ_ONLY")

    def test_04_gold_history_restore_and_pruning(self):
        """Gold plan stores up to 10 snapshots, prunes older revisions on S3, and restores rev 5 cleanly."""
        cloud_url, s3_dir = self._start_cloud_server()
        config.DEFAULT_CLOUD_BACKUP_URL = cloud_url
        phone = "09123339988"
        self._install_signed_plan_token("gold", "gold", phone=phone)

        with self._use_client_slot("gold_pc") as (db_p, _sess):
            for rev in range(1, 13):
                with closing(sqlite3.connect(str(db_p))) as c:
                    c.execute(
                        "INSERT INTO members (first_name, last_name, phone, membership_start_shamsi, membership_expire_shamsi, status) "
                        "VALUES (?, ?, ?, '1405/01/01', '1405/02/01', 'active')",
                        (f"عضو_{rev}", "تست", f"091200000{rev:02d}"),
                    )
                    c.commit()
                res = sync_database_with_cloud(phone, "مربی طلایی", server_url=cloud_url, mode="push", device_name="GoldPC")
                self.assertTrue(res["ok"], res)
                self.assertTrue(res["history_saved"])
                self.assertEqual(res["db_revision"], rev)

            ok_hist, items, err = list_cloud_backup_history(phone, server_url=cloud_url)
            self.assertTrue(ok_hist, err)
            self.assertEqual(len(items), 10)
            revs = [int(it["revision"]) for it in items]
            self.assertEqual(revs, list(range(12, 2, -1)))

            # Verify pruned files rev_1.db and rev_2.db were removed from storage
            hist_dir = s3_dir / "backups" / phone / "history"
            self.assertFalse((hist_dir / "rev_1.db").exists())
            self.assertFalse((hist_dir / "rev_2.db").exists())
            self.assertTrue((hist_dir / "rev_5.db").exists())

            # Restore back to rev 5
            ok_rest, msg_rest = restore_cloud_backup_revision(phone, 5, server_url=cloud_url)
            self.assertTrue(ok_rest, msg_rest)
            with closing(sqlite3.connect(str(db_p))) as c:
                cnt = c.execute("SELECT COUNT(*) FROM members").fetchone()[0]
                self.assertEqual(cnt, 5)
                has_5 = c.execute("SELECT COUNT(*) FROM members WHERE first_name='عضو_5'").fetchone()[0]
                has_6 = c.execute("SELECT COUNT(*) FROM members WHERE first_name='عضو_6'").fetchone()[0]
                self.assertEqual((has_5, has_6), (1, 0))

    def test_05_visual_qa_cloud_history_and_backup_toolbar(self):
        """Visual & geometry QA for CloudHistoryDialog and BackupView toolbar across dark & light themes."""
        sample_items = [
            {"revision": 5, "created_at_shamsi": "1405/09/17 18:45", "device_name": "لپ‌تاپ باشگاه یلدا", "file_size_mb": 1.42},
            {"revision": 4, "created_at_shamsi": "1405/09/17 12:10", "device_name": "رایانه منزل", "file_size_mb": 1.39},
            {"revision": 3, "created_at_shamsi": "1405/09/16 21:05", "device_name": "لپ‌تاپ باشگاه یلدا", "file_size_mb": 1.35},
        ]

        try:
            for theme_key, suffix in (("crimson_fury", "dark"), ("crimson_light", "light")):
                ThemeManager.apply_theme(theme_key, app=self.app, animate=False)
                dlg = CloudHistoryDialog("09123339988", items=sample_items)
                dlg.show()
                self.app.processEvents()

                self.assertEqual(dlg.table.rowCount(), 3)
                self.assertGreater(dlg.btn_close.height(), 30)
                self.assertGreater(dlg.btn_refresh.height(), 30)
                dlg.grab().save(str(ARTIFACT_SCRATCH_DIR / f"qa_phase5_history_{suffix}.png"))
                dlg.close()

                bv = BackupView()
                bv.resize(1120, 720)
                bv.tabs.setCurrentIndex(1)
                bv.show()
                self.app.processEvents()
                tb = bv.backup_toolbar_frame
                self.assertTrue(bv.btn_cloud_history.isVisibleTo(bv))
                self.assertEqual(bv.btn_cloud_history.height(), 36)
                self.assertEqual(bv.btn_restore_cloud.height(), 36)
                self.assertLessEqual(
                    bv.btn_cloud_history.geometry().right(),
                    tb.width(),
                )
                tb.grab().save(str(ARTIFACT_SCRATCH_DIR / f"qa_phase5_toolbar_{suffix}.png"))
                bv.close()
        finally:
            ThemeManager.apply_theme("crimson_fury", app=self.app, animate=False)


if __name__ == "__main__":
    unittest.main()
