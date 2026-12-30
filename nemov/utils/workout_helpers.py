"""Pure-Python helpers, shared constants, grouping, health classification, metrics, and validation
for the Nemov Workout Studio Redesign.

ZERO PyQt6 imports — safe for services, PDF export, archive dialogs, UI widgets, and unit tests.
"""
from __future__ import annotations

import re
from typing import Any

from nemov.utils.medical_conditions import (
    CATALOG_BY_ID,
    deserialize_health_record_conditions,
    get_condition_severity,
)

_EN_TO_FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
_FA_AR_TO_EN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

_NEGATIVE_SENTINELS = frozenset({"", "-", "—", "ندارد", "خیر", "هیچ", "سالم", "none", "no", "false", "null"})


SET_TYPES: tuple[dict[str, str], ...] = (
    {"id": "single", "label": "تک‌ست", "short": "تک‌ست"},
    {"id": "superset", "label": "سوپرست (با بعدی)", "short": "سوپرست"},
    {"id": "triset", "label": "تری‌ست (با ۲ بعدی)", "short": "تری‌ست"},
    {"id": "dropset", "label": "دراپ‌ست", "short": "دراپ‌ست"},
    {"id": "rest_pause", "label": "رست-پاز", "short": "رست-پاز"},
    {"id": "pyramid", "label": "هرمی", "short": "هرمی"},
)

_SET_TYPE_MAP: dict[str, dict[str, str]] = {item["id"]: item for item in SET_TYPES}
VALID_SET_TYPE_IDS: frozenset[str] = frozenset(_SET_TYPE_MAP.keys())

GOAL_OPTIONS: tuple[tuple[str, str], ...] = (
    ("hypertrophy", "هایپرتروفی"),
    ("fat_loss", "چربی‌سوزی"),
    ("strength", "قدرت"),
    ("corrective", "اصلاحی"),
    ("endurance", "استقامت"),
    ("general_fitness", "آمادگی عمومی"),
)

EQUIPMENT_OPTIONS: tuple[tuple[str, str], ...] = (
    ("barbell", "هالتر"),
    ("dumbbell", "دمبل"),
    ("machine", "دستگاه"),
    ("cable", "سیم‌کش"),
    ("bodyweight", "وزن بدن"),
    ("plate", "صفحه وزنه"),
    ("band", "کش مقاومتی"),
    ("kettlebell", "کتل‌بل"),
)
EQUIPMENT_LABEL_BY_KEY: dict[str, str] = dict(EQUIPMENT_OPTIONS)

# Exact 12 items in 4×3 grid order (NO "all" button).
# Body-muscle filenames match resources/images/anatomy/ on disk.
MUSCLE_FILTERS: tuple[dict[str, Any], ...] = (
    {
        "key": "chest",
        "label": "سینه",
        "view": "front",
        "layers": ("front_chest.webp",),
        "thumb_base": "front_grey_body.webp",
        "thumb_overlay": "front_chest.webp",
        "color": "#EF4444",
        "legacy_muscles": ("chest", "سینه", "قفسه سینه"),
    },
    {
        "key": "back",
        "label": "پشت",
        "view": "back",
        "layers": ("back_erector_spinae.webp",),
        "thumb_base": "back_grey_body.webp",
        "thumb_overlay": "back_erector_spinae.webp",
        "color": "#6366F1",
        "legacy_muscles": (
            "back",
            "upper_back",
            "lats",
            "lower_back",
            "traps",
            "پشت",
            "زیربغل",
            "زیر بغل",
            "پشت و زیربغل",
            "بالای کمر",
            "پایین کمر",
            "فیله",
            "فیله کمر",
            "کول",
            "تراپزیوس",
        ),
    },
    {
        "key": "shoulder",
        "label": "شانه",
        "view": "front",
        "layers": ("front_deltoid_anterior.webp", "front_deltoid_lateral.webp"),
        "thumb_base": "front_grey_body.webp",
        "thumb_overlay": "front_deltoid_lateral.webp",
        "color": "#F97316",
        "legacy_muscles": ("shoulders", "shoulder", "شانه", "سرشانه", "دلتوئید"),
    },
    {
        "key": "biceps",
        "label": "جلوبازو",
        "view": "front",
        "layers": ("front_biceps.webp",),
        "thumb_base": "front_grey_body.webp",
        "thumb_overlay": "front_biceps.webp",
        "color": "#06B6D4",
        "legacy_muscles": ("biceps", "forearms", "arms", "جلوبازو", "جلو بازو", "بازو", "ساعد"),
    },
    {
        "key": "triceps",
        "label": "پشت‌بازو",
        "view": "back",
        "layers": ("back_triceps.webp",),
        "thumb_base": "back_grey_body.webp",
        "thumb_overlay": "back_triceps.webp",
        "color": "#8B5CF6",
        "legacy_muscles": ("triceps", "پشت‌بازو", "پشت بازو", "پشتبازو", "سه سر"),
    },
    {
        "key": "legs",
        "label": "پا",
        "view": "front",
        "layers": ("front_quadriceps.webp",),
        "thumb_base": "front_grey_body.webp",
        "thumb_overlay": "front_quadriceps.webp",
        "color": "#DC2626",
        "legacy_muscles": (
            "legs",
            "legs_front",
            "legs_back",
            "glutes",
            "quadriceps",
            "hamstrings",
            "پا",
            "پا و باسن",
            "پا و سرینی",
            "چهارسر",
            "چهارسر ران",
            "جلو پا",
            "جلو ران",
            "جلوران",
            "پشت پا",
            "پشت ران",
            "همسترینگ",
            "باسن",
            "سرینی",
            "ران",
        ),
    },
    {
        "key": "core",
        "label": "شکم",
        "view": "front",
        "layers": ("front_rectus_abdominis.webp", "front_oliques.webp"),
        "thumb_base": "front_grey_body.webp",
        "thumb_overlay": "front_rectus_abdominis.webp",
        "color": "#EAB308",
        "legacy_muscles": (
            "abs",
            "core",
            "obliques",
            "شکم",
            "شکم و میان‌تنه",
            "شکم و مرکز بدن",
            "میان‌تنه",
            "میان تنه",
            "مرکز بدن",
            "پهلو",
        ),
    },
    {
        "key": "calves",
        "label": "ساق",
        "view": "back",
        "layers": ("back_gastrocnemius.webp", "back_soleus.webp"),
        "thumb_base": "back_grey_body.webp",
        "thumb_overlay": "back_gastrocnemius.webp",
        "color": "#14B8A6",
        "legacy_muscles": ("calves", "calf", "ساق", "ساق پا"),
    },
    {
        "key": "neck",
        "label": "گردن",
        "view": "front",
        "layers": ("front_neck.webp",),
        "thumb_base": "front_grey_body.webp",
        "thumb_overlay": "front_neck.webp",
        "color": "#EC4899",
        "legacy_muscles": ("neck", "گردن", "عضلات گردن"),
    },
    {
        "key": "cardio",
        "label": "هوازی",
        "view": "none",
        "layers": (),
        "thumb_base": "",
        "thumb_overlay": "",
        "color": "#F43F5E",
        "legacy_muscles": ("cardio", "هوازی", "کاردیو", "قلبی عروقی"),
    },
    {
        "key": "stretch",
        "label": "کششی",
        "view": "none",
        "layers": (),
        "thumb_base": "",
        "thumb_overlay": "",
        "color": "#38BDF8",
        "legacy_muscles": ("stretch", "stretching", "mobility", "کششی", "کشش", "موبیلیتی", "انعطاف"),
    },
    {
        "key": "corrective",
        "label": "اصلاحی",
        "view": "back",
        "layers": ("back_erector_spinae.webp",),
        "thumb_base": "",
        "thumb_overlay": "bLumbar-Thoracic.png",
        "color": "#10B981",
        "legacy_muscles": ("corrective", "اصلاحی", "حرکات اصلاحی"),
    },
)

MUSCLE_FILTER_BY_KEY: dict[str, dict[str, Any]] = {m["key"]: m for m in MUSCLE_FILTERS}


def _norm_text(val: str | None) -> str:
    if not val:
        return ""
    s = str(val).strip().lower()
    s = s.replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ")
    s = re.sub(r"\s+", " ", s)
    return s


def _norm_compact(val: str | None) -> str:
    return _norm_text(val).replace(" ", "")


def _get_attr(obj: Any, name: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


_MUSCLE_LOOKUP_EXACT: dict[str, str] = {}
_MUSCLE_LOOKUP_COMPACT: dict[str, str] = {}
for _mf in MUSCLE_FILTERS:
    _key = _mf["key"]
    _MUSCLE_LOOKUP_EXACT[_norm_text(_key)] = _key
    _MUSCLE_LOOKUP_COMPACT[_norm_compact(_key)] = _key
    _MUSCLE_LOOKUP_EXACT[_norm_text(_mf["label"])] = _key
    _MUSCLE_LOOKUP_COMPACT[_norm_compact(_mf["label"])] = _key
    for _lm in _mf["legacy_muscles"]:
        _MUSCLE_LOOKUP_EXACT[_norm_text(_lm)] = _key
        _MUSCLE_LOOKUP_COMPACT[_norm_compact(_lm)] = _key


_JOINT_FIELDS: tuple[tuple[str, str], ...] = (
    ("knee_injury", "آسیب زانو"),
    ("back_injury", "آسیب کمر"),
    ("shoulder_injury", "آسیب شانه"),
    ("wrist_injury", "آسیب مچ"),
    ("ankle_injury", "آسیب مچ پا"),
    ("other_injuries", "سایر آسیب‌های مفصلی"),
)

_CONTRA_TO_ALERT_IDS: dict[str, tuple[str, ...]] = {
    "knee_injury": ("knee_injury",),
    "knee": ("knee_injury",),
    "زانو": ("knee_injury",),
    "back_injury": ("back_injury",),
    "back": ("back_injury",),
    "lower_back": ("back_injury",),
    "spine": ("back_injury",),
    "disc": ("back_injury",),
    "کمر": ("back_injury",),
    "دیسک": ("back_injury",),
    "shoulder_injury": ("shoulder_injury",),
    "shoulder": ("shoulder_injury",),
    "شانه": ("shoulder_injury",),
    "کتف": ("shoulder_injury",),
    "wrist_injury": ("wrist_injury",),
    "wrist": ("wrist_injury",),
    "مچ": ("wrist_injury",),
    "ankle_injury": ("ankle_injury",),
    "ankle": ("ankle_injury",),
    "hypertension": ("bp",),
    "high_bp": ("bp",),
    "bp": ("bp",),
    "blood_pressure": ("bp",),
    "فشار خون": ("bp",),
    "heart_issue": ("heart",),
    "heart": ("heart",),
    "cardiac": ("heart",),
    "قلب": ("heart",),
    "diabetes": ("diabetes",),
    "دیابت": ("diabetes",),
    "asthma": ("asthma",),
    "آسم": ("asthma",),
    "epilepsy": ("epilepsy",),
    "صرع": ("epilepsy",),
}

_DAY_PREFIX_RE = re.compile(r"^روز\s+([0-9۰-۹٠-٩]+)(?:\s*[:\-–—]\s*(.*)|\s+(.*)|$)")


def to_fa_digits(val: Any) -> str:
    """Converts ASCII digits in `val` to Persian numerals."""
    if val is None:
        return ""
    return str(val).translate(_EN_TO_FA_DIGITS)


def _to_en_digits(val: Any) -> str:
    if val is None:
        return ""
    return str(val).translate(_FA_AR_TO_EN_DIGITS)


def normalize_set_type(val: str | None) -> str:
    """Normalizes any raw set_type value to a valid id in `VALID_SET_TYPE_IDS` (default `'single'`)."""
    if not val:
        return "single"
    s = str(val).strip().lower()
    if s in VALID_SET_TYPE_IDS:
        return s
    return "single"


def get_set_type_label(set_type: str | None, short: bool = False) -> str:
    """Returns Persian display label for a set type id."""
    st = normalize_set_type(set_type)
    entry = _SET_TYPE_MAP.get(st, _SET_TYPE_MAP["single"])
    return entry["short"] if short else entry["label"]


def compute_set_group_roles(exercises: list[Any]) -> list[dict[str, Any]]:
    """Computes leader/paired/single role metadata for each exercise row in a workout day.

    Accepts dicts or ORM `WorkoutExercise` instances.
    """
    n = len(exercises) if exercises else 0
    if n == 0:
        return []

    roles: list[dict[str, Any]] = []
    i = 0
    group_counter = 0

    while i < n:
        st = normalize_set_type(_get_attr(exercises[i], "set_type", "single"))
        if st in ("superset", "triset"):
            span = 2 if st == "superset" else 3
            actual_size = min(span, n - i)
            group_counter += 1
            g_idx = group_counter
            short_lbl = get_set_type_label(st, short=True)
            full_lbl = get_set_type_label(st, short=False)
            roles.append({
                "role": "leader",
                "kind": st,
                "group_index": g_idx,
                "position_in_group": 1,
                "group_size": actual_size,
                "display_label": full_lbl,
                "pdf_label": short_lbl,
            })
            paired_pdf = "متصل سوپرست" if st == "superset" else "متصل تری‌ست"
            for offset in range(1, actual_size):
                roles.append({
                    "role": "paired",
                    "kind": st,
                    "group_index": g_idx,
                    "position_in_group": offset + 1,
                    "group_size": actual_size,
                    "display_label": "↳ متصل به بالایی",
                    "pdf_label": paired_pdf,
                })
            i += actual_size
        else:
            roles.append({
                "role": "single",
                "kind": st,
                "group_index": None,
                "position_in_group": 1,
                "group_size": 1,
                "display_label": get_set_type_label(st, short=False),
                "pdf_label": get_set_type_label(st, short=True),
            })
            i += 1

    return roles


def map_exercise_to_muscle_key(primary_muscle: str | None, is_corrective: bool = False) -> str:
    """Maps a Persian or legacy English `primary_muscle` string to a canonical key in `MUSCLE_FILTERS`.

    Returns `""` only when `is_corrective` is False and the input is empty/unrecognized.
    """
    if is_corrective:
        return "corrective"

    norm = _norm_text(primary_muscle)
    if not norm:
        return ""
    if norm in _MUSCLE_LOOKUP_EXACT:
        return _MUSCLE_LOOKUP_EXACT[norm]

    compact = norm.replace(" ", "")
    if compact in _MUSCLE_LOOKUP_COMPACT:
        return _MUSCLE_LOOKUP_COMPACT[compact]

    # Substring fallback ordered from most specific to broadest
    keyword_rules: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("corrective", ("اصلاحی", "corrective")),
        ("cardio", ("هوازی", "کاردیو", "قلبی عروقی", "cardio")),
        ("stretch", ("کششی", "موبیلیتی", "انعطاف", "stretch", "mobility")),
        ("neck", ("گردن", "neck")),
        ("triceps", ("پشت بازو", "پشتبازو", "tricep", "سه سر")),
        ("biceps", ("جلو بازو", "جلوبازو", "bicep", "ساعد", "forearm", "arm", "بازو")),
        ("calves", ("ساق", "calv", "calf")),
        ("legs", ("پا", "چهارسر", "همسترینگ", "باسن", "سرینی", "ران", "leg", "glute", "quad", "hamstring")),
        ("core", ("شکم", "میان تنه", "مرکز بدن", "پهلو", "abs", "core", "oblique")),
        ("shoulder", ("سرشانه", "شانه", "دلتوئید", "shoulder", "delt")),
        ("back", ("پشت", "زیربغل", "زیر بغل", "کمر", "فیله", "کول", "back", "lat", "trap")),
        ("chest", ("سینه", "chest", "pec")),
        ("stretch", ("کشش",)),
    )
    for key, tokens in keyword_rules:
        for tok in tokens:
            if tok in norm or tok.replace(" ", "") in compact:
                return key
    return ""


def _is_meaningful_note(raw: Any) -> str:
    if raw is None or isinstance(raw, bool):
        return ""
    s = str(raw).strip()
    if s.lower() in _NEGATIVE_SENTINELS:
        return ""
    return s


def classify_member_health_alerts(health_record: Any) -> dict[str, Any]:
    """Classifies a member's `HealthRecord` ORM object or dict into structured severity buckets."""
    empty: dict[str, Any] = {
        "total": 0,
        "critical": [],
        "joint": [],
        "other": [],
        "all": [],
        "caution_tokens": set(),
    }
    if health_record is None:
        return empty

    critical: list[dict[str, str]] = []
    joint: list[dict[str, str]] = []
    other: list[dict[str, str]] = []
    caution_tokens: set[str] = set()

    # 1. Structured medical conditions (with automatic legacy migration via medical_conditions.py)
    conditions = deserialize_health_record_conditions(health_record)
    for cond_id, entry in conditions.items():
        cat_item = CATALOG_BY_ID.get(cond_id)
        if not cat_item:
            continue
        opt_map = {opt["id"]: opt for opt in cat_item["options"]}
        subs = entry.get("subs") or []
        sub_labels = [str(opt_map[sid]["label"]) for sid in subs if sid in opt_map]
        if len(sub_labels) == 1:
            title = sub_labels[0]
        elif len(sub_labels) > 1:
            title = f"{cat_item['title']} ({'، '.join(sub_labels)})"
        else:
            title = str(cat_item["title"])
        note = str(entry.get("note") or "").strip()
        sev = get_condition_severity(cond_id, entry)
        bucket_name = "critical" if sev == "crit" else "other"
        alert = {"id": cond_id, "title": title, "category": bucket_name, "note": note}
        if bucket_name == "critical":
            critical.append(alert)
        else:
            other.append(alert)

        caution_tokens.add(cond_id)
        if cond_id == "bp":
            caution_tokens.add("hypertension")
            if "high" in subs:
                caution_tokens.add("high_bp")
        elif cond_id == "heart":
            caution_tokens.add("heart_issue")
        caution_tokens.add(_norm_text(cat_item["title"]))
        caution_tokens.add(_norm_text(title))

    # 2. Legacy joint injury text fields (safe getattr — ankle_injury is optional)
    for field_name, fa_title in _JOINT_FIELDS:
        note = _is_meaningful_note(_get_attr(health_record, field_name, None))
        if not note:
            continue
        alert = {"id": field_name, "title": fa_title, "category": "joint", "note": note}
        joint.append(alert)
        caution_tokens.add(field_name)
        caution_tokens.add(_norm_text(fa_title))

    # 3. Free-text medical / limitation / extra notes
    other_medical = _is_meaningful_note(_get_attr(health_record, "other_medical", None))
    if other_medical:
        other.append({"id": "other_medical", "title": "سایر موارد پزشکی", "category": "other", "note": other_medical})
        caution_tokens.add("other_medical")

    exercise_lims = _is_meaningful_note(_get_attr(health_record, "exercise_limitations", None))
    if exercise_lims:
        other.append({"id": "exercise_limitations", "title": "محدودیت تمرینی", "category": "other", "note": exercise_lims})
        caution_tokens.add("exercise_limitations")

    other_notes = _is_meaningful_note(_get_attr(health_record, "other_notes", None))
    if other_notes:
        other.append({"id": "other_notes", "title": "توضیحات پزشکی", "category": "other", "note": other_notes})
        caution_tokens.add("other_notes")

    all_alerts = critical + joint + other
    return {
        "total": len(all_alerts),
        "critical": critical,
        "joint": joint,
        "other": other,
        "all": all_alerts,
        "caution_tokens": caution_tokens,
    }


def get_exercise_health_caution(exercise_info: Any, health_summary: dict[str, Any] | None) -> str:
    """Matches an exercise's contraindications/name against a member's health alerts.

    Returns a concise Persian caution string (up to 2 alert titles joined by `' • '`) or `""`.
    """
    if not exercise_info or not health_summary or not health_summary.get("total"):
        return ""

    alerts_by_id: dict[str, str] = {}
    for a in health_summary.get("all") or []:
        aid = a.get("id")
        if aid and aid not in alerts_by_id:
            alerts_by_id[aid] = str(a.get("title") or "").strip()

    matched: list[str] = []

    def _add_match(alert_id: str) -> None:
        title = alerts_by_id.get(alert_id)
        if title and title not in matched:
            matched.append(title)

    # 1. Explicit contraindications field
    raw_contra = _get_attr(exercise_info, "contraindications", "") or ""
    if raw_contra:
        parts = [p.strip() for p in re.split(r"[,،;|/\n]+", str(raw_contra)) if p.strip()]
        for part in parts:
            norm_p = _norm_text(part)
            if norm_p in _CONTRA_TO_ALERT_IDS:
                for aid in _CONTRA_TO_ALERT_IDS[norm_p]:
                    _add_match(aid)
            else:
                for tok, target_ids in _CONTRA_TO_ALERT_IDS.items():
                    if tok in norm_p:
                        for aid in target_ids:
                            _add_match(aid)

    # 2. Keyword safeguards for non-corrective exercises when contraindications are absent
    is_corr = bool(_get_attr(exercise_info, "is_corrective", False))
    if not is_corr:
        name_fa = _norm_text(
            _get_attr(exercise_info, "name_fa", "")
            or _get_attr(exercise_info, "custom_exercise_name", "")
            or ""
        )
        if name_fa:
            if "knee_injury" in alerts_by_id and any(k in name_fa for k in ("اسکوات", "لانج", "جلو پا", "پرس پا", "پرش")):
                _add_match("knee_injury")
            if "back_injury" in alerts_by_id and any(k in name_fa for k in ("ددلیفت", "سلام ژاپنی", "زیربغل خم")):
                _add_match("back_injury")
            if "shoulder_injury" in alerts_by_id and any(k in name_fa for k in ("پرس سرشانه", "نشر جانب", "پارالل", "دیپ")):
                _add_match("shoulder_injury")
            if "bp" in alerts_by_id and any(k in name_fa for k in ("ددلیفت", "اسکوات با هالتر", "اسکوات هالتر", "پرس سرشانه هالتر")):
                _add_match("bp")
            if "heart" in alerts_by_id and any(k in name_fa for k in ("ددلیفت", "اسکوات با هالتر", "اسکوات هالتر", "اسپرینت", "برپی")):
                _add_match("heart")

    return " • ".join(matched[:2])


def _parse_int_strict(val: Any) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, int):
        return val
    s = _to_en_digits(str(val)).strip()
    if not s or s == "-":
        return None
    if not re.fullmatch(r"-?\d+", s):
        return None
    try:
        return int(s)
    except ValueError:
        return None


def _parse_nonneg_sets(ex: Any) -> int:
    v = _parse_int_strict(_get_attr(ex, "sets", None))
    return v if (v is not None and v > 0) else 0


def _parse_rest_seconds(ex: Any) -> int:
    raw = _get_attr(ex, "rest", None)
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        raw = _get_attr(ex, "rest_seconds", None)
    v = _parse_int_strict(raw)
    if v is not None and v >= 0:
        return v
    return 60


def calc_day_metrics(exercises: list[Any]) -> dict[str, Any]:
    """Calculates exercise count, total sets, estimated minutes, and per-muscle set breakdowns for one day."""
    ex_list = list(exercises or [])
    total_sets = 0
    total_seconds = 0
    muscle_sets: dict[str, int] = {}
    normal_sets: dict[str, int] = {}
    corrective_sets: dict[str, int] = {}

    for ex in ex_list:
        sets = _parse_nonneg_sets(ex)
        rest = _parse_rest_seconds(ex)
        total_sets += sets
        if sets > 0:
            total_seconds += sets * (45 + rest)

        is_corr = bool(_get_attr(ex, "is_corrective", False))
        pm = _get_attr(ex, "primary_muscle", None)
        m_key = map_exercise_to_muscle_key(pm, is_corrective=False)
        if not m_key and is_corr:
            m_key = "corrective"

        if m_key and sets > 0:
            muscle_sets[m_key] = muscle_sets.get(m_key, 0) + sets
            if is_corr or m_key == "corrective":
                corrective_sets[m_key] = corrective_sets.get(m_key, 0) + sets
            else:
                normal_sets[m_key] = normal_sets.get(m_key, 0) + sets

    mins = max(1, round(total_seconds / 60)) if total_sets > 0 else 0
    return {
        "count": len(ex_list),
        "total_sets": total_sets,
        "mins": mins,
        "muscle_sets": muscle_sets,
        "normal_sets": normal_sets,
        "corrective_sets": corrective_sets,
    }


def calc_week_metrics(days: list[Any]) -> dict[str, Any]:
    """Aggregates weekly workout KPIs, top 4 non-corrective muscles, and total corrective sets."""
    day_list = list(days or [])
    total_exercises = 0
    total_sets = 0
    total_mins = 0
    normal_totals: dict[str, int] = {}
    corr_total = 0

    for d in day_list:
        exs = _get_attr(d, "exercises", None)
        if exs is None:
            exs = _get_attr(d, "workout_exercises", [])
        dm = calc_day_metrics(exs or [])
        total_exercises += dm["count"]
        total_sets += dm["total_sets"]
        total_mins += dm["mins"]
        for k, v in dm["normal_sets"].items():
            if k != "corrective":
                normal_totals[k] = normal_totals.get(k, 0) + v
        corr_total += sum(dm["corrective_sets"].values())

    sorted_muscles = sorted(normal_totals.items(), key=lambda kv: (-kv[1], kv[0]))[:4]
    top_muscles: list[tuple[str, str, int]] = [
        (k, MUSCLE_FILTER_BY_KEY[k]["label"] if k in MUSCLE_FILTER_BY_KEY else k, v)
        for k, v in sorted_muscles
    ]
    return {
        "day_count": len(day_list),
        "total_exercises": total_exercises,
        "total_sets": total_sets,
        "total_mins": total_mins,
        "top_muscles": top_muscles,
        "corrective_sets": corr_total,
    }


def _validate_reps_pure(val: Any) -> str | None:
    if val is None:
        return "تعداد تکرار را وارد کنید."
    s = _to_en_digits(str(val)).strip()
    if not s or s == "-":
        return "تعداد تکرار را وارد کنید."
    if s.startswith("-") and re.fullmatch(r"-\d+(?:\.\d+)?", s):
        return "تعداد تکرار نمی‌تواند منفی باشد."
    if "-" in s:
        parts = [p.strip() for p in s.split("-")]
        # Check negative start like "-5-10"
        if any(p == "" for p in parts[:1]):
            return "تعداد تکرار نمی‌تواند منفی باشد."
    else:
        try:
            num = int(s)
            if num < 0:
                return "تعداد تکرار نمی‌تواند منفی باشد."
        except ValueError:
            pass
    return None


def _validate_weight_pure(val: Any) -> str | None:
    """Pure-Python equivalent of `field_validator.validate_workout_weight`."""
    if val is None:
        return None
    s = _to_en_digits(str(val)).strip()
    if not s or s == "-":
        return None
    try:
        num = float(s)
        if num < 0:
            return "وزنه نمی‌تواند عدد منفی باشد."
    except ValueError:
        pass
    return None


def collect_workout_validation_errors(
    plan_title: str,
    days: list[dict[str, Any]],
    mode: str = "assign",
    member_id: int | None = None,
) -> list[dict[str, Any]]:
    """Collects ordered smart validation errors for a workout plan before saving/assigning."""
    errors: list[dict[str, Any]] = []

    if not str(plan_title or "").strip():
        errors.append({
            "rule": "plan_title",
            "target_key": "plan_title",
            "day_idx": None,
            "ex_idx": None,
            "msg": "عنوان برنامه تمرینی را وارد کنید.",
        })

    if mode == "assign" and not member_id:
        errors.append({
            "rule": "athlete",
            "target_key": "athlete",
            "day_idx": None,
            "ex_idx": None,
            "msg": "ورزشکار هدف را انتخاب کنید.",
        })

    for d_idx, d in enumerate(days or []):
        day_fa = to_fa_digits(d_idx + 1)
        day_title = str(_get_attr(d, "day_title", "") or "").strip()
        if not day_title:
            errors.append({
                "rule": "day_title",
                "target_key": f"day_title:{d_idx}",
                "day_idx": d_idx,
                "ex_idx": None,
                "msg": f"عنوان روز {day_fa} را وارد کنید.",
            })

        exs = _get_attr(d, "exercises", None)
        if exs is None:
            exs = _get_attr(d, "workout_exercises", [])
        exs = list(exs or [])
        if not exs:
            errors.append({
                "rule": "day_empty",
                "target_key": f"day_empty:{d_idx}",
                "day_idx": d_idx,
                "ex_idx": None,
                "msg": f"روز {day_fa} هیچ حرکتی ندارد. حداقل یک حرکت اضافه کنید.",
            })
            continue

        n_exs = len(exs)
        for e_idx, ex in enumerate(exs):
            ex_fa = to_fa_digits(e_idx + 1)

            sets_val = _parse_int_strict(_get_attr(ex, "sets", None))
            if sets_val is None or sets_val <= 0:
                errors.append({
                    "rule": "sets",
                    "target_key": f"sets:{d_idx}:{e_idx}",
                    "day_idx": d_idx,
                    "ex_idx": e_idx,
                    "msg": f"تعداد ست حرکت {ex_fa} در روز {day_fa} باید عددی بزرگ‌تر از صفر باشد.",
                })

            reps_err = _validate_reps_pure(_get_attr(ex, "reps", None))
            if reps_err:
                errors.append({
                    "rule": "reps",
                    "target_key": f"reps:{d_idx}:{e_idx}",
                    "day_idx": d_idx,
                    "ex_idx": e_idx,
                    "msg": f"حرکت {ex_fa} در روز {day_fa}: {reps_err}",
                })

            raw_weight = _get_attr(ex, "weight", None)
            if raw_weight is None:
                raw_weight = _get_attr(ex, "weight_suggestion", None)
            weight_err = _validate_weight_pure(raw_weight)
            if weight_err:
                errors.append({
                    "rule": "weight",
                    "target_key": f"weight:{d_idx}:{e_idx}",
                    "day_idx": d_idx,
                    "ex_idx": e_idx,
                    "msg": f"حرکت {ex_fa} در روز {day_fa}: {weight_err}",
                })

            raw_rest = _get_attr(ex, "rest", None)
            if raw_rest is None:
                raw_rest = _get_attr(ex, "rest_seconds", None)
            rest_val = _parse_int_strict(raw_rest)
            if rest_val is None or rest_val < 0:
                errors.append({
                    "rule": "rest",
                    "target_key": f"rest:{d_idx}:{e_idx}",
                    "day_idx": d_idx,
                    "ex_idx": e_idx,
                    "msg": f"زمان استراحت حرکت {ex_fa} در روز {day_fa} باید عددی نامنفی (ثانیه) باشد.",
                })

            st = normalize_set_type(_get_attr(ex, "set_type", "single"))
            if st == "superset" and e_idx >= n_exs - 1:
                errors.append({
                    "rule": "superset",
                    "target_key": f"set_type:{d_idx}:{e_idx}",
                    "day_idx": d_idx,
                    "ex_idx": e_idx,
                    "msg": f"حرکت {ex_fa} در روز {day_fa} به‌عنوان سوپرست تنظیم شده اما حرکت بعدی برای اتصال وجود ندارد.",
                })
            elif st == "triset" and e_idx >= n_exs - 2:
                errors.append({
                    "rule": "triset",
                    "target_key": f"set_type:{d_idx}:{e_idx}",
                    "day_idx": d_idx,
                    "ex_idx": e_idx,
                    "msg": f"حرکت {ex_fa} در روز {day_fa} به‌عنوان تری‌ست تنظیم شده اما ۲ حرکت بعدی برای اتصال وجود ندارد.",
                })

    return errors


def format_workout_day_header(day_number: int, day_title: str | None) -> str:
    """Formats a workout day title without ever duplicating `روز X: روز X:`."""
    num_fa = to_fa_digits(day_number)
    raw = str(day_title or "").strip()
    if not raw:
        return f"روز {num_fa}"

    m = _DAY_PREFIX_RE.match(raw)
    if m:
        existing_num = to_fa_digits(m.group(1))
        rest = (m.group(2) if m.group(2) is not None else (m.group(3) or "")).strip()
        if rest:
            return f"روز {existing_num}: {rest}"
        return f"روز {existing_num}"

    return f"روز {num_fa}: {raw}"
