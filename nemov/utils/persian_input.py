"""Persian/Arabic text, digit, float parsing, and app-wide Qt6 numeric keyboard input filter."""

from __future__ import annotations

import math
import re
from typing import Any, Optional

from PyQt6.QtCore import QEvent, QObject, Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import QAbstractSpinBox, QApplication, QDoubleSpinBox

_DIGIT_TRANS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_DIGIT_KEY_MAP = {
    "0": Qt.Key.Key_0,
    "1": Qt.Key.Key_1,
    "2": Qt.Key.Key_2,
    "3": Qt.Key.Key_3,
    "4": Qt.Key.Key_4,
    "5": Qt.Key.Key_5,
    "6": Qt.Key.Key_6,
    "7": Qt.Key.Key_7,
    "8": Qt.Key.Key_8,
    "9": Qt.Key.Key_9,
}
_PERSIAN_ARABIC_DIGITS = set("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩")
_DECIMAL_SEPARATORS = {"٫", "/", "،"}


def normalize_persian_text(text: Any) -> str:
    """Normalizes Arabic yeh/kaf to Persian yeh/kaf and collapses redundant horizontal whitespace."""
    if text is None:
        return ""
    s = str(text).replace("ي", "ی").replace("ى", "ی").replace("ك", "ک")
    s = re.sub(r"[ \t\r\f\v\u00a0]+", " ", s).strip()
    return s


def persian_search_variants(query: Any) -> list[str]:
    """Returns unique non-empty search variants covering Persian/Arabic yeh/kaf and ASCII digits."""
    raw = str(query or "").strip()
    if not raw:
        return []
    raw_clean = re.sub(r"[ \t\r\f\v\u00a0]+", " ", raw).strip()
    fa = normalize_persian_text(raw_clean)
    ar = fa.replace("ی", "ي").replace("ک", "ك")
    fa_ascii = fa.translate(_DIGIT_TRANS)
    ar_ascii = ar.translate(_DIGIT_TRANS)
    raw_ascii = raw_clean.translate(_DIGIT_TRANS)

    variants: list[str] = []
    for cand in (raw_clean, fa, ar, fa_ascii, ar_ascii, raw_ascii):
        if cand and cand not in variants:
            variants.append(cand)
    return variants


def parse_persian_float(value: Any, default: float = 0.0) -> float:
    """Parses ints, floats, or Persian/Arabic numeric strings (handles ٫, /, thousands separators)."""
    if value is None or isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        fval = float(value)
        return fval if math.isfinite(fval) else default

    s = str(value).translate(_DIGIT_TRANS).strip()
    if not s:
        return default

    # Strip whitespace and obvious thousands separators (Arabic thousands sep ٬)
    s = s.replace("\u066c", "").replace("٬", "").replace(" ", "").replace("\u00a0", "")
    # Convert Persian decimal separator ٫ to dot
    s = s.replace("٫", ".")
    # Convert slash used as decimal separator (e.g. "82/5") when matching numeric pattern
    if "/" in s and re.fullmatch(r"[+-]?\d+/\d+", s):
        s = s.replace("/", ".")
    # Handle Arabic comma ،: if followed by 1-2 digits and no dot, treat as decimal; else strip as thousands sep
    if "،" in s:
        if "." not in s and re.fullmatch(r"[+-]?\d+،\d{1,2}", s):
            s = s.replace("،", ".")
        else:
            s = s.replace("،", "")
    # Handle ASCII comma , similarly
    if "," in s:
        if "." not in s and re.fullmatch(r"[+-]?\d+,\d{1,2}", s):
            s = s.replace(",", ".")
        else:
            s = s.replace(",", "")

    try:
        fval = float(s)
        return fval if math.isfinite(fval) else default
    except (ValueError, TypeError):
        return default


def _is_double_spinbox_target(watched: QObject) -> bool:
    if isinstance(watched, QDoubleSpinBox):
        return True
    parent = watched.parent() if watched is not None else None
    return isinstance(parent, QDoubleSpinBox)


def _is_spinbox_target(watched: QObject) -> bool:
    if isinstance(watched, QAbstractSpinBox):
        return True
    parent = watched.parent() if watched is not None else None
    return isinstance(parent, QAbstractSpinBox)


class PersianNumericInputFilter(QObject):
    """App-wide event filter translating Persian/Arabic digits & decimals on QAbstractSpinBox widgets."""

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._dispatching = False

    def eventFilter(self, watched: Optional[QObject], event: Optional[QEvent]) -> bool:
        if (
            self._dispatching
            or watched is None
            or event is None
            or event.type() != QEvent.Type.KeyPress
        ):
            return False

        if not _is_spinbox_target(watched):
            return False

        if not isinstance(event, QKeyEvent):
            return False

        text = event.text()
        if not text:
            return False

        is_double = _is_double_spinbox_target(watched)
        needs_translation = any(ch in _PERSIAN_ARABIC_DIGITS for ch in text) or (
            is_double and any(ch in _DECIMAL_SEPARATORS for ch in text)
        )
        if not needs_translation:
            return False

        translated_chars: list[str] = []
        for ch in text:
            if ch in _PERSIAN_ARABIC_DIGITS:
                translated_chars.append(ch.translate(_DIGIT_TRANS))
            elif is_double and ch in _DECIMAL_SEPARATORS:
                translated_chars.append(".")
            else:
                translated_chars.append(ch)
        new_text = "".join(translated_chars)
        if new_text == text:
            return False

        if len(new_text) == 1 and new_text in _DIGIT_KEY_MAP:
            new_key = int(_DIGIT_KEY_MAP[new_text])
        elif len(new_text) == 1 and new_text == ".":
            new_key = int(Qt.Key.Key_Period)
        else:
            new_key = event.key()

        new_event = QKeyEvent(
            QEvent.Type.KeyPress,
            new_key,
            event.modifiers(),
            new_text,
            event.isAutoRepeat(),
            event.count(),
        )
        self._dispatching = True
        try:
            QApplication.sendEvent(watched, new_event)
        finally:
            self._dispatching = False
        return True


def install_persian_input_filter(app: QApplication) -> PersianNumericInputFilter:
    """Installs a global PersianNumericInputFilter on the given QApplication and returns it."""
    flt = PersianNumericInputFilter(app)
    app.installEventFilter(flt)
    return flt
