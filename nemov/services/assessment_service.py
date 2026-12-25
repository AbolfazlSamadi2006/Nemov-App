from nemov.database.connection import get_session, mark_data_changed
from nemov.models.database_models import PhysicalAssessment, Member
from nemov.utils.jalali_date import format_shamsi, get_today_shamsi, is_valid_shamsi
from nemov.utils.persian_input import parse_persian_float
from nemov.utils.bmr_calculator import (
    calculate_bmr_tdee,
    calculate_age_from_shamsi,
    calculate_us_navy_body_fat,
)

_BILATERAL_COLS = (
    "right_shoulder_circ",
    "left_shoulder_circ",
    "right_arm_circ",
    "left_arm_circ",
    "right_forearm_circ",
    "left_forearm_circ",
    "right_thigh_circ",
    "left_thigh_circ",
    "right_calf_circ",
    "left_calf_circ",
)


def _mean_pair(right_val: float, left_val: float) -> float:
    vals = [v for v in (right_val, left_val) if v and v > 0]
    if not vals:
        return 0.0
    return round(sum(vals) / len(vals), 1)


def _f(data: dict, key: str) -> float:
    return parse_persian_float(data.get(key), 0.0)


class AssessmentService:
    @staticmethod
    def add_assessment(member_id: int, data: dict) -> PhysicalAssessment:
        session = get_session()
        try:
            member = session.query(Member).filter(Member.id == member_id).first()
            input_height = _f(data, "height_cm")
            height_cm = input_height if input_height > 0 else (member.height_cm if member else 0.0)
            gender = member.gender if member else "male"

            weight_kg = _f(data, "weight_kg")
            bmr_val = None
            tdee_val = None
            if height_cm and height_cm > 0 and weight_kg > 0:
                age = calculate_age_from_shamsi(member.birth_date_shamsi if member else None)
                act_level = getattr(member, "activity_level", None) or "moderately_active"
                bmr_c, tdee_c, _, _, _ = calculate_bmr_tdee(height_cm, weight_kg, age, gender, act_level)
                if bmr_c > 0:
                    bmr_val = float(bmr_c)
                    tdee_val = float(tdee_c)

            neck_circ = _f(data, "neck_circ")
            waist_circ = _f(data, "waist_circ")
            hip_circ = _f(data, "hip_circ")

            bilateral = {col: _f(data, col) for col in _BILATERAL_COLS}
            arm_circ = _f(data, "arm_circ")
            if arm_circ <= 0:
                arm_circ = _mean_pair(bilateral["right_arm_circ"], bilateral["left_arm_circ"])
            thigh_circ = _f(data, "thigh_circ")
            if thigh_circ <= 0:
                thigh_circ = _mean_pair(bilateral["right_thigh_circ"], bilateral["left_thigh_circ"])

            body_fat = _f(data, "body_fat_percentage")
            if body_fat <= 0 and height_cm and neck_circ > 0 and waist_circ > 0:
                auto_bf, _ = calculate_us_navy_body_fat(
                    height_cm=height_cm,
                    neck_cm=neck_circ,
                    waist_cm=waist_circ,
                    gender=gender,
                    hip_cm=hip_circ if hip_circ > 0 else None,
                )
                if auto_bf is not None:
                    body_fat = auto_bf

            raw_date = str(data.get("assessment_date_shamsi") or "").strip()
            norm_date = (format_shamsi(raw_date) if is_valid_shamsi(raw_date) else raw_date) if raw_date else get_today_shamsi()
            assessment = PhysicalAssessment(
                member_id=member_id,
                assessment_date_shamsi=norm_date,
                height_cm=input_height if input_height > 0 else None,
                weight_kg=weight_kg,
                body_fat_percentage=body_fat,
                bmr=bmr_val,
                tdee=tdee_val,
                neck_circ=neck_circ,
                chest_circ=_f(data, "chest_circ"),
                arm_circ=arm_circ,
                abdomen_circ=_f(data, "abdomen_circ"),
                waist_circ=waist_circ,
                hip_circ=hip_circ,
                thigh_circ=thigh_circ,
                **bilateral,
                before_photo_path=data.get("before_photo_path"),
                after_photo_path=data.get("after_photo_path"),
                notes=data.get("notes")
            )
            session.add(assessment)
            session.commit()
            mark_data_changed()
            return assessment
        finally:
            session.close()

    @staticmethod
    def get_member_assessments(member_id: int):
        session = get_session()
        try:
            return session.query(PhysicalAssessment)\
                .filter(PhysicalAssessment.member_id == member_id)\
                .order_by(PhysicalAssessment.id.desc())\
                .all()
        finally:
            session.close()

    @staticmethod
    def compare_assessments(id_first: int, id_second: int):
        session = get_session()
        try:
            a1 = session.query(PhysicalAssessment).filter(PhysicalAssessment.id == id_first).first()
            a2 = session.query(PhysicalAssessment).filter(PhysicalAssessment.id == id_second).first()
            if not a1 or not a2:
                return None

            member = session.query(Member).filter(Member.id == a1.member_id).first()
            fallback_h = member.height_cm if (member and member.height_cm) else 175.0
            age = calculate_age_from_shamsi(member.birth_date_shamsi if member else None)
            gender = member.gender if member else "male"
            act_level = getattr(member, "activity_level", None) or "moderately_active"

            h1 = getattr(a1, "height_cm", None) or fallback_h
            h2 = getattr(a2, "height_cm", None) or fallback_h
            bmr1_calc, tdee1_calc, _, _, _ = calculate_bmr_tdee(h1, a1.weight_kg, age, gender, act_level)
            bmr2_calc, tdee2_calc, _, _, _ = calculate_bmr_tdee(h2, a2.weight_kg, age, gender, act_level)

            bmr1 = int(round(getattr(a1, "bmr", None) or bmr1_calc))
            bmr2 = int(round(getattr(a2, "bmr", None) or bmr2_calc))
            tdee1 = int(round(getattr(a1, "tdee", None) or tdee1_calc))
            tdee2 = int(round(getattr(a2, "tdee", None) or tdee2_calc))

            diff = {
                "height_diff": round((getattr(a2, 'height_cm', None) or 0) - (getattr(a1, 'height_cm', None) or 0), 1),
                "weight_diff": round(a2.weight_kg - a1.weight_kg, 1),
                "fat_diff": round((a2.body_fat_percentage or 0) - (a1.body_fat_percentage or 0), 1),
                "bmr1": bmr1,
                "bmr2": bmr2,
                "bmr_diff": bmr2 - bmr1,
                "tdee1": tdee1,
                "tdee2": tdee2,
                "tdee_diff": tdee2 - tdee1,
                "neck_diff": round((a2.neck_circ or 0) - (a1.neck_circ or 0), 1),
                "chest_diff": round((a2.chest_circ or 0) - (a1.chest_circ or 0), 1),
                "arm_diff": round((a2.arm_circ or 0) - (a1.arm_circ or 0), 1),
                "abdomen_diff": round((a2.abdomen_circ or 0) - (a1.abdomen_circ or 0), 1),
                "waist_diff": round((a2.waist_circ or 0) - (a1.waist_circ or 0), 1),
                "hip_diff": round((a2.hip_circ or 0) - (a1.hip_circ or 0), 1),
                "thigh_diff": round((a2.thigh_circ or 0) - (a1.thigh_circ or 0), 1),
            }
            for col in _BILATERAL_COLS:
                diff_key = col.replace("_circ", "_diff")
                diff[diff_key] = round((getattr(a2, col, None) or 0) - (getattr(a1, col, None) or 0), 1)
            return {"first": a1, "second": a2, "diff": diff}
        finally:
            session.close()

    @staticmethod
    def update_assessment(assessment_id: int, data: dict) -> bool:
        session = get_session()
        try:
            assessment = session.query(PhysicalAssessment).filter(PhysicalAssessment.id == assessment_id).first()
            if not assessment:
                return False

            member = session.query(Member).filter(Member.id == assessment.member_id).first()
            input_height = _f(data, "height_cm")
            height_cm = input_height if input_height > 0 else (member.height_cm if member else 0.0)
            gender = member.gender if member else "male"
            weight_kg = _f(data, "weight_kg")
            bmr_val = None
            tdee_val = None
            if height_cm and height_cm > 0 and weight_kg > 0:
                age = calculate_age_from_shamsi(member.birth_date_shamsi if member else None)
                act_level = getattr(member, "activity_level", None) or "moderately_active"
                bmr_c, tdee_c, _, _, _ = calculate_bmr_tdee(height_cm, weight_kg, age, gender, act_level)
                if bmr_c > 0:
                    bmr_val = float(bmr_c)
                    tdee_val = float(tdee_c)

            neck_circ = _f(data, "neck_circ")
            waist_circ = _f(data, "waist_circ")
            hip_circ = _f(data, "hip_circ")

            bilateral = {col: _f(data, col) for col in _BILATERAL_COLS}
            arm_circ = _f(data, "arm_circ")
            if arm_circ <= 0:
                arm_circ = _mean_pair(bilateral["right_arm_circ"], bilateral["left_arm_circ"])
            thigh_circ = _f(data, "thigh_circ")
            if thigh_circ <= 0:
                thigh_circ = _mean_pair(bilateral["right_thigh_circ"], bilateral["left_thigh_circ"])

            body_fat = _f(data, "body_fat_percentage")
            if body_fat <= 0 and height_cm and neck_circ > 0 and waist_circ > 0:
                auto_bf, _ = calculate_us_navy_body_fat(
                    height_cm=height_cm,
                    neck_cm=neck_circ,
                    waist_cm=waist_circ,
                    gender=gender,
                    hip_cm=hip_circ if hip_circ > 0 else None,
                )
                if auto_bf is not None:
                    body_fat = auto_bf

            if "assessment_date_shamsi" in data and data["assessment_date_shamsi"]:
                raw_date = str(data["assessment_date_shamsi"]).strip()
                assessment.assessment_date_shamsi = format_shamsi(raw_date) if is_valid_shamsi(raw_date) else raw_date
            assessment.height_cm = input_height if input_height > 0 else None
            assessment.weight_kg = weight_kg
            assessment.body_fat_percentage = body_fat
            assessment.bmr = bmr_val
            assessment.tdee = tdee_val
            assessment.neck_circ = neck_circ
            assessment.chest_circ = _f(data, "chest_circ")
            assessment.arm_circ = arm_circ
            assessment.abdomen_circ = _f(data, "abdomen_circ")
            assessment.waist_circ = waist_circ
            assessment.hip_circ = hip_circ
            assessment.thigh_circ = thigh_circ
            for col in _BILATERAL_COLS:
                if col in data:
                    setattr(assessment, col, bilateral[col])
            if "before_photo_path" in data and data["before_photo_path"] is not None:
                assessment.before_photo_path = data["before_photo_path"]
            if "after_photo_path" in data and data["after_photo_path"] is not None:
                assessment.after_photo_path = data["after_photo_path"]

            session.commit()
            mark_data_changed()
            return True
        finally:
            session.close()

    @staticmethod
    def delete_assessment(assessment_id: int) -> bool:
        session = get_session()
        try:
            assessment = session.query(PhysicalAssessment).filter(PhysicalAssessment.id == assessment_id).first()
            if assessment:
                session.delete(assessment)
                session.commit()
                mark_data_changed()
                return True
            return False
        finally:
            session.close()
