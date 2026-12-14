import pytest
from PyQt6.QtCore import Qt


@pytest.mark.e2e
def test_login_boundary_and_invalid_inputs(qtbot, isolated_nemov_env):
    from nemov.auth.authentication import CurrentUser
    from nemov.utils import rate_limiter
    from nemov.views.login_view import LoginView

    CurrentUser.logout()
    view = LoginView()
    qtbot.addWidget(view)
    view.resize(1100, 760)
    view.show()
    qtbot.wait(20)

    emitted = []
    view.login_success.connect(lambda: emitted.append(True))

    invalid_cases = [
        ("", ""),
        ("   ", "   "),
        ("qa_coach", ""),
        ("qa_coach", "WrongPass!"),
        ("nonexistent_user", "QaPass123!"),
        ("' OR 1=1 --", "QaPass123!"),
        ("۰۹۱۲۳۴۵۶۷۸۹", "۱۲۳۴۵"),
    ]

    for username, password in invalid_cases:
        rate_limiter.reset_attempts("login:desktop")
        view.login_lock_countdown = 0
        view.txt_username.clear()
        view.txt_password.clear()
        view.txt_username.setText(username)
        view.txt_password.setText(password)
        qtbot.mouseClick(view.btn_login, Qt.MouseButton.LeftButton)
        qtbot.wait(10)

    assert emitted == []
    assert CurrentUser.get() is None
    view.close()


@pytest.mark.e2e
def test_login_valid_credentials_emits_success(qtbot, isolated_nemov_env):
    from nemov.auth.authentication import CurrentUser
    from nemov.utils import rate_limiter
    from nemov.views.login_view import LoginView

    CurrentUser.logout()
    rate_limiter.reset_attempts("login:desktop")

    view = LoginView()
    qtbot.addWidget(view)
    view.resize(1100, 760)
    view.show()
    qtbot.wait(20)

    view.txt_username.setText("qa_coach")
    view.txt_password.setText("QaPass123!")

    with qtbot.waitSignal(view.login_success, timeout=2000):
        qtbot.mouseClick(view.btn_login, Qt.MouseButton.LeftButton)

    assert CurrentUser.get() is not None
    assert CurrentUser.get().username == "qa_coach"
    view.close()


@pytest.mark.e2e
def test_register_and_recovery_dialogs_boundary(qtbot, isolated_nemov_env):
    from nemov.views.password_recovery_dialog import PasswordRecoveryDialog
    from nemov.views.trainer_register_dialog import TrainerRegisterDialog

    reg = TrainerRegisterDialog()
    qtbot.addWidget(reg)
    reg.show()
    qtbot.wait(15)
    reg.txt_username.clear()
    reg.txt_password.clear()
    reg.do_register()
    assert reg.result() == 0
    reg.close()

    rec = PasswordRecoveryDialog()
    qtbot.addWidget(rec)
    rec.show()
    qtbot.wait(15)
    rec.txt_phone.clear()
    rec.txt_recovery_code.clear()
    rec.do_verify_secret()
    rec.switch_mode(1)
    rec.txt_sms_identity.clear()
    rec.do_verify_sms_otp()
    assert rec.result() == 0
    rec.close()
