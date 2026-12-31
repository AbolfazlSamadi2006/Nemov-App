"""Pure-Python helpers, shared constants, macro math, health badges, gap-filler logic,
meal-name codecs, and validation for the Nemov Nutrition Studio Redesign (Model 3 Final).

ZERO PyQt6 imports — safe for services, PDF export, dialogs, UI widgets, and unit tests.
"""
from __future__ import annotations

import math
import re
from typing import Any, Iterable

from nemov.utils.workout_helpers import to_fa_digits

_FA_AR_TO_EN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

_EMOJI_RE = re.compile(
    "["
    "\U00010000-\U0010FFFF"
    "\u2600-\u27BF"
    "\u2300-\u23FF"
    "\u2B50-\u2B55"
    "\uFE00-\uFE0F"
    "\u200D"
    "]+",
    flags=re.UNICODE,
)

# Canonical food categories (locked shared contract)
FOOD_CATEGORIES: tuple[dict[str, str], ...] = (
    {"key": "all", "label": "همه", "color": "#E11D48"},
    {"key": "meat", "label": "پروتئین", "color": "#3B82F6"},
    {"key": "rice", "label": "نان و غلات", "color": "#F59E0B"},
    {"key": "fruits", "label": "میوه", "color": "#10B981"},
    {"key": "dairy", "label": "لبنیات", "color": "#06B6D4"},
    {"key": "supplements", "label": "مکمل", "color": "#A855F7"},
    {"key": "nuts", "label": "آجیل", "color": "#D97706"},
    {"key": "legumes", "label": "حبوبات", "color": "#14B8A6"},
    {"key": "other", "label": "سایر", "color": "#64748B"},
)

FOOD_CATEGORY_LABEL_BY_KEY: dict[str, str] = {c["key"]: c["label"] for c in FOOD_CATEGORIES}

_EXTRA_CATEGORY_META: dict[str, tuple[str, str]] = {
    "beverages": ("نوشیدنی", "#38BDF8"),
    "vegetables": ("سبزیجات", "#22C55E"),
    "bread": ("نان", "#F59E0B"),
    "snacks": ("تنقلات", "#EC4899"),
    "fats": ("چربی و روغن", "#EAB308"),
    "sweets": ("شیرینی", "#F43F5E"),
}

_FALLBACK_CATEGORY_COLORS: tuple[str, ...] = (
    "#8B5CF6",
    "#EC4899",
    "#0EA5E9",
    "#84CC16",
    "#F97316",
)

# Canonical meal slots (locked shared contract)
MEAL_SLOTS: tuple[dict[str, str], ...] = (
    {"key": "breakfast", "label": "صبحانه", "legacy_prefix": "🌅 صبحانه", "icon": "sunrise"},
    {"key": "morning_snack", "label": "میان‌وعده صبح", "legacy_prefix": "🍎 میان‌وعده صبح", "icon": "apple"},
    {"key": "lunch", "label": "ناهار", "legacy_prefix": "🍗 ناهار", "icon": "sun"},
    {"key": "afternoon_snack", "label": "عصرانه", "legacy_prefix": "🍌 عصرانه", "icon": "coffee"},
    {"key": "dinner", "label": "شام", "legacy_prefix": "🍲 شام", "icon": "moon"},
    {"key": "evening_snack", "label": "قبل از خواب", "legacy_prefix": "🥛 قبل از خواب", "icon": "bed"},
)

MEAL_SLOT_BY_KEY: dict[str, dict[str, str]] = {s["key"]: s for s in MEAL_SLOTS}

# Nutrition goal options (locked shared contract)
NUTRITION_GOAL_OPTIONS: tuple[dict[str, Any], ...] = (
    {
        "key": "muscle_gain",
        "label": "عضله‌سازی",
        "protein_factor": 2.2,
        "carbs_factor": 5.0,
        "fat_factor": 1.0,
    },
    {
        "key": "weight_loss",
        "label": "کاهش وزن و چربی‌سوزی",
        "protein_factor": 2.0,
        "carbs_factor": 2.5,
        "fat_factor": 0.8,
    },
    {
        "key": "weight_gain",
        "label": "افزایش وزن",
        "protein_factor": 1.8,
        "carbs_factor": 5.5,
        "fat_factor": 1.1,
    },
    {
        "key": "maintenance",
        "label": "تثبیت وزن",
        "protein_factor": 1.6,
        "carbs_factor": 3.5,
        "fat_factor": 0.9,
    },
)

NUTRITION_GOAL_BY_KEY: dict[str, dict[str, Any]] = {g["key"]: g for g in NUTRITION_GOAL_OPTIONS}

# Days mode options (locked shared contract)
DAYS_MODE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("7_days", "۷ روزه (شنبه تا جمعه)"),
    ("training_rest", "تمرینی و استراحت"),
    ("2_days", "۲ روز در هفته"),
    ("3_days", "۳ روز در هفته"),
    ("4_days", "۴ روز در هفته"),
    ("5_days", "۵ روز در هفته"),
    ("6_days", "۶ روز در هفته"),
    ("all_days", "کلیه روزها (ثابت)"),
)

_DAY_NAMES_MAP: dict[str, tuple[str, ...]] = {
    "7_days": ("شنبه", "یکشنبه", "دوشنبه", "سه‌شنبه", "چهارشنبه", "پنج‌شنبه", "جمعه"),
    "training_rest": ("روزهای تمرینی", "روزهای استراحت"),
    "2_days": ("روز اول", "روز دوم"),
    "3_days": ("روز اول", "روز دوم", "روز سوم"),
    "4_days": ("روز اول", "روز دوم", "روز سوم", "روز چهارم"),
    "5_days": ("روز اول", "روز دوم", "روز سوم", "روز چهارم", "روز پنجم"),
    "6_days": ("روز اول", "روز دوم", "روز سوم", "روز چهارم", "روز پنجم", "روز ششم"),
}

_MEAL_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("morning_snack", ("morning_snack", "میان وعده صبح", "میان‌وعده صبح")),
    ("afternoon_snack", ("afternoon_snack", "عصرانه", "میان وعده عصر", "میان‌وعده عصر")),
    ("evening_snack", ("evening_snack", "قبل از خواب", "آخر شب", "اخر شب", "خواب")),
    ("breakfast", ("breakfast", "صبحانه")),
    ("lunch", ("lunch", "ناهار")),
    ("dinner", ("dinner", "شام")),
)

_PREFERRED_GAP_IDS: dict[str, tuple[int, ...]] = {
    "protein_g": (10, 13, 84, 79, 36, 303),
    "carbs_g": (7, 2, 8, 26, 3, 120, 209),
    "fat_g": (287, 288, 283, 271, 293),
}

_UNIT_KEYWORDS: tuple[str, ...] = (
    "قاشق غذاخوری",
    "قاشق چای‌خوری",
    "قاشق چای خوری",
    "قاشق مرباخوری",
    "قاشق",
    "کفگیر",
    "ملاقه",
    "اسکوپ",
    "پیمانه",
    "قوطی",
    "کاسه",
    "سیخ",
    "لیوان",
    "ورق",
    "برش",
    "تکه",
    "عدد",
    "فنجان",
    "بشقاب",
    "بطری",
    "بسته",
    "حبه",
    "شاخه",
    "ساقه",
    "واحد",
)

_DAIRY_KEYWORDS = (
    "شیر", "ماست", "پنیر", "کشک", "دوغ", "خامه", "کره", "بستنی",
    "وی", "whey", "کازئین", "casein", "لبنی", "سرشیر", "پروبیوتیک",
)
_LACTOSE_FREE_KEYWORDS = (
    "بدون لاکتوز", "فاقد لاکتوز", "ایزوله", "isolate",
    "شیر بادام", "شیر سویا", "شیر جو", "شیر نارگیل", "گیاهی", "lactose free", "lactose-free",
)
_NUT_KEYWORDS = (
    "بادام", "گردو", "پسته", "فندق", "بادام زمینی", "بادام‌زمینی",
    "کاجو", "ماکادمیا", "پکان", "مغز", "آجیل", "کره بادام", "کره پسته", "کره فندق",
)
_GLUTEN_KEYWORDS = (
    "نان", "ماکارونی", "پاستا", "گندم", "جو", "بلغور", "رشته", "لازانیا",
    "بیسکویت", "کیک", "سمولینا", "اسپاگتی", "پیتزا", "فطیر", "شیرینی",
)
_SEAFOOD_KEYWORDS = (
    "ماهی", "میگو", "تن ماهی", "سالمون", "قزل", "خرچنگ", "لابستر", "صدف", "دریایی",
)
_HIGH_SODIUM_KEYWORDS = (
    "سوسیس", "کالباس", "ژامبون", "کنسرو", "ترشی", "شور", "چیپس", "پفک",
    "خیارشور", "زیتون", "کشک", "پنیر", "سویا سس", "سس", "تن ماهی", "پف", "نمک",
)
_LOW_SODIUM_CATEGORIES = frozenset({"fruits", "meat", "rice", "legumes", "nuts"})
_HIGH_SUGAR_KEYWORDS = (
    "شکر", "قند", "عسل", "مربا", "شیرینی", "کیک", "شکلات", "نوشابه", "آبمیوه",
    "خرما", "شربت", "دسر", "بستنی", "نان سفید", "لواشک", "پولکی", "نبات", "کلوچه", "دونات",
)
_MOD_SUGAR_KEYWORDS = (
    "برنج سفید", "ماکارونی", "سیب زمینی", "سیب‌زمینی", "موز", "انگور", "هندوانه", "طالبی", "خربزه", "انبه",
)
_DIGESTIVE_TRIGGER_KEYWORDS = (
    "قهوه", "نسکافه", "اسپرسو", "فلفل", "ترشی", "سرخ", "پرتقال", "لیمو", "گوجه", "نوشابه", "تند",
)


def _get_attr(obj: Any, name: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _to_en_digits(value: Any) -> str:
    if value is None:
        return ""
    return str(value).translate(_FA_AR_TO_EN_DIGITS)


def _norm_text(value: Any) -> str:
    if value is None:
        return ""
    s = _EMOJI_RE.sub("", str(value))
    s = s.replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ")
    s = re.sub(r"\s+", " ", s).strip().lower()
    return s


def _safe_float(value: Any, default: float = 0.0) -> float:
    if value is None or isinstance(value, bool):
        return default
    try:
        v = float(value)
    except (ValueError, TypeError):
        return default
    if not math.isfinite(v):
        return default
    return v


def _fmt_number(value: float, max_decimals: int = 2) -> str:
    if not math.isfinite(value):
        return "0"
    if abs(value - round(value)) < 1e-6:
        return str(int(round(value)))
    s = f"{value:.{max_decimals}f}".rstrip("0").rstrip(".")
    return "0" if s == "-0" else s


def resolve_food_categories(foods: Iterable[Any]) -> list[dict[str, str]]:
    """Returns canonical food categories plus any unknown/custom category keys present in `foods`."""
    canonical_keys = {c["key"] for c in FOOD_CATEGORIES}
    discovered: list[str] = []
    seen_extra: set[str] = set()

    for food in foods or ():
        raw_cat = _get_attr(food, "category", None)
        if raw_cat is None:
            continue
        cat_key = str(raw_cat).strip()
        if not cat_key or cat_key in canonical_keys or cat_key in seen_extra:
            continue
        seen_extra.add(cat_key)
        discovered.append(cat_key)

    discovered.sort()
    head = [dict(c) for c in FOOD_CATEGORIES if c["key"] != "other"]
    extras: list[dict[str, str]] = []
    for idx, cat_key in enumerate(discovered):
        meta = _EXTRA_CATEGORY_META.get(cat_key.lower())
        if meta:
            label, color = meta
        else:
            label = cat_key
            color = _FALLBACK_CATEGORY_COLORS[idx % len(_FALLBACK_CATEGORY_COLORS)]
        extras.append({"key": cat_key, "label": label, "color": color})

    tail = [dict(c) for c in FOOD_CATEGORIES if c["key"] == "other"]
    return head + extras + tail


def get_day_names_for_mode(days_mode: str) -> list[str]:
    """Returns ordered Persian day names matching the existing `NutritionEditorView` modes."""
    return list(_DAY_NAMES_MAP.get(days_mode, ("برنامه کلیه روزهای هفته",)))


def parse_nutrition_amount(value: Any, default: float = 1.0) -> float:
    """Parses Persian/Arabic/Latin numeric amounts (dot, comma, or slash decimal), clamped >= 0."""
    fallback = max(0.0, _safe_float(default, 1.0))
    if value is None or isinstance(value, bool):
        return fallback
    if isinstance(value, (int, float)):
        if not math.isfinite(float(value)):
            return fallback
        return max(0.0, float(value))

    s = _to_en_digits(str(value)).strip()
    if not s:
        return fallback
    s = s.replace("٫", ".").replace("،", ".").replace(",", ".").replace("/", ".")
    s = re.sub(r"\s+", "", s)
    if s.startswith("-"):
        # Confirm it looks numeric before clamping negative values to 0
        try:
            v = float(s)
        except ValueError:
            return fallback
        return 0.0 if math.isfinite(v) else fallback
    try:
        v = float(s)
    except ValueError:
        return fallback
    if not math.isfinite(v):
        return fallback
    return max(0.0, v)


def format_amount_unit(amount: float, unit: str) -> str:
    """Formats a multiplier and food unit cleanly in Persian (e.g. `150 گرم`, `2 عدد`, `1.5 کفگیر`)."""
    amt = parse_nutrition_amount(amount, default=0.0)
    raw_unit = str(unit or "").strip()
    if not raw_unit:
        return f"{_fmt_number(amt)} واحد"

    norm_u = _to_en_digits(raw_unit).strip()
    if re.match(r"^100\s*گرم\b", norm_u) or "100 گرم" in norm_u:
        scaled = amt * 100.0
        return f"{_fmt_number(scaled, max_decimals=1)} گرم"

    m_grams = re.fullmatch(r"(\d+(?:\.\d+)?)\s*گرم", norm_u)
    if m_grams:
        base_g = float(m_grams.group(1))
        return f"{_fmt_number(amt * base_g, max_decimals=1)} گرم"

    if norm_u == "گرم":
        return f"{_fmt_number(amt, max_decimals=1)} گرم"

    amt_str = _fmt_number(amt)
    for kw in _UNIT_KEYWORDS:
        if kw in raw_unit:
            return f"{amt_str} {kw}"

    return f"{amt_str} × ({raw_unit})"


def calc_food_macros(food_dict_or_obj: Any, amount: float) -> dict[str, float]:
    """Calculates scaled non-negative macros for a food dict or ORM/SimpleNamespace object."""
    if food_dict_or_obj is None:
        return {"calories": 0.0, "protein_g": 0.0, "carbs_g": 0.0, "fat_g": 0.0}

    amt = parse_nutrition_amount(amount, default=0.0)
    cal = max(0.0, _safe_float(_get_attr(food_dict_or_obj, "calories", 0.0), 0.0))
    pro = max(0.0, _safe_float(_get_attr(food_dict_or_obj, "protein_g", 0.0), 0.0))
    carb = max(0.0, _safe_float(_get_attr(food_dict_or_obj, "carbs_g", 0.0), 0.0))
    fat = max(0.0, _safe_float(_get_attr(food_dict_or_obj, "fat_g", 0.0), 0.0))

    return {
        "calories": round(cal * amt, 1),
        "protein_g": round(pro * amt, 1),
        "carbs_g": round(carb * amt, 1),
        "fat_g": round(fat * amt, 1),
    }


def _extract_item_macros(item: Any) -> dict[str, float]:
    """Computes macros for a meal item dict or ORM `MealItem`.

    Supports:
      - `{"food": <FoodItem|dict>, "amount": ...}` (or ORM `MealItem`)
      - `{"calories": ..., "protein_g": ..., "carbs_g": ..., "fat_g": ..., "amount": ...}`
        (where omitting `"amount"` defaults to `1.0`, matching pre-computed macro dicts)
    """
    if item is None:
        return {"calories": 0.0, "protein_g": 0.0, "carbs_g": 0.0, "fat_g": 0.0}

    food = _get_attr(item, "food", None)
    raw_amt = _get_attr(item, "amount", None)
    if food is not None:
        amt = parse_nutrition_amount(raw_amt, default=1.0)
        return calc_food_macros(food, amt)

    amt = 1.0 if raw_amt is None else parse_nutrition_amount(raw_amt, default=0.0)
    return calc_food_macros(item, amt)


def calc_meal_metrics(items: list[Any] | None) -> dict[str, float | int]:
    """Aggregates item count and macro totals for a single meal."""
    item_list = list(items or [])
    total_cal = 0.0
    total_p = 0.0
    total_c = 0.0
    total_f = 0.0

    for item in item_list:
        m = _extract_item_macros(item)
        total_cal += m["calories"]
        total_p += m["protein_g"]
        total_c += m["carbs_g"]
        total_f += m["fat_g"]

    return {
        "count": len(item_list),
        "calories": round(total_cal, 1),
        "protein_g": round(total_p, 1),
        "carbs_g": round(total_c, 1),
        "fat_g": round(total_f, 1),
    }


def _iter_day_meal_items(meals: dict[str, list[Any]] | list[Any] | None) -> list[list[Any]]:
    if not meals:
        return []
    if isinstance(meals, dict):
        return [list(v or []) for v in meals.values()]

    meal_list = list(meals)
    if not meal_list:
        return []

    first = meal_list[0]
    if (isinstance(first, dict) and "items" in first) or (not isinstance(first, dict) and hasattr(first, "items")):
        return [list(_get_attr(m, "items", None) or []) for m in meal_list]

    return [meal_list]


def calc_day_metrics(meals: dict[str, list[dict]] | list[dict] | None) -> dict[str, float | int]:
    """Aggregates item count and macro totals for one day of meals."""
    total_count = 0
    meals_with_items = 0
    total_cal = 0.0
    total_p = 0.0
    total_c = 0.0
    total_f = 0.0

    for item_list in _iter_day_meal_items(meals):
        mm = calc_meal_metrics(item_list)
        if mm["count"] > 0:
            meals_with_items += 1
        total_count += int(mm["count"])
        total_cal += float(mm["calories"])
        total_p += float(mm["protein_g"])
        total_c += float(mm["carbs_g"])
        total_f += float(mm["fat_g"])

    return {
        "count": total_count,
        "meals_with_items": meals_with_items,
        "calories": round(total_cal, 1),
        "protein_g": round(total_p, 1),
        "carbs_g": round(total_c, 1),
        "fat_g": round(total_f, 1),
    }


def calc_week_metrics(days: list[Any] | None) -> dict[str, float | int]:
    """Aggregates multi-day nutrition KPIs and per-day macro averages."""
    day_list = list(days or [])
    days_count = len(day_list)
    if days_count == 0:
        return {
            "days_count": 0,
            "total_meals_with_items": 0,
            "total_items": 0,
            "avg_calories": 0.0,
            "avg_protein_g": 0.0,
            "avg_carbs_g": 0.0,
            "avg_fat_g": 0.0,
        }

    total_meals_with_items = 0
    total_items = 0
    sum_cal = 0.0
    sum_p = 0.0
    sum_c = 0.0
    sum_f = 0.0

    for day in day_list:
        if isinstance(day, dict) and "meals" in day:
            day_meals = day["meals"]
        elif not isinstance(day, dict) and hasattr(day, "meals"):
            day_meals = day.meals
        else:
            day_meals = day
        dm = calc_day_metrics(day_meals)
        total_meals_with_items += int(dm["meals_with_items"])
        total_items += int(dm["count"])
        sum_cal += float(dm["calories"])
        sum_p += float(dm["protein_g"])
        sum_c += float(dm["carbs_g"])
        sum_f += float(dm["fat_g"])

    return {
        "days_count": days_count,
        "total_meals_with_items": total_meals_with_items,
        "total_items": total_items,
        "avg_calories": round(sum_cal / days_count, 1),
        "avg_protein_g": round(sum_p / days_count, 1),
        "avg_carbs_g": round(sum_c / days_count, 1),
        "avg_fat_g": round(sum_f / days_count, 1),
    }


def calc_remaining_macros(consumed: dict[str, Any] | None, targets: dict[str, Any] | None) -> dict[str, float]:
    """Returns `target - consumed` for calories, protein_g, carbs_g, and fat_g."""
    c = consumed or {}
    t = targets or {}

    def _pick(d: dict[str, Any], primary: str, fallback: str | None = None) -> float:
        raw = d.get(primary)
        if raw is None and fallback:
            raw = d.get(fallback)
        return _safe_float(raw, 0.0)

    return {
        "calories": round(_pick(t, "calories") - _pick(c, "calories"), 1),
        "protein_g": round(_pick(t, "protein_g", "protein") - _pick(c, "protein_g", "protein"), 1),
        "carbs_g": round(_pick(t, "carbs_g", "carbs") - _pick(c, "carbs_g", "carbs"), 1),
        "fat_g": round(_pick(t, "fat_g", "fat") - _pick(c, "fat_g", "fat"), 1),
    }


def get_food_health_badges(food: Any, health_alerts: list[dict] | dict | None) -> list[dict[str, str]]:
    """Returns health-awareness badges (`safe` | `warn` | `danger`) for a food vs member alerts.

    Interoperates cleanly with `classify_member_health_alerts(...)["all"]` (list)
    as well as the full summary dict returned by `classify_member_health_alerts(...)`.
    """
    if not food or not health_alerts:
        return []

    if isinstance(health_alerts, dict):
        alerts = list(health_alerts.get("all") or [])
    else:
        alerts = list(health_alerts)

    if not alerts:
        return []

    name = _norm_text(_get_attr(food, "name_fa", "") or _get_attr(food, "name", "") or "")
    cat = _norm_text(_get_attr(food, "category", "") or "")
    protein_g = _safe_float(_get_attr(food, "protein_g", 0.0), 0.0)

    has_lactose_alert = False
    has_nut_alert = False
    has_gluten_alert = False
    has_egg_alert = False
    has_seafood_alert = False
    has_bp_high_alert = False
    has_diabetes_alert = False
    has_kidney_alert = False
    has_no_supp_alert = False
    has_digestive_alert = False

    for alert in alerts:
        aid = _norm_text(_get_attr(alert, "id", ""))
        title = _norm_text(_get_attr(alert, "title", ""))
        note = _norm_text(_get_attr(alert, "note", ""))
        combined = f"{aid} {title} {note}"

        if any(k in combined for k in ("لاکتوز", "lactose", "شیر", "لبنی")):
            has_lactose_alert = True
        if any(k in combined for k in ("آجیل", "بادام", "مغز", "پسته", "گردو", "فندق", "nut", "peanut")):
            has_nut_alert = True
        if any(k in combined for k in ("گلوتن", "سلیاک", "گندم", "gluten", "celiac")):
            has_gluten_alert = True
        if any(k in combined for k in ("تخم مرغ", "egg")):
            has_egg_alert = True
        if any(k in combined for k in ("ماهی", "میگو", "دریایی", "seafood", "fish")):
            has_seafood_alert = True
        if aid in ("bp", "hypertension", "high_bp") or ("فشار خون" in combined and "پایین" not in title):
            if "پایین" not in title or "بالا" in note or "نوسانی" in title:
                has_bp_high_alert = True
        if aid == "diabetes" or any(k in combined for k in ("دیابت", "قند خون", "diabetes")):
            has_diabetes_alert = True
        if aid == "liver_kidney" or any(k in combined for k in ("کلیه", "کلیوی", "کراتین", "kidney")):
            has_kidney_alert = True
        if any(k in combined for k in ("منع مکمل", "no_supp")):
            has_no_supp_alert = True
        if aid == "digestive" or any(k in combined for k in ("رفلاکس", "زخم معده", "گوارش", "معده")):
            has_digestive_alert = True

    badges: list[dict[str, str]] = []
    seen_texts: set[str] = set()

    def _add(text: str, kind: str) -> None:
        if text not in seen_texts:
            seen_texts.add(text)
            badges.append({"text": text, "kind": kind})

    if has_lactose_alert:
        is_explicit_lf = any(k in name for k in _LACTOSE_FREE_KEYWORDS)
        is_dairy = (cat == "dairy") or any(k in name for k in _DAIRY_KEYWORDS)
        if is_explicit_lf:
            _add("بدون لاکتوز", "safe")
        elif is_dairy:
            _add("حاوی لاکتوز", "danger")
        else:
            _add("بدون لاکتوز", "safe")

    if has_nut_alert and ((cat == "nuts") or any(k in name for k in _NUT_KEYWORDS)):
        _add("حاوی آجیل/مغز", "danger")

    if has_gluten_alert:
        if "بدون گلوتن" in name:
            _add("بدون گلوتن", "safe")
        elif any(k in name for k in _GLUTEN_KEYWORDS):
            _add("احتمال گلوتن", "danger")

    if has_egg_alert and "تخم" in name:
        _add("حاوی تخم‌مرغ", "danger")

    if has_seafood_alert and any(k in name for k in _SEAFOOD_KEYWORDS):
        _add("غذای دریایی", "danger")

    if has_no_supp_alert and cat == "supplements":
        _add("منع مکمل", "danger")

    if has_kidney_alert:
        if cat == "supplements" and ("کراتین" in name or "creatine" in name):
            _add("احتیاط کلیوی", "danger")
        elif cat == "supplements" and protein_g >= 15.0:
            _add("سنگین برای کلیه", "warn")

    if has_bp_high_alert:
        if any(k in name for k in _HIGH_SODIUM_KEYWORDS):
            _add("مراقب سدیم", "warn")
        elif cat in _LOW_SODIUM_CATEGORIES and not any(k in name for k in ("بو داده", "بوداده", "نمک", "شور")):
            _add("کم‌سدیم", "safe")

    if has_diabetes_alert:
        if any(k in name for k in _HIGH_SUGAR_KEYWORDS):
            _add("قند بالا", "danger")
        elif any(k in name for k in _MOD_SUGAR_KEYWORDS):
            _add("مراقب قند", "warn")

    if has_digestive_alert and any(k in name for k in _DIGESTIVE_TRIGGER_KEYWORDS):
        _add("محرک معده", "warn")

    kind_rank = {"danger": 0, "warn": 1, "safe": 2}
    badges.sort(key=lambda b: kind_rank.get(b["kind"], 3))
    return badges[:3]


def find_gap_filler_candidates(
    foods: list[Any],
    macro_key: str,
    gap_grams: float,
    health_alerts: list[dict] | dict | None = None,
    limit: int = 6,
) -> list[dict[str, Any]]:
    """Suggests pure macro-dense foods to close a deficit, prioritizing safe options for member alerts."""
    gap = _safe_float(gap_grams, 0.0)
    if not foods or gap <= 0.0 or limit <= 0:
        return []

    norm_key = {
        "protein": "protein_g",
        "protein_g": "protein_g",
        "carbs": "carbs_g",
        "carbs_g": "carbs_g",
        "fat": "fat_g",
        "fat_g": "fat_g",
    }.get(str(macro_key or "").strip().lower(), "")
    if not norm_key:
        return []

    kcal_per_g = 9.0 if norm_key == "fat_g" else 4.0
    min_grams, min_ratio = {
        "protein_g": (5.0, 0.70),
        "carbs_g": (15.0, 0.80),
        "fat_g": (8.0, 0.80),
    }[norm_key]
    preferred_ids = _PREFERRED_GAP_IDS.get(norm_key, ())

    ranked: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    seen_ids: set[Any] = set()

    for food in foods:
        f_id = _get_attr(food, "id", None)
        if f_id is not None and f_id in seen_ids:
            continue

        m_val = max(0.0, _safe_float(_get_attr(food, norm_key, 0.0), 0.0))
        cal = max(0.0, _safe_float(_get_attr(food, "calories", 0.0), 0.0))
        if m_val <= 0.0:
            continue

        is_preferred = f_id in preferred_ids if f_id is not None else False
        purity = ((m_val * kcal_per_g) / cal) if cal > 0.0 else 0.0
        if not is_preferred:
            if cal <= 0.0 or m_val < min_grams or purity < min_ratio:
                continue

        amount = round(gap / m_val, 2)
        if amount <= 0.0:
            continue

        if f_id is not None:
            seen_ids.add(f_id)

        macros = calc_food_macros(food, amount)
        badges = get_food_health_badges(food, health_alerts)
        has_danger = any(b["kind"] == "danger" for b in badges)
        has_warn = any(b["kind"] == "warn" for b in badges)
        name_fa = str(_get_attr(food, "name_fa", "") or "").strip()
        unit = str(_get_attr(food, "unit", "") or "").strip()

        pref_order = preferred_ids.index(f_id) if is_preferred else len(preferred_ids)
        sort_key = (
            1 if has_danger else 0,
            1 if has_warn else 0,
            0 if is_preferred else 1,
            pref_order,
            -round(purity, 3),
            name_fa,
        )
        ranked.append((
            sort_key,
            {
                "food": food,
                "food_id": f_id,
                "name_fa": name_fa,
                "amount": amount,
                "unit": unit,
                "amount_display": format_amount_unit(amount, unit),
                "calories": macros["calories"],
                "protein_g": macros["protein_g"],
                "carbs_g": macros["carbs_g"],
                "fat_g": macros["fat_g"],
                "macros": macros,
                "badges": badges,
                "safe": (not has_danger and not has_warn),
            },
        ))

    ranked.sort(key=lambda pair: pair[0])
    return [entry for _, entry in ranked[:limit]]


def _resolve_meal_slot_key(raw_meal: str) -> str:
    norm = _norm_text(raw_meal)
    if not norm:
        return ""
    if norm in MEAL_SLOT_BY_KEY:
        return norm
    for slot in MEAL_SLOTS:
        if norm == _norm_text(slot["label"]) or norm == _norm_text(slot["legacy_prefix"]):
            return slot["key"]
    for slot_key, aliases in _MEAL_ALIASES:
        for alias in aliases:
            if _norm_text(alias) in norm:
                return slot_key
    return str(raw_meal).strip()


def format_meal_db_name(day_name: str, meal_key: str, days_mode: str) -> str:
    """Formats `MealPlan.meal_name` compatibly with existing Nemov DB records."""
    resolved_key = _resolve_meal_slot_key(meal_key)
    slot = MEAL_SLOT_BY_KEY.get(resolved_key)
    day_clean = str(day_name or "").strip()

    if days_mode == "all_days" or not day_clean:
        return slot["key"] if slot else str(meal_key or "").strip()

    meal_part = slot["legacy_prefix"] if slot else str(meal_key or "").strip()
    return f"{day_clean}: {meal_part}"


def parse_meal_db_name(meal_name: str) -> tuple[str | None, str]:
    """Parses legacy (`'شنبه: 🌅 صبحانه'`) or plain (`'breakfast'`, `'صبحانه'`) DB meal names."""
    raw = str(meal_name or "").strip()
    if not raw:
        return (None, "")

    if ":" in raw:
        day_part, meal_part = raw.split(":", 1)
        day_clean = _EMOJI_RE.sub("", day_part).strip() or None
        slot_key = _resolve_meal_slot_key(meal_part)
        return (day_clean, slot_key)

    return (None, _resolve_meal_slot_key(raw))


def collect_nutrition_validation_errors(
    title: str,
    days_data: list[dict],
    target_calories: float,
    require_member: bool = False,
    member_id: int | None = None,
) -> list[dict[str, Any]]:
    """Collects ordered validation errors before saving or assigning a nutrition plan."""
    errors: list[dict[str, Any]] = []

    if not str(title or "").strip():
        errors.append({
            "rule": "title",
            "target_key": "title",
            "day_idx": None,
            "meal_key": None,
            "msg": "عنوان برنامه غذایی را وارد کنید.",
        })

    if require_member and not member_id:
        errors.append({
            "rule": "member",
            "target_key": "member",
            "day_idx": None,
            "meal_key": None,
            "msg": "ورزشکار هدف را انتخاب کنید.",
        })

    if target_calories is not None:
        cal_raw = _safe_float(target_calories, float("nan"))
        if not math.isfinite(cal_raw) or cal_raw < 0.0:
            errors.append({
                "rule": "target_calories",
                "target_key": "target_calories",
                "day_idx": None,
                "meal_key": None,
                "msg": "کالری هدف روزانه نمی‌تواند منفی یا نامعتبر باشد.",
            })

    total_items = 0
    for d_idx, day in enumerate(days_data or []):
        day_fa = to_fa_digits(d_idx + 1)
        raw_meals = _get_attr(day, "meals", None)
        meal_pairs: list[tuple[str, list[Any]]] = []

        if isinstance(raw_meals, dict):
            for mk, m_val in raw_meals.items():
                if isinstance(m_val, dict):
                    raw_items = m_val.get("items") or []
                elif hasattr(m_val, "items") and not isinstance(m_val, (list, tuple)):
                    raw_items = _get_attr(m_val, "items", None) or []
                else:
                    raw_items = m_val or []
                meal_pairs.append((str(mk), list(raw_items)))
        elif isinstance(raw_meals, list):
            for m in raw_meals:
                mk = (
                    _get_attr(m, "meal_key", None)
                    or _get_attr(m, "meal_name", None)
                    or _get_attr(m, "meal_title", None)
                    or ""
                )
                meal_pairs.append((str(mk), list(_get_attr(m, "items", None) or [])))

        for mk, items in meal_pairs:
            for item_idx, item in enumerate(items):
                has_food = bool(
                    _get_attr(item, "food_id", None)
                    or _get_attr(item, "food", None)
                    or str(_get_attr(item, "custom_food_name", "") or "").strip()
                    or str(_get_attr(item, "food_text", "") or "").strip()
                    or str(_get_attr(item, "name_fa", "") or "").strip()
                )
                if not has_food:
                    continue
                total_items += 1
                raw_amt = _get_attr(item, "amount", None)
                if raw_amt is not None:
                    amt = parse_nutrition_amount(raw_amt, default=-1.0)
                    if amt <= 0.0:
                        slot_key = _resolve_meal_slot_key(mk)
                        slot_label = MEAL_SLOT_BY_KEY[slot_key]["label"] if slot_key in MEAL_SLOT_BY_KEY else (mk or "وعده")
                        errors.append({
                            "rule": "item_amount",
                            "target_key": f"amount:{d_idx}:{slot_key}:{item_idx}",
                            "day_idx": d_idx,
                            "meal_key": slot_key or mk or None,
                            "msg": f"مقدار ماده غذایی شماره {to_fa_digits(item_idx + 1)} در {slot_label} (روز {day_fa}) باید بزرگ‌تر از صفر باشد.",
                        })

    if total_items == 0:
        errors.append({
            "rule": "empty_plan",
            "target_key": "meals",
            "day_idx": None,
            "meal_key": None,
            "msg": "لطفاً حداقل یک ماده غذایی به برنامه اضافه کنید.",
        })

    return errors
