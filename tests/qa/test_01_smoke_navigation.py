import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog


ALL_COACH_PAGES = [
    "dashboard",
    "members",
    "workouts",
    "nutrition",
    "templates",
    "exercises",
    "foods",
    "accounting",
    "sms",
    "backup",
]


@pytest.mark.smoke
def test_all_pages_load_and_preserve_rtl(qtbot, main_window):
    for page_id in ALL_COACH_PAGES:
        main_window.switch_page(page_id)
        qtbot.wait(20)
        current = main_window.stack.currentWidget()
        assert current is not None, f"Page {page_id} did not set a current widget"
        assert current.isVisible(), f"Page {page_id} is not visible"
        assert current.layoutDirection() == Qt.LayoutDirection.RightToLeft, (
            f"Page {page_id} lost RightToLeft direction"
        )


@pytest.mark.smoke
def test_dashboard_four_quick_actions(qtbot, main_window, monkeypatch):
    main_window.switch_page("dashboard")
    qtbot.wait(20)
    dash = main_window.view_dashboard

    calls = {"member_dlg": 0, "tuition_dlg": 0}

    from nemov.views import main_window as mw_mod
    from nemov.views.components import tuition_payment_dialog as tpd_mod

    monkeypatch.setattr(
        mw_mod.MemberFormDialog,
        "exec",
        lambda self: (calls.__setitem__("member_dlg", calls["member_dlg"] + 1), QDialog.DialogCode.Rejected)[1],
    )
    monkeypatch.setattr(
        tpd_mod.TuitionPaymentDialog,
        "exec",
        lambda self: (calls.__setitem__("tuition_dlg", calls["tuition_dlg"] + 1), QDialog.DialogCode.Rejected)[1],
    )

    qtbot.mouseClick(dash.btn_add_member, Qt.MouseButton.LeftButton)
    qtbot.wait(15)
    assert calls["member_dlg"] == 1

    qtbot.mouseClick(dash.btn_quick_tuition, Qt.MouseButton.LeftButton)
    qtbot.wait(15)
    assert calls["tuition_dlg"] == 1

    qtbot.mouseClick(dash.btn_new_workout, Qt.MouseButton.LeftButton)
    qtbot.wait(20)
    assert main_window.stack.currentWidget() is main_window.view_workouts

    main_window.switch_page("dashboard")
    qtbot.wait(15)
    qtbot.mouseClick(dash.btn_new_nutrition, Qt.MouseButton.LeftButton)
    qtbot.wait(20)
    assert main_window.stack.currentWidget() is main_window.view_nutrition


@pytest.mark.smoke
def test_sidebar_responsive_collapse_and_expand(qtbot, main_window):
    main_window._user_sidebar_override = None
    main_window.resize(980, 700)
    qtbot.wait(50)
    assert main_window.sidebar.is_collapsed() is True

    main_window.resize(1280, 800)
    qtbot.wait(50)
    assert main_window.sidebar.is_collapsed() is False


@pytest.mark.smoke
def test_sidebar_refresh_notifications_resilient_to_db_errors(main_window, monkeypatch):
    from nemov.services.notification_service import NotificationService

    def _raise_db_err():
        raise RuntimeError("simulated missing/closed DB")

    monkeypatch.setattr(NotificationService, "sync_and_get_unread_sidebar_notifications", staticmethod(_raise_db_err))
    main_window.sidebar.refresh_notifications()
    assert main_window.sidebar._total_notifs >= 0
