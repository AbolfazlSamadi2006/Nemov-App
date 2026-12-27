"""Structured catalog, normalization, legacy migration, risk scoring, and sync merge for medical conditions.

Pure Python module with zero PyQt6 dependencies.
"""
from __future__ import annotations

import json
from typing import Any

_EN_TO_FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def _to_fa_digits(value: int | str) -> str:
    return str(value).translate(_EN_TO_FA_DIGITS)


MEDICAL_CONDITION_CATALOG: tuple[dict[str, Any], ...] = (
    {
        "id": "bp",
        "title": "فشار خون",
        "short": "فشار خون",
        "icon": "gauge",
        "multi": False,
        "note_placeholder": "مثلاً: آخرین عدد ۱۴ روی ۹ یا مصرف قرص لوزارتان",
        "options": (
            {"id": "high", "label": "فشار خون بالا", "chip": "بالا", "severity": "crit"},
            {"id": "low", "label": "فشار خون پایین", "chip": "پایین", "severity": "warn"},
            {"id": "fluctuating", "label": "نوسانی / تحت کنترل", "chip": "نوسانی", "severity": "warn"},
        ),
    },
    {
        "id": "diabetes",
        "title": "دیابت",
        "short": "دیابت",
        "icon": "drop",
        "multi": False,
        "note_placeholder": "مثلاً: قند ناشتا یا دوز انسولین و متفورمین",
        "options": (
            {"id": "type1", "label": "نوع ۱ (انسولینی)", "chip": "نوع ۱", "severity": "crit"},
            {"id": "type2", "label": "نوع ۲", "chip": "نوع ۲", "severity": "warn"},
            {"id": "prediabetes", "label": "پیش‌دیابت", "chip": "پیش‌دیابت", "severity": "warn"},
            {"id": "gestational", "label": "دیابت بارداری", "chip": "بارداری", "severity": "warn"},
        ),
    },
    {
        "id": "heart",
        "title": "مشکلات قلبی",
        "short": "مشکلات قلبی",
        "icon": "heart",
        "multi": True,
        "note_placeholder": "مثلاً: تاییدیه پزشک قلب، سقف ضربان مجاز یا سابقه عمل",
        "options": (
            {"id": "mi", "label": "سابقه سکته قلبی", "chip": "سکته", "severity": "crit"},
            {"id": "hf", "label": "نارسایی قلبی", "chip": "نارسایی", "severity": "crit"},
            {"id": "arrhythmia", "label": "آریتمی", "chip": "آریتمی", "severity": "crit"},
            {"id": "coronary", "label": "تنگی عروق / استنت", "chip": "عروقی", "severity": "crit"},
            {"id": "valve", "label": "دریچه قلب", "chip": "دریچه", "severity": "warn"},
            {"id": "angina", "label": "درد قفسه سینه", "chip": "درد قفسه", "severity": "crit"},
        ),
    },
    {
        "id": "asthma",
        "title": "آسم و تنفسی",
        "short": "آسم و تنفسی",
        "icon": "lungs",
        "multi": True,
        "note_placeholder": "مثلاً: همراه داشتن اسپری سالبوتامول حین تمرین",
        "options": (
            {"id": "exercise", "label": "آسم ورزشی", "chip": "ورزشی", "severity": "warn"},
            {"id": "chronic", "label": "آسم مزمن", "chip": "مزمن", "severity": "warn"},
            {"id": "dyspnea", "label": "تنگی نفس فعالیتی", "chip": "تنگی نفس", "severity": "warn"},
        ),
    },
    {
        "id": "epilepsy",
        "title": "صرع / تشنج",
        "short": "صرع / تشنج",
        "icon": "bolt",
        "multi": False,
        "note_placeholder": "مثلاً: آخرین حمله و داروی مصرفی",
        "options": (
            {"id": "controlled", "label": "تحت کنترل با دارو", "chip": "تحت کنترل", "severity": "warn"},
            {"id": "recent", "label": "سابقه تشنج اخیر (پرخطر)", "chip": "اخیر", "severity": "crit"},
        ),
    },
    {
        "id": "migraine",
        "title": "میگرن و عصبی",
        "short": "میگرن و عصبی",
        "icon": "brain",
        "multi": True,
        "note_placeholder": "مثلاً: حساسیت به نور، کم‌آبی یا تمرینات پرفشار",
        "options": (
            {"id": "migraine", "label": "میگرن", "chip": "میگرن", "severity": "warn"},
            {"id": "tension", "label": "سردرد تنشی شدید", "chip": "تنشی", "severity": "warn"},
            {"id": "vertigo", "label": "سرگیجه مزمن", "chip": "سرگیجه", "severity": "warn"},
        ),
    },
    {
        "id": "thyroid",
        "title": "تیروئید",
        "short": "تیروئید",
        "icon": "thyroid",
        "multi": False,
        "note_placeholder": "مثلاً: دوز لووتیروکسین یا نتیجه آخرین آزمایش تیروئید",
        "options": (
            {"id": "hypo", "label": "کم‌کاری تیروئید", "chip": "کم‌کاری", "severity": "warn"},
            {"id": "hyper", "label": "پرکاری تیروئید", "chip": "پرکاری", "severity": "warn"},
        ),
    },
    {
        "id": "liver_kidney",
        "title": "کبد و کلیه",
        "short": "کبد و کلیه",
        "icon": "organ",
        "multi": True,
        "note_placeholder": "مثلاً: محدودیت سقف پروتئین یا منع مصرف کراتین",
        "options": (
            {"id": "fatty_liver", "label": "کبد چرب", "chip": "کبد چرب", "severity": "warn"},
            {"id": "kidney_fail", "label": "نارسایی کلیوی", "chip": "کلیوی", "severity": "crit"},
            {"id": "kidney_stone", "label": "سنگ کلیه", "chip": "سنگ کلیه", "severity": "warn"},
        ),
    },
    {
        "id": "anemia",
        "title": "کم‌خونی",
        "short": "کم‌خونی",
        "icon": "cell",
        "multi": False,
        "note_placeholder": "مثلاً: سطح فریتین یا مصرف قرص آهن",
        "options": (
            {"id": "iron", "label": "فقر آهن", "chip": "فقر آهن", "severity": "warn"},
            {"id": "thal", "label": "تالاسمی مینور", "chip": "تالاسمی", "severity": "warn"},
        ),
    },
    {
        "id": "digestive",
        "title": "گوارش و معده",
        "short": "گوارش و معده",
        "icon": "stomach",
        "multi": True,
        "note_placeholder": "مثلاً: پرهیز از مکمل‌های اسیدی یا تمرین بلافاصله بعد غذا",
        "options": (
            {"id": "reflux", "label": "رفلاکس معده", "chip": "رفلاکس", "severity": "warn"},
            {"id": "ulcer", "label": "زخم معده / التهاب", "chip": "زخم معده", "severity": "warn"},
            {"id": "ibs", "label": "روده تحریک‌پذیر", "chip": "روده تحریک‌پذیر", "severity": "warn"},
        ),
    },
    {
        "id": "allergy",
        "title": "آلرژی / حساسیت",
        "short": "آلرژی / حساسیت",
        "icon": "shield",
        "multi": True,
        "note_placeholder": "مثلاً: حساسیت غذایی به لاکتوز، بادام‌زمینی یا پنی‌سیلین",
        "options": (
            {"id": "food", "label": "آلرژی غذایی", "chip": "غذایی", "severity": "warn"},
            {"id": "drug", "label": "آلرژی دارویی", "chip": "دارویی", "severity": "warn"},
            {"id": "seasonal", "label": "حساسیت فصلی", "chip": "فصلی", "severity": "warn"},
        ),
    },
    {
        "id": "medication",
        "title": "محدودیت دارویی",
        "short": "محدودیت دارویی",
        "icon": "pill",
        "multi": True,
        "note_placeholder": "مثلاً: منع مصرف مکمل خاص یا تداخل دارویی",
        "options": (
            {"id": "no_supp", "label": "منع مکمل ورزشی", "chip": "منع مکمل", "severity": "warn"},
            {"id": "anticoag", "label": "رقیق‌کننده خون", "chip": "رقیق‌کننده", "severity": "crit"},
            {"id": "interaction", "label": "تداخل دارویی", "chip": "تداخل", "severity": "warn"},
        ),
    },
)

CATALOG_BY_ID: dict[str, dict[str, Any]] = {item["id"]: item for item in MEDICAL_CONDITION_CATALOG}
_OPTIONS_BY_COND: dict[str, dict[str, dict[str, Any]]] = {
    item["id"]: {opt["id"]: opt for opt in item["options"]}
    for item in MEDICAL_CONDITION_CATALOG
}


def _get_field(rec: Any, name: str, default: Any = None) -> Any:
    if rec is None:
        return default
    if isinstance(rec, dict):
        return rec.get(name, default)
    return getattr(rec, name, default)


def normalize_conditions_state(raw: Any) -> dict[str, dict[str, Any]]:
    """Normalizes raw dict or JSON string into canonical `{cond_id: {'subs': [...], 'note': str}}`."""
    if raw is None:
        return {}
    data: Any = raw
    if isinstance(raw, str):
        stripped = raw.strip()
        if not stripped:
            return {}
        try:
            data = json.loads(stripped)
        except (ValueError, TypeError):
            return {}
    if not isinstance(data, dict):
        return {}

    normalized: dict[str, dict[str, Any]] = {}
    for item in MEDICAL_CONDITION_CATALOG:
        cond_id = item["id"]
        if cond_id not in data:
            continue
        entry = data.get(cond_id)
        if not isinstance(entry, dict):
            # Ignore invalid/non-dict values unless explicitly boolean True
            if entry is True:
                normalized[cond_id] = {"subs": [], "note": ""}
            continue

        raw_subs = entry.get("subs") or []
        if isinstance(raw_subs, str):
            raw_subs = [raw_subs]
        valid_sub_set = {str(s).strip() for s in raw_subs if isinstance(s, str) and str(s).strip()}
        ordered_subs = [opt["id"] for opt in item["options"] if opt["id"] in valid_sub_set]
        if not item["multi"]:
            ordered_subs = ordered_subs[:1]

        note_raw = entry.get("note")
        note = str(note_raw).strip() if note_raw is not None else ""
        normalized[cond_id] = {"subs": ordered_subs, "note": note}

    return normalized


def deserialize_health_record_conditions(rec: Any) -> dict[str, dict[str, Any]]:
    """Loads structured conditions from an ORM `HealthRecord` or dict, migrating legacy fields if needed."""
    if rec is None:
        return {}

    raw_json = _get_field(rec, "medical_conditions_json", None)
    if isinstance(raw_json, str) and raw_json.strip():
        try:
            parsed = json.loads(raw_json.strip())
            if isinstance(parsed, dict):
                return normalize_conditions_state(parsed)
        except (ValueError, TypeError):
            pass

    migrated: dict[str, dict[str, Any]] = {}
    if bool(_get_field(rec, "has_hypertension", False)):
        migrated["bp"] = {"subs": ["high"], "note": ""}
    if bool(_get_field(rec, "has_diabetes", False)):
        migrated["diabetes"] = {"subs": [], "note": ""}
    if bool(_get_field(rec, "has_heart_issue", False)):
        migrated["heart"] = {"subs": [], "note": ""}

    allergy_details = str(_get_field(rec, "allergy_details", "") or "").strip()
    if bool(_get_field(rec, "has_allergy", False)) or allergy_details:
        migrated["allergy"] = {"subs": [], "note": allergy_details}

    med_details = str(_get_field(rec, "medication_restriction_details", "") or "").strip()
    if bool(_get_field(rec, "has_medication_restriction", False)) or med_details:
        migrated["medication"] = {"subs": [], "note": med_details}

    return normalize_conditions_state(migrated)


def serialize_conditions_to_fields(conditions: Any) -> dict[str, Any]:
    """Serializes conditions dict into `medical_conditions_json` plus synced legacy boolean/detail columns."""
    norm = normalize_conditions_state(conditions)
    json_str = json.dumps(norm, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return {
        "medical_conditions_json": json_str,
        "has_hypertension": "bp" in norm,
        "has_diabetes": "diabetes" in norm,
        "has_heart_issue": "heart" in norm,
        "has_allergy": "allergy" in norm,
        "has_medication_restriction": "medication" in norm,
        "allergy_details": norm["allergy"]["note"] if "allergy" in norm else "",
        "medication_restriction_details": norm["medication"]["note"] if "medication" in norm else "",
    }


def get_condition_severity(cond_id: str, entry: dict[str, Any] | None) -> str:
    """Returns `'none'`, `'warn'`, or `'crit'` for a condition ID and entry."""
    if entry is None:
        return "none"
    opt_map = _OPTIONS_BY_COND.get(cond_id)
    if not opt_map:
        return "warn"
    subs = entry.get("subs") or []
    for sub_id in subs:
        opt = opt_map.get(sub_id)
        if opt and opt.get("severity") == "crit":
            return "crit"
    return "warn"


def get_chip_sub_summary(cond_id: str, entry: dict[str, Any] | None) -> str:
    """Returns concise Persian sub-label displayed inside a condition chip."""
    if entry is None:
        return ""
    subs = entry.get("subs") or []
    if not subs:
        return "تعیین نوع"
    if len(subs) == 1:
        opt = _OPTIONS_BY_COND.get(cond_id, {}).get(subs[0])
        return str(opt["chip"]) if opt else "تعیین نوع"
    return f"{_to_fa_digits(len(subs))} مورد"


def evaluate_medical_risk(conditions: Any) -> tuple[int, int, str]:
    """Returns `(active_count, crit_count, level)` where level is `'safe'`, `'warn'`, or `'crit'`."""
    norm = normalize_conditions_state(conditions)
    active_count = len(norm)
    if active_count == 0:
        return 0, 0, "safe"
    crit_count = sum(1 for cid, entry in norm.items() if get_condition_severity(cid, entry) == "crit")
    level = "crit" if crit_count > 0 else "warn"
    return active_count, crit_count, level


def merge_conditions_json(
    dst_raw: str | None,
    src_raw: str | None,
    rem_is_newer: bool,
) -> str | None:
    """Merges two devices' `medical_conditions_json` payloads safely per condition ID."""
    dst_has = isinstance(dst_raw, str) and bool(dst_raw.strip())
    src_has = isinstance(src_raw, str) and bool(src_raw.strip())
    if not dst_has and not src_has:
        return None
    if dst_has and not src_has:
        return dst_raw
    if src_has and not dst_has:
        return src_raw

    dst_map = normalize_conditions_state(dst_raw)
    src_map = normalize_conditions_state(src_raw)
    merged: dict[str, dict[str, Any]] = {}

    for item in MEDICAL_CONDITION_CATALOG:
        cond_id = item["id"]
        in_dst = cond_id in dst_map
        in_src = cond_id in src_map
        if not in_dst and not in_src:
            continue
        if in_dst and not in_src:
            merged[cond_id] = dst_map[cond_id]
            continue
        if in_src and not in_dst:
            merged[cond_id] = src_map[cond_id]
            continue

        d_entry = dst_map[cond_id]
        s_entry = src_map[cond_id]
        newer, older = (s_entry, d_entry) if rem_is_newer else (d_entry, s_entry)

        if item["multi"]:
            union_subs = set(d_entry.get("subs") or []) | set(s_entry.get("subs") or [])
            subs = [opt["id"] for opt in item["options"] if opt["id"] in union_subs]
        else:
            subs = list(newer.get("subs") or []) or list(older.get("subs") or [])
            subs = subs[:1]

        note = (newer.get("note") or "").strip() or (older.get("note") or "").strip()
        merged[cond_id] = {"subs": subs, "note": note}

    return json.dumps(merged, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def format_conditions_report_lines(conditions: Any, other_medical: str = "") -> list[str]:
    """Formats structured medical conditions into clean Persian bullet lines for exports."""
    norm = normalize_conditions_state(conditions)
    lines: list[str] = []

    for item in MEDICAL_CONDITION_CATALOG:
        cond_id = item["id"]
        if cond_id not in norm:
            continue
        entry = norm[cond_id]
        opt_map = _OPTIONS_BY_COND[cond_id]
        sub_labels = [opt_map[sid]["label"] for sid in (entry.get("subs") or []) if sid in opt_map]
        note = str(entry.get("note") or "").strip()

        parts: list[str] = []
        if sub_labels:
            parts.append("، ".join(sub_labels))
        else:
            parts.append("دارد")
        detail_text = " — ".join(parts)
        if note:
            detail_text = f"{detail_text} — توضیح: {note}"
        lines.append(f"  • {item['title']}: {detail_text}")

    other_clean = str(other_medical or "").strip()
    if other_clean:
        lines.append(f"  • سایر موارد پزشکی: {other_clean}")

    return lines
