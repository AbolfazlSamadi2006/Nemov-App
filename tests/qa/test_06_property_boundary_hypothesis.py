import math
import pytest
from hypothesis import given, settings, strategies as st


@pytest.mark.property
@settings(max_examples=40, deadline=None)
@given(st.text())
def test_normalize_digits_idempotent_and_no_non_ascii_digits(text):
    from nemov.utils.security import normalize_digits

    once = normalize_digits(text)
    twice = normalize_digits(once)
    assert once == twice
    for ch in once:
        assert ch not in "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩"


@pytest.mark.property
@settings(max_examples=40, deadline=None)
@given(st.integers(min_value=-365, max_value=365))
def test_jalali_add_days_and_days_until_expire_consistency(offset):
    from nemov.utils.jalali_date import add_days_shamsi, days_until_expire, get_today_shamsi

    today = get_today_shamsi()
    target = add_days_shamsi(today, offset)
    assert target != ""
    assert days_until_expire(target) == offset


@pytest.mark.property
@settings(max_examples=40, deadline=None)
@given(st.text())
def test_jalali_parsers_handle_arbitrary_input_safely(raw):
    from nemov.utils.jalali_date import add_days_shamsi, days_until_expire, is_valid_shamsi

    valid = is_valid_shamsi(raw)
    assert isinstance(valid, bool)
    res_add = add_days_shamsi(raw, 10)
    assert isinstance(res_add, str)
    res_days = days_until_expire(raw)
    assert res_days is None or isinstance(res_days, int)


@pytest.mark.property
@settings(max_examples=40, deadline=None)
@given(
    height=st.floats(min_value=120.0, max_value=230.0, allow_nan=False, allow_infinity=False),
    weight=st.floats(min_value=35.0, max_value=200.0, allow_nan=False, allow_infinity=False),
    age=st.integers(min_value=12, max_value=90),
    gender=st.sampled_from(["male", "female", "آقا", "خانم"]),
    activity=st.sampled_from(
        ["sedentary", "lightly_active", "semi_active", "moderately_active", "very_active", "extra_active"]
    ),
)
def test_bmr_tdee_valid_ranges(height, weight, age, gender, activity):
    from nemov.utils.bmr_calculator import calculate_bmr_tdee

    bmr, tdee, pal, title, color = calculate_bmr_tdee(
        height_cm=height,
        weight_kg=weight,
        age=age,
        gender=gender,
        activity_level=activity,
    )
    assert isinstance(bmr, int) and bmr > 0
    assert isinstance(tdee, int) and tdee >= bmr
    assert math.isfinite(pal) and pal >= 1.0
    assert isinstance(title, str) and len(title) > 0
    assert isinstance(color, str) and color.startswith("#")


@pytest.mark.property
@settings(max_examples=20, deadline=None)
@given(
    height=st.one_of(st.just(0), st.just(-10), st.none(), st.just(float("nan"))),
    weight=st.one_of(st.just(0), st.just(-5), st.none()),
)
def test_bmr_tdee_invalid_boundary_inputs(height, weight):
    from nemov.utils.bmr_calculator import calculate_bmr_tdee

    bmr, tdee, pal, _title, _color = calculate_bmr_tdee(height_cm=height, weight_kg=weight)
    assert bmr == 0
    assert tdee == 0
    assert math.isfinite(pal)


@pytest.mark.property
@settings(max_examples=40, deadline=None)
@given(
    password=st.text(min_size=1, max_size=64),
    other=st.text(min_size=1, max_size=64),
)
def test_password_hash_verify_roundtrip(password, other):
    from nemov.utils.security import hash_password, normalize_digits, verify_password

    hashed = hash_password(password)
    assert ":" in hashed
    assert verify_password(password, hashed) is True
    if normalize_digits(other) != normalize_digits(password):
        assert verify_password(other, hashed) is False
