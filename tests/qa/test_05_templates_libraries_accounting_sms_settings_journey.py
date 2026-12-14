import pytest
from PyQt6.QtCore import Qt


@pytest.mark.e2e
def test_templates_manager_and_libraries(qtbot, main_window, isolated_nemov_env):
    from nemov.services.nutrition_service import NutritionService
    from nemov.services.workout_service import WorkoutService

    # Seed one template of each and verify TemplatesManagerView renders them
    ex = isolated_nemov_env["exercises"][0]
    food = isolated_nemov_env["foods"][0]

    w_plan = WorkoutService.create_workout_plan(
        {"title": "الگو تمرینی QA", "goal": "hypertrophy", "days_per_week": 2},
        [{"day_number": 1, "day_title": "روز ۱", "exercises": [{"exercise_id": ex.id, "sets": 3, "reps": "10"}]}],
    )
    n_plan = NutritionService.create_nutrition_plan(
        {"title": "الگو غذایی QA", "goal": "muscle_gain", "target_calories": 2100},
        [{"meal_name": "breakfast", "order_index": 1, "items": [{"food_id": food.id, "amount": 1.0, "unit": food.unit}]}],
    )

    main_window.switch_page("templates")
    qtbot.wait(25)
    tpl = main_window.view_templates
    tpl.load_all_templates()
    assert tpl.table_workouts.rowCount() >= 1
    assert tpl.table_nutrition.rowCount() >= 1

    tpl.txt_search_workout.setText("الگو تمرینی QA")
    tpl.filter_workout_table()
    visible_w = sum(1 for r in range(tpl.table_workouts.rowCount()) if not tpl.table_workouts.isRowHidden(r))
    assert visible_w >= 1

    # Exercise library page + custom exercise creation
    main_window.switch_page("exercises")
    qtbot.wait(25)
    ex_view = main_window.view_exercises
    ex_view.txt_search.setText("پرس سینه")
    ex_view.load_exercises()
    assert ex_view.table.rowCount() >= 1

    # Food library page + custom food creation
    main_window.switch_page("foods")
    qtbot.wait(25)
    food_view = main_window.view_foods
    NutritionService.create_food(
        {"name_fa": "تست جو دوسر", "category": "carbs", "unit": "۱۰۰ گرم", "calories": 389, "protein_g": 16.9, "carbs_g": 66.3, "fat_g": 6.9}
    )
    food_view.txt_search.setText("جو دوسر")
    food_view.load_foods()
    assert food_view.table.rowCount() == 1

    WorkoutService.delete_plan(w_plan.id)
    NutritionService.delete_nutrition_plan(n_plan.id)


@pytest.mark.e2e
def test_accounting_filters_and_transactions(qtbot, main_window, isolated_nemov_env):
    from nemov.services.accounting_service import AccountingService
    from nemov.utils.jalali_date import get_today_shamsi

    member = isolated_nemov_env["members"][0]
    coach = isolated_nemov_env["coach"]
    today = get_today_shamsi()

    AccountingService.add_expense(
        title="خرید آب معدنی باشگاه",
        amount=450000.0,
        expense_date_shamsi=today,
        category="خرید بوفه و مکمل",
        user_id=coach.id,
    )
    AccountingService.add_tuition_payment(
        member_id=member.id,
        amount=1500000.0,
        payment_date_shamsi=today,
        payment_type="شهریه دوره ماهانه",
        user_id=coach.id,
    )

    main_window.switch_page("accounting")
    qtbot.wait(25)
    acc = main_window.view_accounting
    assert acc.table.rowCount() >= 2

    for btn in (acc.btn_filter_today, acc.btn_filter_week, acc.btn_filter_month, acc.btn_filter_all):
        qtbot.mouseClick(btn, Qt.MouseButton.LeftButton)
        qtbot.wait(10)
    assert acc.table.rowCount() >= 2


@pytest.mark.e2e
def test_sms_view_offline_interactions(qtbot, main_window):
    main_window.switch_page("sms")
    qtbot.wait(25)
    sms = main_window.view_sms

    sms.on_balance_received({"success": True, "remaining": 91, "total_credited": 100})
    assert "91" in sms.lbl_balance_val.text()

    if sms.combo_templates.count() > 1:
        sms.combo_templates.setCurrentIndex(1)
        qtbot.wait(10)
        sms.combo_templates.setCurrentIndex(0)
        qtbot.wait(10)
    assert sms.lbl_preview_msg.text().strip() != ""

    sms.tabs.setCurrentIndex(1)
    qtbot.wait(10)
    sms.chk_auto_welcome.setChecked(True)
    sms.chk_auto_birthday.setChecked(True)
    sms.save_auto_settings()
    sms.load_auto_settings()
    assert sms.chk_auto_welcome.isChecked() is True
    assert sms.chk_auto_birthday.isChecked() is True


@pytest.mark.e2e
def test_settings_backup_appearance_branding_journey(qtbot, main_window, isolated_nemov_env, monkeypatch):
    from nemov.services.backup_service import BackupService
    from nemov.services.branding_service import BrandingService
    from nemov.utils.theme_manager import ThemeManager

    main_window.switch_page("backup")
    qtbot.wait(25)
    bv = main_window.view_backup

    # Tab 0: Profile
    bv.tabs.setCurrentIndex(0)
    bv.txt_first_name.setText("سهراب")
    bv.txt_last_name.setText("کاظمی")
    bv.save_trainer_profile()
    qtbot.wait(15)
    assert bv.txt_first_name.text() == "سهراب"

    # Tab 1: Backup (isolated BACKUPS_DIR)
    from pathlib import Path
    bv.tabs.setCurrentIndex(1)
    backup_file = BackupService.create_backup()
    bv.load_backups()
    assert backup_file is not None and Path(backup_file).exists()
    assert bv.table.rowCount() >= 1

    # Tab 3: Branding
    bv.tabs.setCurrentIndex(3)
    bv.txt_club_name.setText("باشگاه نمونه QA")
    bv.txt_club_phone.setText("02188776655")
    # Pre-existing bug in nemov/views/backup_view.py:1635: QTimer.singleShot(3000, lambda ...) lacks QObject context
    # and raises RuntimeError on deleted QLabel in later tests if BackupView closes before 3s.
    monkeypatch.setattr("nemov.views.backup_view.QTimer.singleShot", lambda *a, **kw: None)
    bv.save_club_info_action()
    assert BrandingService.get_active_club_name() == "باشگاه نمونه QA"

    # Tab 4: Appearance & themes
    bv.tabs.setCurrentIndex(4)
    qtbot.mouseClick(bv.btn_filter_dark, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(bv.btn_filter_light, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(bv.btn_filter_all, Qt.MouseButton.LeftButton)

    bv._on_theme_card_clicked("fresh_mint", record_undo=False)
    assert ThemeManager.get_current_theme_key() == "fresh_mint"
    bv._on_theme_card_clicked("crimson_fury", record_undo=False)
    assert ThemeManager.get_current_theme_key() == "crimson_fury"
