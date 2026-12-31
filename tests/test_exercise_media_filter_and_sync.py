import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QCheckBox, QMessageBox
from PyQt6.QtGui import QFontDatabase, QPainter, QPixmap
from PyQt6.QtCore import Qt, QRect, QTimer, QEventLoop

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestExerciseMediaFilterAndSync(unittest.TestCase):
    """Unit & geometry QA tests for Exercise Bank sort/media filters, 3-button sync popup, and 1-by-1 selective sync."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        for fp in (
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Regular.ttf",
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Bold.ttf",
        ):
            if fp.exists():
                QFontDatabase.addApplicationFont(str(fp))

    @classmethod
    def tearDownClass(cls):
        from nemov.utils.theme_manager import ThemeManager
        ThemeManager.apply_theme("crimson_fury", cls.app, animate=False)

    def _pump_ms(self, ms: int = 80):
        step = 20
        for _ in range(max(1, ms // step)):
            loop = QEventLoop()
            QTimer.singleShot(step, loop.quit)
            loop.exec()
            self.app.processEvents()

    @staticmethod
    def _sample_exercises():
        now = datetime(2026, 12, 1, 12, 0, 0)
        return [
            SimpleNamespace(
                id=1, name_fa="الف پرس سینه", primary_muscle="chest", equipment="barbell",
                contraindications="-", description="توضیح ۱", is_corrective=False,
                media_path="a.mp4", video_cloud_url="https://storage.nemovapp.ir/a.mp4",
                video_url="https://storage.nemovapp.ir/a.mp4", updated_at=now - timedelta(days=5),
            ),
            SimpleNamespace(
                id=2, name_fa="ب جلو بازو", primary_muscle="biceps", equipment="dumbbell",
                contraindications="-", description="توضیح ۲", is_corrective=False,
                media_path="pending1.mp4", video_cloud_url=None,
                video_url=None, updated_at=now - timedelta(minutes=20),
            ),
            SimpleNamespace(
                id=3, name_fa="ج زیربغل", primary_muscle="lats", equipment="cable",
                contraindications="-", description="توضیح ۳", is_corrective=False,
                media_path=None, video_cloud_url=None,
                video_url=None, updated_at=now - timedelta(days=2),
            ),
            SimpleNamespace(
                id=4, name_fa="د اسکوات", primary_muscle="legs_front", equipment="barbell",
                contraindications="-", description="توضیح ۴", is_corrective=False,
                media_path="pending2.mp4", video_cloud_url=None,
                video_url=None, updated_at=now,
            ),
            SimpleNamespace(
                id=5, name_fa="ه کشش شانه", primary_muscle="shoulders", equipment="bodyweight",
                contraindications="-", description="توضیح ۵", is_corrective=True,
                media_path="pending3.mp4", video_cloud_url=None,
                video_url=None, updated_at=now - timedelta(minutes=5),
            ),
        ]

    def test_01_sort_and_media_status_filters_plus_dynamic_pending_count(self):
        from nemov.views.workout_library_view import WorkoutLibraryView

        exercises = self._sample_exercises()
        pending_ids = {2, 4, 5}

        with patch("nemov.views.workout_library_view.WorkoutService.get_all_exercises", return_value=exercises), \
             patch("nemov.services.cloud_sync_service.get_pending_sync_count", return_value=len(pending_ids)), \
             patch("nemov.services.cloud_sync_service.get_pending_sync_ids", return_value=set(pending_ids)):
            wv = WorkoutLibraryView()
            wv.resize(1050, 720)
            wv.show()
            self.app.processEvents()

            # Check dynamic pending count in button & combo
            self.assertIn("۳ جدید", wv.btn_cloud_sync.text())
            p_idx = wv.combo_sort_filter.findData("pending")
            self.assertIn("۳", wv.combo_sort_filter.itemText(p_idx))

            # 1) Recent sort puts id=4 (now), id=5 (-5m), id=2 (-20m), id=3 (-2d), id=1 (-5d)
            wv.combo_sort_filter.setCurrentIndex(wv.combo_sort_filter.findData("recent"))
            self.app.processEvents()
            recent_names = [wv.table.item(r, 2).text() for r in range(wv.table.rowCount())]
            self.assertEqual(recent_names, ["د اسکوات", "ه کشش شانه", "ب جلو بازو", "ج زیربغل", "الف پرس سینه"])

            # 2) Pending filter shows only {2, 4, 5}
            wv.combo_sort_filter.setCurrentIndex(p_idx)
            self.app.processEvents()
            pending_names = [wv.table.item(r, 2).text() for r in range(wv.table.rowCount())]
            self.assertEqual(pending_names, ["ب جلو بازو", "د اسکوات", "ه کشش شانه"])

            # 3) Has media filter shows {1, 2, 4, 5}
            wv.combo_sort_filter.setCurrentIndex(wv.combo_sort_filter.findData("has_media"))
            self.app.processEvents()
            self.assertEqual(wv.table.rowCount(), 4)

            # 4) No media filter shows only {3}
            wv.combo_sort_filter.setCurrentIndex(wv.combo_sort_filter.findData("no_media"))
            self.app.processEvents()
            self.assertEqual(wv.table.rowCount(), 1)
            self.assertEqual(wv.table.item(0, 2).text(), "ج زیربغل")

            # Verify 3-state roles on Operations column (col 7)
            wv.combo_sort_filter.setCurrentIndex(wv.combo_sort_filter.findData("alpha"))
            self.app.processEvents()
            self.assertEqual(wv.table.item(0, 7).data(Qt.ItemDataRole.UserRole + 1), True)   # synced
            self.assertEqual(wv.table.item(0, 7).data(Qt.ItemDataRole.UserRole + 2), False)
            self.assertEqual(wv.table.item(1, 7).data(Qt.ItemDataRole.UserRole + 2), True)   # pending
            self.assertEqual(wv.table.item(2, 7).data(Qt.ItemDataRole.UserRole + 3), False)  # no media
            wv.close()

    def test_02_sync_popup_view_button_works_offline_and_switches_to_pending(self):
        from nemov.views.workout_library_view import WorkoutLibraryView

        exercises = self._sample_exercises()
        pending_ids = {2, 4}

        class FakeOfflineViewBox:
            Icon = QMessageBox.Icon
            ButtonRole = QMessageBox.ButtonRole
            def __init__(self, parent=None):
                self._buttons = []
            def setWindowTitle(self, *_): pass
            def setIcon(self, *_): pass
            def setText(self, *_): pass
            def addButton(self, text, role):
                btn = SimpleNamespace(text=text, role=role)
                self._buttons.append(btn)
                return btn
            def setDefaultButton(self, *_): pass
            def exec(self): pass
            def clickedButton(self):
                return self._buttons[1]  # "مشاهده رسانه‌های در انتظار"

        with patch("nemov.views.workout_library_view.WorkoutService.get_all_exercises", return_value=exercises), \
             patch("nemov.services.cloud_sync_service.get_pending_sync_count", return_value=2), \
             patch("nemov.services.cloud_sync_service.get_pending_sync_ids", return_value=set(pending_ids)), \
             patch("nemov.services.cloud_sync_service.check_internet_connection", return_value=False), \
             patch("nemov.views.workout_library_view.QMessageBox", FakeOfflineViewBox):
            wv = WorkoutLibraryView()
            wv.txt_search.setText("متن قبلی")
            wv.sync_videos_to_cloud()
            self.app.processEvents()

            self.assertEqual(wv.txt_search.text(), "")
            self.assertEqual(wv.combo_sort_filter.currentData(), "pending")
            self.assertEqual(wv.table.rowCount(), 2)
            wv.close()

    def test_03_selective_sync_visibility_and_realtime_one_by_one_countdown(self):
        from nemov.views.workout_library_view import WorkoutLibraryView

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            state_by_id = {}
            exercises = []
            for idx in range(1, 6):
                mp = td_path / f"ex_{idx}.mp4"
                mp.write_bytes(b"mp4data")
                ex = SimpleNamespace(
                    id=idx, name_fa=f"حرکت {idx}", primary_muscle="chest", equipment="barbell",
                    contraindications="-", description="توضیح", is_corrective=False,
                    media_path=str(mp), video_cloud_url=None, video_url=None, updated_at=datetime.now(),
                )
                exercises.append(ex)
                state_by_id[idx] = ex

            def fake_pending_ids():
                return {eid for eid, ex in state_by_id.items() if not ex.video_cloud_url}

            def fake_sync_media(progress_callback=None, exercise_ids=None, item_synced_callback=None):
                all_p = [ex for ex in exercises if not ex.video_cloud_url]
                rem_global = len(all_p)
                targets = [ex for ex in all_p if (exercise_ids is None or ex.id in set(exercise_ids))]
                rem_batch = len(targets)
                for i, ex in enumerate(targets, 1):
                    if progress_callback:
                        progress_callback(i, len(targets), ex.name_fa)
                    ex.video_cloud_url = f"https://storage.nemovapp.ir/video/ex_{ex.id}.mp4"
                    rem_global = max(0, rem_global - 1)
                    rem_batch = max(0, rem_batch - 1)
                    if item_synced_callback:
                        item_synced_callback(ex.id, ex.name_fa, rem_global, rem_batch)
                return len(targets), 0, []

            with patch("nemov.views.workout_library_view.WorkoutService.get_all_exercises", return_value=exercises), \
                 patch("nemov.services.cloud_sync_service.get_pending_sync_ids", side_effect=fake_pending_ids), \
                 patch("nemov.services.cloud_sync_service.get_pending_sync_count", side_effect=lambda: len(fake_pending_ids())), \
                 patch("nemov.services.cloud_sync_service.check_internet_connection", return_value=True), \
                 patch("nemov.services.cloud_sync_service.sync_all_pending_exercise_videos", side_effect=fake_sync_media), \
                 patch("nemov.views.workout_library_view.QMessageBox.information"):
                wv = WorkoutLibraryView()
                wv.resize(1100, 760)
                wv.show()
                self.app.processEvents()

                # Initially 5 pending, bulk sync hidden
                self.assertIn("۵ جدید", wv.btn_cloud_sync.text())
                self.assertFalse(wv.btn_bulk_sync.isVisible())

                # Select first 3 pending exercises -> btn_bulk_sync shows (3)
                for row in (0, 1, 2):
                    wv.set_row_checked(row, True)
                    self.assertTrue(wv.is_row_checked(row))
                self.app.processEvents()

                self.assertTrue(wv.btn_bulk_sync.isVisible())
                self.assertIn("۳", wv.btn_bulk_sync.text())

                # Spy on real-time 1-by-1 signals & UI updates
                live_btn_texts = []
                orig_slot = wv._on_sync_item_completed

                def spy_slot(eid, name, rg, rb):
                    orig_slot(eid, name, rg, rb)
                    live_btn_texts.append((rg, rb, wv.btn_cloud_sync.text(), wv.btn_bulk_sync.text()))

                with patch.object(wv, "_on_sync_item_completed", side_effect=spy_slot):
                    wv.sync_selected_videos_to_cloud()
                    self._pump_ms(180)

                # Verify 3 step-by-step decrements: global 5 -> 4 -> 3 -> 2
                self.assertEqual([(t[0], t[1]) for t in live_btn_texts], [(4, 2), (3, 1), (2, 0)])
                self.assertIn("۴ باقی‌مانده", live_btn_texts[0][2])
                self.assertIn("۳ باقی‌مانده", live_btn_texts[1][2])
                self.assertIn("۲ باقی‌مانده", live_btn_texts[2][2])

                # Final steady state: main sync button shows 2 remaining, bulk sync hidden, 3 selected synced only
                self.assertEqual(len(fake_pending_ids()), 2)
                self.assertIn("۲ جدید", wv.btn_cloud_sync.text())
                self.assertFalse(wv.btn_bulk_sync.isVisible())
                self.assertTrue(exercises[0].video_cloud_url and exercises[1].video_cloud_url and exercises[2].video_cloud_url)
                self.assertIsNone(exercises[3].video_cloud_url)
                self.assertIsNone(exercises[4].video_cloud_url)
                wv.close()

    def test_04_toolbar_controls_geometry_no_clipping_or_overlap_at_1050px(self):
        from nemov.utils.theme_manager import ThemeManager
        from nemov.views.workout_library_view import WorkoutLibraryView

        exercises = self._sample_exercises()
        with patch("nemov.views.workout_library_view.WorkoutService.get_all_exercises", return_value=exercises), \
             patch("nemov.services.cloud_sync_service.get_pending_sync_count", return_value=3), \
             patch("nemov.services.cloud_sync_service.get_pending_sync_ids", return_value={2, 4, 5}):
            for theme_id in ("crimson_fury", "olympic_white"):
                ThemeManager.apply_theme(theme_id, self.app, animate=False)
                wv = WorkoutLibraryView()
                wv.resize(1050, 720)
                wv.show()
                wv.set_row_checked(1, True)
                self.assertTrue(wv.is_row_checked(1))
                self.app.processEvents()

                widgets_row1 = [wv.txt_search, wv.combo_muscle, wv.combo_sort_filter, wv.btn_toggle_mannequin]
                for w in widgets_row1:
                    g = w.geometry()
                    self.assertGreaterEqual(g.x(), 0)
                    self.assertLessEqual(g.x() + g.width(), wv.width())
                    self.assertGreaterEqual(w.width(), 80)
                for i in range(len(widgets_row1)):
                    for j in range(i + 1, len(widgets_row1)):
                        self.assertFalse(widgets_row1[i].geometry().intersects(widgets_row1[j].geometry()))

                widgets_row2 = [wv.chk_select_all, wv.btn_bulk_sync, wv.btn_bulk_delete]
                for w in widgets_row2:
                    self.assertTrue(w.isVisible())
                    g = w.geometry()
                    self.assertGreaterEqual(g.x(), 0)
                    self.assertLessEqual(g.x() + g.width(), wv.width())
                for i in range(len(widgets_row2)):
                    for j in range(i + 1, len(widgets_row2)):
                        self.assertFalse(widgets_row2[i].geometry().intersects(widgets_row2[j].geometry()))

                wv.close()
            ThemeManager.apply_theme("crimson_fury", self.app, animate=False)

    def test_05_exercise_updated_at_column_migrated_and_set_on_crud(self):
        from sqlalchemy import inspect as sa_inspect
        from nemov.database.connection import engine, init_db
        from nemov.models.database_models import Exercise

        init_db()
        cols = [c["name"] for c in sa_inspect(engine).get_columns("exercises")]
        self.assertIn("updated_at", cols)
        self.assertTrue(hasattr(Exercise, "updated_at"))


if __name__ == "__main__":
    unittest.main()
