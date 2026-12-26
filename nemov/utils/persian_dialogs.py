"""Global context-aware Persian button localizer for Qt QMessageBox and QDialogButtonBox."""

from __future__ import annotations

import re
from typing import Optional

from PyQt6.QtCore import QEvent, QObject, Qt
from PyQt6.QtWidgets import QApplication, QDialogButtonBox, QMessageBox

_ARABIC_NORM_TABLE = str.maketrans({
    "ي": "ی",
    "ى": "ی",
    "ك": "ک",
    "أ": "ا",
    "إ": "ا",
})

_ENGLISH_STANDARD_LABELS = {
    "ok": "تأیید",
    "yes": "بله",
    "no": "خیر",
    "cancel": "انصراف",
    "close": "بستن",
    "save": "ذخیره",
    "apply": "اعمال",
    "retry": "تلاش مجدد",
    "discard": "صرف‌نظر",
    "ignore": "نادیده گرفتن",
    "abort": "لغو",
    "yes to all": "بله برای همه",
    "no to all": "خیر برای همه",
}

_SECONDARY_MSG_BUTTONS = (
    QMessageBox.StandardButton.No,
    QMessageBox.StandardButton.NoToAll,
    QMessageBox.StandardButton.Cancel,
    QMessageBox.StandardButton.Close,
    QMessageBox.StandardButton.Discard,
    QMessageBox.StandardButton.Ignore,
    QMessageBox.StandardButton.Abort,
)


def _normalize_for_match(text: Optional[str]) -> str:
    if not text:
        return ""
    norm = str(text).translate(_ARABIC_NORM_TABLE)
    return re.sub(r"[ \t\r\f\v]+", " ", norm).strip()


def _strip_undo_footnotes(text: str) -> str:
    """Removes Undo footnote lines so 'فرصت بازگردانی' never triggers restore wording."""
    if not text:
        return ""
    kept_lines = []
    for line in str(text).splitlines():
        norm_line = _normalize_for_match(line)
        if "فرصت بازگردانی" in norm_line:
            continue
        cleaned = re.sub(r"نکته\s*:.*$", "", norm_line).strip()
        if cleaned:
            kept_lines.append(cleaned)
    return "\n".join(kept_lines)


def _clean_btn_key(raw_text: Optional[str]) -> str:
    return (raw_text or "").replace("&", "").strip().lower()


def resolve_yes_no_labels(title: str, text: str) -> tuple[str, str]:
    """Returns context-aware Persian (yes_label, no_label) for a Yes/No confirmation dialog."""
    title_norm = _normalize_for_match(title)
    body_norm = _strip_undo_footnotes(text)
    combined = f"{title_norm}\n{body_norm}"

    if "تایید نهایی حذف" in combined or "تأیید نهایی حذف" in combined:
        return ("بله، حذف نهایی", "انصراف")
    if "بازنشانی" in title_norm:
        return ("بله، بازنشانی شود", "انصراف")
    if "بازگردانی" in title_norm:
        return ("بله، بازگردانی شود", "انصراف")
    if "ارسال پیامک" in combined:
        return ("بله، ارسال شود", "انصراف")
    if any(k in combined for k in ("به‌روزرسانی", "بروزرسانی", "به روزرسانی")):
        return ("بله، به‌روزرسانی شود", "انصراف")
    if any(k in combined for k in ("عکس‌برداری مجدد", "عکس برداری مجدد", "ثبت مجدد عکس")):
        return ("بله، ثبت مجدد", "خیر")
    if "ضبط مجدد" in combined:
        return ("بله، ضبط مجدد", "خیر")
    if "هشدار پزشکی" in combined:
        return ("بله، ادامه می‌دهم", "انصراف")
    if "تکراری" in combined:
        return ("بله، ثبت شود", "انصراف")
    if any(k in combined for k in ("حذف", "پاک کردن", "پاک‌سازی", "پاک سازی", "پاک خواهد شد")):
        return ("بله، حذف شود", "انصراف")
    return ("بله", "خیر")


def _get_palette():
    try:
        from nemov.utils.theme_manager import ThemeManager
        return ThemeManager.get_current_palette()
    except Exception:
        return None


def _style_message_box_buttons(box: QMessageBox) -> None:
    pal = _get_palette()
    if pal is not None:
        pri_bg = pal.primary
        pri_fg = pal.primary_text
        pri_hv = pal.primary_hover
        sec_bg = pal.btn_sec_bg
        sec_fg = pal.btn_sec_text
        sec_bd = pal.btn_sec_border
        sec_hv = pal.btn_sec_hover
        sec_hv_fg = pal.text_primary
    else:
        pri_bg = "#DC2626"
        pri_fg = "#FFFFFF"
        pri_hv = "#B91C1C"
        sec_bg = "#252525"
        sec_fg = "#E0E0E0"
        sec_bd = "#3D3D3D"
        sec_hv = "#303030"
        sec_hv_fg = "#FFFFFF"

    primary_qss = (
        f"QPushButton {{"
        f" background-color: {pri_bg};"
        f" color: {pri_fg};"
        f" border: 1px solid {pri_bg};"
        f" border-radius: 7px;"
        f" padding: 6px 14px;"
        f" min-width: 84px;"
        f" font-weight: bold;"
        f"}}"
        f"QPushButton:hover {{"
        f" background-color: {pri_hv};"
        f" border-color: {pri_hv};"
        f"}}"
    )
    secondary_qss = (
        f"QPushButton {{"
        f" background-color: {sec_bg};"
        f" color: {sec_fg};"
        f" border: 1px solid {sec_bd};"
        f" border-radius: 7px;"
        f" padding: 6px 14px;"
        f" min-width: 84px;"
        f" font-weight: bold;"
        f"}}"
        f"QPushButton:hover {{"
        f" background-color: {sec_hv};"
        f" color: {sec_hv_fg};"
        f"}}"
    )

    secondary_set = set(_SECONDARY_MSG_BUTTONS)
    for btn in box.buttons():
        if btn is None:
            continue
        std = box.standardButton(btn)
        if std in secondary_set:
            btn.setStyleSheet(secondary_qss)
        else:
            btn.setStyleSheet(primary_qss)


def localize_message_box(box: QMessageBox) -> None:
    """Applies RTL direction, context-aware Persian button text, and crisp theme styles."""
    box.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

    if not box.property("_nemov_localized"):
        btn_yes = box.button(QMessageBox.StandardButton.Yes)
        btn_no = box.button(QMessageBox.StandardButton.No)
        if (
            btn_yes is not None
            and btn_no is not None
            and _clean_btn_key(btn_yes.text()) == "yes"
            and _clean_btn_key(btn_no.text()) == "no"
        ):
            yes_lbl, no_lbl = resolve_yes_no_labels(box.windowTitle(), box.text())
            btn_yes.setText(yes_lbl)
            btn_no.setText(no_lbl)

        for btn in box.buttons():
            if btn is None:
                continue
            key = _clean_btn_key(btn.text())
            translated = _ENGLISH_STANDARD_LABELS.get(key)
            if translated:
                btn.setText(translated)
        box.setProperty("_nemov_localized", True)

    _style_message_box_buttons(box)
    box.adjustSize()


def localize_dialog_button_box(bbox: QDialogButtonBox) -> None:
    """Translates English default StandardButton labels inside QDialogButtonBox."""
    if isinstance(bbox.parent(), QMessageBox):
        return
    for btn in bbox.buttons():
        if btn is None:
            continue
        if bbox.standardButton(btn) == QDialogButtonBox.StandardButton.NoButton:
            continue
        key = _clean_btn_key(btn.text())
        translated = _ENGLISH_STANDARD_LABELS.get(key)
        if translated:
            btn.setText(translated)


class PersianDialogLocalizer(QObject):
    """App-wide event filter localizing QMessageBox and QDialogButtonBox on show."""

    def eventFilter(self, obj, event):
        try:
            if event is not None and event.type() == QEvent.Type.Show:
                if isinstance(obj, QMessageBox):
                    localize_message_box(obj)
                elif isinstance(obj, QDialogButtonBox):
                    localize_dialog_button_box(obj)
        except RuntimeError:
            pass
        return False


def install_persian_dialog_localizer(app: QApplication) -> PersianDialogLocalizer:
    """Idempotently installs the global Persian dialog button localizer on app."""
    existing = getattr(app, "_persian_dialog_localizer", None)
    if isinstance(existing, PersianDialogLocalizer):
        return existing
    localizer = PersianDialogLocalizer(app)
    app.installEventFilter(localizer)
    app._persian_dialog_localizer = localizer
    return localizer
