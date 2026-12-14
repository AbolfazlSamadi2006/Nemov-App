import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QMessageBox


@pytest.mark.e2e
def test_member_form_create_gender_avatar_and_duration_sync(qtbot, main_window, isolated_nemov_env):
    from nemov.services.member_service import MemberService
    from nemov.utils.jalali_date import add_months_shamsi
    from nemov.views.member_form_dialog import MemberFormDialog

    dlg = MemberFormDialog()
    qtbot.addWidget(dlg)
    dlg.show()
    qtbot.wait(20)

    dlg.txt_first_name.setText("کیان")
    dlg.txt_last_name.setText("مرادی")
    dlg.txt_phone.setText("09129998877")
    dlg.spin_height.setValue(182.0)
    dlg.spin_weight.setValue(81.0)

    qtbot.mouseClick(dlg.btn_gender_female, Qt.MouseButton.LeftButton)
    qtbot.wait(10)
    assert dlg.combo_gender.currentData() == "female"
    assert dlg.lbl_avatar.pixmap() is not None and not dlg.lbl_avatar.pixmap().isNull()

    qtbot.mouseClick(dlg.btn_gender_male, Qt.MouseButton.LeftButton)
    qtbot.wait(10)
    assert dlg.combo_gender.currentData() == "male"

    start_str = dlg.picker_start.text()
    for months, btn in ((1, dlg.btn_dur_1m), (3, dlg.btn_dur_3m), (6, dlg.btn_dur_6m)):
        qtbot.mouseClick(btn, Qt.MouseButton.LeftButton)
        qtbot.wait(10)
        assert dlg.picker_expire.text() == add_months_shamsi(start_str, months)

    qtbot.mouseClick(dlg.btn_save, Qt.MouseButton.LeftButton)
    qtbot.wait(20)
    assert dlg.result() == dlg.DialogCode.Accepted
    dlg.close()

    main_window.switch_page("members")
    qtbot.wait(20)
    members_view = main_window.view_members
    members_view.txt_search.setText("کیان مرادی")
    members_view._flush_search_load()
    qtbot.wait(15)

    assert members_view.table.rowCount() >= 1
    found = [m for m in MemberService.get_all_members() if m.first_name == "کیان" and m.last_name == "مرادی"]
    assert len(found) == 1


@pytest.mark.e2e
def test_member_detail_health_record_and_assessment_crud(qtbot, main_window, isolated_nemov_env, monkeypatch):
    member = isolated_nemov_env["members"][0]
    main_window.open_member_detail(member.id)
    qtbot.wait(30)

    detail = main_window.stack.currentWidget()
    assert detail is not None

    # Tab 0: Health record
    detail.tabs.setCurrentIndex(0)
    qtbot.wait(15)
    health = detail.view_health
    health.txt_allergy.setText("حساسیت فصلی خفیف")
    health.txt_knee.setText("درد خفیف زانوی راست")
    health.save_data()
    health.load_data()
    assert health.txt_allergy.toPlainText() == "حساسیت فصلی خفیف"
    assert health.txt_knee.toPlainText() == "درد خفیف زانوی راست"

    # Tab 1: Physical Assessment CRUD
    detail.tabs.setCurrentIndex(1)
    qtbot.wait(15)
    assess = detail.view_assessment
    initial_rows = assess.table.rowCount()

    assess.spin_height.setValue(179.0)
    assess.spin_weight.setValue(79.5)
    assess.spin_waist.setValue(84.0)
    assess.spin_neck.setValue(39.0)
    assess.spin_hip.setValue(96.0)
    assess.update_live_bmr()
    assert assess.lbl_live_bmr.text().strip() != ""

    assess.save_assessment()
    qtbot.wait(20)
    assert assess.table.rowCount() == initial_rows + 1

    from nemov.services.assessment_service import AssessmentService

    history = AssessmentService.get_member_assessments(member.id)
    assert len(history) == 1
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.Yes)
    assess.delete_assessment_confirm(history[0])
    assert assess.table.isRowHidden(0) is True
    assess.undo_banner.commit_now()
    qtbot.wait(20)
    assert AssessmentService.get_member_assessments(member.id) == []

    # Tabs 2 & 3: Workout & Nutrition archive tables render cleanly
    detail.tabs.setCurrentIndex(2)
    qtbot.wait(10)
    assert detail.table_workout is not None
    detail.tabs.setCurrentIndex(3)
    qtbot.wait(10)
    assert detail.table_nutrition is not None


@pytest.mark.e2e
def test_delete_single_assessment_keeps_other_assessments_visible(qtbot, main_window, isolated_nemov_env, monkeypatch):
    from nemov.services.assessment_service import AssessmentService

    member = isolated_nemov_env["members"][0]
    a1 = AssessmentService.add_assessment(member.id, {"assessment_date_shamsi": "1405/01/10", "height_cm": 178.0, "weight_kg": 76.0})
    a2 = AssessmentService.add_assessment(member.id, {"assessment_date_shamsi": "1405/02/10", "height_cm": 178.0, "weight_kg": 78.0})
    a3 = AssessmentService.add_assessment(member.id, {"assessment_date_shamsi": "1405/03/10", "height_cm": 178.0, "weight_kg": 80.0})

    main_window.open_member_detail(member.id)
    qtbot.wait(30)
    detail = main_window.stack.currentWidget()
    detail.tabs.setCurrentIndex(1)
    qtbot.wait(20)
    assess = detail.view_assessment

    assert assess.table.rowCount() == 3
    for r in range(3):
        assert assess.table.isRowHidden(r) is False

    records = list(assess.records_list)
    deleted_rec = records[0]
    kept_ids = {r.id for r in records[1:]}
    assert {a1.id, a2.id, a3.id} == {deleted_rec.id} | kept_ids

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.Yes)

    # First test Undo restores visibility of all 3 rows and preserves DB records
    assess.delete_assessment_confirm(deleted_rec)
    assert assess.table.isRowHidden(0) is True
    assert assess.table.isRowHidden(1) is False
    assert assess.table.isRowHidden(2) is False
    assess.undo_banner.trigger_undo()
    qtbot.wait(20)
    assert len(AssessmentService.get_member_assessments(member.id)) == 3
    assert assess.table.rowCount() == 3
    for r in range(3):
        assert assess.table.isRowHidden(r) is False

    # Now commit deletion of row 0 and confirm the remaining 2 stay in DB and remain visible
    assess.delete_assessment_confirm(deleted_rec)
    assess.undo_banner.commit_now()
    qtbot.wait(20)

    remaining = AssessmentService.get_member_assessments(member.id)
    assert [x.id for x in remaining] and {x.id for x in remaining} == kept_ids
    assert assess.table.rowCount() == 2
    assert assess.table.isRowHidden(0) is False
    assert assess.table.isRowHidden(1) is False
