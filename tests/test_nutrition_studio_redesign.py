# -*- coding: utf-8 -*-
"""Comprehensive unit, integration, PDF, and Qt6 UI tests for the Nemov Nutrition Studio Redesign.

Strictly isolated from production DB (`data/nemov.db`) and real `data/drafts/`.
"""
from __future__ import annotations

import math
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PyQt6.QtCore import QPoint, QRect, Qt
from PyQt6.QtWidgets import QApplication, QComboBox, QDialog, QLineEdit, QMessageBox
from sqlalchemy import create_engine
from sqlalchemy.orm import scoped_session, sessionmaker

from nemov.utils.nutrition_helpers import (
    FOOD_CATEGORIES,
    MEAL_SLOTS,
    NUTRITION_GOAL_OPTIONS,
    calc_day_metrics,
    calc_food_macros,
    calc_meal_metrics,
    calc_remaining_macros,
    calc_week_metrics,
    collect_nutrition_validation_errors,
    find_gap_filler_candidates,
    format_amount_unit,
    format_meal_db_name,
    get_day_names_for_mode,
    get_food_health_badges,
    parse_meal_db_name,
    parse_nutrition_amount,
    resolve_food_categories,
)

# Keep a module-level QApplication reference to prevent Shiboken/PyQt6 teardown crashes.
_APP_REF = QApplication.instance() or QApplication([])


def _pump(n: int = 4) -> None:
    for _ in range(n):
        _APP_REF.processEvents()


def _cleanup_widget(widget) -> None:
    if widget is None:
        return
    try:
        widget.close()
        widget.deleteLater()
        _pump(3)
    except RuntimeError:
        pass


def _make_sample_foods(count: int = 0) -> list[dict]:
    base = [
        {"id": 1, "name_fa": "فیله مرغ گریل", "category": "meat", "unit": "100 گرم", "calories": 165.0, "protein_g": 31.0, "carbs_g": 0.0, "fat_g": 3.6},
        {"id": 2, "name_fa": "برنج قهوه‌ای پخته", "category": "rice", "unit": "100 گرم", "calories": 123.0, "protein_g": 2.7, "carbs_g": 25.6, "fat_g": 1.0},
        {"id": 3, "name_fa": "سفیده تخم‌مرغ", "category": "meat", "unit": "عدد", "calories": 17.0, "protein_g": 3.6, "carbs_g": 0.2, "fat_g": 0.1},
        {"id": 4, "name_fa": "ماست یونانی پرپروتئین", "category": "dairy", "unit": "100 گرم", "calories": 97.0, "protein_g": 9.0, "carbs_g": 3.6, "fat_g": 5.0},
        {"id": 5, "name_fa": "پروتئین وی کنسانتره", "category": "supplements", "unit": "30 گرم", "calories": 120.0, "protein_g": 24.0, "carbs_g": 3.0, "fat_g": 1.5},
        {"id": 6, "name_fa": "پروتئین وی ایزوله بدون لاکتوز", "category": "supplements", "unit": "30 گرم", "calories": 110.0, "protein_g": 26.0, "carbs_g": 0.5, "fat_g": 0.5},
        {"id": 7, "name_fa": "آلو سیاه / قرمز", "category": "fruits", "unit": "۱ عدد (۶۰ گرم)", "calories": 30.0, "protein_g": 0.5, "carbs_g": 7.5, "fat_g": 0.2},
        {"id": 8, "name_fa": "بادام درختی خام", "category": "nuts", "unit": "100 گرم", "calories": 579.0, "protein_g": 21.0, "carbs_g": 21.6, "fat_g": 50.0},
        {"id": 9, "name_fa": "روغن زیتون فرابکر", "category": "other", "unit": "قاشق غذاخوری", "calories": 119.0, "protein_g": 0.0, "carbs_g": 0.0, "fat_g": 13.5},
        {"id": 10, "name_fa": "خیارشور سنتی", "category": "other", "unit": "100 گرم", "calories": 14.0, "protein_g": 0.6, "carbs_g": 2.3, "fat_g": 0.2},
        {"id": 11, "name_fa": "جو دوسر پرک", "category": "rice", "unit": "100 گرم", "calories": 389.0, "protein_g": 16.9, "carbs_g": 66.3, "fat_g": 6.9},
        {"id": 12, "name_fa": "سیب‌زمینی آب‌پز", "category": "rice", "unit": "100 گرم", "calories": 87.0, "protein_g": 1.9, "carbs_g": 20.1, "fat_g": 0.1},
    ]
    if count <= len(base):
        return base if count == 0 else base[:count]
    cats = ["meat", "rice", "fruits", "dairy", "supplements", "nuts", "legumes", "other"]
    for i in range(len(base) + 1, count + 1):
        cat = cats[i % len(cats)]
        base.append({
            "id": i,
            "name_fa": f"ماده غذایی شماره {i}",
            "category": cat,
            "unit": "100 گرم" if i % 2 == 0 else "عدد",
            "calories": float(60 + (i % 250)),
            "protein_g": float(1 + (i % 30)),
            "carbs_g": float(i % 45),
            "fat_g": float(i % 15),
        })
    return base


class TestNutritionHelpersPurePython(unittest.TestCase):
    """Pure-Python tests for `nemov/utils/nutrition_helpers.py`."""

    def test_parse_nutrition_amount_edge_cases(self):
        self.assertAlmostEqual(parse_nutrition_amount(2), 2.0)
        self.assertAlmostEqual(parse_nutrition_amount(1.75), 1.75)
        self.assertAlmostEqual(parse_nutrition_amount("۲.۵"), 2.5)
        self.assertAlmostEqual(parse_nutrition_amount("۲٫۷۵"), 2.75)
        self.assertAlmostEqual(parse_nutrition_amount("۱،۵"), 1.5)
        self.assertAlmostEqual(parse_nutrition_amount("٢/٥"), 2.5)  # Arabic digits + slash
        self.assertAlmostEqual(parse_nutrition_amount("  3,25  "), 3.25)
        self.assertAlmostEqual(parse_nutrition_amount("-5"), 0.0)
        self.assertAlmostEqual(parse_nutrition_amount("-۲.۴"), 0.0)
        self.assertAlmostEqual(parse_nutrition_amount(-3.0), 0.0)
        self.assertAlmostEqual(parse_nutrition_amount(""), 1.0)
        self.assertAlmostEqual(parse_nutrition_amount("   ", default=0.5), 0.5)
        self.assertAlmostEqual(parse_nutrition_amount(None, default=2.0), 2.0)
        self.assertAlmostEqual(parse_nutrition_amount(True, default=0.0), 0.0)
        self.assertAlmostEqual(parse_nutrition_amount(float("nan"), default=1.2), 1.2)
        self.assertAlmostEqual(parse_nutrition_amount(float("inf"), default=0.7), 0.7)
        self.assertAlmostEqual(parse_nutrition_amount("abc", default=0.0), 0.0)
        self.assertAlmostEqual(parse_nutrition_amount("abc", default=-5.0), 0.0)

    def test_format_amount_unit_variants(self):
        self.assertEqual(format_amount_unit(1.5, "100 گرم"), "150 گرم")
        self.assertEqual(format_amount_unit(1.5, "۱۰۰ گرم"), "150 گرم")
        self.assertEqual(format_amount_unit(2.0, "30 گرم"), "60 گرم")
        self.assertEqual(format_amount_unit(75, "گرم"), "75 گرم")
        self.assertEqual(format_amount_unit(2, "عدد متوسط"), "2 عدد")
        self.assertEqual(format_amount_unit(1.5, "کفگیر پلو"), "1.5 کفگیر")
        self.assertEqual(format_amount_unit(2, "قاشق غذاخوری پر"), "2 قاشق غذاخوری")
        self.assertEqual(format_amount_unit(3, ""), "3 واحد")
        self.assertEqual(format_amount_unit(2, "مقدار خاص"), "2 × (مقدار خاص)")
        self.assertEqual(format_amount_unit(0, "100 گرم"), "0 گرم")

    def test_calc_food_macros_and_metrics_aggregations(self):
        chicken_dict = {"calories": 165, "protein_g": 31, "carbs_g": 0, "fat_g": 3.6}
        chicken_ns = SimpleNamespace(calories=165, protein_g=31, carbs_g=0, fat_g=3.6)

        m_dict = calc_food_macros(chicken_dict, "۲")
        m_ns = calc_food_macros(chicken_ns, 2.0)
        self.assertEqual(m_dict, {"calories": 330.0, "protein_g": 62.0, "carbs_g": 0.0, "fat_g": 7.2})
        self.assertEqual(m_ns, m_dict)
        self.assertEqual(calc_food_macros(None, 2.0), {"calories": 0.0, "protein_g": 0.0, "carbs_g": 0.0, "fat_g": 0.0})
        self.assertEqual(calc_food_macros({"calories": -10, "protein_g": float("nan")}, 3), {"calories": 0.0, "protein_g": 0.0, "carbs_g": 0.0, "fat_g": 0.0})

        rice_dict = {"calories": 120, "protein_g": 2.5, "carbs_g": 26, "fat_g": 0.5}
        meal_items = [
            {"food": chicken_dict, "amount": 1.5},
            {"food": rice_dict, "amount": 2.0},
            {"calories": 50, "protein_g": 1, "carbs_g": 10, "fat_g": 0.2},  # pre-scaled flat dict
        ]
        mm = calc_meal_metrics(meal_items)
        self.assertEqual(mm["count"], 3)
        self.assertAlmostEqual(mm["calories"], 165 * 1.5 + 240 + 50, places=1)
        self.assertAlmostEqual(mm["protein_g"], 31 * 1.5 + 5 + 1, places=1)
        self.assertEqual(calc_meal_metrics(None)["count"], 0)

        day_dict = {"breakfast": meal_items, "lunch": []}
        dm = calc_day_metrics(day_dict)
        self.assertEqual(dm["count"], 3)
        self.assertEqual(dm["meals_with_items"], 1)

        day_meal_list = [{"items": meal_items}, {"items": [{"food": rice_dict, "amount": 1.0}]}]
        dm2 = calc_day_metrics(day_meal_list)
        self.assertEqual(dm2["count"], 4)
        self.assertEqual(dm2["meals_with_items"], 2)

        week_empty = calc_week_metrics([])
        self.assertEqual(week_empty["days_count"], 0)
        self.assertEqual(week_empty["avg_calories"], 0.0)

        wm = calc_week_metrics([{"meals": day_dict}, {"meals": day_meal_list}])
        self.assertEqual(wm["days_count"], 2)
        self.assertEqual(wm["total_meals_with_items"], 3)
        self.assertEqual(wm["total_items"], 7)
        self.assertAlmostEqual(wm["avg_calories"], (dm["calories"] + dm2["calories"]) / 2.0, places=1)

        rem = calc_remaining_macros(
            {"calories": 1500, "protein_g": 120, "carbs_g": 100, "fat_g": 65},
            {"calories": 2200, "protein": 160, "carbs": 200, "fat": 60},
        )
        self.assertEqual(rem, {"calories": 700.0, "protein_g": 40.0, "carbs_g": 100.0, "fat_g": -5.0})
        self.assertEqual(calc_remaining_macros(None, None)["calories"], 0.0)

    def test_resolve_food_categories_with_custom_and_extra(self):
        foods = [
            {"category": "meat"},
            {"category": "beverages"},
            {"category": "کالای_محلی"},
            {"category": "  "},
            {"category": None},
            {"category": "beverages"},  # duplicate
        ]
        cats = resolve_food_categories(foods)
        keys = [c["key"] for c in cats]
        self.assertEqual(keys[0], "all")
        self.assertEqual(keys[-1], "other")
        self.assertIn("beverages", keys)
        self.assertIn("کالای_محلی", keys)
        self.assertEqual(keys.count("beverages"), 1)
        bev_meta = next(c for c in cats if c["key"] == "beverages")
        self.assertEqual(bev_meta["label"], "نوشیدنی")
        self.assertTrue(len(cats) == len(FOOD_CATEGORIES) + 2)

    def test_health_badges_and_gap_filler_safe_first_ranking(self):
        foods = _make_sample_foods()
        lactose_alerts = {"all": [{"id": "lactose", "title": "عدم تحمل لاکتوز", "note": "حساسیت به شیر و لبنیات"}]}
        bp_alerts = [{"id": "hypertension", "title": "فشار خون بالا", "note": "محدودیت سدیم"}]
        low_bp_alerts = [{"id": "bp", "title": "فشار خون پایین", "note": "افت فشار"}]

        self.assertEqual(get_food_health_badges(foods[0], None), [])
        self.assertEqual(get_food_health_badges(None, lactose_alerts), [])

        yogurt_badges = get_food_health_badges(foods[3], lactose_alerts)
        self.assertTrue(any(b["kind"] == "danger" and "لاکتوز" in b["text"] for b in yogurt_badges))

        isolate_badges = get_food_health_badges(foods[5], lactose_alerts)
        self.assertTrue(any(b["kind"] == "safe" and "بدون لاکتوز" in b["text"] for b in isolate_badges))

        pickle_badges = get_food_health_badges(foods[9], bp_alerts)
        self.assertTrue(any(b["kind"] == "warn" and "سدیم" in b["text"] for b in pickle_badges))

        chicken_bp = get_food_health_badges(foods[0], bp_alerts)
        self.assertTrue(any(b["kind"] == "safe" and "کم‌سدیم" in b["text"] for b in chicken_bp))
        # Low BP should not emit high-sodium warning
        self.assertEqual(get_food_health_badges(foods[9], low_bp_alerts), [])

        # Gap filler ranks safe protein foods BEFORE lactose-containing whey concentrate!
        cands = find_gap_filler_candidates(foods, "protein_g", 30.0, health_alerts=lactose_alerts, limit=6)
        self.assertTrue(len(cands) >= 2)
        self.assertTrue(cands[0]["safe"])
        # Whey concentrate (id=5) must appear AFTER safe candidates if present
        ids = [c["food_id"] for c in cands]
        if 5 in ids:
            self.assertGreater(ids.index(5), ids.index(1))
            self.assertGreater(ids.index(5), ids.index(6))

        self.assertEqual(find_gap_filler_candidates(foods, "protein_g", 0.0), [])
        self.assertEqual(find_gap_filler_candidates(foods, "invalid_macro", 20.0), [])
        self.assertEqual(find_gap_filler_candidates([], "protein_g", 20.0), [])

    def test_meal_db_name_codec_roundtrips(self):
        for slot in MEAL_SLOTS:
            mk = slot["key"]
            plain = format_meal_db_name("شنبه", mk, "all_days")
            self.assertEqual(plain, mk)
            self.assertEqual(parse_meal_db_name(plain), (None, mk))

            legacy = format_meal_db_name("شنبه", mk, "7_days")
            self.assertIn("شنبه:", legacy)
            day_out, slot_out = parse_meal_db_name(legacy)
            self.assertEqual(day_out, "شنبه")
            self.assertEqual(slot_out, mk)

        self.assertEqual(parse_meal_db_name("شنبه: 🌅 صبحانه"), ("شنبه", "breakfast"))
        self.assertEqual(parse_meal_db_name("breakfast"), (None, "breakfast"))
        self.assertEqual(parse_meal_db_name("روزهای تمرینی: 🍎 میان‌وعده صبح"), ("روزهای تمرینی", "morning_snack"))
        self.assertEqual(parse_meal_db_name("قبل از خواب"), (None, "evening_snack"))
        self.assertEqual(parse_meal_db_name(""), (None, ""))
        self.assertEqual(len(get_day_names_for_mode("7_days")), 7)
        self.assertEqual(len(get_day_names_for_mode("training_rest")), 2)

    def test_collect_nutrition_validation_errors_both_shapes(self):
        # Shape 1: flat list of items per meal
        days_list_shape = [
            {
                "name": "شنبه",
                "meals": {
                    "breakfast": [{"food_id": 1, "amount": 0}],
                    "lunch": [{"food_id": 2, "amount": 1.5}],
                },
            }
        ]
        errs1 = collect_nutrition_validation_errors("", days_list_shape, -100, require_member=True, member_id=None)
        rules1 = [e["rule"] for e in errs1]
        self.assertEqual(rules1, ["title", "member", "target_calories", "item_amount"])

        # Shape 2: canonical dict {"items": [...], "notes": "..."}
        days_dict_shape = [
            {
                "name": "شنبه",
                "meals": {
                    "breakfast": {"items": [], "notes": "فقط یادداشت"},
                    "lunch": {"items": [{"food_id": 1, "amount": "0"}], "notes": "پروتئین بالا"},
                },
            }
        ]
        errs2 = collect_nutrition_validation_errors("برنامه معتبر", days_dict_shape, 2000, require_member=False)
        rules2 = [e["rule"] for e in errs2]
        self.assertEqual(rules2, ["item_amount"])
        self.assertEqual(errs2[0]["target_key"], "amount:0:lunch:0")

        # Note-only plan still triggers empty_plan
        days_note_only = [{"name": "شنبه", "meals": {"breakfast": {"items": [], "notes": "یادداشت"}}}]
        errs3 = collect_nutrition_validation_errors("برنامه خالی", days_note_only, 2000)
        self.assertEqual([e["rule"] for e in errs3], ["empty_plan"])

        # Valid plan produces zero errors
        days_ok = [{"name": "شنبه", "meals": {"lunch": {"items": [{"food_id": 1, "amount": 1.5}], "notes": ""}}}]
        self.assertEqual(collect_nutrition_validation_errors("رژیم سالم", days_ok, 2100, require_member=True, member_id=5), [])


class TestNutritionDatabaseMigrationCrudAndPdf(unittest.TestCase):
    """Isolated temp SQLite DB tests covering migration, CRUD, and PDF generation."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_nutr_db_test_"))
        self.db_path = self.tmp_dir / "isolated_nutrition.db"
        self.test_engine = create_engine(f"sqlite:///{self.db_path}", echo=False, connect_args={"check_same_thread": False})
        self.TestSession = scoped_session(sessionmaker(autocommit=False, autoflush=False, bind=self.test_engine, expire_on_commit=False))

    def tearDown(self):
        try:
            self.TestSession.remove()
            self.test_engine.dispose()
        except Exception:
            pass
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_legacy_db_migration_is_idempotent(self):
        import nemov.database.connection as db_conn

        # Create minimal legacy schema WITHOUT meal_plans.notes and nutrition_plans.water_target_liters
        raw_conn = sqlite3.connect(str(self.db_path))
        raw_conn.execute(
            "CREATE TABLE nutrition_plans (id INTEGER PRIMARY KEY, title VARCHAR(100), goal VARCHAR(50), "
            "target_calories FLOAT, target_protein FLOAT, target_carbs FLOAT, target_fat FLOAT, notes TEXT);"
        )
        raw_conn.execute(
            "CREATE TABLE meal_plans (id INTEGER PRIMARY KEY, plan_id INTEGER, meal_name VARCHAR(50), order_index INTEGER);"
        )
        raw_conn.execute("CREATE TABLE meal_items (id INTEGER PRIMARY KEY, meal_id INTEGER, food_id INTEGER, amount FLOAT, unit VARCHAR(50), notes VARCHAR(200));")
        raw_conn.commit()
        raw_conn.close()

        with patch.object(db_conn, "engine", self.test_engine):
            db_conn.check_and_migrate_db()
            # Idempotent second call must not error
            db_conn.check_and_migrate_db()

        raw_conn = sqlite3.connect(str(self.db_path))
        np_cols = [r[1] for r in raw_conn.execute("PRAGMA table_info(nutrition_plans);").fetchall()]
        mp_cols = [r[1] for r in raw_conn.execute("PRAGMA table_info(meal_plans);").fetchall()]
        mi_cols = [r[1] for r in raw_conn.execute("PRAGMA table_info(meal_items);").fetchall()]
        raw_conn.close()

        self.assertIn("water_target_liters", np_cols)
        self.assertIn("notes", mp_cols)
        self.assertIn("custom_food_name", mi_cols)

    def test_crud_roundtrip_and_pdf_generation(self):
        import nemov.database.connection as db_conn
        from nemov.models.database_models import Base, FoodItem, Member
        from nemov.pdf.pdf_generator import PDFGenerator
        from nemov.services.nutrition_service import NutritionService

        Base.metadata.create_all(self.test_engine)

        with patch.object(db_conn, "engine", self.test_engine), \
             patch.object(db_conn, "SessionLocal", self.TestSession), \
             patch("nemov.services.nutrition_service.get_session", side_effect=lambda: self.TestSession()):
            # Seed member & foods
            s = self.TestSession()
            member = Member(
                first_name="آرش",
                last_name="مرادی",
                phone="09120001122",
                status="active",
                gender="male",
                membership_start_shamsi="1405/01/01",
                membership_expire_shamsi="1405/02/01",
            )
            f1 = FoodItem(name_fa="فیله مرغ گریل", category="meat", unit="100 گرم", calories=165.0, protein_g=31.0, carbs_g=0.0, fat_g=3.6)
            f2 = FoodItem(name_fa="برنج قهوه‌ای", category="rice", unit="100 گرم", calories=123.0, protein_g=2.7, carbs_g=25.6, fat_g=1.0)
            f3 = FoodItem(name_fa="آلو سیاه / قرمز", category="fruits", unit="۱ عدد (۶۰ گرم)", calories=30.0, protein_g=0.5, carbs_g=7.5, fat_g=0.2)
            s.add_all([member, f1, f2, f3])
            s.commit()
            f1_id, f2_id, f3_id = f1.id, f2.id, f3.id
            s.close()

            # Create with water target, general notes, meal notes, note-only meal, and legacy item note
            created = NutritionService.create_nutrition_plan(
                {
                    "title": "رژیم عضله‌سازی آرش",
                    "goal": "muscle_gain",
                    "target_calories": 2400.0,
                    "target_protein": 180.0,
                    "target_carbs": 260.0,
                    "target_fat": 70.0,
                    "water_target_liters": "۳.۵",
                    "notes": "روزهای تمرینی ۵۰۰ میلی‌لیتر آب بیشتر مصرف شود.",
                },
                [
                    {
                        "meal_name": "شنبه: 🌅 صبحانه",
                        "order_index": 1,
                        "notes": "یک لیوان آب ولرم قبل از صبحانه میل شود.",
                        "items": [],  # note-only meal!
                    },
                    {
                        "meal_name": "شنبه: 🍗 ناهار",
                        "order_index": 2,
                        "notes": "سینه مرغ بدون پوست و با حداقل روغن طبخ شود.",
                        "items": [
                            {"food_id": f1_id, "amount": 2.0, "unit": "100 گرم", "notes": "یادداشت قدیمی آیتم"},
                            {"food_id": f2_id, "amount": 1.5, "unit": "100 گرم", "notes": ""},
                            {"food_id": f3_id, "amount": 2.0, "unit": "۱ عدد (۶۰ گرم)", "notes": ""},
                        ],
                    },
                ],
            )
            loaded = NutritionService.get_plan_by_id(created.id)
            self.assertIsNotNone(loaded)
            self.assertAlmostEqual(loaded.water_target_liters, 3.5)
            self.assertIn("۵۰۰ میلی‌لیتر", loaded.notes)
            self.assertEqual(len(loaded.meals), 2)
            self.assertIn("آب ولرم", loaded.meals[0].notes)
            self.assertEqual(len(loaded.meals[0].items), 0)
            self.assertIn("بدون پوست", loaded.meals[1].notes)
            self.assertEqual(loaded.meals[1].items[0].notes, "یادداشت قدیمی آیتم")

            # Generate real PDF & validate signature + size > 10KB
            pdf_path = self.tmp_dir / "arash_nutrition.pdf"
            with patch("nemov.services.branding_service.BrandingService.get_active_club_name", return_value="باشگاه نمو"), \
                 patch("nemov.services.branding_service.BrandingService.get_pdf_logo_path", return_value=None), \
                 patch.object(PDFGenerator, "_get_trainer_info", return_value=("مربی نمو", "09121112233")):
                out = PDFGenerator.generate_nutrition_pdf(member, loaded, str(pdf_path))
            self.assertTrue(Path(out).exists())
            raw_pdf = Path(out).read_bytes()
            self.assertTrue(raw_pdf.startswith(b"%PDF-"))
            self.assertGreater(len(raw_pdf), 10240)
            import pypdfium2 as pdfium
            doc = pdfium.PdfDocument(str(out))
            try:
                page_text = doc[0].get_textpage().get_text_range()
            finally:
                doc.close()
            self.assertNotIn("((", page_text)
            self.assertNotIn("))", page_text)

            # Update plan clearing water_target_liters explicitly to None
            NutritionService.update_nutrition_plan(
                created.id,
                {"water_target_liters": None, "notes": "یادداشت به‌روزرسانی‌شده"},
                [
                    {
                        "meal_name": "شنبه: 🍗 ناهار",
                        "order_index": 1,
                        "notes": "یادداشت ناهار ویرایش‌شده",
                        "items": [{"food_id": f1_id, "amount": 2.5, "unit": "100 گرم", "notes": "یادداشت قدیمی آیتم"}],
                    }
                ],
            )
            reloaded = NutritionService.get_plan_by_id(created.id)
            self.assertIsNone(reloaded.water_target_liters)
            self.assertEqual(reloaded.notes, "یادداشت به‌روزرسانی‌شده")
            self.assertEqual(len(reloaded.meals), 1)
            self.assertEqual(reloaded.meals[0].notes, "یادداشت ناهار ویرایش‌شده")
            self.assertEqual(reloaded.meals[0].items[0].notes, "یادداشت قدیمی آیتم")


class TestNutritionStudioWidgetsAndEditorQt6(unittest.TestCase):
    """Full Qt6 tests for Nutrition Studio widgets and `NutritionEditorView`."""

    def setUp(self):
        self.tmp_drafts = Path(tempfile.mkdtemp(prefix="nemov_nutr_drafts_"))
        self.member = SimpleNamespace(
            id=42,
            full_name="آرش مرادی",
            status="active",
            height_cm=182.0,
            initial_weight_kg=80.0,
            birth_date_shamsi="1378/02/15",
            gender="male",
            activity_level="moderately_active",
        )
        self.health_rec = SimpleNamespace(
            has_allergy=True,
            allergy_details="عدم تحمل لاکتوز و حساسیت به لبنیات",
            has_blood_pressure=True,
            blood_pressure_status="high",
            blood_pressure_details="فشار خون بالا",
            has_diabetes=False,
            has_heart_disease=False,
            has_respiratory=False,
            has_digestive=False,
            has_liver_kidney=False,
            has_thyroid=False,
            has_joint_issue=False,
            has_back_issue=False,
            has_surgery=False,
            has_medication=False,
            injuries="",
            medical_conditions="",
            doctor_clearance=True,
            notes="",
        )
        self.foods = _make_sample_foods(390)

    def tearDown(self):
        shutil.rmtree(self.tmp_drafts, ignore_errors=True)

    def _create_editor(self, foods=None):
        from nemov.views.nutrition_editor_view import NutritionEditorView

        f_list = self.foods if foods is None else foods
        f_objs = [SimpleNamespace(**d) for d in f_list]
        patches = [
            patch("nemov.views.nutrition_editor_view.MemberService.get_all_members", return_value=[self.member]),
            patch("nemov.views.nutrition_editor_view.MemberService.get_member_by_id", return_value=self.member),
            patch("nemov.views.nutrition_editor_view.MemberService.get_health_record", return_value=self.health_rec),
            patch("nemov.views.nutrition_editor_view.NutritionService.get_all_plans", return_value=[]),
            patch("nemov.views.nutrition_editor_view.NutritionService.get_all_foods", return_value=f_objs),
            patch("nemov.services.assessment_service.AssessmentService.get_member_assessments", return_value=[]),
            patch("nemov.services.draft_service._get_drafts_dirs", return_value=[self.tmp_drafts]),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        view = NutritionEditorView()
        view.resize(1440, 900)
        view.show()
        _pump(4)
        self.addCleanup(lambda v=view: _cleanup_widget(v))
        return view

    def test_category_strip_25_categories_height_arrows_and_theme_fade(self):
        from nemov.views.components.nutrition_studio_widgets import (
            ScalableCategoryStripWidget,
            get_studio_tokens,
        )

        strip = ScalableCategoryStripWidget()
        strip.resize(318, 32)
        cats = [{"key": "all", "label": "همه", "color": "#E11D48"}] + [
            {"key": f"cat_{i}", "label": f"دسته {i}", "color": "#3B82F6"} for i in range(1, 25)
        ]
        self.assertEqual(len(cats), 25)
        strip.set_categories(cats)
        strip.show()
        _pump(6)
        self.addCleanup(lambda: _cleanup_widget(strip))

        self.assertEqual(strip.height(), 32)
        # Overflow exists -> starting at RTL right edge means left scroll button is visible
        hsb = strip._scroll.horizontalScrollBar()
        self.assertGreater(hsb.maximum(), hsb.minimum())
        self.assertTrue(strip._btn_left.isVisible())
        self.assertFalse(strip._btn_right.isVisible())

        # Scroll toward left edge -> right arrow becomes visible
        hsb.setValue(hsb.minimum())
        _pump(4)
        self.assertTrue(strip._btn_right.isVisible())

        # Theme fade recomputes cleanly in Dark vs Light
        from nemov.utils.theme_manager import ThemeManager
        dark_tok = get_studio_tokens(ThemeManager.PALETTES["crimson_fury"])
        light_tok = get_studio_tokens(ThemeManager.PALETTES["olympic_white"])
        strip.apply_theme(dark_tok)
        dark_bg = strip._overlay._bg_color.name().lower()
        strip.apply_theme(light_tok)
        light_bg = strip._overlay._bg_color.name().lower()
        self.assertNotEqual(dark_bg, light_bg)
        self.assertEqual(dark_bg, str(dark_tok["surface"]).lower())
        self.assertEqual(light_bg, str(light_tok["surface"]).lower())

        # Regression: transient rangeChanged(0, 0) -> (0, max) keeps RTL strip pinned at 'همه'
        strip._user_scrolled = False
        strip._on_range_changed(0, 0)
        hsb.setValue(0)
        strip._on_range_changed(0, hsb.maximum())
        self.assertEqual(hsb.value(), hsb.maximum())

        # Regression: eventFilter safely handles missing _scroll during Qt teardown
        from PyQt6.QtCore import QEvent
        orig_scroll = strip._scroll
        del strip._scroll
        try:
            self.assertFalse(strip.eventFilter(strip, QEvent(QEvent.Type.Wheel)))
        finally:
            strip._scroll = orig_scroll

    def test_quick_food_rail_virtualized_search_and_persistent_batch_queue(self):
        from nemov.views.components.nutrition_studio_widgets import (
            QuickFoodLibraryRail,
            _format_food_card_title,
        )

        # Nested parens prevention
        titled = _format_food_card_title("آلو سیاه / قرمز", "۱ عدد (۶۰ گرم)")
        self.assertEqual(titled.count("("), 1)
        self.assertEqual(titled.count(")"), 1)
        self.assertIn("·", titled)
        self.assertEqual(_format_food_card_title("فیله مرغ گریل", "100 گرم"), "فیله مرغ گریل (100 گرم)")

        rail = QuickFoodLibraryRail()
        rail.resize(340, 720)
        rail.set_foods(self.foods)
        rail.set_active_meal_label("ناهار")
        rail.show()
        _pump(5)
        self.addCleanup(lambda: _cleanup_widget(rail))

        self.assertEqual(rail.food_model.rowCount(), len(self.foods))
        self.assertFalse(rail.batch_bar.isVisible())

        # Multi-select across category switches and searches
        rail._toggle_queue_id(1)
        rail.category_strip.set_active_category("rice", emit_signal=True)
        _pump(3)
        rail._toggle_queue_id(2)
        rail.txt_search.setText("آلو")
        rail._rebuild_filtered_list()
        _pump(3)
        # While filtered to "rice", searching a fruit ("آلو") returns 0 matches
        self.assertEqual(rail.food_model.rowCount(), 0)
        rail.category_strip.set_active_category("all", emit_signal=True)
        _pump(3)
        self.assertEqual(rail.food_model.rowCount(), 1)
        rail._toggle_queue_id(7)

        # Queue persists order [1, 2, 7] across filter changes!
        self.assertEqual([f["id"] for f in rail.get_selected_foods()], [1, 2, 7])
        self.assertTrue(rail.batch_bar.isVisible())
        self.assertIn("3", rail.btn_batch_add.text())

        # Single add signal & batch add signal + clear
        singles = []
        batches = []
        customs = []
        rail.food_add_requested.connect(singles.append)
        rail.batch_add_requested.connect(batches.append)
        rail.custom_food_requested.connect(lambda: customs.append(True))

        rail.btn_custom_food.click()
        self.assertEqual(customs, [True])

        rail.btn_batch_add.click()
        self.assertEqual(len(batches), 1)
        self.assertEqual([f["id"] for f in batches[0]], [1, 2, 7])
        self.assertFalse(rail.batch_bar.isVisible())
        self.assertEqual(rail.get_selected_foods(), [])

        # Clear button path
        rail._toggle_queue_id(1)
        rail.btn_batch_clear.click()
        self.assertEqual(rail.get_selected_foods(), [])

    def test_meal_accordion_and_row_card_stepper_and_silent_legacy_notes(self):
        from nemov.views.components.nutrition_studio_widgets import MealAccordionCard, NutritionFoodRowCard

        lookup = {f["id"]: f for f in self.foods[:12]}
        item_data = {"food_id": 1, "amount": 1.5, "unit": "100 گرم", "notes": "یادداشت قدیمی آیتم"}
        row = NutritionFoodRowCard(0, item_data, lookup)
        row.show()
        _pump(3)
        self.addCleanup(lambda: _cleanup_widget(row))

        # ZERO per-row note QLineEdit (only the single amount stepper QLineEdit exists)
        self.assertEqual(len(row.findChildren(QLineEdit)), 1)
        self.assertEqual(row.txt_amount.text(), "150")

        emitted = []
        row.amount_changed.connect(emitted.append)
        row.btn_plus.click()
        self.assertEqual(row.txt_amount.text(), "160")
        self.assertEqual(emitted, [1.6])
        self.assertEqual(row.get_item_data()["notes"], "یادداشت قدیمی آیتم")

        # 3-state meal-level note toggle on MealAccordionCard + uniform pill widths
        card = MealAccordionCard("lunch", "ناهار", "sun")
        card.resize(900, 320)
        card.set_items([item_data], lookup)
        card.show()
        _pump(4)
        self.addCleanup(lambda: _cleanup_widget(card))

        # State 1: empty ghost, closed
        self.assertFalse(card.is_note_open())
        self.assertEqual(card.btn_note_toggle.text(), "یادداشت")

        exp_widths = (card._lbl_kcal.width(), card._lbl_p.width(), card._lbl_c.width(), card._lbl_f.width())
        card.set_expanded(False)
        _pump(3)
        col_widths = (card._lbl_kcal.width(), card._lbl_p.width(), card._lbl_c.width(), card._lbl_f.width())
        self.assertEqual(exp_widths, col_widths)
        card.set_expanded(True)

        # State 2: saved note closed
        card.set_note("سینه مرغ بدون پوست")
        self.assertFalse(card.is_note_open())
        self.assertIn("یادداشت", card.btn_note_toggle.text())
        self.assertIn("1", card.btn_note_toggle.text())

        # State 3: open amber box
        card.btn_note_toggle.click()
        _pump(2)
        self.assertTrue(card.is_note_open())
        self.assertTrue(card._note_wrap.isVisible())

    def test_editor_unified_header_rings_kanban_undo_draft_and_theme(self):
        from nemov.services.draft_service import DraftService
        from nemov.utils.theme_manager import ThemeManager
        from nemov.views.components.nutrition_studio_widgets import WaterAndGeneralNotesDialog

        view = self._create_editor()

        # Unified athlete picker & ZERO duplicate footer dropdown
        self.assertIs(view.combo_member, view.combo_member_top)
        self.assertEqual(len(view.footer_card.findChildren(QComboBox)), 0)

        view.set_selected_member(42)
        _pump(4)
        self.assertGreater(view._current_member_tdee, 0)
        self.assertGreater(len(view.food_rail._health_alerts), 0)
        self.assertTrue(view.health_header.isVisible())

        # Option 2 rule: collapsed_macro_pill stays visible across both tabs and when rail is collapsed
        self.assertEqual(view.food_rail.current_rail_mode, "food")
        self.assertTrue(view.collapsed_macro_pill.isVisible())
        view.food_rail.set_rail_mode("rings", animate=False, emit_signal=True)
        _pump(3)
        self.assertTrue(view.collapsed_macro_pill.isVisible())
        view.food_rail.set_rail_mode("food", animate=False, emit_signal=True)
        _pump(3)
        self.assertTrue(view.collapsed_macro_pill.isVisible())

        base_tdee = view._current_member_tdee
        view.btn_tdee_p300.click()
        self.assertEqual(view._current_member_tdee, base_tdee + 300)
        view.btn_tdee_m300.click()
        view.btn_tdee_p500.click()
        view.btn_tdee_m500.click()
        self.assertEqual(view._current_member_tdee, base_tdee)

        for tab_idx in (0, 1, 2, 3):
            view.rings_card.set_active_tab(tab_idx)
            _pump(2)
        view.rings_card.set_collapsed(True)
        self.assertTrue(view.rings_card.is_collapsed())
        view.rings_card.set_collapsed(False)

        # Collapsing side rail keeps collapsed_macro_pill visible across all states (Option 2)
        view.food_rail.set_rail_mode("rings", animate=False, emit_signal=True)
        _pump(2)
        self.assertTrue(view.collapsed_macro_pill.isVisible())
        view.set_side_rail_visible(False, animate=False)
        _pump(3)
        self.assertTrue(view.collapsed_macro_pill.isVisible())
        view.set_side_rail_visible(True, animate=False)
        _pump(3)
        self.assertTrue(view.collapsed_macro_pill.isVisible())
        view.food_rail.set_rail_mode("food", animate=False, emit_signal=True)
        _pump(2)
        self.assertTrue(view.collapsed_macro_pill.isVisible())

        # Add food + meal note + water/general notes + verify Kanban move/copy & Undo/Redo
        view.txt_title.setText("رژیم کامل استودیو")
        view._on_meal_activated("lunch")
        view._on_rail_add_single(self.foods[0])
        view._on_meal_note_changed("lunch", "با سالاد سبز")
        view._days_data[0]["meals"]["lunch"]["items"][0]["notes"] = "یادداشت قدیمی مخفی"

        # Water dialog presets & clear
        dlg = WaterAndGeneralNotesDialog(water_target_liters=None, general_notes="", parent=view)
        dlg._preset_buttons[3.5].click()
        dlg.txt_notes.setPlainText("آب کافی در طول روز")
        self.assertEqual(dlg.get_values(), (3.5, "آب کافی در طول روز"))
        dlg.btn_clear_water.click()
        self.assertEqual(dlg.get_values()[0], None)
        _cleanup_widget(dlg)

        view._water_target_liters = 3.5
        view._general_notes = "آب کافی در طول روز"
        view._update_water_notes_button()
        view._snapshot_change()

        # Verify silent preservation of legacy item.notes in get_plan_data()
        view._on_meal_item_amount_changed("lunch", 0, 2.0)
        plan_info, meals_data = view.get_plan_data()
        self.assertEqual(plan_info["water_target_liters"], 3.5)
        self.assertEqual(plan_info["notes"], "آب کافی در طول روز")
        lunch_m = next(m for m in meals_data if "ناهار" in m["meal_name"] and "شنبه" in m["meal_name"])
        self.assertEqual(lunch_m["notes"], "با سالاد سبز")
        self.assertEqual(lunch_m["items"][0]["notes"], "یادداشت قدیمی مخفی")
        self.assertAlmostEqual(lunch_m["items"][0]["amount"], 2.0)

        # Kanban mode: fit 7 columns at 960px canvas width, cross-day move + Undo/Redo + copy + jump
        view._set_view_mode("board")
        _pump(4)
        self.assertEqual(view.content_stack.currentIndex(), 1)
        hsb = view.kanban_board.scroll_area.horizontalScrollBar()
        self.assertEqual(hsb.maximum(), 0)

        view._on_kanban_meal_moved(0, "lunch", 1, "dinner")
        _pump(2)
        self.assertEqual(len(view._days_data[0]["meals"]["lunch"]["items"]), 0)
        self.assertEqual(len(view._days_data[1]["meals"]["dinner"]["items"]), 1)

        view.undo()
        _pump(2)
        self.assertEqual(len(view._days_data[0]["meals"]["lunch"]["items"]), 1)
        view.redo()
        _pump(2)
        self.assertEqual(len(view._days_data[1]["meals"]["dinner"]["items"]), 1)

        view._on_kanban_meal_copied(1, "dinner", 2, "breakfast")
        _pump(2)
        self.assertEqual(len(view._days_data[2]["meals"]["breakfast"]["items"]), 1)
        self.assertIn("با سالاد سبز", view._days_data[2]["meals"]["breakfast"]["notes"])

        # day_clicked jumps back to single-day view on that day
        view.kanban_board.day_clicked.emit(2)
        _pump(3)
        self.assertEqual(view._view_mode, "day")
        self.assertEqual(view._active_day_idx, 2)

        # DraftService autosave + restore (incl. meal.notes & water_target_liters)
        payload = view._capture_draft_payload()
        meta = view._get_draft_meta()
        saved_draft = DraftService.save_draft(
            draft_id=view.get_active_draft_id() or "test_nutr_draft_1",
            section="nutrition_editor",
            section_title="برنامه‌ریزی تغذیه",
            title=meta.get("title", "رژیم کامل استودیو"),
            summary=meta.get("summary", ""),
            payload=payload,
            member_id=meta.get("member_id"),
            member_name=meta.get("member_name", ""),
            entity_id=meta.get("entity_id"),
        )
        self.assertIsNotNone(saved_draft)
        view.reset_form(clear_draft=False)
        self.assertIsNone(view._water_target_liters)
        view.restore_draft(saved_draft)
        _pump(3)
        self.assertEqual(view._water_target_liters, 3.5)
        self.assertEqual(view._general_notes, "آب کافی در طول روز")
        self.assertEqual(view._days_data[1]["meals"]["dinner"]["notes"], "با سالاد سبز")

        # Live Dark & Light theme switching
        from nemov.views.components.nutrition_studio_widgets import get_studio_tokens
        view.apply_theme(get_studio_tokens(ThemeManager.PALETTES["crimson_fury"]))
        dark_fade = view.food_rail.category_strip._overlay._bg_color.name().lower()
        view.apply_theme(get_studio_tokens(ThemeManager.PALETTES["olympic_white"]))
        light_fade = view.food_rail.category_strip._overlay._bg_color.name().lower()
        self.assertNotEqual(dark_fade, light_fade)

        # SmartValidationCallout triggers on empty title
        view.reset_form(clear_draft=True)
        res = view.assign_plan()
        self.assertIsNone(res)
        _pump(3)
        self.assertTrue(view.validation_callout.isVisible())
        self.assertIs(view._val_active_target, view.txt_title)
        view.txt_title.setText("عنوان اصلاح‌شده")
        view._on_title_edited("عنوان اصلاح‌شده")
        self.assertTrue(view.validation_callout.is_fixed_state)

    def test_uiux_polish_regressions(self):
        import inspect
        from nemov.utils.theme_manager import ThemeManager
        from nemov.views.components.nutrition_studio_widgets import (
            MacroRingGaugeWidget,
            _FoodLibraryDelegate,
            get_studio_tokens,
        )
        from nemov.views.components.workout_studio_widgets import DraggableDayTabBar

        # 1. DraggableDayTabBar active tab uses high-contrast rose in Dark crimson_fury, accent in Light
        ThemeManager.apply_theme("crimson_fury")
        dark_tok = get_studio_tokens(ThemeManager.PALETTES["crimson_fury"])
        tab_bar = DraggableDayTabBar()
        tab_bar.set_days([("شنبه", 3), ("یکشنبه", 2)], active_idx=0)
        _pump(2)
        dark_pill_name_qss = tab_bar._pills[0].lbl_name.styleSheet().lower()
        self.assertIn(str(dark_tok["rose"]).lower(), dark_pill_name_qss)
        self.assertNotIn("#8b0000", dark_pill_name_qss)

        ThemeManager.apply_theme("olympic_white")
        light_tok = get_studio_tokens(ThemeManager.PALETTES["olympic_white"])
        tab_bar._on_theme_changed("olympic_white")
        _pump(2)
        light_pill_name_qss = tab_bar._pills[0].lbl_name.styleSheet().lower()
        self.assertIn(str(light_tok["accent"]).lower(), light_pill_name_qss)
        _cleanup_widget(tab_bar)

        # 2. MacroRingGaugeWidget renders borderless percentage across 0%, 87%, 115% in Dark & Light
        src = inspect.getsource(MacroRingGaugeWidget.paintEvent)
        self.assertNotIn("drawRoundedRect", src)
        ring = MacroRingGaugeWidget(diameter=84, stroke_width=7)
        ring.resize(84, 84)
        for tok in (dark_tok, light_tok):
            ring.apply_theme(tok)
            for cur, tgt in ((0, 2800), (2424, 2802), (3220, 2800)):
                ring.set_values(
                    cur,
                    tgt,
                    center_title=f"{cur:,}",
                    center_sub=f"از {tgt:,}",
                    accent_color=str(tok["emerald"]),
                    show_pct_badge=True,
                )
                ring.repaint()
                pm = ring.grab()
                self.assertFalse(pm.isNull())
        _cleanup_widget(ring)

        # 3-6. Editor margins, delegate inset, meal active border, transparent wrappers, BiDi tab
        ThemeManager.apply_theme("crimson_fury")
        view = self._create_editor()
        view.apply_theme(dark_tok)
        _pump(3)

        m = view._rows_box.layout().contentsMargins()
        self.assertGreaterEqual(m.left(), 8)
        self.assertGreaterEqual(m.bottom(), 8)

        cr = _FoodLibraryDelegate._card_rect(QRect(0, 0, 310, 62))
        self.assertGreaterEqual(cr.left(), 6)

        # Preview 3: active meal pill border + transparent note wrap + MealPillTabBar active color
        view._on_meal_activated("lunch")
        _pump(2)
        lunch_pill = view.meal_pill_bar._pills["lunch"]
        self.assertIn("1.5px solid", lunch_pill.styleSheet().lower())
        self.assertIn(str(dark_tok["rose"]).lower(), lunch_pill._lbl_name.styleSheet().lower())
        self.assertIn("background: transparent", view._meal_note_wrap.styleSheet().lower())

        tdee_tab = view.rings_card._tab_buttons[1]
        self.assertEqual(tdee_tab.text().replace("\u200e", ""), "TDEE ±")
        self.assertEqual(tdee_tab.layoutDirection(), Qt.LayoutDirection.LeftToRight)
        self.assertIn(str(dark_tok["rose"]).lower(), view.food_rail._lbl_active_meal.styleSheet().lower())

    def test_preview3_switcher_goal_pills_meal_pills_alignment_and_breakdown(self):
        from PyQt6.QtWidgets import QLabel
        from nemov.utils.theme_manager import ThemeManager
        from nemov.views.components.nutrition_studio_widgets import (
            MacroRingGaugeWidget,
            NutritionRailModeSwitcher,
            get_studio_tokens,
        )

        # 1. NutritionRailModeSwitcher mode switching, animated path, Persian food count & % badge
        ThemeManager.apply_theme("crimson_fury")
        sw = NutritionRailModeSwitcher()
        sw.resize(340, 38)
        sw.show()
        _pump(3)
        self.addCleanup(lambda: _cleanup_widget(sw))

        emitted = []
        sw.mode_changed.connect(emitted.append)
        sw.set_counts(390, 87)
        self.assertEqual(sw._food_count, 390)
        self.assertEqual(sw._kcal_pct, 87)
        sw.repaint()
        self.assertFalse(sw.grab().isNull())

        sw.set_mode("rings", animate=True, emit_signal=True)
        _pump(3)
        self.assertEqual(sw.current_mode, "rings")
        self.assertEqual(emitted, ["rings"])
        sw.set_mode("food", animate=False, emit_signal=True)
        self.assertEqual(sw.current_mode, "food")
        self.assertEqual(emitted, ["rings", "food"])

        # 2. Full editor Preview 3 integration
        view = self._create_editor()
        _pump(4)

        # Empty state ("بدون ورزشکار"): zero overlap between mini ring gauge & 0/0g label
        view.food_rail.set_rail_mode("rings", animate=False, emit_signal=True)
        _pump(4)
        self.assertEqual(view.rings_card._lbl_status_pill.text(), "بدون ورزشکار")
        self.assertEqual(view.food_rail.rail_switcher._food_count, len(self.foods))
        self.assertEqual(view.food_rail.rail_switcher._kcal_pct, 0)
        for m_key, mw in view.rings_card._mini_widgets.items():
            box = mw["box"]
            ring = mw["ring"]
            val_lbl = mw["val"]
            sub_lbl = mw["sub"]
            self.assertGreaterEqual(box.height(), 112, f"mini_ring_box_{m_key} too short")
            self.assertFalse(ring.geometry().intersects(val_lbl.geometry()), f"ring overlaps val_lbl for {m_key}")
            self.assertFalse(val_lbl.geometry().intersects(sub_lbl.geometry()), f"val_lbl overlaps sub_lbl for {m_key}")
            self.assertIn("0/0g", val_lbl.text())
        self.assertTrue(view.collapsed_macro_pill.isVisible())

        # Borderless collapsed_macro_pill styling (scoped on header_card) + always-visible matrix
        hdr_qss = view.header_card.styleSheet().lower().replace(" ", "").replace("\n", "")
        self.assertIn("qframe#collapsed_macro_summary_pill{background:transparent;border:none;}", hdr_qss)
        view.food_rail.set_rail_mode("food", animate=False, emit_signal=True)
        _pump(2)
        self.assertTrue(view.collapsed_macro_pill.isVisible())
        view.food_rail.set_rail_mode("rings", animate=True, emit_signal=True)
        _pump(3)
        self.assertTrue(view.collapsed_macro_pill.isVisible())
        view.set_side_rail_visible(False, animate=False)
        _pump(2)
        self.assertTrue(view.collapsed_macro_pill.isVisible())
        view.set_side_rail_visible(True, animate=False)
        _pump(2)
        self.assertTrue(view.collapsed_macro_pill.isVisible())
        view.food_rail.set_rail_mode("food", animate=False, emit_signal=True)
        _pump(2)

        # 3. 4 Goal Pills bidirectionally synced with hidden combo_goal
        self.assertFalse(view.combo_goal.isVisible())
        self.assertEqual(set(view.goal_buttons.keys()), {"muscle_gain", "weight_loss", "weight_gain", "maintenance"})
        view.goal_buttons["weight_loss"].click()
        _pump(2)
        self.assertEqual(view.combo_goal.currentData(), "weight_loss")
        idx_maint = view.combo_goal.findData("maintenance")
        view.combo_goal.setCurrentIndex(idx_maint)
        _pump(2)
        dark_tok = get_studio_tokens(ThemeManager.PALETTES["crimson_fury"])
        self.assertIn(str(dark_tok["rose"]).lower(), view.goal_buttons["maintenance"].styleSheet().lower())

        # 4. MealPillTabBar switching, amber note dot, collapsible note box
        self.assertEqual(len(view.meal_pill_bar._pills), 6)
        view.meal_pill_bar.meal_selected.emit("breakfast")
        _pump(2)
        self.assertEqual(view._active_meal_key, "breakfast")
        self.assertFalse(view._meal_note_wrap.isVisible())
        view.btn_meal_note_toggle.click()
        _pump(2)
        self.assertTrue(view._meal_note_wrap.isVisible())
        view.txt_meal_note.setPlainText("یادداشت صبحانه تست")
        _pump(3)
        self.assertTrue(view.meal_pill_bar._pills["breakfast"]._note_dot.isVisible())
        self.assertFalse(view.meal_pill_bar._pills["lunch"]._note_dot.isVisible())
        # Switching to lunch hides note wrap (per-meal open state)
        view.meal_pill_bar.meal_selected.emit("lunch")
        _pump(2)
        self.assertFalse(view._meal_note_wrap.isVisible())
        # Switching back to breakfast restores open note box & text
        view.meal_pill_bar.meal_selected.emit("breakfast")
        _pump(2)
        self.assertTrue(view._meal_note_wrap.isVisible())
        self.assertEqual(view.txt_meal_note.toPlainText(), "یادداشت صبحانه تست")

        # 5. NutritionTableHeader 1:1 column alignment with NutritionFoodRowCard (mapped to _day_page)
        view._on_rail_add_single(self.foods[0])
        _pump(4)
        self.assertEqual(len(view._active_row_cards), 1)
        rc = view._active_row_cards[0]
        hl = view.table_header.layout()
        rl = rc.layout()
        self.assertEqual(hl.count(), rl.count())
        for i in range(hl.count()):
            hw = hl.itemAt(i).widget()
            rw = rl.itemAt(i).widget()
            if hw is not None and rw is not None:
                hx = hw.mapTo(view._day_page, QPoint(0, 0)).x()
                rx = rw.mapTo(view._day_page, QPoint(0, 0)).x()
                self.assertEqual(hw.width(), rw.width(), f"col {i} width mismatch")
                self.assertEqual(hx, rx, f"col {i} x mismatch")

        # 6. Option B meal breakdown card live update via set_meal_breakdown + live switcher % update
        self.assertEqual(view.rings_card._lbl_mb_title.text(), "تفکیک کالری وعده‌های امروز")
        view.rings_card.set_meal_breakdown({"breakfast": 420.0, "lunch": 680.0, "dinner": 500.0})
        _pump(2)
        self.assertIn("420", view.rings_card._mb_rows["breakfast"]["kcal"].text())
        self.assertIn("680", view.rings_card._mb_rows["lunch"]["kcal"].text())
        self.assertIn("1,600", view.rings_card._lbl_mb_total.text())
        view.set_selected_member(42)
        _pump(3)
        self.assertGreater(view.food_rail.rail_switcher._kcal_pct, 0)

        # Live theme switch to Light keeps switcher/goal pills/meal pills/macro pill clean
        light_tok = get_studio_tokens(ThemeManager.PALETTES["olympic_white"])
        view.apply_theme(light_tok)
        _pump(2)
        self.assertIn(str(light_tok["accent"]).lower(), view.goal_buttons["maintenance"].styleSheet().lower())
        self.assertIn(str(light_tok["accent"]).lower(), view.meal_pill_bar._pills["breakfast"]._lbl_name.styleSheet().lower())

        # 7. Full "کربوهیدرات" labels, compact no-scroll height, renamed headers & hidden redundant counts
        self.assertEqual(view.rings_card._mini_widgets["carbs"]["title"].text(), "کربوهیدرات")
        self.assertEqual(view.rings_card._factor_labels["carbs"].text(), "کربوهیدرات")
        hdr_texts = [lbl.text() for lbl in view.table_header._labels]
        self.assertIn("کربوهیدرات", hdr_texts)
        self.assertNotIn("کرب", hdr_texts)
        self.assertIn("تحلیل کالری و ماکروها", view.rings_card._lbl_title.text())
        self.assertEqual(view.food_rail._lbl_bank_title.text(), "انتخاب سریع مواد غذایی")
        self.assertTrue(view.food_rail._lbl_total_count.isHidden())
        self.assertLessEqual(view.rings_card.sizeHint().height(), 525)

        # Workout rail hides redundant sub-header title/count
        from nemov.views.components.workout_studio_widgets import QuickExerciseLibraryRail
        w_rail = QuickExerciseLibraryRail()
        self.assertTrue(w_rail._lbl_lib_title.isHidden())
        self.assertTrue(w_rail._lbl_lib_count.isHidden())
        _cleanup_widget(w_rail)
        self.assertIn(
            "qframe#collapsed_macro_summary_pill{background:transparent;border:none;}",
            view.header_card.styleSheet().lower().replace(" ", "").replace("\n", ""),
        )

    def test_opt2_header_default_breakfast_and_dnd_reordering(self):
        from PyQt6.QtCore import QMimeData, QPointF
        from PyQt6.QtGui import QDropEvent
        from nemov.views.components.nutrition_studio_widgets import (
            MIME_NUTR_FOOD_ROW,
            MIME_NUTR_MEAL,
        )

        view = self._create_editor()
        view.resize(1440, 900)
        _pump(4)

        # 1. Default active meal is "breakfast" ("صبحانه") on init and after reset_form()
        self.assertEqual(view._active_meal_key, "breakfast")
        self.assertEqual(view.meal_pill_bar.current_meal_key, "breakfast")
        self.assertIn("صبحانه", view.food_rail._lbl_active_meal.text())

        view._on_meal_activated("dinner")
        self.assertEqual(view._active_meal_key, "dinner")
        view.reset_form(clear_draft=False)
        _pump(3)
        self.assertEqual(view._active_meal_key, "breakfast")
        self.assertEqual(view.meal_pill_bar.current_meal_key, "breakfast")
        self.assertIn("صبحانه", view.food_rail._lbl_active_meal.text())

        # 2. Option 2: undo_redo_rocker in header_card Row 2 at height 26, zero overlap at 1440 & 1366
        self.assertIs(view.undo_redo_rocker.parent(), view.header_card)
        self.assertEqual(view.undo_redo_rocker.height(), 26)
        self.assertTrue(view.undo_redo_rocker.isVisible())
        self.assertTrue(view.collapsed_macro_pill.isVisible())
        for w, h in ((1440, 900), (1366, 768)):
            view.resize(w, h)
            _pump(4)
            r_rocker = view.undo_redo_rocker.geometry()
            r_macro = view.collapsed_macro_pill.geometry()
            r_health = view.health_header.geometry()
            self.assertFalse(r_rocker.intersects(r_macro), f"rocker overlaps macro pill at {w}x{h}")
            self.assertFalse(r_rocker.intersects(r_health), f"rocker overlaps health header at {w}x{h}")
            self.assertGreaterEqual(r_rocker.x(), 0, f"rocker clipped left at {w}x{h}")
            self.assertLessEqual(r_rocker.right(), view.header_card.width(), f"rocker clipped right at {w}x{h}")
            # In RTL, undo_redo_rocker sits to the far left of collapsed_macro_pill
            self.assertLess(r_rocker.x(), r_macro.x(), f"rocker should be left of macro pills at {w}x{h}")

        # 3. Food row drag-and-drop reordering (0->last, last->0, same-index & invalid no-op, Undo/Redo)
        view._on_meal_activated("breakfast")
        for f in self.foods[:3]:
            view._on_rail_add_single(f)
        _pump(3)
        ids_orig = [it["food_id"] for it in view._days_data[0]["meals"]["breakfast"]["items"]]
        self.assertEqual(len(ids_orig), 3)

        # Simulate QDropEvent on row 2 dropping MIME_NUTR_FOOD_ROW = "0"
        md_row = QMimeData()
        md_row.setData(MIME_NUTR_FOOD_ROW, b"0")
        ev_row = QDropEvent(
            QPointF(10, 10),
            Qt.DropAction.MoveAction,
            md_row,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        view._active_row_cards[2].dropEvent(ev_row)
        _pump(2)
        ids_after_0_to_2 = [it["food_id"] for it in view._days_data[0]["meals"]["breakfast"]["items"]]
        self.assertEqual(ids_after_0_to_2, [ids_orig[1], ids_orig[2], ids_orig[0]])

        # Undo restores original order; redo reapplies
        view.undo()
        _pump(2)
        self.assertEqual([it["food_id"] for it in view._days_data[0]["meals"]["breakfast"]["items"]], ids_orig)
        view.redo()
        _pump(2)
        self.assertEqual([it["food_id"] for it in view._days_data[0]["meals"]["breakfast"]["items"]], ids_after_0_to_2)

        # last->0
        view._on_meal_item_moved("breakfast", 2, 0)
        _pump(2)
        self.assertEqual([it["food_id"] for it in view._days_data[0]["meals"]["breakfast"]["items"]], ids_orig)

        # Same-index & invalid-index no-ops
        undo_len = len(view._undo_stack)
        view._on_meal_item_moved("breakfast", 1, 1)
        view._on_meal_item_moved("breakfast", -1, 2)
        view._on_meal_item_moved("breakfast", 0, 99)
        self.assertEqual(len(view._undo_stack), undo_len)

        # 4. MealPillTabBar drag-move & Ctrl+drag copy in Single-Day view + Undo/Redo
        md_meal = QMimeData()
        md_meal.setData(MIME_NUTR_MEAL, b"breakfast")
        ev_move = QDropEvent(
            QPointF(10, 10),
            Qt.DropAction.MoveAction,
            md_meal,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        view.meal_pill_bar._pills["dinner"].dropEvent(ev_move)
        _pump(2)
        self.assertEqual(len(view._days_data[0]["meals"]["breakfast"]["items"]), 0)
        self.assertEqual(len(view._days_data[0]["meals"]["dinner"]["items"]), 3)
        self.assertEqual(view._active_meal_key, "dinner")

        # Undo restores breakfast
        view.undo()
        _pump(2)
        self.assertEqual(len(view._days_data[0]["meals"]["breakfast"]["items"]), 3)
        self.assertEqual(len(view._days_data[0]["meals"]["dinner"]["items"]), 0)

        # Ctrl+drop copies meal without emptying source
        md_meal_c = QMimeData()
        md_meal_c.setData(MIME_NUTR_MEAL, b"breakfast")
        ev_copy = QDropEvent(
            QPointF(10, 10),
            Qt.DropAction.CopyAction,
            md_meal_c,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.ControlModifier,
        )
        view.meal_pill_bar._pills["lunch"].dropEvent(ev_copy)
        _pump(2)
        self.assertEqual(len(view._days_data[0]["meals"]["breakfast"]["items"]), 3)
        self.assertEqual(len(view._days_data[0]["meals"]["lunch"]["items"]), 3)

        # 5. Day tab reordering preserves day names and moves contents
        day0_name = view._days_data[0]["name"]
        day2_name = view._days_data[2]["name"]
        view._on_day_moved(0, 2)
        _pump(2)
        self.assertEqual(view._days_data[0]["name"], day0_name)
        self.assertEqual(view._days_data[2]["name"], day2_name)
        self.assertEqual(len(view._days_data[2]["meals"]["breakfast"]["items"]), 3)
        self.assertEqual(len(view._days_data[0]["meals"]["breakfast"]["items"]), 0)



if __name__ == "__main__":
    unittest.main()
