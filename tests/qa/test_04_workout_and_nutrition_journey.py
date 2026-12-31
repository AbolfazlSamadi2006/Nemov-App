import pytest
from PyQt6.QtCore import Qt


@pytest.mark.e2e
def test_workout_editor_full_journey(qtbot, main_window, isolated_nemov_env):
    from nemov.services.workout_service import WorkoutService

    main_window.switch_page("workouts")
    qtbot.wait(25)
    we = main_window.view_workouts
    member = isolated_nemov_env["members"][0]

    we.set_selected_member(member.id)
    we.txt_title.setText("برنامه تمرینی تست QA")
    we._snapshot_change()

    # Empty day count change must happen immediately without dialog
    idx_4 = we.combo_days.findData(4)
    assert idx_4 >= 0
    we.combo_days.setCurrentIndex(idx_4)
    qtbot.wait(15)
    assert len(we.day_tables) == 4

    # Add exercise row and select seeded exercise
    _txt_day, tbl = we.day_tables[0]
    _txt_day.setText("روز اول تمرین")
    exercises_list = WorkoutService.get_all_exercises()
    assert len(exercises_list) >= 1
    we.add_exercise_row(tbl, exercises_list)
    assert tbl.rowCount() == 1
    combo_ex = tbl.cellWidget(0, 0)
    idx_ex = next(
        (i for i, e in enumerate(we._exercises_cache) if e["id"] == exercises_list[0].id),
        0,
    )
    combo_ex.setCurrentIndex(idx_ex)
    qtbot.wait(15)

    # Ensure remaining days satisfy smart validation before saving
    for d_i in range(1, len(we.day_tables)):
        dt, d_tbl = we.day_tables[d_i]
        dt.setText(f"روز {d_i + 1}")
        we.add_exercise_row(d_tbl, exercises_list)

    # Exercise undo/redo
    we.undo()
    qtbot.wait(10)
    we.redo()
    qtbot.wait(10)

    # Save plan to DB
    assert we.draft_banner.isVisible() is False
    we.save_plan()
    qtbot.wait(20)

    saved = [p for p in WorkoutService.get_all_plans() if p.title == "برنامه تمرینی تست QA"]
    assert len(saved) == 1
    assert saved[0].days_per_week == 4


@pytest.mark.e2e
def test_nutrition_editor_full_journey(qtbot, main_window, isolated_nemov_env):
    from nemov.services.nutrition_service import NutritionService

    main_window.switch_page("nutrition")
    qtbot.wait(25)
    ne = main_window.view_nutrition
    member = isolated_nemov_env["members"][0]

    ne.set_selected_member(member.id)
    ne.txt_title.setText("رژیم غذایی تست QA")
    ne._snapshot_change()

    # Switch side rail to Tab 2 ("rings") so TDEE quick buttons are visible & clickable
    ne.food_rail.set_rail_mode("rings", animate=False, emit_signal=True)
    ne.rings_card.set_active_tab(1)
    ne.txt_member_tdee.setText("2200")
    ne._on_manual_tdee_edited("2200")
    ne.rings_card.set_active_tab(0)
    qtbot.wait(10)
    for btn in (ne.btn_tdee_p300, ne.btn_tdee_m300, ne.btn_tdee_p500, ne.btn_tdee_m500):
        assert btn.isVisible()
        qtbot.mouseClick(btn, Qt.MouseButton.LeftButton)
        qtbot.wait(5)
    assert int("".join(c for c in ne.txt_member_tdee.text() if c.isdigit())) == 2200
    ne.food_rail.set_rail_mode("food", animate=False, emit_signal=True)

    # Empty pattern switch happens without modal prompt
    idx_2d = ne.combo_days.findData("2_days")
    assert idx_2d >= 0
    ne.combo_days.setCurrentIndex(idx_2d)
    qtbot.wait(15)

    # Add seeded food item to active meal slot via Quick Food Library Rail
    foods_list = NutritionService.get_all_foods()
    assert len(foods_list) >= 1
    ne._on_meal_activated("lunch")
    ne._on_rail_add_single({
        "id": foods_list[0].id,
        "name_fa": foods_list[0].name_fa,
        "category": foods_list[0].category or "other",
        "unit": foods_list[0].unit or "100 گرم",
        "calories": float(foods_list[0].calories or 0.0),
        "protein_g": float(foods_list[0].protein_g or 0.0),
        "carbs_g": float(foods_list[0].carbs_g or 0.0),
        "fat_g": float(foods_list[0].fat_g or 0.0),
    })
    qtbot.wait(15)
    assert len(ne._days_data[0]["meals"]["lunch"]["items"]) == 1

    # Undo & redo rocker actions
    ne.undo()
    qtbot.wait(10)
    assert len(ne._days_data[0]["meals"]["lunch"]["items"]) == 0
    ne.redo()
    qtbot.wait(10)
    assert len(ne._days_data[0]["meals"]["lunch"]["items"]) == 1

    # Save plan to DB
    ne.save_plan(auto_reset=False)
    qtbot.wait(20)
    saved = [p for p in NutritionService.get_all_plans() if p.title == "رژیم غذایی تست QA"]
    assert len(saved) == 1
