"""Phase 7 tests: PostgreSQL startup hardening, production secrets CLI, guide & uvicorn smoke boot."""

from concurrent.futures import ThreadPoolExecutor
import io
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import MagicMock

import requests
from sqlalchemy import select

from nemov.services.license_service import verify_signed_license_token
from nemov_license_server.app import admin_auth
from nemov_license_server.app.config import Settings, load_settings, normalize_admin_path
from nemov_license_server.app.crypto import Ed25519KeyManager
from nemov_license_server.app.database import (
    build_engine,
    create_session_factory,
    init_db,
    normalize_database_url,
    seed_default_plans,
    startup_lock,
)
from nemov_license_server.app.models import Plan, PlanPrice
from nemov_license_server.scripts.generate_prod_secrets import generate_production_bundle, main as secrets_cli_main

ROOT_DIR = Path(__file__).resolve().parent.parent
LICENSE_SERVER_DIR = ROOT_DIR / "nemov_license_server"


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class LicenseDeployPhase7Test(unittest.TestCase):
    """Covers Phase 7 deployment hardening, secrets CLI, spec exclusions, and standalone ASGI boot."""

    def setUp(self) -> None:
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_phase7_"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_database_url_normalization_and_empty_fallback(self):
        self.assertEqual(
            normalize_database_url("postgres://user:pass@pg.host:5432/nemov"),
            "postgresql+psycopg://user:pass@pg.host:5432/nemov",
        )
        self.assertEqual(
            normalize_database_url("  postgresql://user:pass@pg.host:5432/nemov  "),
            "postgresql+psycopg://user:pass@pg.host:5432/nemov",
        )
        self.assertEqual(
            normalize_database_url("sqlite:///C:/temp/test.db"),
            "sqlite:///C:/temp/test.db",
        )
        self.assertEqual(normalize_database_url(""), "")

        prev_db = os.environ.pop("DATABASE_URL", None)
        try:
            cfg = load_settings(database_url=None)
            self.assertTrue(cfg.database_url.startswith("sqlite:///"))
        finally:
            if prev_db is not None:
                os.environ["DATABASE_URL"] = prev_db

    def test_02_concurrent_init_and_seeding_plus_pg_advisory_lock_reentrant(self):
        db_path = self.tmp_dir / "concurrent_seed.db"
        db_url = f"sqlite:///{db_path}"

        def _boot_worker() -> int:
            eng = build_engine(db_url)
            sf = create_session_factory(eng)
            try:
                with startup_lock(eng):
                    init_db(eng)
                    with sf() as sess:
                        seed_default_plans(sess)
                        return len(list(sess.scalars(select(Plan))))
            finally:
                eng.dispose()

        with ThreadPoolExecutor(max_workers=4) as pool:
            counts = list(pool.map(lambda _i: _boot_worker(), range(4)))
        self.assertEqual(counts, [3, 3, 3, 3])

        check_eng = build_engine(db_url)
        try:
            with create_session_factory(check_eng)() as check_sess:
                self.assertEqual(len(list(check_sess.scalars(select(Plan)))), 3)
                self.assertEqual(len(list(check_sess.scalars(select(PlanPrice)))), 12)
        finally:
            check_eng.dispose()

        # Verify PostgreSQL advisory lock branch is acquired/unlocked once even when nested
        executed_sql: list[str] = []
        fake_conn = MagicMock()
        fake_conn.execute.side_effect = lambda stmt, *_a, **_kw: executed_sql.append(str(stmt))
        fake_ctx = MagicMock()
        fake_ctx.__enter__.return_value = fake_conn
        fake_ctx.__exit__.return_value = False
        fake_autocommit_conn = MagicMock()
        fake_autocommit_conn.execution_options.return_value = fake_ctx

        fake_pg_engine = MagicMock()
        fake_pg_engine.dialect.name = "postgresql"
        fake_pg_engine.connect.return_value = fake_autocommit_conn

        with startup_lock(fake_pg_engine):
            with startup_lock(fake_pg_engine):
                pass

        self.assertEqual(len(executed_sql), 2)
        self.assertIn("pg_advisory_lock", executed_sql[0])
        self.assertIn("pg_advisory_unlock", executed_sql[1])

    def test_03_generate_production_bundle_keys_totp_password_and_cli(self):
        bundle = generate_production_bundle(admin_username="coach_reza")
        priv_b64 = bundle["LICENSE_ED25519_PRIVATE_KEY_B64"]
        pub_b64 = bundle["NEMOV_LICENSE_PUBLIC_KEY_B64"]
        self.assertTrue(priv_b64)
        self.assertTrue(pub_b64)
        self.assertNotEqual(priv_b64, pub_b64)
        self.assertEqual(len(bundle["SESSION_SECRET_KEY"]), 64)

        # Desktop verifier validates token signed with generated private seed
        mgr = Ed25519KeyManager.from_env_or_file(priv_b64)
        self.assertEqual(mgr.public_key_b64, pub_b64)
        token = mgr.sign_license_payload({"phone": "09123456789", "plan": "gold", "hwid_hash": "a" * 64})
        claims = verify_signed_license_token(token, pub_b64)
        self.assertEqual(claims["plan"], "gold")

        # Generated hidden path never uses /admin or public prefixes
        self.assertFalse(bundle["ADMIN_SECRET_PATH"].startswith("/admin"))
        self.assertEqual(bundle["ADMIN_SECRET_PATH"], normalize_admin_path(bundle["ADMIN_SECRET_PATH"]))

        # Generated hash and TOTP secret pass admin auth verification
        settings = Settings(
            database_url="sqlite:///:memory:",
            ed25519_private_key_b64=priv_b64,
            dev_key_path=self.tmp_dir / "dev.key",
            session_secret_key=bundle["SESSION_SECRET_KEY"],
            sms_api_key="",
            sms_otp_template_id=585804,
            otp_dev_echo=False,
            admin_secret_path=bundle["ADMIN_SECRET_PATH"],
            admin_username=bundle["ADMIN_USERNAME"],
            admin_password="unused_when_hash_present",
            admin_password_hash=bundle["ADMIN_PASSWORD_HASH"],
            admin_totp_secret=bundle["ADMIN_TOTP_SECRET"],
        )
        now_ts = 1_760_000_000
        totp_code = admin_auth.compute_totp(bundle["ADMIN_TOTP_SECRET"], for_time=now_ts)
        ok, msg = admin_auth.verify_admin_credentials(
            "coach_reza",
            bundle["ADMIN_PASSWORD_PLAINTEXT"],
            totp_code,
            settings,
            for_time=now_ts,
        )
        self.assertTrue(ok, msg)
        self.assertIn("otpauth://totp/", bundle["ADMIN_TOTP_OTPAUTH_URI"])

        # Boundary checks: short password rejected, empty/whitespace username falls back cleanly
        with self.assertRaises(ValueError):
            generate_production_bundle(admin_username="x", admin_password="123")
        fallback_bundle = generate_production_bundle(admin_username="   ", admin_password="StrongPass!99")
        self.assertEqual(fallback_bundle["ADMIN_USERNAME"], "abolfazl")

        # CLI stdout smoke check
        buf = io.StringIO()
        prev_stdout = sys.stdout
        try:
            sys.stdout = buf
            exit_code = secrets_cli_main(["--admin-username", "abolfazl"])
        finally:
            sys.stdout = prev_stdout
        self.assertEqual(exit_code, 0)
        cli_out = buf.getvalue()
        self.assertIn("LICENSE_ED25519_PRIVATE_KEY_B64=", cli_out)
        self.assertIn("NEMOV_LICENSE_PUBLIC_KEY_B64=", cli_out)
        self.assertIn("ADMIN_PASSWORD_HASH=", cli_out)
        self.assertIn("GOOGLE_AUTHENTICATOR_URI=otpauth://totp/", cli_out)

    def test_04_deployment_files_installer_exclusions_and_guide_without_secrets(self):
        dockerfile = (LICENSE_SERVER_DIR / "Dockerfile").read_text(encoding="utf-8")
        procfile = (LICENSE_SERVER_DIR / "Procfile").read_text(encoding="utf-8")
        spec_text = (ROOT_DIR / "Nemov.spec").read_text(encoding="utf-8")
        guide_text = (LICENSE_SERVER_DIR / "DEPLOYMENT_AND_ENAMAD_GUIDE.md").read_text(encoding="utf-8")

        self.assertIn("${PORT:-8000}", dockerfile)
        self.assertIn("--workers 2", dockerfile)
        self.assertIn("--workers 2", procfile)

        for excluded in ("'tests'", "'pytest'", "'nemov_license_server'", "'nemov_cloud_server'"):
            self.assertIn(excluded, spec_text)

        for required_topic in ("Runflare", "PostgreSQL", "license.nemovapp.ir", "eNAMAD", "Zarinpal", "ZARINPAL_SANDBOX"):
            self.assertIn(required_topic, guide_text)
        self.assertNotIn("-----BEGIN", guide_text)

    def test_05_uvicorn_standalone_subprocess_boot_smoke(self):
        port = _find_free_port()
        db_path = self.tmp_dir / "uvicorn_smoke.db"
        key_path = self.tmp_dir / "uvicorn_dev.key"
        env = os.environ.copy()
        env["DATABASE_URL"] = f"sqlite:///{db_path}"
        env["LICENSE_DEV_KEY_PATH"] = str(key_path)
        env["OTP_DEV_ECHO"] = "false"
        env.pop("LICENSE_ED25519_PRIVATE_KEY_B64", None)

        proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=str(LICENSE_SERVER_DIR),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            base = f"http://127.0.0.1:{port}"
            ready = False
            for _ in range(50):
                if proc.poll() is not None:
                    break
                try:
                    resp = requests.get(f"{base}/health", timeout=0.5)
                    if resp.status_code == 200:
                        ready = True
                        break
                except requests.RequestException:
                    time.sleep(0.2)

            if not ready:
                out, err = proc.communicate(timeout=2)
                self.fail(
                    f"uvicorn failed to boot cleanly (rc={proc.returncode}):\n"
                    f"STDOUT:\n{out.decode(errors='replace')}\nSTDERR:\n{err.decode(errors='replace')}"
                )

            health_res = requests.get(f"{base}/health", timeout=2)
            self.assertEqual(health_res.status_code, 200)
            self.assertEqual(health_res.json().get("status"), "ok")

            plans_res = requests.get(f"{base}/api/v1/plans", timeout=2)
            self.assertEqual(plans_res.status_code, 200)
            plan_codes = [p["code"] for p in plans_res.json().get("plans", [])]
            self.assertEqual(plan_codes, ["bronze", "silver", "gold"])
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)
            if proc.stdout:
                proc.stdout.close()
            if proc.stderr:
                proc.stderr.close()


if __name__ == "__main__":
    unittest.main()
