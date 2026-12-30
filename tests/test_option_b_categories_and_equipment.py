# -*- coding: utf-8 -*-
"""Isolated unit & widget tests for Option B: 4×3 Muscle Filter Grid, neck/cardio/stretch, and 3 new equipment types."""
from __future__ import annotations

import gc
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["NEMOV_TEST_ISOLATE_DRAFTS"] = "1"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PyQt6.QtCore import QCoreApplication, QEvent, QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QFontDatabase, QImage, QPainter, QPixmap
from PyQt6.QtWidgets import QApplication, QGridLayout, QLabel, QVBoxLayout, QWidget
from sqlalchemy import create_engine
from sqlalchemy.orm import scoped_session, sessionmaker

import config


def _create_isolated_db(tmp_dir: Path):
    import nemov.database.connection as db_conn
    from nemov.models.database_models import Base

    db_path = tmp_dir / "option_b_test.db"
    test_engine = create_engine(
        f"sqlite:///{db_path}",
        echo=False,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(test_engine)
    orig_engine = db_conn.engine
    orig_session_local = db_conn.SessionLocal
    orig_env_db = os.environ.get("NEMOV_TEST_DB_PATH")
    os.environ["NEMOV_TEST_DB_PATH"] = str(db_path)
    db_conn.engine = test_engine
    db_conn.SessionLocal = scoped_session(
        sessionmaker(autocommit=False, autoflush=False, bind=test_engine, expire_on_commit=False)
    )
    return db_path, test_engine, orig_engine, orig_session_local, orig_env_db


def _restore_db(test_engine, orig_engine, orig_session_local, orig_env_db):
    import nemov.database.connection as db_conn

    try:
        db_conn.SessionLocal.remove()
        test_engine.dispose()
    except Exception:
        pass
    db_conn.engine = orig_engine
    db_conn.SessionLocal = orig_session_local
    if orig_env_db is None:
        os.environ.pop("NEMOV_TEST_DB_PATH", None)
    else:
        os.environ["NEMOV_TEST_DB_PATH"] = orig_env_db


def _grab_qimage(widget: QWidget) -> QImage:
    return widget.grab().toImage().convertToFormat(QImage.Format.Format_RGBA8888)


def _count_diff_pixels(img_a: QImage, img_b: QImage, y_min: int = 0, y_max: int | None = None) -> tuple[int, int, int]:
    """Returns (total_diff, red_dominant_diff, green_dominant_diff) between two RGBA QImages."""
    w = min(img_a.width(), img_b.width())
    h = min(img_a.height(), img_b.height())
    ym = h if y_max is None else min(h, y_max)
    total = 0
    red_dom = 0
    green_dom = 0
    for y in range(max(0, y_min), ym):
        for x in range(w):
            ca = img_a.pixelColor(x, y)
            cb = img_b.pixelColor(x, y)
            dr = abs(ca.red() - cb.red())
            dg = abs(ca.green() - cb.green())
            db = abs(ca.blue() - cb.blue())
            if dr + dg + db > 25:
                total += 1
                if cb.red() > cb.green() + 15 and cb.red() > cb.blue() + 15:
                    red_dom += 1
                elif cb.green() > cb.red() + 15 and cb.green() > cb.blue() + 10:
                    green_dom += 1
    return total, red_dom, green_dom


class TestOptionBCategoriesAndEquipment(unittest.TestCase):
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
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_opt_b_"))
        self.orig_data_dir = config.DATA_DIR
        self.orig_appdata_dir = config.APPDATA_DATA_DIR
        self.orig_db_path = config.DB_PATH
        config.DATA_DIR = self.tmp_dir
        config.APPDATA_DATA_DIR = self.tmp_dir / "appdata"
        config.APPDATA_DATA_DIR.mkdir(parents=True, exist_ok=True)

        (
            self.db_path,
            self.test_engine,
            self.orig_engine,
            self.orig_session_local,
            self.orig_env_db,
        ) = _create_isolated_db(self.tmp_dir)
        config.DB_PATH = self.db_path
        self._widgets: list[QWidget] = []

    def tearDown(self):
        for w in reversed(self._widgets):
            try:
                binder = getattr(w, "_draft_binder", None)
                if binder is not None:
                    binder.clear_draft(rotate_id=False, emit_signal=False)
                w.close()
                w.deleteLater()
            except Exception:
                pass
        self._widgets.clear()
        self.app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()
        gc.collect()

        _restore_db(self.test_engine, self.orig_engine, self.orig_session_local, self.orig_env_db)
        config.DATA_DIR = self.orig_data_dir
        config.APPDATA_DATA_DIR = self.orig_appdata_dir
        config.DB_PATH = self.orig_db_path
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_muscle_filters_constants_and_mapping_edge_cases(self):
        from nemov.utils.workout_helpers import (
            EQUIPMENT_LABEL_BY_KEY,
            EQUIPMENT_OPTIONS,
            MUSCLE_FILTER_BY_KEY,
            MUSCLE_FILTERS,
            calc_day_metrics,
            calc_week_metrics,
            map_exercise_to_muscle_key,
        )

        keys = [m["key"] for m in MUSCLE_FILTERS]
        self.assertEqual(len(MUSCLE_FILTERS), 12)
        self.assertEqual(len(set(keys)), 12)
        self.assertNotIn("all", keys)
        self.assertEqual(
            keys,
            [
                "chest", "back", "shoulder", "biceps",
                "triceps", "legs", "core", "calves",
                "neck", "cardio", "stretch", "corrective",
            ],
        )

        shoulder = MUSCLE_FILTER_BY_KEY["shoulder"]
        self.assertNotIn("neck", shoulder["legacy_muscles"])
        self.assertNotIn("گردن", shoulder["legacy_muscles"])

        neck = MUSCLE_FILTER_BY_KEY["neck"]
        self.assertEqual(neck["label"], "گردن")
        self.assertEqual(neck["view"], "front")
        self.assertEqual(neck["layers"], ("front_neck.webp",))
        self.assertEqual(neck["thumb_base"], "front_grey_body.webp")
        self.assertEqual(neck["thumb_overlay"], "front_neck.webp")
        self.assertEqual(neck["color"], "#EC4899")

        cardio = MUSCLE_FILTER_BY_KEY["cardio"]
        self.assertEqual(cardio["label"], "هوازی")
        self.assertEqual(cardio["view"], "none")
        self.assertEqual(cardio["layers"], ())
        self.assertEqual(cardio["color"], "#F43F5E")

        stretch = MUSCLE_FILTER_BY_KEY["stretch"]
        self.assertEqual(stretch["label"], "کششی")
        self.assertEqual(stretch["view"], "none")
        self.assertEqual(stretch["layers"], ())
        self.assertEqual(stretch["color"], "#38BDF8")

        # Mapping checks (Persian, Arabic chars, English, ZWNJ, broad fallback, empty, invalid)
        self.assertEqual(map_exercise_to_muscle_key("neck"), "neck")
        self.assertEqual(map_exercise_to_muscle_key("گردن"), "neck")
        self.assertEqual(map_exercise_to_muscle_key("عضلات گردن"), "neck")
        self.assertEqual(map_exercise_to_muscle_key("عضله گردن پیشین"), "neck")
        self.assertEqual(map_exercise_to_muscle_key("neck_flexor"), "neck")
        self.assertEqual(map_exercise_to_muscle_key("cardio"), "cardio")
        self.assertEqual(map_exercise_to_muscle_key("هوازی"), "cardio")
        self.assertEqual(map_exercise_to_muscle_key("کاردیو"), "cardio")
        self.assertEqual(map_exercise_to_muscle_key("قلبی عروقی"), "cardio")
        self.assertEqual(map_exercise_to_muscle_key("قلبی\u200cعروقی"), "cardio")
        self.assertEqual(map_exercise_to_muscle_key("stretch"), "stretch")
        self.assertEqual(map_exercise_to_muscle_key("stretching"), "stretch")
        self.assertEqual(map_exercise_to_muscle_key("mobility"), "stretch")
        self.assertEqual(map_exercise_to_muscle_key("کششی"), "stretch")
        self.assertEqual(map_exercise_to_muscle_key("کششی و موبیلیتی"), "stretch")
        self.assertEqual(map_exercise_to_muscle_key("موبیلیتی"), "stretch")
        self.assertEqual(map_exercise_to_muscle_key("انعطاف"), "stretch")
        self.assertEqual(map_exercise_to_muscle_key("کشش پویا"), "stretch")
        self.assertEqual(map_exercise_to_muscle_key("كششي"), "stretch")
        # Ensure "کشش زیربغل" maps to back, NOT stretch!
        self.assertEqual(map_exercise_to_muscle_key("کشش زیربغل"), "back")
        # Empty / invalid / corrective flag
        self.assertEqual(map_exercise_to_muscle_key(""), "")
        self.assertEqual(map_exercise_to_muscle_key(None), "")
        self.assertEqual(map_exercise_to_muscle_key("not_a_real_muscle"), "")
        self.assertEqual(map_exercise_to_muscle_key("neck", is_corrective=True), "corrective")

        # Day & week metrics accept new keys cleanly
        day_exs = [
            {"primary_muscle": "neck", "sets": 3, "rest": 60, "is_corrective": False},
            {"primary_muscle": "cardio", "sets": 2, "rest": 30, "is_corrective": False},
            {"primary_muscle": "stretch", "sets": 1, "rest": 30, "is_corrective": True},
        ]
        dm = calc_day_metrics(day_exs)
        self.assertEqual(dm["muscle_sets"], {"neck": 3, "cardio": 2, "stretch": 1})
        self.assertEqual(dm["normal_sets"], {"neck": 3, "cardio": 2})
        self.assertEqual(dm["corrective_sets"], {"stretch": 1})
        wm = calc_week_metrics([{"exercises": day_exs}])
        self.assertEqual(wm["corrective_sets"], 1)
        top_keys = [t[0] for t in wm["top_muscles"]]
        self.assertEqual(top_keys, ["neck", "cardio"])

        # Equipment single-source-of-truth constants
        self.assertEqual(
            EQUIPMENT_OPTIONS,
            (
                ("barbell", "هالتر"),
                ("dumbbell", "دمبل"),
                ("machine", "دستگاه"),
                ("cable", "سیم‌کش"),
                ("bodyweight", "وزن بدن"),
                ("plate", "صفحه وزنه"),
                ("band", "کش مقاومتی"),
                ("kettlebell", "کتل‌بل"),
            ),
        )
        self.assertEqual(EQUIPMENT_LABEL_BY_KEY["plate"], "صفحه وزنه")
        self.assertEqual(EQUIPMENT_LABEL_BY_KEY["band"], "کش مقاومتی")
        self.assertEqual(EQUIPMENT_LABEL_BY_KEY["kettlebell"], "کتل‌بل")
        self.assertEqual(len(EQUIPMENT_LABEL_BY_KEY), 8)

    def test_02_load_muscle_thumb_pixmaps_at_2x_dpr(self):
        from nemov.utils.workout_helpers import MUSCLE_FILTERS
        from nemov.views.components.workout_studio_widgets import load_muscle_thumb_pixmap

        for mf in MUSCLE_FILTERS:
            key = mf["key"]
            pm = load_muscle_thumb_pixmap(key, size=18, circular=True)
            self.assertFalse(pm.isNull(), f"Null thumbnail for {key}")
            self.assertEqual(pm.width(), 36, f"Expected 36px width for {key}, got {pm.width()}")
            self.assertEqual(pm.height(), 36, f"Expected 36px height for {key}, got {pm.height()}")
            self.assertAlmostEqual(pm.devicePixelRatio(), 2.0, places=2)

            # Verify non-empty alpha content
            img = pm.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
            opaque = sum(
                1 for y in range(img.height()) for x in range(img.width())
                if img.pixelColor(x, y).alpha() > 20
            )
            self.assertGreater(opaque, 150, f"Thumbnail {key} appears blank ({opaque} px)")

        # Non-circular fallback for new items + invalid key
        for k in ("neck", "cardio", "stretch"):
            pm_sq = load_muscle_thumb_pixmap(k, size=18, circular=False)
            self.assertFalse(pm_sq.isNull())
            self.assertEqual((pm_sq.width(), pm_sq.height()), (36, 36))
            self.assertAlmostEqual(pm_sq.devicePixelRatio(), 2.0, places=2)
        self.assertTrue(load_muscle_thumb_pixmap("invalid_muscle", size=18, circular=True).isNull())

        # Cardio should contain rose-ish waveform pixels; stretch should contain sky-ish pixels
        cardio_img = load_muscle_thumb_pixmap("cardio", size=18).toImage()
        stretch_img = load_muscle_thumb_pixmap("stretch", size=18).toImage()
        has_rose = any(
            cardio_img.pixelColor(x, y).red() > 200 and cardio_img.pixelColor(x, y).blue() < 160
            for y in range(36) for x in range(36)
        )
        has_sky = any(
            stretch_img.pixelColor(x, y).blue() > 200 and stretch_img.pixelColor(x, y).red() < 160
            for y in range(36) for x in range(36)
        )
        self.assertTrue(has_rose, "Cardio badge missing rose ECG/ring pixels")
        self.assertTrue(has_sky, "Stretch badge missing sky arc/ring pixels")

    def test_03_mannequin_front_neck_and_cardio_stretch_skip_and_bars(self):
        from nemov.views.components.workout_studio_widgets import (
            WorkoutAnatomyMiniWidget,
            _VolumeBarWidget,
        )

        w = WorkoutAnatomyMiniWidget()
        w.canvas.setFixedSize(276, 340)
        w.resize(296, 540)
        w.set_view("front", animate=False)
        w.update_muscle_stats({})
        w.show()
        self.app.processEvents()
        self._widgets.append(w)

        bare_front = _grab_qimage(w.canvas)
        w.set_view("back", animate=False)
        self.app.processEvents()
        bare_back = _grab_qimage(w.canvas)

        # 1. Normal neck lights up front_neck.webp in red on front view (no caption change for other side)
        w.set_view("front", animate=False)
        w.update_muscle_stats({"neck": {"normal": 3, "corrective": 0}})
        self.app.processEvents()
        neck_norm = _grab_qimage(w.canvas)
        self.assertEqual(bare_front.size(), neck_norm.size())
        tot_diff, red_diff, _ = _count_diff_pixels(bare_front, neck_norm, y_min=0, y_max=neck_norm.height() - 28)
        self.assertGreater(tot_diff, 40, "front_neck.webp did not paint on front view")
        self.assertGreater(red_diff, 20, "normal neck overlay should contain red pixels")

        # 2. Corrective neck lights up front_neck.webp in emerald on front view
        w.update_muscle_stats({"neck": {"normal": 0, "corrective": 2}})
        self.app.processEvents()
        neck_corr = _grab_qimage(w.canvas)
        self.assertEqual(bare_front.size(), neck_corr.size())
        tot_c, _, green_c = _count_diff_pixels(bare_front, neck_corr, y_min=0, y_max=neck_corr.height() - 28)
        self.assertGreater(tot_c, 40, "corrective front_neck.webp did not paint on front view")
        self.assertGreater(green_c, 20, "corrective neck overlay should contain emerald pixels")

        # 3. Cardio & Stretch do NOT paint ANY muscle on front OR back and do NOT increment caption pill
        w.update_muscle_stats({
            "cardio": {"normal": 4, "corrective": 0},
            "stretch": {"normal": 2, "corrective": 0},
        })
        self.app.processEvents()
        cardio_front = _grab_qimage(w.canvas)
        self.assertEqual(bare_front.size(), cardio_front.size())
        diff_cf, _, _ = _count_diff_pixels(bare_front, cardio_front)
        self.assertEqual(diff_cf, 0, "cardio/stretch altered front mannequin canvas or caption pill!")

        w.set_view("back", animate=False)
        self.app.processEvents()
        cardio_back = _grab_qimage(w.canvas)
        self.assertEqual(bare_back.size(), cardio_back.size())
        diff_cb, _, _ = _count_diff_pixels(bare_back, cardio_back)
        self.assertEqual(diff_cb, 0, "cardio/stretch altered back mannequin canvas or caption pill!")

        # 4. Volume bars still count neck, cardio, stretch with exact labels and exact colors
        w.update_muscle_stats({
            "neck": {"normal": 3, "corrective": 0},
            "cardio": {"normal": 4, "corrective": 0},
            "stretch": {"normal": 2, "corrective": 0},
        })
        self.app.processEvents()
        self.assertEqual(w.active_muscle_count(), 3)
        labels = [lbl.text() for lbl in w._bars_wrap.findChildren(QLabel)]
        self.assertIn("گردن", labels)
        self.assertIn("هوازی", labels)
        self.assertIn("کششی", labels)
        bars = w._bars_wrap.findChildren(_VolumeBarWidget)
        self.assertEqual(len(bars), 3)
        bar_colors = {b._bar_color for b in bars}
        self.assertEqual(bar_colors, {"#EC4899", "#F43F5E", "#38BDF8"})

        # Ensure mixed body + non-body produces identical front image to body-only (no "سمت مقابل")
        w.set_view("front", animate=False)
        w.update_muscle_stats({"neck": {"normal": 3, "corrective": 0}})
        self.app.processEvents()
        only_neck = _grab_qimage(w.canvas)
        w.update_muscle_stats({
            "neck": {"normal": 3, "corrective": 0},
            "cardio": {"normal": 4, "corrective": 0},
            "stretch": {"normal": 2, "corrective": 0},
        })
        self.app.processEvents()
        neck_plus_non_body = _grab_qimage(w.canvas)
        self.assertEqual(only_neck.size(), neck_plus_non_body.size())
        diff_mixed, _, _ = _count_diff_pixels(only_neck, neck_plus_non_body)
        self.assertEqual(diff_mixed, 0, "cardio/stretch changed mannequin caption or pixels when mixed with neck!")

    def test_04_service_filters_no_shoulder_leak_and_library_view_sync(self):
        from nemov.services.workout_service import WorkoutService
        from nemov.utils.workout_helpers import EQUIPMENT_OPTIONS
        from nemov.views.workout_library_view import ExerciseFormDialog, WorkoutLibraryView

        WorkoutService.create_exercise({
            "name_fa": "اکستنشن گردن سیم‌کش",
            "primary_muscle": "neck",
            "equipment": "cable",
        })
        WorkoutService.create_exercise({
            "name_fa": "پرس سرشانه هالتر پشت گردن",
            "primary_muscle": "shoulders",
            "equipment": "barbell",
        })
        WorkoutService.create_exercise({
            "name_fa": "الپتیکال هوازی",
            "primary_muscle": "cardio",
            "equipment": "machine",
        })
        WorkoutService.create_exercise({
            "name_fa": "کشش همسترینگ ایستاده",
            "primary_muscle": "stretch",
            "equipment": "band",
        })
        WorkoutService.create_exercise({
            "name_fa": "چرخش صفحه وزنه",
            "primary_muscle": "shoulders",
            "equipment": "plate",
        })
        WorkoutService.create_exercise({
            "name_fa": "سوئینگ کتل‌بل",
            "primary_muscle": "glutes",
            "equipment": "kettlebell",
        })

        # Exact neck query must NOT leak shoulder press containing "گردن"
        neck_exs = WorkoutService.get_all_exercises(muscle_group="neck")
        self.assertEqual([e.name_fa for e in neck_exs], ["اکستنشن گردن سیم‌کش"])

        self.assertEqual(
            [e.name_fa for e in WorkoutService.get_all_exercises(muscle_group="cardio")],
            ["الپتیکال هوازی"],
        )
        self.assertEqual(
            [e.name_fa for e in WorkoutService.get_all_exercises(muscle_group="stretch")],
            ["کشش همسترینگ ایستاده"],
        )
        self.assertEqual(
            [e.name_fa for e in WorkoutService.get_all_exercises(equipment="plate")],
            ["چرخش صفحه وزنه"],
        )
        self.assertEqual(
            [e.name_fa for e in WorkoutService.get_all_exercises(equipment="band")],
            ["کشش همسترینگ ایستاده"],
        )
        self.assertEqual(
            [e.name_fa for e in WorkoutService.get_all_exercises(equipment="kettlebell")],
            ["سوئینگ کتل‌بل"],
        )
        # Invalid / unknown filters return empty cleanly
        self.assertEqual(WorkoutService.get_all_exercises(muscle_group="nonexistent_xyz"), [])
        self.assertEqual(WorkoutService.get_all_exercises(equipment="spaceship"), [])

        # ExerciseFormDialog combos synced with EQUIPMENT_OPTIONS + cardio/stretch
        with patch("nemov.views.workout_library_view.ExerciseFormDialog._init_draft_persistence"):
            dlg = ExerciseFormDialog()
        self._widgets.append(dlg)
        equip_items = [(dlg.combo_equip.itemData(i), dlg.combo_equip.itemText(i)) for i in range(dlg.combo_equip.count())]
        self.assertEqual(tuple(equip_items), EQUIPMENT_OPTIONS)
        muscle_keys = [dlg.combo_muscle.itemData(i) for i in range(dlg.combo_muscle.count())]
        for required_k in ("neck", "cardio", "stretch"):
            self.assertIn(required_k, muscle_keys)

        # Selecting cardio/stretch clears muscle_selector without error
        dlg.combo_muscle.setCurrentIndex(dlg.combo_muscle.findData("chest"))
        self.assertEqual(dlg.muscle_selector.get_selected_muscle(), "chest")
        dlg.combo_muscle.setCurrentIndex(dlg.combo_muscle.findData("cardio"))
        self.assertEqual(dlg.muscle_selector.get_selected_muscle(), "")
        dlg.combo_muscle.setCurrentIndex(dlg.combo_muscle.findData("stretch"))
        self.assertEqual(dlg.muscle_selector.get_selected_muscle(), "")

        # WorkoutLibraryView filter combo & table labels
        view = WorkoutLibraryView()
        self._widgets.append(view)
        view_muscle_keys = [view.combo_muscle.itemData(i) for i in range(view.combo_muscle.count())]
        for required_k in ("neck", "cardio", "stretch"):
            self.assertIn(required_k, view_muscle_keys)

        rows = {
            view.table.item(r, 2).text(): (view.table.item(r, 3).text(), view.table.item(r, 4).text())
            for r in range(view.table.rowCount())
        }
        self.assertEqual(rows["اکستنشن گردن سیم‌کش"], ("گردن", "سیم‌کش"))
        self.assertEqual(rows["الپتیکال هوازی"], ("هوازی", "دستگاه"))
        self.assertEqual(rows["کشش همسترینگ ایستاده"], ("کششی و موبیلیتی", "کش مقاومتی"))
        self.assertEqual(rows["چرخش صفحه وزنه"], ("سرشانه", "صفحه وزنه"))
        self.assertEqual(rows["سوئینگ کتل‌بل"], ("باسن (سرینی)", "کتل‌بل"))

        # Filter combo clears anatomy selector for cardio/stretch
        view.combo_muscle.setCurrentIndex(view.combo_muscle.findData("cardio"))
        self.app.processEvents()
        self.assertEqual(view.table.rowCount(), 1)
        self.assertEqual(view.anat_selector.get_selected_muscle(), "")
        view.combo_muscle.setCurrentIndex(view.combo_muscle.findData("stretch"))
        self.app.processEvents()
        self.assertEqual(view.table.rowCount(), 1)
        self.assertEqual(view.anat_selector.get_selected_muscle(), "")

    def test_05_quick_library_4x3_geometry_and_persian_equipment_delegate(self):
        from nemov.utils.workout_helpers import MUSCLE_FILTERS
        from nemov.views.components.workout_studio_widgets import QuickExerciseLibraryRail

        host = QWidget()
        hlay = QVBoxLayout(host)
        hlay.setContentsMargins(10, 10, 10, 10)
        rail = QuickExerciseLibraryRail(host)
        rail.set_exercises([
            {"id": 1, "name_fa": "اکستنشن گردن", "primary_muscle": "neck", "equipment": "plate"},
            {"id": 2, "name_fa": "الپتیکال", "primary_muscle": "cardio", "equipment": "machine"},
            {"id": 3, "name_fa": "کشش شانه با کش", "primary_muscle": "stretch", "equipment": "band"},
            {"id": 4, "name_fa": "سوئینگ", "primary_muscle": "legs", "equipment": "kettlebell"},
        ])
        hlay.addWidget(rail)
        self._widgets.append(host)

        # Verify exact 4×3 grid positions and 1:1 @2x icon sizing
        grid = rail._grid_wrap.layout()
        self.assertIsInstance(grid, QGridLayout)
        for idx, mf in enumerate(MUSCLE_FILTERS):
            item = grid.itemAtPosition(idx // 3, idx % 3)
            self.assertIsNotNone(item, f"Missing grid item at ({idx // 3}, {idx % 3})")
            btn = item.widget()
            self.assertEqual(btn.objectName(), f"mf_btn_{mf['key']}")
            self.assertEqual(btn.height(), 28)
            self.assertEqual(btn.iconSize(), QSize(18, 18))
            self.assertFalse(btn.icon().isNull())

        # Check vertical budget at both 1024×700 (editor rail height ~520px) and 1280×720 (~540px)
        for rail_h in (520, 540):
            host.resize(316, rail_h + 20)
            host.show()
            self.app.processEvents()
            list_h = rail._list_stack.height()
            self.assertGreaterEqual(list_h, 160, f"List viewport too cramped ({list_h}px) at rail_h={rail_h}")
            # Ensure zero clipping among the 12 buttons
            wrap_rect = rail._grid_wrap.rect()
            for btn in rail.filter_buttons.values():
                self.assertTrue(wrap_rect.contains(btn.geometry()), f"Button {btn.objectName()} clipped: {btn.geometry()} vs {wrap_rect}")

        # Toggle new filters
        for key in ("neck", "cardio", "stretch"):
            rail.toggle_muscle_filter(key)
            self.assertEqual(rail.visible_exercise_count(), 1)
            self.assertEqual(rail.get_visible_exercises()[0]["muscle_key"], key)
            rail.toggle_muscle_filter(key)
            self.assertEqual(rail.visible_exercise_count(), 4)

        # Render list delegate pixmap cleanly without exception (verifies EQUIPMENT_LABEL_BY_KEY path)
        pm = rail.list_view.grab()
        self.assertFalse(pm.isNull())
        self.assertGreater(pm.width(), 100)


if __name__ == "__main__":
    unittest.main()
