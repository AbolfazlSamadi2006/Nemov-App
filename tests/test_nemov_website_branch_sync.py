"""Unit & ASGI smoke tests for the clean `Nemov-Website` branch layout and GitHub auto-sync workflow."""

import importlib
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

from fastapi.testclient import TestClient


ROOT_DIR = Path(__file__).resolve().parent.parent
WORKFLOW_PATH = ROOT_DIR / ".github" / "workflows" / "sync-nemov-website.yml"
CLOUD_RUNFLARE_DIR = ROOT_DIR / "nemov_cloud_server" / "runflare_app"
LICENSE_SERVER_DIR = ROOT_DIR / "nemov_license_server"


def assemble_clean_website_tree(target_dir: Path) -> None:
    """Assembles the exact root directory structure placed on the `Nemov-Website` branch."""
    ignore = shutil.ignore_patterns(
        "__pycache__",
        "*.pyc",
        "*.pyo",
        "*.db",
        "*.sqlite",
        "*.sqlite3",
        ".dev_key",
        ".env",
    )
    for item in CLOUD_RUNFLARE_DIR.iterdir():
        if item.name in ("__pycache__", ".dev_key", ".env") or item.suffix in (
            ".pyc",
            ".pyo",
            ".db",
            ".sqlite",
            ".sqlite3",
        ):
            continue
        dest = target_dir / item.name
        if item.is_dir():
            shutil.copytree(item, dest, ignore=ignore)
        else:
            shutil.copy2(item, dest)

    lic_dest = target_dir / "nemov_license_server"
    lic_dest.mkdir(parents=True, exist_ok=True)
    for fname in ("__init__.py", "main.py"):
        fpath = LICENSE_SERVER_DIR / fname
        if fpath.exists():
            shutil.copy2(fpath, lic_dest / fname)
    shutil.copytree(LICENSE_SERVER_DIR / "app", lic_dest / "app", ignore=ignore)


class NemovWebsiteBranchSyncTest(unittest.TestCase):
    """Validates sync workflow config and standalone Runflare root boot of assembled `Nemov-Website`."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_website_stage_"))
        self.stage_dir = self.tmp_dir / "website_root"
        self.stage_dir.mkdir(parents=True, exist_ok=True)
        assemble_clean_website_tree(self.stage_dir)

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_github_workflow_exists_and_targets_nemov_website_without_desktop_files(self):
        self.assertTrue(WORKFLOW_PATH.exists(), "sync-nemov-website.yml missing")
        yml = WORKFLOW_PATH.read_text(encoding="utf-8")
        self.assertIn("nemov_cloud_server/runflare_app/**", yml)
        self.assertIn("nemov_license_server/**", yml)
        self.assertIn("Nemov-Website", yml)
        self.assertIn("contents: write", yml)
        self.assertIn("__pycache__", yml)
        self.assertIn("*.db", yml)

    def test_02_assembled_root_excludes_desktop_files_and_contains_required_entrypoints(self):
        for required in (
            "main.py",
            "asgi_router.py",
            "db.py",
            "templates_renderer.py",
            "requirements.txt",
            "Procfile",
            "templates/landing.html",
            "nemov_license_server/__init__.py",
            "nemov_license_server/main.py",
            "nemov_license_server/app/main.py",
            "nemov_license_server/app/static/store.css",
        ):
            self.assertTrue((self.stage_dir / required).exists(), f"Missing {required}")

        for forbidden in ("nemov", "config.py", "tests", "resources", "Nemov.spec", "Dockerfile"):
            self.assertFalse((self.stage_dir / forbidden).exists(), f"Forbidden item {forbidden} in stage")

        self.assertEqual(list(self.stage_dir.rglob("*.db")), [])
        self.assertEqual(list(self.stage_dir.rglob("__pycache__")), [])

    def test_03_assembled_root_boots_both_nemovapp_ir_and_license_hosts_cleanly(self):
        stage_str = str(self.stage_dir)
        sys.path.insert(0, stage_str)
        orig_env = {k: os.environ.get(k) for k in ("NEMOV_LOCAL_SQLITE", "DATABASE_URL", "LICENSE_DEV_KEY_PATH")}
        saved_mods = {
            name: sys.modules.pop(name)
            for name in list(sys.modules)
            if name in ("main", "db", "s3_storage", "templates_renderer", "asgi_router")
            or name == "nemov_license_server"
            or name.startswith("nemov_license_server.")
        }
        try:
            os.environ["NEMOV_LOCAL_SQLITE"] = str(self.tmp_dir / "cloud.db")
            os.environ["DATABASE_URL"] = f"sqlite:///{self.tmp_dir / 'license.db'}"
            os.environ["LICENSE_DEV_KEY_PATH"] = str(self.tmp_dir / ".dev_key")

            stage_main = importlib.import_module("main")
            stage_main.cloud_app  # Ensure HostDispatchASGI wrapper is active
            stage_main.db.safe_init_and_seed()
            client = TestClient(stage_main.app, follow_redirects=False)

            r_land = client.get("/", headers={"host": "nemovapp.ir"})
            self.assertEqual(r_land.status_code, 200)
            self.assertIn("a.samadi2006@gmail.com", r_land.text)
            self.assertIn('data-copy-phone="+989336427711"', r_land.text)
            self.assertIn("<span>+98</span><span>933</span><span>642</span><span>7711</span>", r_land.text)
            self.assertIn("footer-pre-cta", r_land.text)
            self.assertNotIn("support@nemovapp.ir", r_land.text)

            r_health = client.get("/health", headers={"host": "license.nemovapp.ir"})
            self.assertEqual(r_health.status_code, 200)
            self.assertEqual(r_health.json().get("status"), "ok")

            r_lic = client.get("/", headers={"host": "license.nemovapp.ir"})
            self.assertEqual(r_lic.status_code, 200)
            self.assertIn("footer-pre-cta", r_lic.text)
            self.assertIn('class="faq-plus"', r_lic.text)
            self.assertNotIn("support@nemovapp.ir", r_lic.text)

            r_css = client.get("/static/store.css", headers={"host": "license.nemovapp.ir"})
            self.assertEqual(r_css.status_code, 200)
            self.assertIn("margin: 42px auto;", r_css.text)

            # Dispose license engine before deleting temp dir on Windows
            if getattr(stage_main.app, "_license_app", None) is not None:
                stage_main.app._license_app.state.engine.dispose()
        finally:
            for k, v in orig_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            for name in list(sys.modules):
                if name in ("main", "db", "s3_storage", "templates_renderer", "asgi_router") or name.startswith(
                    "nemov_license_server"
                ):
                    sys.modules.pop(name, None)
            sys.modules.update(saved_mods)
            if stage_str in sys.path:
                sys.path.remove(stage_str)


if __name__ == "__main__":
    unittest.main()
