"""Unit tests for curated Nemov v2 exercise catalog, JSON assets, and DB migration."""

from __future__ import annotations

import contextlib
import json
import os
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine, text
from sqlalchemy.orm import scoped_session, sessionmaker

ROOT_DIR = Path(__file__).resolve().parent.parent
CATALOG_PATH = ROOT_DIR / "resources" / "data" / "exercises_catalog_v2.json"
CORRECTIVE_PATH = ROOT_DIR / "resources" / "data" / "corrective_exercises.json"
TITLES_PATH = ROOT_DIR / "nemov_cloud_server" / "runflare_app" / "assets" / "exercise_titles.json"

EXPECTED_VERSION = "2026.12.31-nemov-v2.1"
EXPECTED_MUSCLES = {
    "chest",
    "back",
    "traps",
    "shoulders",
    "biceps",
    "triceps",
    "forearms",
    "abs",
    "glutes",
    "legs_front",
    "legs_back",
    "legs",
    "calves",
    "neck",
    "cardio",
    "stretch",
}
EXPECTED_EQUIPMENT = {
    "barbell",
    "dumbbell",
    "machine",
    "cable",
    "bodyweight",
    "band",
    "plate",
    "kettlebell",
}


class TestCatalogV2Assets(unittest.TestCase):
    """Validates bundled catalog JSONs and Runflare exercise_titles.json."""

    def test_exercises_catalog_v2_json_is_clean_and_complete(self):
        raw = CATALOG_PATH.read_text(encoding="utf-8")
        self.assertNotIn("fitamin", raw.lower())
        self.assertNotIn("pulse", raw.lower())

        data = json.loads(raw)
        self.assertEqual(data["catalog_version"], EXPECTED_VERSION)
        self.assertEqual(data["main_count"], 971)
        self.assertEqual(data["corrective_count"], 157)
        self.assertEqual(data["total_exercises"], 1128)
        self.assertEqual(len(data["exercises"]), 971)
        self.assertEqual(len(data["corrective_exercises"]), 157)

        seen_names: set[str] = set()
        seen_muscles: set[str] = set()
        seen_equips: set[str] = set()

        for item in data["exercises"]:
            self.assertFalse(item["is_corrective"])
            self.assertRegex(item["filename"], r"^exercise_nemov_\d{4}\.mp4$")
            expected_url = f"https://storage.nemovapp.ir/video/{item['filename']}"
            self.assertEqual(item["video_url"], expected_url)
            self.assertEqual(item["video_cloud_url"], expected_url)
            self.assertIn(item["primary_muscle"], EXPECTED_MUSCLES)
            self.assertIn(item["equipment"], EXPECTED_EQUIPMENT)
            self.assertLessEqual(len(item["name_fa"]), 100)
            self.assertLessEqual(len(item["name_en"]), 100)
            self.assertLessEqual(len(item["secondary_muscles"]), 100)
            self.assertNotIn(item["name_fa"], seen_names)
            seen_names.add(item["name_fa"])
            seen_muscles.add(item["primary_muscle"])
            seen_equips.add(item["equipment"])

        self.assertEqual(seen_muscles, EXPECTED_MUSCLES)
        self.assertEqual(seen_equips, EXPECTED_EQUIPMENT)

        for item in data["corrective_exercises"]:
            self.assertTrue(item["is_corrective"])
            self.assertRegex(item["filename"], r"^exercise_corrective_\d+\.mp4$")
            expected_url = f"https://storage.nemovapp.ir/video/{item['filename']}"
            self.assertEqual(item["video_url"], expected_url)
            self.assertEqual(item["video_cloud_url"], expected_url)
            self.assertNotIn(item["name_fa"], seen_names)
            seen_names.add(item["name_fa"])

        self.assertEqual(len(seen_names), 1128)

    def test_corrective_exercises_json_zero_fitamin_or_pulse(self):
        raw = CORRECTIVE_PATH.read_text(encoding="utf-8")
        self.assertNotIn("fitamin", raw.lower())
        self.assertNotIn("pulse", raw.lower())

        items = json.loads(raw)
        self.assertEqual(len(items), 157)
        for item in items:
            self.assertRegex(
                item["video_cloud_url"],
                r"^https://storage\.nemovapp\.ir/video/exercise_corrective_\d+\.mp4$",
            )
            self.assertEqual(item["video_url"], item["video_cloud_url"])
            self.assertEqual(item["thumbnail_filename"], "")

        row_28 = [x for x in items if x["name_fa"] == "داخل ران با دمبل"]
        self.assertEqual(len(row_28), 1)
        self.assertTrue(row_28[0]["video_cloud_url"].endswith("/exercise_corrective_0028.mp4"))

    def test_runflare_exercise_titles_json_exact_1128_stems(self):
        raw = TITLES_PATH.read_text(encoding="utf-8")
        self.assertNotIn("fitamin", raw.lower())
        self.assertNotIn("pulse", raw.lower())

        titles = json.loads(raw)
        self.assertEqual(len(titles), 1128)

        nemov_keys = [k for k in titles if re.match(r"^exercise_nemov_\d{4}$", k)]
        corr_keys = [k for k in titles if re.match(r"^exercise_corrective_\d+$", k)]
        self.assertEqual(len(nemov_keys), 971)
        self.assertEqual(len(corr_keys), 157)

        catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
        for item in catalog["exercises"] + catalog["corrective_exercises"]:
            stem = item["filename"].rsplit(".", 1)[0]
            self.assertEqual(titles[stem], item["name_fa"])

        # Verify renderer lookup works seamlessly
        import sys

        rf_dir = str(ROOT_DIR / "nemov_cloud_server" / "runflare_app")
        added = rf_dir not in sys.path
        if added:
            sys.path.insert(0, rf_dir)
        try:
            from templates_renderer import resolve_exercise_title

            self.assertEqual(
                resolve_exercise_title("exercise_nemov_0001.mp4"),
                titles["exercise_nemov_0001"],
            )
            self.assertEqual(
                resolve_exercise_title("exercise_corrective_0028.mp4"),
                "داخل ران با دمبل",
            )
        finally:
            if added:
                sys.path.remove(rf_dir)


class TestExerciseCatalogV2Migration(unittest.TestCase):
    """Tests idempotent migration, FK/custom preservation, edge cases, and WorkoutService filters."""

    def _make_temp_db(self) -> tuple[tempfile.TemporaryDirectory[str], Path, object, object]:
        tmp = tempfile.TemporaryDirectory()
        db_path = Path(tmp.name) / "test_nemov.db"
        engine = create_engine(f"sqlite:///{db_path}", echo=False, connect_args={"check_same_thread": False})
        sf = scoped_session(sessionmaker(autocommit=False, autoflush=False, bind=engine, expire_on_commit=False))
        return tmp, db_path, engine, sf

    def _cleanup(self, tmp: tempfile.TemporaryDirectory[str], engine: object, sf: object) -> None:
        sf.remove()
        engine.dispose()
        tmp.cleanup()

    def test_migration_from_legacy_fitamin_pulse_db_and_idempotency(self):
        from nemov.database.exercise_catalog_sync import sync_exercise_catalog_v2
        from nemov.models.database_models import Base, Exercise, SystemSetting

        catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
        corr_0 = catalog["corrective_exercises"][0]
        corr_0_token = re.search(r"(\d+)\.mp4$", corr_0["filename"]).group(1)
        exact_match_nemov = catalog["exercises"][0]

        tmp, db_path, engine, sf = self._make_temp_db()
        try:
            Base.metadata.create_all(bind=engine)
            sess = sf()
            try:
                # 1. Corrective row matching Pulse numeric token
                c_pulse = Exercise(
                    id=24,
                    name_fa=corr_0["name_fa"],
                    primary_muscle=corr_0["primary_muscle"],
                    equipment=corr_0["equipment"],
                    media_type="video",
                    media_path=f"C:\\old\\exercise_pulse_{corr_0_token}.mp4",
                    thumbnail_path=f"C:\\old\\thumb_pulse_{corr_0_token}.jpg",
                    video_url=f"https://storage.nemovapp.ir/video/exercise_pulse_{corr_0_token}.mp4",
                    video_cloud_url=f"https://storage.nemovapp.ir/video/exercise_pulse_{corr_0_token}.mp4",
                    is_corrective=True,
                    is_custom=False,
                )
                # 2. Corrective row id=28 matching by name (non-pulse legacy filename + stale YaldaGym paths)
                c_28 = Exercise(
                    id=28,
                    name_fa="داخل ران با دمبل",
                    primary_muscle="legs",
                    equipment="dumbbell",
                    media_type="video",
                    media_path=r"C:\Users\user\AppData\Local\Programs\YaldaGym\data\uploads\exercise-media\exercise_video_1789397803_79ab1b.mp4",
                    thumbnail_path=r"C:\Users\user\AppData\Local\Programs\YaldaGym\data\uploads\exercise-media\thumb_exercise_video_1789397803_79ab1b.jpg",
                    video_url="https://storage.nemovapp.ir/video/exercise_video_1789397803_79ab1b.mp4",
                    video_cloud_url="https://storage.nemovapp.ir/video/exercise_video_1789397803_79ab1b.mp4",
                    is_corrective=True,
                    is_custom=False,
                )
                # 3. Duplicate is_corrective=1 Fitamin row with SAME name_fa (must be DELETED)
                c_fitamin_dup = Exercise(
                    id=183,
                    name_fa=corr_0["name_fa"],
                    primary_muscle=corr_0["primary_muscle"],
                    equipment="bodyweight",
                    media_type="video",
                    video_url="https://fitamin.ir/mag/dup.mp4",
                    video_cloud_url="https://storage.nemovapp.ir/video/exercise_fitamin_0026_703d11f5.mp4",
                    is_corrective=True,
                    is_custom=False,
                )
                # 4. Fitamin main row matching exact norm FA (including Arabic yeh/kaf)
                f_exact = Exercise(
                    id=501,
                    name_fa=exact_match_nemov["name_fa"].replace("ی", "ي"),
                    primary_muscle="chest",
                    equipment="dumbbell",
                    media_type="video",
                    video_url="https://fitamin.ir/mag/exact.mp4",
                    video_cloud_url="https://storage.nemovapp.ir/video/exercise_fitamin_0001_aaaa1111.mp4",
                    is_corrective=False,
                    is_custom=False,
                )
                # 5. Legacy edited Fitamin filename with non-matching name (muscle fallback)
                f_edited = Exercise(
                    id=502,
                    name_fa="اسکوات قدیمی خاص",
                    primary_muscle="legs_front",
                    equipment="barbell",
                    media_type="video",
                    video_url="https://storage.nemovapp.ir/video/اسکوات_با_هالتر_edited.mp4",
                    video_cloud_url="https://storage.nemovapp.ir/video/اسکوات_با_هالتر_edited.mp4",
                    is_corrective=False,
                    is_custom=False,
                )
                # 6. Legacy 20240812_120607 Fitamin row with pre-existing custom_exercise_name on workout
                f_2024 = Exercise(
                    id=503,
                    name_fa="حرکت قدیمی",
                    primary_muscle="arms",
                    equipment="dumbbell",
                    media_type="video",
                    video_url="https://storage.nemovapp.ir/video/20240812_120607.mp4",
                    video_cloud_url="https://storage.nemovapp.ir/video/20240812_120607.mp4",
                    is_corrective=False,
                    is_custom=False,
                )
                # 7. Coach custom exercise (MUST be preserved untouched!)
                custom_ex = Exercise(
                    id=9001,
                    name_fa="حرکت اختصاصی مربی",
                    primary_muscle="chest",
                    equipment="cable",
                    media_type="video",
                    video_url="https://storage.nemovapp.ir/video/custom_coach_clip.mp4",
                    video_cloud_url="https://storage.nemovapp.ir/video/custom_coach_clip.mp4",
                    is_corrective=False,
                    is_custom=True,
                )
                # 8. Coach custom exercise whose URL happens to mention fitamin (still protected by is_custom=1)
                custom_fit = Exercise(
                    id=9002,
                    name_fa="حرکت اختصاصی با لینک قدیمی",
                    primary_muscle="back",
                    equipment="barbell",
                    media_type="video",
                    video_url="https://fitamin.ir/custom-keep.mp4",
                    video_cloud_url="https://fitamin.ir/custom-keep.mp4",
                    is_corrective=False,
                    is_custom=True,
                )
                sess.add_all([c_pulse, c_28, c_fitamin_dup, f_exact, f_edited, f_2024, custom_ex, custom_fit])
                sess.flush()

                # Seed minimal workout_exercises rows
                sess.execute(
                    text(
                        "INSERT INTO workout_exercises (id, day_id, exercise_id, custom_exercise_name, sets, reps, order_index) "
                        "VALUES "
                        "(1, 1, 24, NULL, 3, '12', 1), "
                        "(2, 1, 501, NULL, 3, '10', 2), "
                        "(3, 1, 502, '', 4, '8', 3), "
                        "(4, 1, 503, 'نام دلخواه مربی', 3, '15', 4), "
                        "(5, 1, 9001, NULL, 3, '12', 5)"
                    )
                )
                sess.commit()
            finally:
                sess.close()

            res = sync_exercise_catalog_v2(engine, sf, catalog_path=CATALOG_PATH)
            self.assertFalse(res["skipped"])
            self.assertEqual(res["updated_corrective"], 2)
            self.assertEqual(res["inserted_corrective"], 155)
            self.assertEqual(res["inserted_nemov"], 971)
            self.assertEqual(res["repointed_workouts"], 3)
            self.assertEqual(res["deleted_legacy"], 4)  # ids 183, 501, 502, 503

            # Immediate idempotency check
            res2 = sync_exercise_catalog_v2(engine, sf, catalog_path=CATALOG_PATH)
            self.assertTrue(res2["skipped"])
            self.assertEqual(res2["reason"], "already_synced")

            # Verify DB state via raw SQLite
            with contextlib.closing(sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)) as con:
                cur = con.cursor()
                total = cur.execute("SELECT COUNT(*) FROM exercises").fetchone()[0]
                self.assertEqual(total, 1130)  # 971 + 157 + 2 custom

                # Corrective IDs 24 and 28 preserved & dead pulse paths cleared
                r24 = cur.execute(
                    "SELECT video_url, video_cloud_url, media_path, thumbnail_path, is_corrective FROM exercises WHERE id=24"
                ).fetchone()
                self.assertEqual(r24[0], corr_0["video_cloud_url"])
                self.assertEqual(r24[1], corr_0["video_cloud_url"])
                self.assertEqual(r24[2], "")
                self.assertEqual(r24[3], "")
                self.assertEqual(r24[4], 1)

                r28 = cur.execute("SELECT video_cloud_url, media_path, thumbnail_path FROM exercises WHERE id=28").fetchone()
                self.assertTrue(r28[0].endswith("/exercise_corrective_0028.mp4"))
                self.assertEqual(r28[1], "")
                self.assertEqual(r28[2], "")

                # Duplicate Fitamin corrective row deleted
                self.assertIsNone(cur.execute("SELECT id FROM exercises WHERE id=183").fetchone())

                # Zero fitamin/pulse across ALL non-custom rows and ALL columns
                cols = [c[1] for c in cur.execute("PRAGMA table_info(exercises)").fetchall()]
                for col in cols:
                    cnt = cur.execute(
                        f"SELECT COUNT(*) FROM exercises "
                        f"WHERE COALESCE(is_custom, 0) = 0 "
                        f"AND (LOWER(COALESCE(CAST({col} AS TEXT), '')) LIKE '%fitamin%' "
                        f"OR LOWER(COALESCE(CAST({col} AS TEXT), '')) LIKE '%pulse%')"
                    ).fetchone()[0]
                    self.assertEqual(cnt, 0, f"Found fitamin/pulse remnant in column {col}")

                # Both custom rows preserved untouched
                self.assertIsNotNone(cur.execute("SELECT id FROM exercises WHERE id=9001").fetchone())
                self.assertIsNotNone(cur.execute("SELECT id FROM exercises WHERE id=9002").fetchone())

                # workout_exercises checks: 0 orphans, custom_exercise_name preserved
                we_rows = {
                    r[0]: (r[1], r[2])
                    for r in cur.execute("SELECT id, exercise_id, custom_exercise_name FROM workout_exercises").fetchall()
                }
                self.assertEqual(we_rows[1][0], 24)
                self.assertIsNone(we_rows[1][1])
                # Exact normalized Persian match (Arabic yeh -> Persian yeh)
                rep_501 = cur.execute("SELECT name_fa FROM exercises WHERE id=?", (we_rows[2][0],)).fetchone()[0]
                self.assertEqual(rep_501, exact_match_nemov["name_fa"])
                self.assertEqual(we_rows[2][1], exact_match_nemov["name_fa"].replace("ی", "ي"))
                # Muscle fallback (legs_front)
                rep_502 = cur.execute("SELECT primary_muscle FROM exercises WHERE id=?", (we_rows[3][0],)).fetchone()[0]
                self.assertEqual(rep_502, "legs_front")
                self.assertEqual(we_rows[3][1], "اسکوات قدیمی خاص")
                # Pre-existing custom_exercise_name NOT overwritten, 'arms' matches surviving corrective 'arms' or biceps/triceps/forearms
                rep_503 = cur.execute("SELECT primary_muscle FROM exercises WHERE id=?", (we_rows[4][0],)).fetchone()[0]
                self.assertIn(rep_503, {"arms", "biceps", "triceps", "forearms"})
                self.assertEqual(we_rows[4][1], "نام دلخواه مربی")
                # Custom workout row preserved
                self.assertEqual(we_rows[5][0], 9001)

                ver = cur.execute(
                    "SELECT value FROM system_settings WHERE key='exercise_catalog_version'"
                ).fetchone()[0]
                self.assertEqual(ver, EXPECTED_VERSION)

            # WorkoutService filter verification against isolated migrated DB
            from nemov.services import workout_service

            with patch.object(workout_service, "get_session", side_effect=lambda: sf()):
                all_ex = workout_service.WorkoutService.get_all_exercises(muscle_group="all")
                self.assertEqual(len(all_ex), 1130)
                corr_ex = workout_service.WorkoutService.get_all_exercises(muscle_group="corrective")
                self.assertEqual(len(corr_ex), 157)
                for m in EXPECTED_MUSCLES:
                    rows = workout_service.WorkoutService.get_all_exercises(muscle_group=m)
                    self.assertGreater(len(rows), 0, f"Empty muscle filter: {m}")
                for eq in EXPECTED_EQUIPMENT:
                    rows = workout_service.WorkoutService.get_all_exercises(equipment=eq)
                    self.assertGreater(len(rows), 0, f"Empty equipment filter: {eq}")
                sq_rows = workout_service.WorkoutService.get_all_exercises(search_query="اسکوات")
                self.assertGreater(len(sq_rows), 5)
        finally:
            self._cleanup(tmp, engine, sf)

    def test_fresh_empty_db_and_missing_guards_and_old_workout_schema(self):
        from nemov.database.exercise_catalog_sync import sync_exercise_catalog_v2
        from nemov.models.database_models import Base

        # 1. Missing exercises table -> clean no-op
        tmp_empty, _, eng_empty, sf_empty = self._make_temp_db()
        try:
            r = sync_exercise_catalog_v2(eng_empty, sf_empty, catalog_path=CATALOG_PATH)
            self.assertTrue(r["skipped"])
            self.assertEqual(r["reason"], "missing_exercises_table")
        finally:
            self._cleanup(tmp_empty, eng_empty, sf_empty)

        # 2. Fresh empty DB -> inserts all 1,128 rows; missing catalog file -> clean no-op
        tmp_fresh, db_fresh, eng_fresh, sf_fresh = self._make_temp_db()
        try:
            Base.metadata.create_all(bind=eng_fresh)
            r_miss = sync_exercise_catalog_v2(eng_fresh, sf_fresh, catalog_path=Path(tmp_fresh.name) / "nope.json")
            self.assertTrue(r_miss["skipped"])
            self.assertEqual(r_miss["reason"], "catalog_file_missing")

            r_ok = sync_exercise_catalog_v2(eng_fresh, sf_fresh, catalog_path=CATALOG_PATH)
            self.assertEqual(r_ok["inserted_nemov"], 971)
            self.assertEqual(r_ok["inserted_corrective"], 157)
            self.assertEqual(r_ok["deleted_legacy"], 0)

            con = sqlite3.connect(f"file:{db_fresh}?mode=ro", uri=True)
            cnt = con.execute("SELECT COUNT(*) FROM exercises").fetchone()[0]
            con.close()
            self.assertEqual(cnt, 1128)
        finally:
            self._cleanup(tmp_fresh, eng_fresh, sf_fresh)

        # 3. Legacy workout_exercises table lacking set_type column still repoints cleanly
        tmp_old, db_old, eng_old, sf_old = self._make_temp_db()
        try:
            with eng_old.connect() as conn:
                conn.execute(
                    text(
                        "CREATE TABLE exercises ("
                        "id INTEGER PRIMARY KEY AUTOINCREMENT, name_fa VARCHAR(100) NOT NULL, name_en VARCHAR(100), "
                        "primary_muscle VARCHAR(50) NOT NULL, secondary_muscles VARCHAR(100), equipment VARCHAR(50), "
                        "media_path VARCHAR(255), media_type VARCHAR(20), contraindications TEXT, description TEXT, "
                        "video_url VARCHAR(500), is_corrective BOOLEAN DEFAULT 0, thumbnail_path VARCHAR(500), "
                        "video_cloud_url VARCHAR(500), is_custom BOOLEAN DEFAULT 0, is_unlisted BOOLEAN DEFAULT 0, "
                        "updated_at DATETIME)"
                    )
                )
                conn.execute(
                    text(
                        "CREATE TABLE workout_exercises ("
                        "id INTEGER PRIMARY KEY AUTOINCREMENT, day_id INTEGER NOT NULL, exercise_id INTEGER NOT NULL, "
                        "custom_exercise_name VARCHAR(100))"
                    )
                )
                conn.execute(
                    text("CREATE TABLE system_settings (key VARCHAR(50) PRIMARY KEY, value VARCHAR(255))")
                )
                conn.execute(
                    text(
                        "INSERT INTO exercises (id, name_fa, primary_muscle, equipment, video_url, video_cloud_url, is_corrective, is_custom) "
                        "VALUES (1, 'حرکت فیتامین قدیمی', 'chest', 'barbell', 'https://fitamin.ir/old.mp4', 'https://fitamin.ir/old.mp4', 0, 0)"
                    )
                )
                conn.execute(
                    text("INSERT INTO workout_exercises (id, day_id, exercise_id, custom_exercise_name) VALUES (1, 1, 1, NULL)")
                )
                conn.commit()

            res_old = sync_exercise_catalog_v2(eng_old, sf_old, catalog_path=CATALOG_PATH)
            self.assertEqual(res_old["repointed_workouts"], 1)
            self.assertEqual(res_old["deleted_legacy"], 1)

            con = sqlite3.connect(f"file:{db_old}?mode=ro", uri=True)
            row = con.execute("SELECT exercise_id, custom_exercise_name FROM workout_exercises WHERE id=1").fetchone()
            surv = con.execute("SELECT id FROM exercises WHERE id=?", (row[0],)).fetchone()
            con.close()
            self.assertIsNotNone(surv)
            self.assertEqual(row[1], "حرکت فیتامین قدیمی")
        finally:
            self._cleanup(tmp_old, eng_old, sf_old)


if __name__ == "__main__":
    unittest.main()
