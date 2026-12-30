"""Pure-Python Jalali (Solar Hijri) and Tehran timezone helpers (no external deps)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))

_PERSIAN_ARABIC_TO_ASCII = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_ASCII_TO_PERSIAN = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")

# Kazimierz Borkowski / jalaali-js breaks for the official Iranian Solar Hijri calendar.
_JALALI_BREAKS = (
    -61, 9, 38, 199, 426, 686, 756, 818, 1111, 1181, 1210,
    1635, 2060, 2097, 2192, 2262, 2324, 2394, 2456, 3178,
)


def _div(a: int, b: int) -> int:
    """Integer truncation toward zero (matches jalaali-js `div`)."""
    return int(a / b)


def _mod(a: int, b: int) -> int:
    """Remainder matching jalaali-js `mod`."""
    return a - _div(a, b) * b


def _jal_cal(jy: int) -> tuple[int, int, int]:
    """Returns `(leap, gy, march)` where `leap == 0` iff `jy` is a Jalali leap year."""
    if jy < _JALALI_BREAKS[0] or jy >= _JALALI_BREAKS[-1]:
        raise ValueError(f"Invalid Jalali year: {jy}")

    gy = jy + 621
    leap_j = -14
    jp = _JALALI_BREAKS[0]
    jump = 0

    for jm in _JALALI_BREAKS[1:]:
        jump = jm - jp
        if jy < jm:
            break
        leap_j = leap_j + _div(jump, 33) * 8 + _div(_mod(jump, 33), 4)
        jp = jm

    n = jy - jp
    leap_j = leap_j + _div(n, 33) * 8 + _div(_mod(n, 33) + 3, 4)
    if _mod(jump, 33) == 4 and jump - n == 4:
        leap_j += 1

    leap_g = _div(gy, 4) - _div((_div(gy, 100) + 1) * 3, 4) - 150
    march = 20 + leap_j - leap_g

    if jump - n < 6:
        n = n - jump + _div(jump + 4, 33) * 33
    leap = _mod(_mod(n + 1, 33) - 1, 4)
    if leap == -1:
        leap = 4

    return leap, gy, march


def _g2d(gy: int, gm: int, gd: int) -> int:
    d = (
        _div((gy + _div(gm - 8, 6) + 100100) * 1461, 4)
        + _div(153 * _mod(gm + 9, 12) + 2, 5)
        + gd
        - 34840408
    )
    d = d - _div(_div(gy + 100100 + _div(gm - 8, 6), 100) * 3, 4) + 752
    return d


def _d2g(jdn: int) -> tuple[int, int, int]:
    j = 4 * jdn + 139361631
    j = j + _div(_div(4 * jdn + 183187720, 146097) * 3, 4) * 4 - 3908
    i = _div(_mod(j, 1461), 4) * 5 + 308
    gd = _div(_mod(i, 153), 5) + 1
    gm = _mod(_div(i, 153), 12) + 1
    gy = _div(j, 1461) - 100100 + _div(8 - gm, 6)
    return gy, gm, gd


def _j2d(jy: int, jm: int, jd: int) -> int:
    _, gy, march = _jal_cal(jy)
    return _g2d(gy, 3, march) + (jm - 1) * 31 - _div(jm, 7) * (jm - 7) + jd - 1


def _d2j(jdn: int) -> tuple[int, int, int]:
    gy, _, _ = _d2g(jdn)
    jy = gy - 621
    leap, _, march = _jal_cal(jy)
    jdn1f = _g2d(gy, 3, march)
    k = jdn - jdn1f
    if k >= 0:
        if k <= 185:
            jm = 1 + _div(k, 31)
            jd = _mod(k, 31) + 1
            return jy, jm, jd
        k -= 186
    else:
        jy -= 1
        k += 179
        if leap == 1:
            k += 1
    jm = 7 + _div(k, 30)
    jd = _mod(k, 30) + 1
    return jy, jm, jd


def tehran_now(now_utc: datetime | None = None) -> datetime:
    """Returns current datetime in Tehran timezone (`UTC+03:30`)."""
    if now_utc is None:
        base = datetime.now(timezone.utc)
    elif now_utc.tzinfo is None:
        base = now_utc.replace(tzinfo=timezone.utc)
    else:
        base = now_utc.astimezone(timezone.utc)
    return base.astimezone(TEHRAN_TZ)


def normalize_digits(s: str) -> str:
    """Converts Persian/Arabic digits to ASCII and strips surrounding whitespace."""
    if s is None:
        return ""
    return str(s).translate(_PERSIAN_ARABIC_TO_ASCII).strip()


def to_persian_digits(s: str) -> str:
    """Converts ASCII digits to Persian digits."""
    if s is None:
        return ""
    return str(s).translate(_ASCII_TO_PERSIAN)


def is_jalali_leap(jy: int) -> bool:
    """Returns True iff Jalali year `jy` is a leap year (30-day Esfand)."""
    leap, _, _ = _jal_cal(int(jy))
    return leap == 0


def _parse_shamsi_parts(shamsi_str: str) -> tuple[int, int, int]:
    if shamsi_str is None:
        raise ValueError("Empty Shamsi date string")
    clean = normalize_digits(shamsi_str).replace("-", "/")
    if not clean:
        raise ValueError("Empty Shamsi date string")
    parts = [p.strip() for p in clean.split("/") if p.strip()]
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        raise ValueError(f"Invalid Shamsi date format: '{shamsi_str}'")
    jy, jm, jd = int(parts[0]), int(parts[1]), int(parts[2])
    if jy < 1 or jy >= _JALALI_BREAKS[-1]:
        raise ValueError(f"Invalid Jalali year: {jy}")
    if jm < 1 or jm > 12:
        raise ValueError(f"Invalid Jalali month: {jm}")
    max_days = 31 if jm <= 6 else (30 if jm <= 11 else (30 if is_jalali_leap(jy) else 29))
    if jd < 1 or jd > max_days:
        raise ValueError(f"Invalid Jalali day {jd} for {jy:04d}/{jm:02d}")
    return jy, jm, jd


def gregorian_to_shamsi(g_date: date | datetime) -> str:
    """Converts a Gregorian `date` or `datetime` to `YYYY/MM/DD` Shamsi string."""
    if g_date is None:
        raise ValueError("Gregorian date is required")
    d = g_date.date() if isinstance(g_date, datetime) else g_date
    jy, jm, jd = _d2j(_g2d(d.year, d.month, d.day))
    return f"{jy:04d}/{jm:02d}/{jd:02d}"


def shamsi_to_gregorian(shamsi_str: str) -> date:
    """Converts `YYYY/MM/DD` Shamsi string to Gregorian `date`. Raises ValueError if invalid."""
    jy, jm, jd = _parse_shamsi_parts(shamsi_str)
    gy, gm, gd = _d2g(_j2d(jy, jm, jd))
    return date(gy, gm, gd)


def format_shamsi(raw: str) -> str:
    """Returns zero-padded ASCII `YYYY/MM/DD`, or `""` if empty."""
    if raw is None:
        return ""
    clean = normalize_digits(raw).replace("-", "/")
    if not clean:
        return ""
    parts = [p.strip() for p in clean.split("/") if p.strip()]
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        return f"{int(parts[0]):04d}/{int(parts[1]):02d}/{int(parts[2]):02d}"
    return clean


def is_valid_shamsi(raw: str) -> bool:
    """Checks whether `raw` is a complete and valid Shamsi date."""
    try:
        shamsi_to_gregorian(raw)
        return True
    except (ValueError, TypeError):
        return False


def get_today_shamsi(now_utc: datetime | None = None) -> str:
    """Returns today's Shamsi date (`YYYY/MM/DD`) using Tehran time."""
    return gregorian_to_shamsi(tehran_now(now_utc).date())


def add_months_shamsi(shamsi_str: str, months: int) -> str:
    """Adds `months` to a Shamsi date, handling leap-year 30-day Esfand accurately."""
    if not shamsi_str:
        return ""
    try:
        jy, jm, jd = _parse_shamsi_parts(shamsi_str)
        total_m = (jm - 1) + int(months)
        new_y = jy + total_m // 12
        new_m = (total_m % 12) + 1
        max_days = 31 if new_m <= 6 else (30 if new_m <= 11 else (30 if is_jalali_leap(new_y) else 29))
        new_d = min(jd, max_days)
        return f"{new_y:04d}/{new_m:02d}/{new_d:02d}"
    except (ValueError, TypeError):
        return ""


def days_until_expire(expire_shamsi: str, today_g: date | None = None) -> int:
    """Returns days until expiration (negative if expired), or `-999` if empty/invalid."""
    if not expire_shamsi:
        return -999
    try:
        exp_g = shamsi_to_gregorian(expire_shamsi)
        if today_g is None:
            base_g = tehran_now().date()
        elif isinstance(today_g, datetime):
            base_g = today_g.date()
        else:
            base_g = today_g
        return (exp_g - base_g).days
    except (ValueError, TypeError):
        return -999


def is_membership_active(expire_shamsi: str, today_g: date | None = None) -> bool:
    """Returns True iff `days_until_expire >= 0`."""
    return days_until_expire(expire_shamsi, today_g=today_g) >= 0


def utc_now_iso() -> str:
    """Returns current UTC timestamp in fixed-width `YYYY-MM-DDTHH:MM:SSZ` format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
