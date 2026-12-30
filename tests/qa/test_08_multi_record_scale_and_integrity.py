from pathlib import Path
import pytest
from PyQt6.QtWidgets import QCheckBox, QMessageBox


def _assert_all_rows_visible(table, expected_count: int, label: str = "table"):
    assert table.rowCount() == expected_count, (
        f"{label}: expected {expected_count} rows, got {table.rowCount()}"
    )
    hidden = [r for r in range(expected_count) if table.isRowHidden(r)]
    assert hidden == [], f"{label}: unexpected hidden rows after reload: {hidden}"


def _set_row_checkbox(table, row: int, checked: bool = True, col: int = 0):
    cell = table.cellWidget(row, col)
    assert cell is not None, f"Row {row} col {col} has no widget"
    chk = cell if isinstance(cell, QCheckBox) else cell.findChild(QCheckBox)
    assert chk is not None, f"Row {row} col {col} has no QCheckBox"
    chk.setChecked(checked)


def _patch_confirm_yes(monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **kw: QMessageBox.StandardButton.Yes)


@pytest.mark.scale
def test_scale_100_members_search_filter_single_and_bulk_delete_with_undo(
    qtbot, main_window, isolated_nemov_env, monkeypatch
):
    import nemov.database.connection as db_conn
    from nemov.models.database_models import Member
    from nemov.services.member_service import MemberService
    from nemov.utils.jalali_date import add_days_shamsi, get_today_shamsi

    _patch_confirm_yes(monkeypatch)
    today = get_today_shamsi()
    coach = isolated_nemov_env["coach"]

    # Seed 100 members across statuses: 50 active, 10 expiring_soon, 20 expired, 20 archived
    session = db_conn.get_session()
    try:
        created = []
        for idx in range(1, 101):
            if idx <= 50:
                start_d = today
                exp_d = add_days_shamsi(today, 30)
                status = "active"
            elif idx <= 60:
                start_d = add_days_shamsi(today, -27)
                exp_d = add_days_shamsi(today, 3)
                status = "active"
            elif idx <= 80:
                start_d = add_days_shamsi(today, -45)
                exp_d = add_days_shamsi(today, -15)
                status = "expired"
            else:
                start_d = ""
                exp_d = ""
                status = "archived"

            m = Member(
                user_id=coach.id,
                first_name=f"ورزشکار_{idx:03d}",
                last_name="تستی",
                phone=f"0912000{idx:04d}",
                gender="male" if idx % 2 == 1 else "female",
                height_cm=175.0,
                initial_weight_kg=75.0,
                membership_type="12_sessions",
                membership_start_shamsi=start_d,
                membership_expire_shamsi=exp_d,
                status=status,
            )
            created.append(m)
        session.add_all(created)
        session.commit()
    finally:
        session.close()

    main_window.switch_page("members")
    qtbot.wait(30)
    mv = main_window.view_members

    total_initial = len(MemberService.get_all_members())
    assert total_initial == 102  # 2 seeded in conftest + 100 scale members
    _assert_all_rows_visible(mv.table, total_initial, "members_initial")

    # Search by concatenated full name + phone
    mv.txt_search.setText("ورزشکار_050 تستی")
    mv._flush_search_load()
    _assert_all_rows_visible(mv.table, 1, "members_full_name_search")

    mv.txt_search.setText("09120000075")
    mv._flush_search_load()
    _assert_all_rows_visible(mv.table, 1, "members_phone_search")

    mv.txt_search.clear()
    mv._flush_search_load()

    # Status filters match exact counts (conftest seeded 2 active members)
    expected_counts = {
        "active": 62,
        "expiring_soon": 10,
        "expired": 20,
        "archived": 20,
        "all": 102,
    }
    for st_key, exp_cnt in expected_counts.items():
        idx = mv.combo_status.findData(st_key)
        assert idx >= 0
        mv.combo_status.setCurrentIndex(idx)
        qtbot.wait(15)
        _assert_all_rows_visible(mv.table, exp_cnt, f"members_filter_{st_key}")

    # Single delete row 0 -> Undo -> Commit
    all_members = MemberService.get_all_members()
    first_member = all_members[0]
    mv.delete_member(first_member)
    assert mv.table.isRowHidden(0) is True
    mv.undo_banner.trigger_undo()
    qtbot.wait(15)
    assert len(MemberService.get_all_members()) == 102
    _assert_all_rows_visible(mv.table, 102, "members_after_undo")

    mv.delete_member(first_member)
    mv.undo_banner.commit_now()
    qtbot.wait(15)
    assert len(MemberService.get_all_members()) == 101
    _assert_all_rows_visible(mv.table, 101, "members_after_first_delete")

    # Delete middle row & last row cleanly
    remaining = MemberService.get_all_members()
    mv.delete_member(remaining[50])
    mv.undo_banner.commit_now()
    qtbot.wait(15)
    remaining = MemberService.get_all_members()
    mv.delete_member(remaining[-1])
    mv.undo_banner.commit_now()
    qtbot.wait(15)
    assert len(MemberService.get_all_members()) == 99
    _assert_all_rows_visible(mv.table, 99, "members_after_mid_last_delete")

    # Bulk delete 10 rows -> Undo -> Commit
    for r in range(10):
        _set_row_checkbox(mv.table, r, True)
    assert len(mv.get_selected_member_ids()) == 10
    mv.bulk_delete_members()
    mv.undo_banner.trigger_undo()
    qtbot.wait(15)
    assert len(MemberService.get_all_members()) == 99
    _assert_all_rows_visible(mv.table, 99, "members_after_bulk_undo")

    for r in range(10):
        _set_row_checkbox(mv.table, r, True)
    mv.bulk_delete_members()
    mv.undo_banner.commit_now()
    qtbot.wait(20)
    assert len(MemberService.get_all_members()) == 89
    _assert_all_rows_visible(mv.table, 89, "members_after_bulk_commit")


@pytest.mark.scale
def test_scale_25_assessments_multi_member_delete_undo_and_sequential(
    qtbot, main_window, isolated_nemov_env, monkeypatch
):
    from nemov.services.assessment_service import AssessmentService

    _patch_confirm_yes(monkeypatch)
    member_a, member_b = isolated_nemov_env["members"]

    for i in range(1, 16):
        AssessmentService.add_assessment(
            member_a.id,
            {"assessment_date_shamsi": f"1405/01/{i:02d}", "height_cm": 178.0, "weight_kg": 75.0 + i * 0.4},
        )
    for j in range(1, 11):
        AssessmentService.add_assessment(
            member_b.id,
            {"assessment_date_shamsi": f"1405/02/{j:02d}", "height_cm": 165.0, "weight_kg": 58.0 + j * 0.3},
        )

    main_window.open_member_detail(member_a.id)
    qtbot.wait(30)
    detail = main_window.stack.currentWidget()
    detail.tabs.setCurrentIndex(1)
    qtbot.wait(20)
    assess = detail.view_assessment

    _assert_all_rows_visible(assess.table, 15, "assess_initial_15")

    # Delete first -> Undo -> Commit
    assess.delete_assessment_confirm(assess.records_list[0])
    assert assess.table.isRowHidden(0) is True
    assess.undo_banner.trigger_undo()
    qtbot.wait(15)
    assert len(AssessmentService.get_member_assessments(member_a.id)) == 15
    _assert_all_rows_visible(assess.table, 15, "assess_after_undo")

    assess.delete_assessment_confirm(assess.records_list[0])
    assess.undo_banner.commit_now()
    qtbot.wait(15)
    assert len(AssessmentService.get_member_assessments(member_a.id)) == 14
    _assert_all_rows_visible(assess.table, 14, "assess_after_first_delete")

    # Delete middle row & last row
    assess.delete_assessment_confirm(assess.records_list[7])
    assess.undo_banner.commit_now()
    qtbot.wait(15)
    _assert_all_rows_visible(assess.table, 13, "assess_after_mid_delete")

    assess.delete_assessment_confirm(assess.records_list[-1])
    assess.undo_banner.commit_now()
    qtbot.wait(15)
    _assert_all_rows_visible(assess.table, 12, "assess_after_last_delete")

    # Rapid sequential delete: second delete auto-commits first pending item via UndoDeleteBanner
    first_rec = assess.records_list[0]
    second_rec = assess.records_list[1]
    assess.delete_assessment_confirm(first_rec)
    assess.delete_assessment_confirm(second_rec)
    assess.undo_banner.commit_now()
    qtbot.wait(20)

    rem_a = AssessmentService.get_member_assessments(member_a.id)
    assert len(rem_a) == 10
    _assert_all_rows_visible(assess.table, 10, "assess_after_sequential")
    assert len(AssessmentService.get_member_assessments(member_b.id)) == 10

    cmp_res = AssessmentService.compare_assessments(rem_a[0].id, rem_a[-1].id)
    assert cmp_res is not None and "diff" in cmp_res


@pytest.mark.scale
def test_scale_24_plans_templates_and_member_archives_delete_undo(
    qtbot, main_window, isolated_nemov_env, monkeypatch
):
    from nemov.services.nutrition_service import NutritionService
    from nemov.services.workout_service import WorkoutService

    _patch_confirm_yes(monkeypatch)
    member_a, member_b = isolated_nemov_env["members"]
    coach = isolated_nemov_env["coach"]
    ex = isolated_nemov_env["exercises"][0]
    food = isolated_nemov_env["foods"][0]

    w_plans = []
    n_plans = []
    for i in range(1, 13):
        wp = WorkoutService.create_workout_plan(
            {"title": f"تمرینی مقیاس {i:02d}", "goal": "hypertrophy", "days_per_week": 3},
            [{"day_number": 1, "day_title": "روز ۱", "exercises": [{"exercise_id": ex.id, "sets": 3, "reps": "10"}]}],
        )
        np = NutritionService.create_nutrition_plan(
            {"title": f"غذایی مقیاس {i:02d}", "goal": "muscle_gain", "target_calories": 2200},
            [{"meal_name": "breakfast", "order_index": 1, "items": [{"food_id": food.id, "amount": 1.0, "unit": food.unit}]}],
        )
        w_plans.append(wp)
        n_plans.append(np)

    for idx in range(10):
        WorkoutService.assign_plan_to_member(member_a.id, w_plans[idx].id, user_id=coach.id)
        NutritionService.assign_nutrition_plan(member_a.id, n_plans[idx].id, user_id=coach.id)
    for idx in range(10, 12):
        WorkoutService.assign_plan_to_member(member_b.id, w_plans[idx].id, user_id=coach.id)
        NutritionService.assign_nutrition_plan(member_b.id, n_plans[idx].id, user_id=coach.id)

    main_window.open_member_detail(member_a.id)
    qtbot.wait(30)
    detail = main_window.stack.currentWidget()

    # Workout Archive (Tab 2)
    detail.tabs.setCurrentIndex(2)
    qtbot.wait(15)
    _assert_all_rows_visible(detail.table_workout, 10, "member_workout_archive_10")

    w_assigns = WorkoutService.get_member_assignments(member_a.id)
    detail.delete_workout_plan(w_assigns[0].id, w_plans[0].title)
    detail.undo_banner_workout.trigger_undo()
    qtbot.wait(15)
    _assert_all_rows_visible(detail.table_workout, 10, "member_workout_archive_undo")

    detail.delete_workout_plan(w_assigns[0].id, w_plans[0].title)
    detail.undo_banner_workout.commit_now()
    qtbot.wait(15)
    _assert_all_rows_visible(detail.table_workout, 9, "member_workout_archive_single_del")

    for r in range(3):
        _set_row_checkbox(detail.table_workout, r, True)
    assert len(detail.get_selected_workout_assignment_ids()) == 3
    detail.bulk_delete_workout_plans()
    detail.undo_banner_workout.commit_now()
    qtbot.wait(15)
    _assert_all_rows_visible(detail.table_workout, 6, "member_workout_archive_bulk_del")
    assert len(WorkoutService.get_member_assignments(member_b.id)) == 2

    # Nutrition Archive (Tab 3)
    detail.tabs.setCurrentIndex(3)
    qtbot.wait(15)
    _assert_all_rows_visible(detail.table_nutrition, 10, "member_nutrition_archive_10")

    n_assigns = NutritionService.get_member_assignments(member_a.id)
    detail.delete_nutrition_plan(n_assigns[0].id, n_plans[0].title)
    detail.undo_banner_nutrition.trigger_undo()
    qtbot.wait(15)
    _assert_all_rows_visible(detail.table_nutrition, 10, "member_nutrition_archive_undo")

    detail.delete_nutrition_plan(n_assigns[0].id, n_plans[0].title)
    detail.undo_banner_nutrition.commit_now()
    qtbot.wait(15)
    _assert_all_rows_visible(detail.table_nutrition, 9, "member_nutrition_archive_single_del")

    for r in range(3):
        _set_row_checkbox(detail.table_nutrition, r, True)
    assert len(detail.get_selected_nutrition_assignment_ids()) == 3
    detail.bulk_delete_nutrition_plans()
    detail.undo_banner_nutrition.commit_now()
    qtbot.wait(15)
    _assert_all_rows_visible(detail.table_nutrition, 6, "member_nutrition_archive_bulk_del")
    assert len(NutritionService.get_member_assignments(member_b.id)) == 2

    # TemplatesManagerView (4 unreferenced plans cleaned up on assignment delete -> 8 remain per tab)
    main_window.switch_page("templates")
    qtbot.wait(25)
    tv = main_window.view_templates
    _assert_all_rows_visible(tv.table_workouts, 8, "tpl_workouts_8_initial")
    _assert_all_rows_visible(tv.table_nutrition, 8, "tpl_nutrition_8_initial")

    w_all = WorkoutService.get_all_plans()
    tv.delete_workout_template(w_all[0].id, w_all[0].title)
    tv.undo_banner_w.commit_now()
    qtbot.wait(15)
    _assert_all_rows_visible(tv.table_workouts, 7, "tpl_workouts_7")

    for r in range(3):
        _set_row_checkbox(tv.table_workouts, r, True)
    tv.bulk_delete_workout_templates()
    tv.undo_banner_w.commit_now()
    qtbot.wait(15)
    _assert_all_rows_visible(tv.table_workouts, 4, "tpl_workouts_4")

    n_all = NutritionService.get_all_plans()
    tv.delete_nutrition_template(n_all[0].id, n_all[0].title)
    tv.undo_banner_n.commit_now()
    qtbot.wait(15)
    _assert_all_rows_visible(tv.table_nutrition, 7, "tpl_nutrition_7")

    for r in range(3):
        _set_row_checkbox(tv.table_nutrition, r, True)
    tv.bulk_delete_nutrition_templates()
    tv.undo_banner_n.commit_now()
    qtbot.wait(15)
    _assert_all_rows_visible(tv.table_nutrition, 4, "tpl_nutrition_4")


@pytest.mark.scale
def test_scale_30_exercises_and_30_foods_library_filter_delete_undo(
    qtbot, main_window, isolated_nemov_env, monkeypatch
):
    from nemov.services.nutrition_service import NutritionService
    from nemov.services.workout_service import WorkoutService

    _patch_confirm_yes(monkeypatch)

    initial_ex_count = len(WorkoutService.get_all_exercises())
    expected_ex = initial_ex_count + 30

    muscles = ["chest", "back", "legs_front", "shoulders", "biceps"]
    for i in range(1, 31):
        WorkoutService.create_exercise(
            {
                "name_fa": f"حرکت مقیاس {i:02d}",
                "primary_muscle": muscles[i % len(muscles)],
                "equipment": "دمبل",
                "is_custom": True,
            }
        )

    cats = ["protein", "carbs", "fat", "dairy", "fruits"]
    for j in range(1, 31):
        NutritionService.create_food(
            {
                "name_fa": f"غذای مقیاس {j:02d}",
                "category": cats[j % len(cats)],
                "unit": "۱۰۰ گرم",
                "calories": 100 + j,
                "protein_g": 10.0,
                "carbs_g": 10.0,
                "fat_g": 3.0,
            }
        )

    # WorkoutLibraryView (initial + 30)
    main_window.switch_page("exercises")
    qtbot.wait(30)
    ev = main_window.view_exercises
    _assert_all_rows_visible(ev.table, expected_ex, "exercises_33")

    ex_all = WorkoutService.get_all_exercises()
    ev.delete_exercise(ex_all[0])
    ev.undo_banner.trigger_undo()
    qtbot.wait(15)
    assert len(WorkoutService.get_all_exercises()) == expected_ex
    _assert_all_rows_visible(ev.table, expected_ex, "exercises_after_undo")

    ev.delete_exercise(ex_all[0])
    ev.undo_banner.commit_now()
    qtbot.wait(15)
    assert len(WorkoutService.get_all_exercises()) == expected_ex - 1
    _assert_all_rows_visible(ev.table, expected_ex - 1, "exercises_after_single_del")

    for r in range(5):
        _set_row_checkbox(ev.table, r, True)
    assert len(ev.get_selected_exercise_ids()) == 5
    ev.bulk_delete_exercises()
    ev.undo_banner.commit_now()
    qtbot.wait(20)
    assert len(WorkoutService.get_all_exercises()) == expected_ex - 6
    _assert_all_rows_visible(ev.table, expected_ex - 6, "exercises_after_bulk_del")

    # FoodLibraryView (3 seeded + 30 = 33)
    main_window.switch_page("foods")
    qtbot.wait(30)
    fv = main_window.view_foods
    _assert_all_rows_visible(fv.table, 33, "foods_33")

    food_all = NutritionService.get_all_foods()
    fv.delete_food(food_all[0])
    fv.undo_banner.trigger_undo()
    qtbot.wait(15)
    assert len(NutritionService.get_all_foods()) == 33
    _assert_all_rows_visible(fv.table, 33, "foods_after_undo")

    fv.delete_food(food_all[0])
    fv.undo_banner.commit_now()
    qtbot.wait(15)
    assert len(NutritionService.get_all_foods()) == 32
    _assert_all_rows_visible(fv.table, 32, "foods_after_single_del")

    for r in range(5):
        _set_row_checkbox(fv.table, r, True)
    assert len(fv.get_selected_food_ids()) == 5
    fv.bulk_delete_foods()
    fv.undo_banner.commit_now()
    qtbot.wait(20)
    assert len(NutritionService.get_all_foods()) == 27
    _assert_all_rows_visible(fv.table, 27, "foods_after_bulk_del")


@pytest.mark.scale
def test_scale_40_accounting_transactions_and_10_backups_delete_undo(
    qtbot, main_window, isolated_nemov_env, monkeypatch
):
    import config
    import nemov.database.connection as db_conn
    from nemov.models.database_models import BackupRecord
    from nemov.services.accounting_service import AccountingService
    from nemov.services.backup_service import BackupService
    from nemov.utils.jalali_date import add_days_shamsi, get_today_shamsi

    _patch_confirm_yes(monkeypatch)
    today = get_today_shamsi()
    coach = isolated_nemov_env["coach"]
    member_a, member_b = isolated_nemov_env["members"]

    for i in range(1, 21):
        d = today if i <= 10 else add_days_shamsi(today, -i)
        AccountingService.add_tuition_payment(
            member_id=member_a.id if i % 2 else member_b.id,
            amount=1000000.0 + i * 50000.0,
            payment_date_shamsi=d,
            payment_type="شهریه دوره ماهانه",
            user_id=coach.id,
        )
        AccountingService.add_expense(
            title=f"هزینه مقیاس {i:02d}",
            amount=250000.0 + i * 10000.0,
            expense_date_shamsi=d,
            category="متفرقه",
            user_id=coach.id,
        )

    main_window.switch_page("accounting")
    qtbot.wait(30)
    av = main_window.view_accounting
    av.on_quick_period_clicked("all")
    qtbot.wait(15)
    _assert_all_rows_visible(av.table, 40, "accounting_40")

    txs = AccountingService.get_transactions()
    first_income = next(t for t in txs if t["type"] == "income")
    first_expense = next(t for t in txs if t["type"] == "expense")

    av.delete_tuition_payment(first_income)
    av.undo_banner.trigger_undo()
    qtbot.wait(15)
    _assert_all_rows_visible(av.table, 40, "accounting_undo_income")

    av.delete_tuition_payment(first_income)
    av.undo_banner.commit_now()
    qtbot.wait(15)
    _assert_all_rows_visible(av.table, 39, "accounting_del_income")

    av.delete_expense(first_expense)
    av.undo_banner.commit_now()
    qtbot.wait(15)
    _assert_all_rows_visible(av.table, 38, "accounting_del_expense")

    # Seed 10 BackupRecord rows + files in isolated BACKUPS_DIR
    session = db_conn.get_session()
    try:
        for k in range(1, 11):
            fname = f"scale_backup_{k:02d}.zip"
            fpath = Path(config.BACKUPS_DIR) / fname
            fpath.write_bytes(b"PK\x05\x06" + b"\x00" * 18)
            session.add(
                BackupRecord(
                    file_name=fname,
                    file_path=str(fpath),
                    backup_date_shamsi=today,
                    backup_size_mb=0.1,
                )
            )
        session.commit()
    finally:
        session.close()

    main_window.switch_page("backup")
    qtbot.wait(30)
    bv = main_window.view_backup
    bv.tabs.setCurrentIndex(1)
    bv.load_backups()
    qtbot.wait(15)
    _assert_all_rows_visible(bv.table, 10, "backups_10")

    b_recs = BackupService.get_all_backups()
    bv.delete_backup_item(b_recs[0].id, b_recs[0].file_name)
    bv.undo_banner.trigger_undo()
    qtbot.wait(15)
    assert len(BackupService.get_all_backups()) == 10
    _assert_all_rows_visible(bv.table, 10, "backups_undo")

    bv.delete_backup_item(b_recs[0].id, b_recs[0].file_name)
    bv.undo_banner.commit_now()
    qtbot.wait(15)
    assert len(BackupService.get_all_backups()) == 9
    _assert_all_rows_visible(bv.table, 9, "backups_after_single_del")

    for r in range(3):
        _set_row_checkbox(bv.table, r, True)
    assert len(bv._get_selected_backup_ids()) == 3
    bv.delete_selected_backups()
    bv.undo_banner.commit_now()
    qtbot.wait(15)
    assert len(BackupService.get_all_backups()) == 6
    _assert_all_rows_visible(bv.table, 6, "backups_after_bulk_del")
