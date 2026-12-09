import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import jdatetime
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtGui import QColor, QFontDatabase, QImage, QImageReader, QPixmap
from PyQt6.QtWidgets import QApplication, QLabel, QPushButton
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

QA_OUT_DIR = Path(
    r"C:\Users\user\.gemini\antigravity\brain\38286b00-c4a5-4e2e-b521-f8e3e469d089\scratch\member_search_qa"
)


class TestMemberSearchPerformance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        for fp in (
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Regular.ttf",
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Bold.ttf",
        ):
            if fp.exists():
                QFontDatabase.addApplicationFont(str(fp))

    def setUp(self):
        from nemov.utils.image_utils import clear_circular_avatar_cache
        from nemov.utils.theme_manager import ThemeManager

        clear_circular_avatar_cache()
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp_dir.name)

        self.highres_avatar = str(self.tmp_path / "highres_athlete.jpg")
        img = QImage(2400, 3200, QImage.Format.Format_RGB32)
        img.fill(QColor("#1D4ED8"))
        self.assertTrue(img.save(self.highres_avatar, "JPEG", 90))

        self.second_avatar = str(self.tmp_path / "second_athlete.png")
        img2 = QImage(180, 180, QImage.Format.Format_RGB32)
        img2.fill(QColor("#10B981"))
        self.assertTrue(img2.save(self.second_avatar, "PNG"))

        self.corrupt_avatar = str(self.tmp_path / "corrupt_avatar.jpg")
        Path(self.corrupt_avatar).write_bytes(b"not-a-valid-jpeg-image")

        today_j = jdatetime.date.today()
        self.date_start = (today_j - jdatetime.timedelta(days=10)).strftime("%Y/%m/%d")
        self.date_active = (today_j + jdatetime.timedelta(days=20)).strftime("%Y/%m/%d")
        self.date_exp_soon = (today_j + jdatetime.timedelta(days=3)).strftime("%Y/%m/%d")
        self.date_expired = (today_j - jdatetime.timedelta(days=5)).strftime("%Y/%m/%d")

        self.mock_members = [
            SimpleNamespace(
                id=1,
                full_name="ابوالفضل صمدی",
                trainer_name="محراب حاجی‌پور",
                phone="09336427711",
                membership_type="12_sessions",
                membership_expire_shamsi=self.date_active,
                status="active",
                photo_path=self.highres_avatar,
            ),
            SimpleNamespace(
                id=2,
                full_name="هانیه صمدی",
                trainer_name="محراب حاجی‌پور",
                phone="09380551779",
                membership_type="8_sessions",
                membership_expire_shamsi=self.date_exp_soon,
                status="active",
                photo_path=self.second_avatar,
            ),
            SimpleNamespace(
                id=3,
                full_name="John Doe",
                trainer_name="Trainer En",
                phone="09110000001",
                membership_type="16_sessions",
                membership_expire_shamsi=self.date_expired,
                status="expired",
                photo_path="",
            ),
            SimpleNamespace(
                id=4,
                full_name="علی تستی",
                trainer_name="عمومی / ادمین",
                phone="09114444333",
                membership_type="daily_access",
                membership_expire_shamsi=self.date_active,
                status="archived",
                photo_path="missing_avatar_file_12345.png",
            ),
        ]

        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.app.processEvents()

    def tearDown(self):
        from nemov.utils.image_utils import clear_circular_avatar_cache
        from nemov.utils.theme_manager import ThemeManager

        clear_circular_avatar_cache()
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.app.processEvents()
        self._tmp_dir.cleanup()

    # ------------------------------------------------------------------
    # 1. Avatar Cache & Scaled QImageReader Decoding Tests
    # ------------------------------------------------------------------
    def test_01_avatar_cache_hit_invalidation_variants_and_edge_cases(self):
        from nemov.utils.image_utils import get_cached_circular_avatar

        read_calls = 0
        orig_read = QImageReader.read

        def counting_read(reader_self):
            nonlocal read_calls
            read_calls += 1
            return orig_read(reader_self)

        with patch.object(QImageReader, "read", new=counting_read):
            resolved1, pix1 = get_cached_circular_avatar(
                self.highres_avatar, size=34, border_color="#8B0000", border_width=2
            )
            self.assertEqual(resolved1, str(Path(self.highres_avatar).resolve()))
            self.assertIsNotNone(pix1)
            self.assertFalse(pix1.isNull())
            self.assertEqual((pix1.width(), pix1.height()), (34, 34))
            self.assertEqual(read_calls, 1)

            # Second call with same parameters -> cache hit, QImageReader.read NOT invoked
            resolved2, pix2 = get_cached_circular_avatar(
                self.highres_avatar, size=34, border_color="#8B0000", border_width=2
            )
            self.assertEqual(resolved2, resolved1)
            self.assertIs(pix2, pix1)
            self.assertEqual(read_calls, 1)

            # Different border_color or size -> separate cache entry
            _, pix_diff_color = get_cached_circular_avatar(
                self.highres_avatar, size=34, border_color="#2563EB", border_width=2
            )
            self.assertIsNotNone(pix_diff_color)
            self.assertIsNot(pix_diff_color, pix1)
            self.assertEqual(read_calls, 2)

            _, pix_diff_size = get_cached_circular_avatar(
                self.highres_avatar, size=48, border_color="#8B0000", border_width=2
            )
            self.assertIsNotNone(pix_diff_size)
            self.assertEqual((pix_diff_size.width(), pix_diff_size.height()), (48, 48))
            self.assertEqual(read_calls, 3)

            # Modify file size + mtime -> cache invalidation
            new_img = QImage(300, 300, QImage.Format.Format_RGB32)
            new_img.fill(QColor("#F97316"))
            self.assertTrue(new_img.save(self.highres_avatar, "JPEG", 95))
            st = os.stat(self.highres_avatar)
            os.utime(self.highres_avatar, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))

            _, pix_refreshed = get_cached_circular_avatar(
                self.highres_avatar, size=34, border_color="#8B0000", border_width=2
            )
            self.assertIsNotNone(pix_refreshed)
            self.assertIsNot(pix_refreshed, pix1)
            self.assertEqual(read_calls, 4)

        # Edge cases: None, empty, whitespace, missing file, corrupt file
        for bad_path in (None, "", "   ", "nonexistent_file_xyz_999.png"):
            res, px = get_cached_circular_avatar(bad_path)
            self.assertIsNone(res)
            self.assertIsNone(px)

        res_corrupt, px_corrupt = get_cached_circular_avatar(self.corrupt_avatar)
        self.assertEqual(res_corrupt, str(Path(self.corrupt_avatar).resolve()))
        self.assertIsNone(px_corrupt)

    # ------------------------------------------------------------------
    # 2. Search Debounce, Rapid Typing & Total Count Caching Tests
    # ------------------------------------------------------------------
    def test_02_search_debounce_rapid_typing_and_total_count_caching(self):
        from nemov.views.member_list_view import MemberListView

        calls = []

        def fake_get_all_members(search_query=None, status_filter="all", user_id=None):
            calls.append((search_query, status_filter))
            items = list(self.mock_members)
            if search_query:
                q = search_query.strip().lower()
                items = [
                    m for m in items
                    if q in (m.full_name or "").lower() or q in (m.phone or "").lower()
                ]
            if status_filter and status_filter != "all":
                if status_filter == "expiring_soon":
                    items = [m for m in items if m.id == 2]
                else:
                    items = [m for m in items if m.status == status_filter]
            return items

        with patch("nemov.views.member_list_view.MemberService.get_all_members", side_effect=fake_get_all_members):
            view = MemberListView()
            view.resize(1280, 720)
            view.show()
            self.app.processEvents()

            # Initial unfiltered load -> exactly 1 DB query (no duplicate status_filter='all' query)
            self.assertEqual(calls, [("", "all")])
            self.assertIn("۴ نفر", view.lbl_title.text())
            calls.clear()

            # Rapid Persian typing ("ا" -> "اب" -> "ابو"): 0 synchronous queries during typing!
            for text in ("ا", "اب", "ابو"):
                view.txt_search.setText(text)
            self.assertEqual(calls, [], "Typing must not run synchronous DB queries per keystroke")
            self.assertTrue(view._search_debounce_timer.isActive())

            # Wait for debounce timer (~180ms) -> exactly 1 DB call with final text
            QTest.qWait(260)
            self.app.processEvents()
            self.assertEqual(calls, [("ابو", "all")])
            self.assertEqual(view.table.rowCount(), 1)
            self.assertIn("۱ از ۴ نفر", view.lbl_title.text())
            calls.clear()

            # English search with Enter (returnPressed) flushes immediately
            view.txt_search.setText("Jo")
            self.assertEqual(calls, [])
            view.txt_search.returnPressed.emit()
            self.app.processEvents()
            self.assertFalse(view._search_debounce_timer.isActive())
            self.assertEqual(calls, [("Jo", "all")])
            self.assertEqual(view.table.rowCount(), 1)
            self.assertIn("۱ از ۴ نفر", view.lbl_title.text())
            calls.clear()

            # Phone search via debounce
            view.txt_search.setText("0938")
            self.assertEqual(calls, [])
            QTest.qWait(260)
            self.app.processEvents()
            self.assertEqual(calls, [("0938", "all")])
            self.assertEqual(view.table.rowCount(), 1)
            self.assertIn("۱ از ۴ نفر", view.lbl_title.text())
            calls.clear()

            # Clear search -> debounced reload shows all 4 members
            view.txt_search.setText("")
            QTest.qWait(260)
            self.app.processEvents()
            self.assertEqual(calls, [("", "all")])
            self.assertEqual(view.table.rowCount(), 4)
            self.assertIn("۴ نفر", view.lbl_title.text())
            calls.clear()

            # Status combo change cancels any pending debounce & runs single filtered query
            view.txt_search.setText("صمدی")
            self.assertTrue(view._search_debounce_timer.isActive())
            idx_exp_soon = view.combo_status.findData("expiring_soon")
            self.assertGreaterEqual(idx_exp_soon, 0)
            view.combo_status.setCurrentIndex(idx_exp_soon)
            self.app.processEvents()
            self.assertFalse(view._search_debounce_timer.isActive())
            self.assertEqual(calls, [("صمدی", "expiring_soon")])
            self.assertEqual(view.table.rowCount(), 1)
            self.assertIn("۱ از ۴ نفر", view.lbl_title.text())
            calls.clear()

            # Explicit load_members() (e.g. after add/edit/delete) refreshes total count when filtered
            self.mock_members.append(
                SimpleNamespace(
                    id=5,
                    full_name="مهدی رضایی",
                    trainer_name="محراب حاجی‌پور",
                    phone="09120009988",
                    membership_type="12_sessions",
                    membership_expire_shamsi=self.date_active,
                    status="active",
                    photo_path="",
                )
            )
            view.load_members()
            self.assertEqual(calls, [("صمدی", "expiring_soon"), (None, "all")])
            self.assertIn("۱ از ۵ نفر", view.lbl_title.text())

            view.close()
            view.deleteLater()
            self.app.processEvents()

    # ------------------------------------------------------------------
    # 3. N+1 Query Elimination in MemberService.get_all_members
    # ------------------------------------------------------------------
    def test_03_member_service_eliminates_n_plus_1_trainer_queries(self):
        from nemov.models.database_models import Base, Member, User
        from nemov.services.member_service import MemberService

        engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
        Base.metadata.create_all(bind=engine)
        TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine, expire_on_commit=False)

        sql_count = 0

        @event.listens_for(engine, "before_cursor_execute")
        def _count_sql(*_args, **_kwargs):
            nonlocal sql_count
            sql_count += 1

        seed_session = TestingSession()
        try:
            u_fa = User(username="trainer_fa", password_hash="h1", first_name="محراب", last_name="حاجی‌پور", role="trainer")
            u_en = User(username="trainer_en", password_hash="h2", full_name="Coach Alex", role="trainer")
            seed_session.add_all([u_fa, u_en])
            seed_session.flush()

            seed_session.add_all([
                Member(
                    user_id=u_fa.id,
                    first_name="ابوالفضل",
                    last_name="صمدی",
                    phone="09336427711",
                    membership_start_shamsi=self.date_start,
                    membership_expire_shamsi=self.date_active,
                    status="active",
                ),
                Member(
                    user_id=u_fa.id,
                    first_name="هانیه",
                    last_name="صمدی",
                    phone="09380551779",
                    membership_start_shamsi=self.date_start,
                    membership_expire_shamsi=self.date_exp_soon,
                    status="active",
                ),
                Member(
                    user_id=u_en.id,
                    first_name="John",
                    last_name="Doe",
                    phone="09110000001",
                    membership_start_shamsi=self.date_start,
                    membership_expire_shamsi=self.date_expired,
                    status="expired",
                ),
                Member(
                    user_id=None,
                    first_name="علی",
                    last_name="تستی",
                    phone="09114444333",
                    membership_start_shamsi=self.date_start,
                    membership_expire_shamsi=self.date_active,
                    status="archived",
                ),
                Member(
                    user_id=u_fa.id,
                    first_name="سارا",
                    last_name="محمدی",
                    phone="09123334455",
                    membership_start_shamsi=self.date_start,
                    membership_expire_shamsi=self.date_active,
                    status="active",
                ),
                Member(
                    user_id=u_en.id,
                    first_name="Ali",
                    last_name="Rezaei",
                    phone="09128887766",
                    membership_start_shamsi=self.date_start,
                    membership_expire_shamsi=self.date_exp_soon,
                    status="active",
                ),
            ])
            seed_session.commit()
        finally:
            seed_session.close()

        with (
            patch("nemov.services.member_service.get_session", side_effect=TestingSession),
            patch("nemov.auth.authentication.CurrentUser.is_admin", return_value=True),
        ):
            # Empty query / all statuses
            all_rows = MemberService.get_all_members(search_query="", status_filter="all")
            self.assertEqual(len(all_rows), 6)
            sql_count = 0
            trainer_names = [m.trainer_name for m in all_rows]
            self.assertEqual(sql_count, 0, "Accessing m.trainer_name must execute 0 extra SQL queries")
            self.assertIn("محراب حاجی‌پور", trainer_names)
            self.assertIn("Coach Alex", trainer_names)
            self.assertIn("عمومی / ادمین", trainer_names)

            # Persian search
            fa_rows = MemberService.get_all_members(search_query="صمدی", status_filter="all")
            self.assertEqual(len(fa_rows), 2)
            sql_count = 0
            self.assertEqual([m.trainer_name for m in fa_rows], ["محراب حاجی‌پور", "محراب حاجی‌پور"])
            self.assertEqual(sql_count, 0)

            # English search
            en_rows = MemberService.get_all_members(search_query="John", status_filter="all")
            self.assertEqual(len(en_rows), 1)
            sql_count = 0
            self.assertEqual(en_rows[0].trainer_name, "Coach Alex")
            self.assertEqual(sql_count, 0)

            # Phone search
            ph_rows = MemberService.get_all_members(search_query="09114444", status_filter="all")
            self.assertEqual(len(ph_rows), 1)
            sql_count = 0
            self.assertEqual(ph_rows[0].trainer_name, "عمومی / ادمین")
            self.assertEqual(sql_count, 0)

            # Non-matching search
            none_rows = MemberService.get_all_members(search_query="zzz_no_match_zzz", status_filter="all")
            self.assertEqual(none_rows, [])

            # Status filters
            self.assertEqual(len(MemberService.get_all_members(status_filter="expiring_soon")), 2)
            self.assertEqual(len(MemberService.get_all_members(status_filter="expired")), 1)
            self.assertEqual(len(MemberService.get_all_members(status_filter="archived")), 1)
            self.assertEqual(len(MemberService.get_all_members(status_filter="active")), 4)

        engine.dispose()

    # ------------------------------------------------------------------
    # 4. Visual, Geometry & Multi-Theme QA Inspection
    # ------------------------------------------------------------------
    def test_04_visual_geometry_rtl_and_multi_theme_qa(self):
        from nemov.utils.theme_manager import ThemeManager
        from nemov.views.member_list_view import MemberListView

        QA_OUT_DIR.mkdir(parents=True, exist_ok=True)

        def fake_get_all_members(search_query=None, status_filter="all", user_id=None):
            items = list(self.mock_members)
            if search_query:
                q = search_query.strip().lower()
                items = [
                    m for m in items
                    if q in (m.full_name or "").lower() or q in (m.phone or "").lower()
                ]
            return items

        def _assert_view_geometry(view: MemberListView):
            self.assertEqual(view.layoutDirection(), Qt.LayoutDirection.RightToLeft)
            self.assertTrue(view.rect().contains(view.txt_search.geometry()), "Search box clipped")
            self.assertGreater(view.txt_search.width(), 150)

            for row in range(view.table.rowCount()):
                cell_w = view.table.cellWidget(row, 1)
                self.assertIsNotNone(cell_w)
                lbl_photo = cell_w.findChild(QLabel, "member_avatar_photo")
                lbl_placeholder = cell_w.findChild(QLabel, "member_avatar_placeholder")
                if lbl_photo is not None:
                    self.assertEqual((lbl_photo.width(), lbl_photo.height()), (34, 34))
                    pm = lbl_photo.pixmap()
                    self.assertIsNotNone(pm)
                    self.assertFalse(pm.isNull())
                else:
                    self.assertIsNotNone(lbl_placeholder)
                    self.assertEqual((lbl_placeholder.width(), lbl_placeholder.height()), (34, 34))

                btn_container = view.table.cellWidget(row, 7)
                self.assertIsNotNone(btn_container)
                btns = btn_container.findChildren(QPushButton)
                self.assertEqual(len(btns), 4)
                c_rect = btn_container.rect()
                for b in btns:
                    self.assertTrue(c_rect.contains(b.geometry()), f"Button clipped in row {row}: {b.text()}")

                # Verify uniform horizontal gap between adjacent action buttons
                xs = sorted(b.geometry().x() for b in btns)
                ordered_btns = sorted(btns, key=lambda b: b.geometry().x())
                gaps = [
                    ordered_btns[i + 1].geometry().x() - (ordered_btns[i].geometry().x() + ordered_btns[i].geometry().width())
                    for i in range(len(ordered_btns) - 1)
                ]
                self.assertTrue(all(g >= 3 for g in gaps), f"Unexpected button overlap/gap in row {row}: {gaps}, xs={xs}")
                self.assertLessEqual(max(gaps) - min(gaps), 1, f"Non-uniform button spacing in row {row}: {gaps}")

        with patch("nemov.views.member_list_view.MemberService.get_all_members", side_effect=fake_get_all_members):
            view = MemberListView()
            view.resize(1280, 720)
            view.show()
            self.app.processEvents()

            _assert_view_geometry(view)
            view.grab().save(str(QA_OUT_DIR / "dark_1280_all.png"))

            # Filtered search in Dark theme
            view.txt_search.setText("صمدی")
            QTest.qWait(260)
            self.app.processEvents()
            self.assertEqual(view.table.rowCount(), 2)
            _assert_view_geometry(view)
            view.grab().save(str(QA_OUT_DIR / "dark_1280_filtered.png"))

            # Switch to Light theme while filtered
            ThemeManager.apply_theme("olympic_white", self.app, animate=False)
            self.app.processEvents()
            _assert_view_geometry(view)
            view.grab().save(str(QA_OUT_DIR / "light_1280_filtered.png"))

            # Switch back to Dark theme, clear search, test compact 1024x640 resolution
            ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
            view.txt_search.setText("")
            QTest.qWait(260)
            view.resize(1024, 640)
            self.app.processEvents()
            self.assertEqual(view.table.rowCount(), 4)
            _assert_view_geometry(view)
            view.grab().save(str(QA_OUT_DIR / "dark_1024_all.png"))

            view.close()
            view.deleteLater()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
