"""Cross-phase end-to-end verification across Phases 1-5 (License Server + Cloud Sync Server + Desktop Client)."""

from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import importlib
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import requests
from sqlalchemy import create_engine
from sqlalchemy.orm import scoped_session, sessionmaker
import uvicorn

import config
from nemov.auth.authentication import CurrentUser
import nemov.database.connection as db_conn
from nemov.models.database_models import Base
from nemov.services.cloud_sync_service import (
    list_cloud_backup_history,
    restore_cloud_backup_revision,
    sync_database_with_cloud,
)
from nemov.services.license_service import LicenseService
from nemov_license_server.app import admin_auth
from nemov_license_server.app.config import Settings
from nemov_license_server.app.crypto import Ed25519KeyManager
from nemov_license_server.app.main import create_app


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _FakeSmsSender:
    def __init__(self):
        self.sent: list[tuple[str, str]] = []

    def send_otp(self, phone: str, code: str) -> tuple[bool, str]:
        self.sent.append((phone, code))
        return True, "mock_sent"


class _FakeZarinpalGateway:
    def __init__(self, ref_id: str = "ZP-FULL-E2E-7788"):
        self.ref_id = ref_id
        self.verifies: list[dict] = []
        self._seq = 0

    def request_payment(
        self,
        amount_rial: int,
        callback_url: str,
        description: str,
        mobile: str = "",
        email: str = "",
    ) -> tuple[bool, str, str, str]:
        self._seq += 1
        auth = f"A0000000000000000000000000E2E{self._seq:07d}"
        return True, auth, f"https://sandbox.zarinpal.com/pg/StartPay/{auth}", ""

    def verify_payment(self, authority: str, amount_rial: int) -> dict:
        self.verifies.append({"authority": authority, "amount_rial": amount_rial})
        return {"ok": True, "code": 100, "ref_id": self.ref_id, "message": "Verified"}


def _hwid_tuple(raw: str) -> tuple[str, str]:
    cleaned = raw.strip().upper()
    return cleaned, hashlib.sha256(cleaned.encode("utf-8")).hexdigest()


def _create_empty_schema_db(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    eng = create_engine(f"sqlite:///{db_path}", echo=False, connect_args={"check_same_thread": False})
    try:
        Base.metadata.create_all(bind=eng)
    finally:
        eng.dispose()


class Phases1To5FullE2ETest(unittest.TestCase):
    """Boots both live FastAPI servers and runs the full coach subscription + multi-PC sync lifecycle."""

    def setUp(self):
        LicenseService.reset_instance()
        CurrentUser.logout()
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_e2e_1to5_"))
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

        # 1) Boot nemov_license_server
        self.key_mgr = Ed25519KeyManager.generate()
        self.sms = _FakeSmsSender()
        self.zp = _FakeZarinpalGateway()
        self.totp_secret = admin_auth.generate_totp_secret()
        self.admin_path = "/ops-e2e-9911"
        self.lic_settings = Settings(
            database_url=f"sqlite:///{self.tmp_dir / 'license.db'}",
            ed25519_private_key_b64="",
            dev_key_path=self.tmp_dir / ".dev_key",
            session_secret_key="e2e_full_session_secret",
            sms_api_key="",
            sms_otp_template_id=585804,
            otp_dev_echo=True,
            zarinpal_merchant_id="00000000-0000-0000-0000-000000000000",
            zarinpal_sandbox=True,
            admin_secret_path=self.admin_path,
            admin_username="abolfazl",
            admin_password="FullE2EOwnerPass!123",
            admin_totp_secret=self.totp_secret,
        )
        self.lic_app = create_app(
            key_manager=self.key_mgr,
            sms_sender=self.sms,
            zarinpal_gateway=self.zp,
            settings=self.lic_settings,
        )
        lic_port = _find_free_port()
        self.lic_server = uvicorn.Server(uvicorn.Config(self.lic_app, host="127.0.0.1", port=lic_port, log_level="error"))
        self.lic_thread = threading.Thread(target=self.lic_server.run, daemon=True)
        self.lic_thread.start()

        # 2) Boot nemov_cloud_server
        srv_root = str(config.BASE_DIR / "nemov_cloud_server" / "runflare_app")
        self._cloud_dir_added = srv_root
        if srv_root not in sys.path:
            sys.path.insert(0, srv_root)
        os.environ["NEMOV_LOCAL_SQLITE"] = str(self.tmp_dir / "cloud_server.db")
        os.environ["S3_LOCAL_FALLBACK_DIR"] = str(self.tmp_dir / "cloud_s3")
        for mod_name in ("main", "db", "s3_storage", "templates_renderer"):
            sys.modules.pop(mod_name, None)
        cloud_main = importlib.import_module("main")
        cloud_main.db.safe_init_and_seed()
        cloud_port = _find_free_port()
        self.cloud_server = uvicorn.Server(
            uvicorn.Config(cloud_main.app, host="127.0.0.1", port=cloud_port, log_level="error")
        )
        self.cloud_thread = threading.Thread(target=self.cloud_server.run, daemon=True)
        self.cloud_thread.start()

        for _ in range(60):
            if getattr(self.lic_server, "started", False) and getattr(self.cloud_server, "started", False):
                break
            time.sleep(0.05)

        self.lic_url = f"http://127.0.0.1:{lic_port}"
        self.cloud_url = f"http://127.0.0.1:{cloud_port}"
        config.DEFAULT_CLOUD_BACKUP_URL = self.cloud_url

    def tearDown(self):
        LicenseService.reset_instance()
        CurrentUser.logout()
        for srv, th in ((self.lic_server, self.lic_thread), (self.cloud_server, self.cloud_thread)):
            try:
                srv.should_exit = True
                th.join(timeout=3.0)
            except Exception:
                pass
        try:
            self.lic_app.state.engine.dispose()
        except Exception:
            pass
        os.environ.pop("NEMOV_LOCAL_SQLITE", None)
        os.environ.pop("S3_LOCAL_FALLBACK_DIR", None)
        if self._cloud_dir_added in sys.path:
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

    def _new_device_license_svc(self, slot: str, hwid_raw: str) -> LicenseService:
        with patch(
            "nemov.services.license_service.get_machine_hwid_and_hash",
            return_value=_hwid_tuple(hwid_raw),
        ):
            return LicenseService(
                server_url=self.lic_url,
                public_key_b64=self.key_mgr.public_key_b64,
                enforcement_mode="strict",
                state_paths=[self.tmp_dir / f"lic_{slot}_a.json", self.tmp_dir / f"lic_{slot}_b.json"],
                http_timeout=5.0,
            )

    @contextmanager
    def _use_pc(self, slot: str, lic_svc: LicenseService, ensure_db: bool = True):
        data_dir = self.tmp_dir / f"pc_{slot}" / "data"
        appdata_dir = self.tmp_dir / f"pc_{slot}" / "appdata"
        backups_dir = data_dir / "backups"
        db_path = data_dir / "nemov.db"
        data_dir.mkdir(parents=True, exist_ok=True)
        appdata_dir.mkdir(parents=True, exist_ok=True)
        backups_dir.mkdir(parents=True, exist_ok=True)
        if ensure_db and not db_path.exists():
            _create_empty_schema_db(db_path)

        eng = create_engine(f"sqlite:///{db_path}", echo=False, connect_args={"check_same_thread": False})
        sess_local = scoped_session(sessionmaker(autocommit=False, autoflush=False, bind=eng, expire_on_commit=False))
        prev_inst = LicenseService._instance

        config.DATA_DIR = data_dir
        config.DB_PATH = db_path
        config.APPDATA_DATA_DIR = appdata_dir
        config.BACKUPS_DIR = backups_dir
        config.DATABASE_URI = f"sqlite:///{db_path}"
        db_conn.engine = eng
        db_conn.SessionLocal = sess_local
        LicenseService._instance = lic_svc
        try:
            yield db_path
        finally:
            LicenseService._instance = prev_inst
            try:
                sess_local.remove()
            except Exception:
                pass
            try:
                eng.dispose()
            except Exception:
                pass

    def test_full_coach_lifecycle_phases_1_through_5(self):
        phone = "09127776655"
        club_lic = self._new_device_license_svc("club_pc", "NEMOV-CLUB-PC-001")
        home_lic = self._new_device_license_svc("home_laptop", "NEMOV-HOME-LAPTOP-002")

        # 1) OTP Signup -> 5-Day Gold Trial + Ed25519 Offline Verification
        ok_req, _ = club_lic.request_otp(phone)
        self.assertTrue(ok_req)
        otp_code = self.sms.sent[-1][1]
        ok_ver, ver_data = club_lic.verify_otp(phone, otp_code, full_name="مربی فول تست", password="CoachPass!99")
        self.assertTrue(ok_ver, ver_data)

        ok_act1, act1 = club_lic.activate_current_device(device_name="ClubPC")
        self.assertTrue(ok_act1, act1)
        st_trial = club_lic.get_effective_state()
        self.assertEqual(st_trial["state"], "trial")
        self.assertEqual(st_trial["plan_code"], "gold")
        self.assertEqual(st_trial["days_remaining"], 5)
        self.assertTrue(st_trial["features"]["cloud_backup_history"])
        self.assertTrue(st_trial["features"]["cloud_media"])

        # 2) Gold Trial Cloud Push -> saves db_revision=1 + snapshot history
        with self._use_pc("club_pc", club_lic) as club_db:
            with closing(sqlite3.connect(str(club_db))) as c:
                c.execute(
                    "INSERT INTO members (first_name, last_name, phone, membership_start_shamsi, membership_expire_shamsi, status) "
                    "VALUES ('آرش', 'کریمی', '09121010101', '1405/01/01', '1405/02/01', 'active')"
                )
                c.commit()
            res_r1 = sync_database_with_cloud(phone, "مربی", server_url=self.cloud_url, mode="push", device_name="ClubPC")
            self.assertTrue(res_r1["ok"], res_r1)
            self.assertEqual(res_r1["db_revision"], 1)
            self.assertTrue(res_r1["history_saved"])

        # 3) Zarinpal Checkout Bronze Monthly (999,000 Toman) + Idempotent Callback
        with requests.Session() as http:
            co = http.post(
                f"{self.lic_url}/api/v1/payments/checkout",
                headers={"Authorization": f"Bearer {club_lic._state['session_token']}"},
                json={"plan_code": "bronze", "period_code": "monthly"},
                timeout=5,
            )
            self.assertEqual(co.status_code, 200, co.text)
            self.assertEqual(co.json()["amount_toman"], 999_000)
            auth_tok = co.json()["authority"]

            cb1 = http.get(f"{self.lic_url}/payment/callback?Authority={auth_tok}&Status=OK", timeout=5)
            cb2 = http.get(f"{self.lic_url}/payment/callback?Authority={auth_tok}&Status=OK", timeout=5)
            self.assertEqual(cb1.status_code, 200)
            self.assertEqual(cb2.status_code, 200)
            self.assertEqual(len(self.zp.verifies), 1)

            # 4) Hidden Admin Console Check
            self.assertEqual(http.get(f"{self.lic_url}/admin", timeout=5).status_code, 404)
            totp_code = admin_auth.compute_totp(self.totp_secret)
            adm_log = http.post(
                f"{self.lic_url}{self.admin_path}/login",
                json={"username": "abolfazl", "password": "FullE2EOwnerPass!123", "totp_code": totp_code},
                timeout=5,
            )
            self.assertEqual(adm_log.status_code, 200)
            self.assertTrue(adm_log.json().get("csrf_token"))
            adm_accts = http.get(f"{self.lic_url}{self.admin_path}/api/accounts?q={phone}", timeout=5)
            self.assertEqual(adm_accts.status_code, 200)
            accounts = adm_accts.json()["accounts"]
            self.assertEqual(len(accounts), 1)
            account_id = int(accounts[0]["id"])
            self.assertEqual(accounts[0]["subscription"]["plan_code"], "bronze")

        # 5) Heartbeat on ClubPC enforces Bronze tier (accounting/sms/history/media=False, sync_latest=True)
        ok_hb1, hb1 = club_lic.send_heartbeat()
        self.assertTrue(ok_hb1, hb1)
        st_bronze = club_lic.get_effective_state()
        self.assertEqual(st_bronze["state"], "active")
        self.assertEqual(st_bronze["plan_code"], "bronze")
        self.assertTrue(st_bronze["features"]["cloud_sync_latest"])
        self.assertFalse(st_bronze["features"]["accounting"])
        self.assertFalse(st_bronze["features"]["sms_panel"])
        self.assertFalse(st_bronze["features"]["cloud_backup_history"])
        self.assertFalse(st_bronze["features"]["cloud_media"])

        # 6) HomeLaptop logs in with password, hits 409 DEVICE_LIMIT_REACHED -> deactivates ClubPC -> activates -> Auto-Pulls Member 1!
        ok_login2, login2_data = home_lic.login_with_password(phone, "CoachPass!99")
        self.assertTrue(ok_login2, login2_data)

        ok_act_fail, fail_info = home_lic.activate_current_device(device_name="HomeLaptop")
        self.assertFalse(ok_act_fail)
        self.assertEqual(fail_info.get("code"), "DEVICE_LIMIT_REACHED")

        ok_devs, dev_data = home_lic.list_devices()
        self.assertTrue(ok_devs)
        club_dev_id = next(d["id"] for d in dev_data["devices"] if d["is_active"])
        ok_deact, _ = home_lic.deactivate_device(club_dev_id)
        self.assertTrue(ok_deact)

        ok_act2, _ = home_lic.activate_current_device(device_name="HomeLaptop")
        self.assertTrue(ok_act2)

        with self._use_pc("home_laptop", home_lic) as home_db:
            pull_home = sync_database_with_cloud(phone, "مربی", server_url=self.cloud_url, mode="pull", device_name="HomeLaptop")
            self.assertTrue(pull_home["ok"], pull_home)
            self.assertEqual(pull_home["action"], "pulled")
            self.assertEqual(pull_home["db_revision"], 1)
            with closing(sqlite3.connect(str(home_db))) as c:
                cnt = c.execute("SELECT COUNT(*) FROM members WHERE first_name='آرش'").fetchone()[0]
                self.assertEqual(cnt, 1)

        # ClubPC heartbeat now receives 403 DEVICE_DEACTIVATED
        ok_kicked, kicked_info = club_lic.send_heartbeat()
        self.assertFalse(ok_kicked)
        self.assertEqual(kicked_info.get("code"), "DEVICE_DEACTIVATED")

        # 7) Upgrade to Gold Annual (15,990,000 Toman, 3 devices) -> both PCs active -> offline conflict merge + restore rev 1
        with requests.Session() as http:
            co_gold = http.post(
                f"{self.lic_url}/api/v1/payments/checkout",
                headers={"Authorization": f"Bearer {home_lic._state['session_token']}"},
                json={"plan_code": "gold", "period_code": "annual"},
                timeout=5,
            )
            self.assertEqual(co_gold.status_code, 200, co_gold.text)
            self.assertEqual(co_gold.json()["amount_toman"], 15_990_000)
            http.get(f"{self.lic_url}/payment/callback?Authority={co_gold.json()['authority']}&Status=OK", timeout=5)

        ok_h_hb, _ = home_lic.send_heartbeat()
        ok_c_react, _ = club_lic.activate_current_device(device_name="ClubPC")
        self.assertTrue(ok_h_hb)
        self.assertTrue(ok_c_react)
        self.assertEqual(club_lic.get_effective_state()["plan_code"], "gold")

        # ClubPC is still on rev 1, edits Member 2 offline & pushes rev 2
        with self._use_pc("club_pc", club_lic, ensure_db=False) as club_db:
            with closing(sqlite3.connect(str(club_db))) as c:
                c.execute(
                    "INSERT INTO members (first_name, last_name, phone, membership_start_shamsi, membership_expire_shamsi, status) "
                    "VALUES ('بهرام', 'تهرانی', '09122020202', '1405/01/02', '1405/02/02', 'active')"
                )
                c.commit()
            res_r2 = sync_database_with_cloud(phone, "مربی", server_url=self.cloud_url, mode="push", device_name="ClubPC")
            self.assertTrue(res_r2["ok"], res_r2)
            self.assertEqual(res_r2["db_revision"], 2)
            self.assertTrue(res_r2["history_saved"])

        # HomeLaptop is at local_rev=1, adds Member 3 offline & pushes -> triggers Smart Merge -> rev 3 (all 3 members!)
        with self._use_pc("home_laptop", home_lic, ensure_db=False) as home_db:
            with closing(sqlite3.connect(str(home_db))) as c:
                c.execute(
                    "INSERT INTO members (first_name, last_name, phone, membership_start_shamsi, membership_expire_shamsi, status) "
                    "VALUES ('پریسا', 'شیرازی', '09123030303', '1405/01/03', '1405/02/03', 'active')"
                )
                c.commit()
            res_r3 = sync_database_with_cloud(phone, "مربی", server_url=self.cloud_url, mode="push", device_name="HomeLaptop")
            self.assertTrue(res_r3["ok"], res_r3)
            self.assertEqual(res_r3["action"], "merged_and_pushed")
            self.assertEqual(res_r3["db_revision"], 3)
            self.assertTrue(res_r3["history_saved"])

            with closing(sqlite3.connect(str(home_db))) as c:
                names = {r[0] for r in c.execute("SELECT first_name FROM members").fetchall()}
                self.assertEqual(names, {"آرش", "بهرام", "پریسا"})

            ok_hist, items, err = list_cloud_backup_history(phone, server_url=self.cloud_url)
            self.assertTrue(ok_hist, err)
            self.assertEqual([int(x["revision"]) for x in items], [3, 2, 1])

            ok_roll, _ = restore_cloud_backup_revision(phone, 1, server_url=self.cloud_url)
            self.assertTrue(ok_roll)
            with closing(sqlite3.connect(str(home_db))) as c:
                names_r1 = {r[0] for r in c.execute("SELECT first_name FROM members").fetchall()}
                self.assertEqual(names_r1, {"آرش"})

        # 8) Anti-Clock-Tamper + Admin Block
        backdated = datetime.now(timezone.utc) - timedelta(days=10)
        self.assertTrue(club_lic.get_effective_state(now=backdated)["clock_tampered"])

        with requests.Session() as http:
            adm_log2 = http.post(
                f"{self.lic_url}{self.admin_path}/login",
                json={"username": "abolfazl", "password": "FullE2EOwnerPass!123", "totp_code": admin_auth.compute_totp(self.totp_secret)},
                timeout=5,
            )
            csrf2 = adm_log2.json()["csrf_token"]
            blk = http.post(
                f"{self.lic_url}{self.admin_path}/api/accounts/{account_id}/block",
                headers={"X-CSRF-Token": csrf2},
                json={"blocked": True},
                timeout=5,
            )
            self.assertEqual(blk.status_code, 200)

        ok_blk_hb, blk_info = home_lic.send_heartbeat()
        self.assertFalse(ok_blk_hb)
        self.assertEqual(blk_info.get("code"), "ACCOUNT_BLOCKED")
        club_lic._session.close()
        home_lic._session.close()


if __name__ == "__main__":
    unittest.main()
