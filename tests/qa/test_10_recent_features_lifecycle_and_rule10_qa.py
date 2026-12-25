"""Item #6 Permanent CI QA Suite 10:
Flagship feature smoke coverage (Wallet, Notification Center, TrainerRegisterDialog v2,
Bilateral AssessmentView + US Navy + BodyAnatomyWidget, HealthRecordView conditional boxes,
SmsView + DuplicateSmsWarningDialog + SmsLog), Dark <-> Light theme lifecycle stress test,
permanent Rule-10 & CI static gate, and Visual QA captures for modified Item #6 views.
"""

import re
from pathlib import Path

import pytest
from PyQt6.QtWidgets import QMessageBox

ARTIFACT_DIR = Path(
    "C:/Users/user/.gemini/antigravity/brain/38286b00-c4a5-4e2e-b521-f8e3e469d089"
)


def test_flagship_features_smoke(qtbot, isolated_nemov_env, monkeypatch):
    from nemov.services.notification_service import NotificationService
    from nemov.services.sms_service import SmsService
    from nemov.utils.bmr_calculator import calculate_us_navy_body_fat
    from nemov.views.assessment_view import AssessmentView
    from nemov.views.components.duplicate_sms_dialog import DuplicateSmsWarningDialog
    from nemov.views.components.wallet_topup_dialog import WalletTopupDialog
    from nemov.views.health_record_view import HealthRecordView
    from nemov.views.sms_view import SmsView, _SmoothScrollTableWidget
    from nemov.views.trainer_register_dialog import TrainerRegisterDialog

    member = isolated_nemov_env["members"][0]
    monkeypatch.setattr(SmsService, "get_balance", lambda *a, **kw: {"success": True, "remaining": 100})
    monkeypatch.setattr(SmsService, "get_wallet_balance", lambda *a, **kw: {"success": True, "balance_toman": 50000})
    monkeypatch.setattr(SmsService, "get_history", lambda *a, **kw: [])

    # 1) Wallet constants + dialog
    assert SmsService.WALLET_MIN_TOPUP_TOMAN == 10_000
    assert SmsService.WALLET_MAX_TOPUP_TOMAN == 1_000_000
    w_dlg = WalletTopupDialog(current_balance=50000)
    qtbot.addWidget(w_dlg)
    assert w_dlg is not None

    # 2) Notification Center mark-all-read
    NotificationService.mark_all_as_read()
    assert isinstance(NotificationService.get_history(), list)

    # 3) TrainerRegisterDialog v2
    tr_dlg = TrainerRegisterDialog()
    qtbot.addWidget(tr_dlg)
    assert hasattr(tr_dlg, "set_gender") and hasattr(tr_dlg, "go_to_step")
    tr_dlg.set_gender("female")
    assert tr_dlg.selected_gender == "female"

    # 4) AssessmentView + US Navy + BodyAnatomyWidget + HealthRecordView conditional boxes
    bf, cat = calculate_us_navy_body_fat(180, 39, 86, gender="male")
    assert bf is not None and bool(cat)

    av = AssessmentView(member.id)
    qtbot.addWidget(av)
    assert hasattr(av, "anatomy_widget")
    av.anatomy_widget.set_active_region("left_calf", 38.5, animate=False)
    assert av.anatomy_widget.current_view == "back"

    hr = HealthRecordView(member.id)
    qtbot.addWidget(hr)
    assert hasattr(hr, "box_allergy") and hasattr(hr, "box_medication")

    # 5) SmsView + DuplicateSmsWarningDialog
    sv = SmsView()
    qtbot.addWidget(sv)
    assert isinstance(sv.table_members, _SmoothScrollTableWidget)
    assert isinstance(sv.table_history, _SmoothScrollTableWidget)
    assert hasattr(sv, "combo_member_filter")

    dup = DuplicateSmsWarningDialog(
        [{"name": "آرش", "phone": "09121112233", "last_sent_display": "1405/10/01 - 12:00"}],
        total_selected=2,
        message_type="tuition",
    )
    qtbot.addWidget(dup)
    assert dup.get_final_send_count() == 1


def test_theme_lifecycle_stress_all_major_views(qapp, qtbot, isolated_nemov_env, monkeypatch):
    from nemov.services.sms_service import SmsService
    from nemov.utils.theme_manager import ThemeManager
    from nemov.views.accounting_view import AccountingView
    from nemov.views.assessment_view import AssessmentView
    from nemov.views.backup_view import BackupView
    from nemov.views.components.duplicate_sms_dialog import DuplicateSmsWarningDialog
    from nemov.views.dashboard_view import DashboardView
    from nemov.views.health_record_view import HealthRecordView
    from nemov.views.login_view import LoginView
    from nemov.views.member_list_view import MemberListView
    from nemov.views.sms_view import SmsView
    from nemov.views.trainer_register_dialog import TrainerRegisterDialog

    member = isolated_nemov_env["members"][0]
    monkeypatch.setattr(SmsService, "get_balance", lambda *a, **kw: {"success": True, "remaining": 50})
    monkeypatch.setattr(SmsService, "get_wallet_balance", lambda *a, **kw: {"success": True, "balance_toman": 0})
    monkeypatch.setattr(SmsService, "get_history", lambda *a, **kw: [])
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **kw: QMessageBox.StandardButton.Ok)

    factories = (
        lambda: LoginView(),
        lambda: DashboardView(),
        lambda: MemberListView(),
        lambda: AccountingView(),
        lambda: BackupView(),
        lambda: SmsView(),
        lambda: AssessmentView(member.id),
        lambda: HealthRecordView(member.id),
        lambda: DuplicateSmsWarningDialog(
            [{"name": "آرش", "phone": "09121112233", "last_sent_display": "1405/10/01 - 12:00"}],
            total_selected=1,
            message_type="tuition",
        ),
        lambda: TrainerRegisterDialog(),
    )

    try:
        ThemeManager.apply_theme("crimson_fury", qapp, animate=False)
        widgets = []
        for make_widget in factories:
            w = make_widget()
            w.show()
            widgets.append(w)
        qapp.processEvents()
        ThemeManager.apply_theme("olympic_white", qapp, animate=False)
        qapp.processEvents()
        ThemeManager.apply_theme("crimson_fury", qapp, animate=False)
        qapp.processEvents()
        for w in widgets:
            w.close()
            w.deleteLater()
        qapp.processEvents()
        # Trigger theme switch AFTER destroy to catch dangling lambdas / RuntimeErrors
        ThemeManager.apply_theme("olympic_white", qapp, animate=False)
        ThemeManager.apply_theme("crimson_fury", qapp, animate=False)
    finally:
        ThemeManager.apply_theme("crimson_fury", qapp, animate=False)


def test_rule10_and_ci_static_gate():
    repo_root = Path(__file__).resolve().parents[2]
    hex8_re = re.compile(r"#[0-9A-Fa-f]{8}\b")
    lambda_theme_re = re.compile(r"theme_changed\.connect\(\s*lambda\b")
    dashed_re = re.compile(r"border(?:-[a-z]+)?\s*:\s*[^;\n]*\bdashed\b", re.IGNORECASE)
    ph_re = re.compile(r"setPlaceholderText\(\s*(['\"])(.*?)\1", re.DOTALL)

    scan_files = list((repo_root / "nemov" / "views").rglob("*.py")) + [
        repo_root / "nemov" / "utils" / "theme_manager.py"
    ]
    assert len(scan_files) >= 15

    violations = []
    for path in scan_files:
        src = path.read_text(encoding="utf-8")
        rel = path.relative_to(repo_root)
        if hex8_re.findall(src):
            violations.append(f"8-digit hex in {rel}: {hex8_re.findall(src)}")
        if lambda_theme_re.search(src):
            violations.append(f"lambda on theme_changed in {rel}")
        if dashed_re.findall(src):
            violations.append(f"dashed border in {rel}: {dashed_re.findall(src)}")
        for m in ph_re.finditer(src):
            if "..." in m.group(2):
                violations.append(f"ellipsis in placeholder {rel}: {m.group(2)!r}")

    assert violations == [], "Rule-10 / CI static gate violations:\n" + "\n".join(violations)

    spec_src = (repo_root / "Nemov.spec").read_text(encoding="utf-8")
    assert "'tests'" in spec_src, "Nemov.spec must exclude 'tests'"


def test_item6_visual_qa_renders(qapp, qtbot, isolated_nemov_env):
    from PyQt6.QtGui import QFont, QFontDatabase
    from nemov.utils.theme_manager import ThemeManager
    from nemov.views.accounting_view import AccountingView
    from nemov.views.backup_view import BackupView
    from nemov.views.login_view import LoginView

    repo_root = Path(__file__).resolve().parents[2]
    fonts_dir = repo_root / "resources" / "fonts"
    if fonts_dir.exists():
        for f in sorted(fonts_dir.glob("*.ttf")):
            QFontDatabase.addApplicationFont(str(f))
    if "Vazirmatn" in QFontDatabase.families():
        qapp.setFont(QFont("Vazirmatn", 10))

    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    try:
        ThemeManager.apply_theme("crimson_fury", qapp, animate=False)

        lv = LoginView()
        lv.resize(980, 680)
        lv.show()
        qapp.processEvents()
        p_login = ARTIFACT_DIR / "qa_item6_login_dark.png"
        lv.grab().save(str(p_login))
        assert p_login.exists() and p_login.stat().st_size > 10000
        lv.close()

        bv = BackupView()
        bv.resize(1200, 760)
        bv.show()
        qapp.processEvents()
        p_bkp = ARTIFACT_DIR / "qa_item6_backup_dark.png"
        bv.grab().save(str(p_bkp))
        assert p_bkp.exists() and p_bkp.stat().st_size > 10000
        bv.close()

        av = AccountingView()
        av.resize(1240, 760)
        av.show()
        qapp.processEvents()
        p_acc_d = ARTIFACT_DIR / "qa_item6_accounting_dark.png"
        img_d = av.grab().toImage()
        img_d.save(str(p_acc_d))
        assert p_acc_d.exists() and p_acc_d.stat().st_size > 10000

        ThemeManager.apply_theme("olympic_white", qapp, animate=False)
        qapp.processEvents()
        p_acc_l = ARTIFACT_DIR / "qa_item6_accounting_light.png"
        img_l = av.grab().toImage()
        img_l.save(str(p_acc_l))
        assert p_acc_l.exists() and p_acc_l.stat().st_size > 10000
        assert img_d.bits().asstring(img_d.sizeInBytes()) != img_l.bits().asstring(img_l.sizeInBytes())
        av.close()
    finally:
        ThemeManager.apply_theme("crimson_fury", qapp, animate=False)
