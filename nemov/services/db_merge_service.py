"""Smart deterministic SQLite database merge engine for Nemov multi-device offline conflicts."""

from dataclasses import dataclass, asdict
from pathlib import Path
import re
import sqlite3
from typing import Any, Iterable

from nemov.utils.jalali_date import format_shamsi

_PERSIAN_DIGIT_TRANS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


@dataclass
class MergeReport:
    """Summary of records merged from a remote database into the local snapshot."""

    added_users: int = 0
    added_members: int = 0
    updated_members: int = 0
    added_health_records: int = 0
    added_medical_docs: int = 0
    added_assessments: int = 0
    added_exercises: int = 0
    added_foods: int = 0
    added_workout_plans: int = 0
    added_workout_assignments: int = 0
    added_nutrition_plans: int = 0
    added_nutrition_assignments: int = 0
    added_tuition_payments: int = 0
    added_club_expenses: int = 0
    added_notifications: int = 0
    added_backup_records: int = 0

    @property
    def total_merged_records(self) -> int:
        return (
            self.added_users
            + self.added_members
            + self.updated_members
            + self.added_health_records
            + self.added_medical_docs
            + self.added_assessments
            + self.added_exercises
            + self.added_foods
            + self.added_workout_plans
            + self.added_workout_assignments
            + self.added_nutrition_plans
            + self.added_nutrition_assignments
            + self.added_tuition_payments
            + self.added_club_expenses
            + self.added_notifications
            + self.added_backup_records
        )

    @property
    def summary_fa(self) -> str:
        parts: list[str] = []
        if self.added_members:
            parts.append(f"{self.added_members} ورزشکار جدید")
        if self.updated_members:
            parts.append(f"{self.updated_members} ورزشکار به‌روزرسانی‌شده")
        if self.added_workout_plans or self.added_workout_assignments:
            parts.append(f"{self.added_workout_plans + self.added_workout_assignments} برنامه تمرینی")
        if self.added_nutrition_plans or self.added_nutrition_assignments:
            parts.append(f"{self.added_nutrition_plans + self.added_nutrition_assignments} برنامه غذایی")
        if self.added_tuition_payments or self.added_club_expenses:
            parts.append(f"{self.added_tuition_payments + self.added_club_expenses} سند مالی")
        if self.added_assessments or self.added_health_records or self.added_medical_docs:
            parts.append(f"{self.added_assessments + self.added_health_records + self.added_medical_docs} پرونده و ارزیابی")
        if self.added_exercises or self.added_foods:
            parts.append(f"{self.added_exercises + self.added_foods} حرکت/غذا")
        if not parts:
            return "هیچ رکورد متعارض جدیدی وجود نداشت؛ داده‌ها یکدست شدند."
        return "ادغام هوشمند انجام شد: " + "، ".join(parts)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["total_merged_records"] = self.total_merged_records
        d["summary_fa"] = self.summary_fa
        return d


def _norm(val: Any) -> str:
    if val is None:
        return ""
    return " ".join(str(val).strip().split())


def _clean_digits(val: Any) -> str:
    if val is None:
        return ""
    s = str(val).translate(_PERSIAN_DIGIT_TRANS)
    return re.sub(r"\D", "", s)


def _sqlite_backup_file(src_path: Path, dst_path: Path) -> None:
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    if dst_path.exists():
        dst_path.unlink()
    src_conn = sqlite3.connect(str(src_path), timeout=5.0)
    dst_conn = sqlite3.connect(str(dst_path), timeout=5.0)
    try:
        src_conn.backup(dst_conn)
        dst_conn.commit()
    finally:
        dst_conn.close()
        src_conn.close()


def _get_tables(conn: sqlite3.Connection) -> set[str]:
    cur = conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    return {str(r[0]) for r in cur.fetchall()}


def _get_columns(conn: sqlite3.Connection, table: str) -> list[str]:
    cur = conn.execute(f'PRAGMA table_info("{table}")')
    return [str(r[1]) for r in cur.fetchall()]


def _common_non_pk_cols(dst_conn: sqlite3.Connection, src_conn: sqlite3.Connection, table: str, pk: str = "id") -> list[str]:
    dst_cols = _get_columns(dst_conn, table)
    src_cols = set(_get_columns(src_conn, table))
    return [c for c in dst_cols if c != pk and c in src_cols]


def _insert_row(conn: sqlite3.Connection, table: str, cols: list[str], values: Iterable[Any]) -> int:
    cols_sql = ", ".join(f'"{c}"' for c in cols)
    ph_sql = ", ".join("?" for _ in cols)
    cur = conn.execute(f'INSERT INTO "{table}" ({cols_sql}) VALUES ({ph_sql})', tuple(values))
    return int(cur.lastrowid)


def _build_values(row: sqlite3.Row, cols: list[str], overrides: dict[str, Any] | None = None) -> list[Any]:
    ovr = overrides or {}
    row_keys = set(row.keys())
    return [ovr[c] if c in ovr else (row[c] if c in row_keys else None) for c in cols]


def _is_empty(val: Any) -> bool:
    if val is None:
        return True
    if isinstance(val, str):
        return val.strip() == ""
    return False


def _merge_users(dst: sqlite3.Connection, src: sqlite3.Connection, report: MergeReport) -> dict[int, int]:
    cols = _common_non_pk_cols(dst, src, "users")
    dst_by_user: dict[str, int] = {}
    for r in dst.execute("SELECT id, username FROM users").fetchall():
        key = _norm(r["username"]).lower()
        if key:
            dst_by_user[key] = int(r["id"])

    user_map: dict[int, int] = {}
    for sr in src.execute("SELECT * FROM users").fetchall():
        rid = int(sr["id"])
        uname = _norm(sr["username"]).lower()
        if uname and uname in dst_by_user:
            user_map[rid] = dst_by_user[uname]
            continue
        vals = _build_values(sr, cols)
        new_id = _insert_row(dst, "users", cols, vals)
        user_map[rid] = new_id
        if uname:
            dst_by_user[uname] = new_id
        report.added_users += 1
    return user_map


def _merge_members(
    dst: sqlite3.Connection,
    src: sqlite3.Connection,
    user_map: dict[int, int],
    report: MergeReport,
) -> dict[int, int]:
    cols = _common_non_pk_cols(dst, src, "members")
    dst_rows = [dict(r) for r in dst.execute("SELECT * FROM members").fetchall()]

    exact_idx: dict[tuple[str, str, str], dict[str, Any]] = {}
    phone_buckets: dict[str, list[dict[str, Any]]] = {}
    for dr in dst_rows:
        cp = _clean_digits(dr.get("phone"))
        fn = _norm(dr.get("first_name")).lower()
        ln = _norm(dr.get("last_name")).lower()
        exact_idx[(cp, fn, ln)] = dr
        if cp:
            phone_buckets.setdefault(cp, []).append(dr)

    member_map: dict[int, int] = {}
    fill_fields = (
        "gender",
        "job",
        "birth_date_shamsi",
        "height_cm",
        "initial_weight_kg",
        "activity_level",
        "photo_path",
        "registration_date_shamsi",
        "insurance_date_shamsi",
        "tuition_fee",
        "export_folder_path",
    )

    for sr in src.execute("SELECT * FROM members").fetchall():
        rid = int(sr["id"])
        cp = _clean_digits(sr["phone"])
        fn = _norm(sr["first_name"]).lower()
        ln = _norm(sr["last_name"]).lower()
        match = exact_idx.get((cp, fn, ln))
        if match is None and cp and not fn and not ln and len(phone_buckets.get(cp, [])) == 1:
            match = phone_buckets[cp][0]

        if match is not None:
            dst_id = int(match["id"])
            member_map[rid] = dst_id
            updates: dict[str, Any] = {}
            sr_keys = set(sr.keys())
            for f in fill_fields:
                if f in cols and f in sr_keys and _is_empty(match.get(f)) and not _is_empty(sr[f]):
                    updates[f] = sr[f]

            rem_exp = format_shamsi(_norm(sr["membership_expire_shamsi"])) if "membership_expire_shamsi" in sr_keys else ""
            dst_exp = format_shamsi(_norm(match.get("membership_expire_shamsi")))
            if rem_exp and (not dst_exp or rem_exp > dst_exp):
                updates["membership_expire_shamsi"] = rem_exp
                if "membership_start_shamsi" in cols and not _is_empty(sr["membership_start_shamsi"]):
                    updates["membership_start_shamsi"] = sr["membership_start_shamsi"]
                if "membership_type" in cols and not _is_empty(sr["membership_type"]):
                    updates["membership_type"] = sr["membership_type"]
                if "status" in cols and not _is_empty(sr["status"]):
                    updates["status"] = sr["status"]

            if "notes" in cols and "notes" in sr_keys and not _is_empty(sr["notes"]):
                d_note = _norm(match.get("notes"))
                s_note = _norm(sr["notes"])
                if not d_note:
                    updates["notes"] = sr["notes"]
                elif s_note not in d_note:
                    updates["notes"] = f"{match.get('notes', '').rstrip()}\n{sr['notes']}".strip()

            if updates:
                set_sql = ", ".join(f'"{k}" = ?' for k in updates)
                dst.execute(f'UPDATE members SET {set_sql} WHERE id = ?', (*updates.values(), dst_id))
                match.update(updates)
                report.updated_members += 1
            continue

        remapped_uid = user_map.get(int(sr["user_id"])) if sr["user_id"] is not None else None
        vals = _build_values(sr, cols, overrides={"user_id": remapped_uid} if "user_id" in cols else None)
        new_id = _insert_row(dst, "members", cols, vals)
        member_map[rid] = new_id
        new_dict = dict(sr)
        new_dict["id"] = new_id
        if "user_id" in cols:
            new_dict["user_id"] = remapped_uid
        exact_idx[(cp, fn, ln)] = new_dict
        if cp:
            phone_buckets.setdefault(cp, []).append(new_dict)
        report.added_members += 1

    return member_map


def _merge_health_records(
    dst: sqlite3.Connection,
    src: sqlite3.Connection,
    member_map: dict[int, int],
    report: MergeReport,
) -> None:
    cols = _common_non_pk_cols(dst, src, "health_records")
    existing = {int(r["member_id"]): dict(r) for r in dst.execute("SELECT * FROM health_records").fetchall()}
    bool_cols = ("has_hypertension", "has_diabetes", "has_heart_issue", "has_allergy", "has_medication_restriction")

    for sr in src.execute("SELECT * FROM health_records").fetchall():
        dst_mid = member_map.get(int(sr["member_id"]))
        if not dst_mid:
            continue
        cur_row = existing.get(dst_mid)
        if cur_row is None:
            vals = _build_values(sr, cols, overrides={"member_id": dst_mid})
            _insert_row(dst, "health_records", cols, vals)
            new_d = dict(sr)
            new_d["member_id"] = dst_mid
            existing[dst_mid] = new_d
            report.added_health_records += 1
            continue

        sr_keys = set(sr.keys())
        rem_ts = str(sr["updated_at"] or "") if "updated_at" in sr_keys else ""
        dst_ts = str(cur_row.get("updated_at") or "")
        rem_is_newer = bool(rem_ts and (not dst_ts or rem_ts > dst_ts))
        updates: dict[str, Any] = {}
        for c in cols:
            if c in ("member_id", "updated_at"):
                continue
            val = sr[c] if c in sr_keys else None
            if c == "medical_conditions_json":
                from nemov.utils.medical_conditions import merge_conditions_json
                merged_json = merge_conditions_json(cur_row.get(c), val, rem_is_newer)
                if merged_json != cur_row.get(c):
                    updates[c] = merged_json
            elif c in bool_cols:
                if rem_is_newer and val is not None:
                    if bool(val) != bool(cur_row.get(c)):
                        updates[c] = val
                elif bool(val) and not bool(cur_row.get(c)):
                    updates[c] = val
            else:
                if rem_is_newer and not _is_empty(val):
                    if val != cur_row.get(c):
                        updates[c] = val
                elif _is_empty(cur_row.get(c)) and not _is_empty(val):
                    updates[c] = val
        if updates:
            if "updated_at" in cols and rem_is_newer:
                updates["updated_at"] = sr["updated_at"]
            set_sql = ", ".join(f'"{k}" = ?' for k in updates)
            dst.execute(f'UPDATE health_records SET {set_sql} WHERE member_id = ?', (*updates.values(), dst_mid))
            cur_row.update(updates)


def _merge_medical_documents(
    dst: sqlite3.Connection,
    src: sqlite3.Connection,
    member_map: dict[int, int],
    report: MergeReport,
) -> None:
    cols = _common_non_pk_cols(dst, src, "medical_documents")
    seen = {
        (int(r["member_id"]), _norm(r["title"]), _norm(r["created_at_shamsi"]), _norm(r["file_path"]))
        for r in dst.execute("SELECT member_id, title, created_at_shamsi, file_path FROM medical_documents").fetchall()
    }
    for sr in src.execute("SELECT * FROM medical_documents").fetchall():
        dst_mid = member_map.get(int(sr["member_id"]))
        if not dst_mid:
            continue
        key = (dst_mid, _norm(sr["title"]), _norm(sr["created_at_shamsi"]), _norm(sr["file_path"]))
        if key in seen:
            continue
        vals = _build_values(sr, cols, overrides={"member_id": dst_mid})
        _insert_row(dst, "medical_documents", cols, vals)
        seen.add(key)
        report.added_medical_docs += 1


def _merge_assessments(
    dst: sqlite3.Connection,
    src: sqlite3.Connection,
    member_map: dict[int, int],
    report: MergeReport,
) -> None:
    cols = _common_non_pk_cols(dst, src, "physical_assessments")
    seen = {
        (int(r["member_id"]), _norm(r["assessment_date_shamsi"]), round(float(r["weight_kg"] or 0.0), 2))
        for r in dst.execute("SELECT member_id, assessment_date_shamsi, weight_kg FROM physical_assessments").fetchall()
    }
    for sr in src.execute("SELECT * FROM physical_assessments").fetchall():
        dst_mid = member_map.get(int(sr["member_id"]))
        if not dst_mid:
            continue
        key = (dst_mid, _norm(sr["assessment_date_shamsi"]), round(float(sr["weight_kg"] or 0.0), 2))
        if key in seen:
            continue
        vals = _build_values(sr, cols, overrides={"member_id": dst_mid})
        _insert_row(dst, "physical_assessments", cols, vals)
        seen.add(key)
        report.added_assessments += 1


def _merge_exercises(dst: sqlite3.Connection, src: sqlite3.Connection, report: MergeReport) -> dict[int, int]:
    cols = _common_non_pk_cols(dst, src, "exercises")
    existing: dict[tuple[str, str], dict[str, Any]] = {}
    for r in dst.execute("SELECT * FROM exercises").fetchall():
        k = (_norm(r["name_fa"]).lower(), _norm(r["primary_muscle"]).lower())
        existing[k] = dict(r)

    ex_map: dict[int, int] = {}
    fill_cols = ("name_en", "secondary_muscles", "equipment", "media_path", "video_url", "thumbnail_path", "video_cloud_url", "contraindications", "description")
    for sr in src.execute("SELECT * FROM exercises").fetchall():
        rid = int(sr["id"])
        k = (_norm(sr["name_fa"]).lower(), _norm(sr["primary_muscle"]).lower())
        cur = existing.get(k)
        if cur is not None:
            dst_id = int(cur["id"])
            ex_map[rid] = dst_id
            updates: dict[str, Any] = {}
            sr_keys = set(sr.keys())
            for fc in fill_cols:
                if fc in cols and fc in sr_keys and _is_empty(cur.get(fc)) and not _is_empty(sr[fc]):
                    updates[fc] = sr[fc]
            if updates:
                set_sql = ", ".join(f'"{c}" = ?' for c in updates)
                dst.execute(f'UPDATE exercises SET {set_sql} WHERE id = ?', (*updates.values(), dst_id))
                cur.update(updates)
            continue

        vals = _build_values(sr, cols)
        new_id = _insert_row(dst, "exercises", cols, vals)
        ex_map[rid] = new_id
        d = dict(sr)
        d["id"] = new_id
        existing[k] = d
        report.added_exercises += 1
    return ex_map


def _merge_foods(dst: sqlite3.Connection, src: sqlite3.Connection, report: MergeReport) -> dict[int, int]:
    cols = _common_non_pk_cols(dst, src, "food_items")
    existing: dict[tuple[str, str], int] = {}
    for r in dst.execute("SELECT id, name_fa, category FROM food_items").fetchall():
        k = (_norm(r["name_fa"]).lower(), _norm(r["category"]).lower())
        existing[k] = int(r["id"])

    food_map: dict[int, int] = {}
    for sr in src.execute("SELECT * FROM food_items").fetchall():
        rid = int(sr["id"])
        k = (_norm(sr["name_fa"]).lower(), _norm(sr["category"]).lower())
        if k in existing:
            food_map[rid] = existing[k]
            continue
        vals = _build_values(sr, cols)
        new_id = _insert_row(dst, "food_items", cols, vals)
        food_map[rid] = new_id
        existing[k] = new_id
        report.added_foods += 1
    return food_map


def _merge_workout_plans(
    dst: sqlite3.Connection,
    src: sqlite3.Connection,
    tables: set[str],
    user_map: dict[int, int],
    exercise_map: dict[int, int],
    report: MergeReport,
) -> dict[int, int]:
    plan_cols = _common_non_pk_cols(dst, src, "workout_plans")
    day_cols = _common_non_pk_cols(dst, src, "workout_days") if "workout_days" in tables else []
    we_cols = _common_non_pk_cols(dst, src, "workout_exercises") if "workout_exercises" in tables else []

    existing_plans: dict[tuple[str, str, int, str], int] = {}
    for r in dst.execute("SELECT id, title, goal, days_per_week, created_at FROM workout_plans").fetchall():
        k = (_norm(r["title"]), _norm(r["goal"]), int(r["days_per_week"] or 3), _norm(r["created_at"]))
        existing_plans[k] = int(r["id"])

    fallback_ex_row = dst.execute("SELECT id FROM exercises ORDER BY id LIMIT 1").fetchone()
    fallback_ex_id = int(fallback_ex_row["id"]) if fallback_ex_row else None

    wplan_map: dict[int, int] = {}
    for sp in src.execute("SELECT * FROM workout_plans").fetchall():
        rpid = int(sp["id"])
        k = (_norm(sp["title"]), _norm(sp["goal"]), int(sp["days_per_week"] or 3), _norm(sp["created_at"]))
        if k in existing_plans:
            wplan_map[rpid] = existing_plans[k]
            continue

        uid = user_map.get(int(sp["created_by_user_id"])) if sp["created_by_user_id"] is not None else None
        p_vals = _build_values(sp, plan_cols, overrides={"created_by_user_id": uid} if "created_by_user_id" in plan_cols else None)
        new_plan_id = _insert_row(dst, "workout_plans", plan_cols, p_vals)
        wplan_map[rpid] = new_plan_id
        existing_plans[k] = new_plan_id
        report.added_workout_plans += 1

        if "workout_days" in tables and day_cols:
            for sd in src.execute("SELECT * FROM workout_days WHERE plan_id = ? ORDER BY day_number, id", (rpid,)).fetchall():
                rdid = int(sd["id"])
                d_vals = _build_values(sd, day_cols, overrides={"plan_id": new_plan_id})
                new_day_id = _insert_row(dst, "workout_days", day_cols, d_vals)
                if "workout_exercises" in tables and we_cols:
                    for swe in src.execute(
                        "SELECT * FROM workout_exercises WHERE day_id = ? ORDER BY order_index, id", (rdid,)
                    ).fetchall():
                        ex_id = exercise_map.get(int(swe["exercise_id"]), fallback_ex_id)
                        if ex_id is None:
                            continue
                        we_vals = _build_values(swe, we_cols, overrides={"day_id": new_day_id, "exercise_id": ex_id})
                        _insert_row(dst, "workout_exercises", we_cols, we_vals)

    return wplan_map


def _merge_nutrition_plans(
    dst: sqlite3.Connection,
    src: sqlite3.Connection,
    tables: set[str],
    user_map: dict[int, int],
    food_map: dict[int, int],
    report: MergeReport,
) -> dict[int, int]:
    plan_cols = _common_non_pk_cols(dst, src, "nutrition_plans")
    meal_cols = _common_non_pk_cols(dst, src, "meal_plans") if "meal_plans" in tables else []
    item_cols = _common_non_pk_cols(dst, src, "meal_items") if "meal_items" in tables else []

    existing_plans: dict[tuple[str, str, float, str], int] = {}
    for r in dst.execute("SELECT id, title, goal, target_calories, created_at FROM nutrition_plans").fetchall():
        k = (_norm(r["title"]), _norm(r["goal"]), round(float(r["target_calories"] or 0.0), 1), _norm(r["created_at"]))
        existing_plans[k] = int(r["id"])

    fallback_food_row = dst.execute("SELECT id FROM food_items ORDER BY id LIMIT 1").fetchone()
    fallback_food_id = int(fallback_food_row["id"]) if fallback_food_row else None

    nplan_map: dict[int, int] = {}
    for sp in src.execute("SELECT * FROM nutrition_plans").fetchall():
        rpid = int(sp["id"])
        k = (_norm(sp["title"]), _norm(sp["goal"]), round(float(sp["target_calories"] or 0.0), 1), _norm(sp["created_at"]))
        if k in existing_plans:
            nplan_map[rpid] = existing_plans[k]
            continue

        uid = user_map.get(int(sp["created_by_user_id"])) if sp["created_by_user_id"] is not None else None
        p_vals = _build_values(sp, plan_cols, overrides={"created_by_user_id": uid} if "created_by_user_id" in plan_cols else None)
        new_plan_id = _insert_row(dst, "nutrition_plans", plan_cols, p_vals)
        nplan_map[rpid] = new_plan_id
        existing_plans[k] = new_plan_id
        report.added_nutrition_plans += 1

        if "meal_plans" in tables and meal_cols:
            for sm in src.execute("SELECT * FROM meal_plans WHERE plan_id = ? ORDER BY order_index, id", (rpid,)).fetchall():
                rmid = int(sm["id"])
                m_vals = _build_values(sm, meal_cols, overrides={"plan_id": new_plan_id})
                new_meal_id = _insert_row(dst, "meal_plans", meal_cols, m_vals)
                if "meal_items" in tables and item_cols:
                    for smi in src.execute("SELECT * FROM meal_items WHERE meal_id = ? ORDER BY id", (rmid,)).fetchall():
                        fid = food_map.get(int(smi["food_id"]), fallback_food_id)
                        if fid is None:
                            continue
                        mi_vals = _build_values(smi, item_cols, overrides={"meal_id": new_meal_id, "food_id": fid})
                        _insert_row(dst, "meal_items", item_cols, mi_vals)

    return nplan_map


def _merge_assignments(
    dst: sqlite3.Connection,
    src: sqlite3.Connection,
    table: str,
    member_map: dict[int, int],
    plan_map: dict[int, int],
    user_map: dict[int, int],
) -> int:
    cols = _common_non_pk_cols(dst, src, table)
    seen = {
        (int(r["member_id"]), int(r["plan_id"]), _norm(r["assigned_date_shamsi"]), _norm(r["start_date_shamsi"]))
        for r in dst.execute(f'SELECT member_id, plan_id, assigned_date_shamsi, start_date_shamsi FROM "{table}"').fetchall()
    }
    added = 0
    for sr in src.execute(f'SELECT * FROM "{table}"').fetchall():
        dst_mid = member_map.get(int(sr["member_id"]))
        dst_pid = plan_map.get(int(sr["plan_id"]))
        if not dst_mid or not dst_pid:
            continue
        k = (dst_mid, dst_pid, _norm(sr["assigned_date_shamsi"]), _norm(sr["start_date_shamsi"]))
        if k in seen:
            continue
        uid = user_map.get(int(sr["assigned_by_user_id"])) if sr["assigned_by_user_id"] is not None else None
        ovr = {"member_id": dst_mid, "plan_id": dst_pid}
        if "assigned_by_user_id" in cols:
            ovr["assigned_by_user_id"] = uid
        vals = _build_values(sr, cols, overrides=ovr)
        _insert_row(dst, table, cols, vals)
        seen.add(k)
        added += 1
    return added


def merge_sqlite_databases(local_db_path: Path, remote_db_path: Path, output_db_path: Path) -> MergeReport:
    """
    Produces an atomic, FK-safe SQLite database at `output_db_path` by merging records from
    `remote_db_path` into a clean copy of `local_db_path` without overwriting or duplicating either side.
    """
    local_p = Path(local_db_path)
    remote_p = Path(remote_db_path)
    output_p = Path(output_db_path)

    if not local_p.exists() or local_p.stat().st_size == 0:
        raise FileNotFoundError(f"Local database missing or empty: {local_p}")
    if not remote_p.exists() or remote_p.stat().st_size == 0:
        raise FileNotFoundError(f"Remote database missing or empty: {remote_p}")

    _sqlite_backup_file(local_p, output_p)
    report = MergeReport()

    dst = sqlite3.connect(str(output_p), timeout=10.0)
    src = sqlite3.connect(str(remote_p), timeout=10.0)
    dst.row_factory = sqlite3.Row
    src.row_factory = sqlite3.Row

    try:
        common_tables = _get_tables(dst) & _get_tables(src)

        user_map = _merge_users(dst, src, report) if "users" in common_tables else {}
        member_map = _merge_members(dst, src, user_map, report) if "members" in common_tables else {}

        if "health_records" in common_tables:
            _merge_health_records(dst, src, member_map, report)
        if "medical_documents" in common_tables:
            _merge_medical_documents(dst, src, member_map, report)
        if "physical_assessments" in common_tables:
            _merge_assessments(dst, src, member_map, report)

        exercise_map = _merge_exercises(dst, src, report) if "exercises" in common_tables else {}
        food_map = _merge_foods(dst, src, report) if "food_items" in common_tables else {}

        if "workout_plans" in common_tables:
            wplan_map = _merge_workout_plans(dst, src, common_tables, user_map, exercise_map, report)
            if "workout_assignments" in common_tables:
                report.added_workout_assignments = _merge_assignments(
                    dst, src, "workout_assignments", member_map, wplan_map, user_map
                )

        if "nutrition_plans" in common_tables:
            nplan_map = _merge_nutrition_plans(dst, src, common_tables, user_map, food_map, report)
            if "nutrition_assignments" in common_tables:
                report.added_nutrition_assignments = _merge_assignments(
                    dst, src, "nutrition_assignments", member_map, nplan_map, user_map
                )

        if "tuition_payments" in common_tables:
            tp_cols = _common_non_pk_cols(dst, src, "tuition_payments")
            seen_tp = {
                (int(r["member_id"]), round(float(r["amount"] or 0.0), 2), _norm(r["payment_date_shamsi"]), _norm(r["payment_type"]))
                for r in dst.execute("SELECT member_id, amount, payment_date_shamsi, payment_type FROM tuition_payments").fetchall()
            }
            for sr in src.execute("SELECT * FROM tuition_payments").fetchall():
                dst_mid = member_map.get(int(sr["member_id"]))
                if not dst_mid:
                    continue
                k = (dst_mid, round(float(sr["amount"] or 0.0), 2), _norm(sr["payment_date_shamsi"]), _norm(sr["payment_type"]))
                if k in seen_tp:
                    continue
                uid = user_map.get(int(sr["user_id"])) if sr["user_id"] is not None else None
                ovr = {"member_id": dst_mid}
                if "user_id" in tp_cols:
                    ovr["user_id"] = uid
                _insert_row(dst, "tuition_payments", tp_cols, _build_values(sr, tp_cols, overrides=ovr))
                seen_tp.add(k)
                report.added_tuition_payments += 1

        if "club_expenses" in common_tables:
            ce_cols = _common_non_pk_cols(dst, src, "club_expenses")
            seen_ce = {
                (_norm(r["title"]), round(float(r["amount"] or 0.0), 2), _norm(r["expense_date_shamsi"]), _norm(r["category"]))
                for r in dst.execute("SELECT title, amount, expense_date_shamsi, category FROM club_expenses").fetchall()
            }
            for sr in src.execute("SELECT * FROM club_expenses").fetchall():
                k = (_norm(sr["title"]), round(float(sr["amount"] or 0.0), 2), _norm(sr["expense_date_shamsi"]), _norm(sr["category"]))
                if k in seen_ce:
                    continue
                uid = user_map.get(int(sr["user_id"])) if sr["user_id"] is not None else None
                ovr = {"user_id": uid} if "user_id" in ce_cols else None
                _insert_row(dst, "club_expenses", ce_cols, _build_values(sr, ce_cols, overrides=ovr))
                seen_ce.add(k)
                report.added_club_expenses += 1

        if "notification_history" in common_tables:
            nh_cols = _common_non_pk_cols(dst, src, "notification_history")
            seen_nh = {_norm(r["notif_key"]) for r in dst.execute("SELECT notif_key FROM notification_history").fetchall()}
            for sr in src.execute("SELECT * FROM notification_history").fetchall():
                nk = _norm(sr["notif_key"])
                if not nk or nk in seen_nh:
                    continue
                ovr: dict[str, Any] = {}
                if "user_id" in nh_cols and sr["user_id"] is not None:
                    ovr["user_id"] = user_map.get(int(sr["user_id"]))
                if "member_id" in nh_cols and sr["member_id"] is not None:
                    ovr["member_id"] = member_map.get(int(sr["member_id"]))
                _insert_row(dst, "notification_history", nh_cols, _build_values(sr, nh_cols, overrides=ovr))
                seen_nh.add(nk)
                report.added_notifications += 1

        if "backup_records" in common_tables:
            br_cols = _common_non_pk_cols(dst, src, "backup_records")
            seen_br = {(_norm(r["file_name"]), _norm(r["backup_date_shamsi"])) for r in dst.execute("SELECT file_name, backup_date_shamsi FROM backup_records").fetchall()}
            for sr in src.execute("SELECT * FROM backup_records").fetchall():
                k = (_norm(sr["file_name"]), _norm(sr["backup_date_shamsi"]))
                if k in seen_br:
                    continue
                _insert_row(dst, "backup_records", br_cols, _build_values(sr, br_cols))
                seen_br.add(k)
                report.added_backup_records += 1

        if "system_settings" in common_tables:
            for sr in src.execute("SELECT key, value FROM system_settings").fetchall():
                dst.execute("INSERT OR IGNORE INTO system_settings (key, value) VALUES (?, ?)", (sr["key"], sr["value"]))

        dst.commit()
        check_row = dst.execute("PRAGMA integrity_check").fetchone()
        if not check_row or str(check_row[0]).lower() != "ok":
            raise RuntimeError(f"Merged database integrity check failed: {check_row}")
        return report
    finally:
        src.close()
        dst.close()
