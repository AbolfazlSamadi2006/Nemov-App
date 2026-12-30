"""Idempotent migration helper to sync the curated Nemov v2 exercise catalog."""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from sqlalchemy import inspect, text

logger = logging.getLogger(__name__)

CATALOG_VERSION_KEY = "exercise_catalog_version"
CATALOG_RELATIVE_PATH = Path("resources") / "data" / "exercises_catalog_v2.json"

_LEGACY_MUSCLE_EQUIVALENTS: dict[str, tuple[str, ...]] = {
    "arms": ("biceps", "triceps", "forearms"),
    "legs": ("legs_front", "legs_back", "glutes", "calves"),
    "back": ("back", "upper_back", "lats", "lower_back", "traps"),
}


def resolve_catalog_v2_path(catalog_path: Optional[Path] = None) -> Path:
    """Resolves the bundled exercises_catalog_v2.json path for dev and PyInstaller builds."""
    if catalog_path is not None:
        return Path(catalog_path)

    candidates: list[Path] = []
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        candidates.append(Path(sys._MEIPASS) / CATALOG_RELATIVE_PATH)

    try:
        import config

        candidates.append(Path(config.BASE_DIR) / CATALOG_RELATIVE_PATH)
    except Exception:
        pass

    candidates.append(Path(__file__).resolve().parents[2] / CATALOG_RELATIVE_PATH)

    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


def _norm_fa(val: Optional[str]) -> str:
    if not val:
        return ""
    s = str(val).strip().lower()
    s = s.replace("ي", "ی").replace("ى", "ی").replace("ك", "ک").replace("\u200c", " ")
    s = re.sub(r"\s+", " ", s)
    return s


def _extract_filename(url: Optional[str]) -> str:
    if not url:
        return ""
    raw = str(url).split("?", 1)[0].split("#", 1)[0].rstrip("/")
    return raw.rsplit("/", 1)[-1].lower() if "/" in raw else raw.lower()


def _is_fitamin_url(video_url: Optional[str], video_cloud_url: Optional[str]) -> bool:
    combined = f"{(video_url or '').lower()} {(video_cloud_url or '').lower()}"
    return (
        "fitamin" in combined
        or "20240812_120607" in combined
        or ("اسکوات" in (video_cloud_url or "").lower() and "هالتر" in (video_cloud_url or "").lower())
    )


def _is_legacy_row(video_url: Optional[str], video_cloud_url: Optional[str]) -> bool:
    if _is_fitamin_url(video_url, video_cloud_url):
        return True
    combined = f"{(video_url or '').lower()} {(video_cloud_url or '').lower()}"
    if "exercise_pulse_" in combined:
        return True
    return False


def _extract_corrective_token(filename: str) -> str:
    m = re.match(r"^exercise_corrective_(\d+)\.[a-z0-9]+$", filename.lower())
    return m.group(1) if m else ""


def _extract_legacy_numeric_token(filename: str) -> str:
    m = re.match(r"^exercise_[a-z0-9]+_(\d+)\.[a-z0-9]+$", filename.lower())
    return m.group(1) if m else ""


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def sync_exercise_catalog_v2(
    engine: Any,
    session_factory: Callable[[], Any],
    catalog_path: Optional[Path] = None,
) -> dict[str, Any]:
    """
    Idempotently upgrades the `exercises` table to the curated Nemov v2 catalog:
    1. Skips immediately when `system_settings[exercise_catalog_version]` matches.
    2. Updates all corrective exercises in place (preserving IDs) or inserts missing ones.
    3. Inserts all new Nemov exercises (skipping duplicates if already present by URL).
    4. Repoints any `workout_exercises` rows referencing legacy non-custom Fitamin/Pulse
       exercises (preserving the original `name_fa` into `custom_exercise_name` when empty).
    5. Deletes legacy non-custom Fitamin/Pulse exercises while preserving all `is_custom=1` rows.
    6. Upserts `system_settings[exercise_catalog_version]`.
    """
    result: dict[str, Any] = {
        "skipped": False,
        "reason": "",
        "catalog_version": "",
        "updated_corrective": 0,
        "inserted_corrective": 0,
        "updated_nemov": 0,
        "inserted_nemov": 0,
        "repointed_workouts": 0,
        "deleted_legacy": 0,
    }

    inspector = inspect(engine)
    table_names = set(inspector.get_table_names())
    if "exercises" not in table_names:
        result["skipped"] = True
        result["reason"] = "missing_exercises_table"
        return result

    resolved_path = resolve_catalog_v2_path(catalog_path)
    if not resolved_path.exists():
        result["skipped"] = True
        result["reason"] = "catalog_file_missing"
        return result

    with open(resolved_path, "r", encoding="utf-8") as fh:
        catalog = json.load(fh)

    target_version = str(catalog.get("catalog_version") or "").strip()
    if not target_version:
        raise ValueError("exercises_catalog_v2.json missing required 'catalog_version'")
    result["catalog_version"] = target_version

    has_settings = "system_settings" in table_names
    has_workouts = "workout_exercises" in table_names

    if has_settings:
        with engine.connect() as conn:
            current = conn.execute(
                text("SELECT value FROM system_settings WHERE key = :k"),
                {"k": CATALOG_VERSION_KEY},
            ).scalar()
        if str(current or "").strip() == target_version:
            result["skipped"] = True
            result["reason"] = "already_synced"
            return result

    corrective_items: list[dict[str, Any]] = list(catalog.get("corrective_exercises") or [])
    nemov_items: list[dict[str, Any]] = list(catalog.get("exercises") or [])

    from nemov.models.database_models import Exercise, SystemSetting

    session = session_factory()
    try:
        now_utc = _utc_now_naive()
        all_rows: list[Exercise] = session.query(Exercise).order_by(Exercise.id.asc()).all()

        # Index existing non-custom rows for deterministic matching
        non_custom_rows = [r for r in all_rows if not bool(r.is_custom)]
        non_fitamin_rows = [r for r in non_custom_rows if not _is_fitamin_url(r.video_url, r.video_cloud_url)]
        by_url: dict[str, list[Exercise]] = {}
        by_filename: dict[str, list[Exercise]] = {}
        by_corr_token: dict[str, list[Exercise]] = {}
        by_corr_norm_name: dict[str, list[Exercise]] = {}
        for row in non_custom_rows:
            for u in (row.video_cloud_url, row.video_url):
                u_norm = (u or "").strip().lower()
                if u_norm:
                    by_url.setdefault(u_norm, []).append(row)
                    fn = _extract_filename(u_norm)
                    if fn:
                        by_filename.setdefault(fn, []).append(row)
        for row in non_fitamin_rows:
            if bool(row.is_corrective):
                for u in (row.video_cloud_url, row.video_url):
                    tok = _extract_legacy_numeric_token(_extract_filename(u))
                    if tok:
                        by_corr_token.setdefault(tok, []).append(row)
                n_fa = _norm_fa(row.name_fa)
                if n_fa:
                    by_corr_norm_name.setdefault(n_fa, []).append(row)

        def _pick_unclaimed(candidates: list[Exercise], claimed: set[int], prefer_corrective: bool) -> Optional[Exercise]:
            avail = [c for c in candidates if c.id not in claimed]
            if not avail:
                return None
            for c in avail:
                if bool(c.is_corrective) == prefer_corrective:
                    return c
            return avail[0]

        surviving_corrective: dict[int, Exercise] = {}
        surviving_nemov: dict[int, Exercise] = {}
        claimed_ids: set[int] = set()

        # 1. Update corrective exercises in place (preserving IDs) or insert missing ones
        for item in corrective_items:
            name_fa = str(item.get("name_fa") or "").strip()
            dst_url = str(item.get("video_cloud_url") or item.get("video_url") or "").strip()
            if not name_fa or not dst_url:
                continue

            match: Optional[Exercise] = None
            src_fn = str(item.get("src_filename") or "").strip().lower()
            dst_fn = _extract_filename(dst_url)
            old_url = str(item.get("old_video_cloud_url") or item.get("old_url") or "").strip().lower()
            corr_token = _extract_corrective_token(dst_fn)

            if old_url and old_url in by_url:
                cand_list = [c for c in by_url[old_url] if not _is_fitamin_url(c.video_url, c.video_cloud_url)]
                match = _pick_unclaimed(cand_list, claimed_ids, prefer_corrective=True)
            if match is None and src_fn and src_fn in by_filename:
                cand_list = [c for c in by_filename[src_fn] if not _is_fitamin_url(c.video_url, c.video_cloud_url)]
                match = _pick_unclaimed(cand_list, claimed_ids, prefer_corrective=True)
            if match is None and dst_fn and dst_fn in by_filename:
                cand_list = [c for c in by_filename[dst_fn] if not _is_fitamin_url(c.video_url, c.video_cloud_url)]
                match = _pick_unclaimed(cand_list, claimed_ids, prefer_corrective=True)
            if match is None and corr_token and corr_token in by_corr_token:
                match = _pick_unclaimed(by_corr_token[corr_token], claimed_ids, prefer_corrective=True)
            if match is None:
                n_fa = _norm_fa(name_fa)
                if n_fa and n_fa in by_corr_norm_name:
                    match = _pick_unclaimed(by_corr_norm_name[n_fa], claimed_ids, prefer_corrective=True)

            if match is not None:
                match.video_url = dst_url
                match.video_cloud_url = dst_url
                match.is_corrective = True
                match.is_custom = False
                match.is_unlisted = False
                stale_tokens = ("pulse", "fitamin", "exercise_video_1789397803_79ab1b", "yaldagym")
                if match.thumbnail_path and any(tok in match.thumbnail_path.lower() for tok in stale_tokens):
                    match.thumbnail_path = ""
                if match.media_path and any(tok in match.media_path.lower() for tok in stale_tokens):
                    match.media_path = ""
                if not match.media_type:
                    match.media_type = "video"
                match.updated_at = now_utc
                claimed_ids.add(match.id)
                surviving_corrective[match.id] = match
                result["updated_corrective"] += 1
            else:
                new_ex = Exercise(
                    name_fa=name_fa,
                    name_en=str(item.get("name_en") or "").strip(),
                    primary_muscle=str(item.get("primary_muscle") or "abs").strip(),
                    secondary_muscles=str(item.get("secondary_muscles") or "").strip(),
                    equipment=str(item.get("equipment") or "bodyweight").strip(),
                    media_path="",
                    media_type="video",
                    video_url=dst_url,
                    video_cloud_url=dst_url,
                    is_corrective=True,
                    thumbnail_path="",
                    contraindications=str(item.get("contraindications") or "").strip(),
                    description=str(item.get("description") or "").strip(),
                    is_custom=False,
                    is_unlisted=False,
                    updated_at=now_utc,
                )
                session.add(new_ex)
                session.flush()
                claimed_ids.add(new_ex.id)
                surviving_corrective[new_ex.id] = new_ex
                result["inserted_corrective"] += 1

        # 2. Insert all new Nemov curated exercises (update in place if exact URL already present)
        for item in nemov_items:
            name_fa = str(item.get("name_fa") or "").strip()
            video_url = str(item.get("video_cloud_url") or item.get("video_url") or "").strip()
            if not name_fa or not video_url:
                continue

            url_key = video_url.lower()
            fn_key = _extract_filename(url_key)
            existing_nemov = None
            if url_key in by_url:
                existing_nemov = _pick_unclaimed(by_url[url_key], claimed_ids, prefer_corrective=False)
            if existing_nemov is None and fn_key and fn_key in by_filename:
                existing_nemov = _pick_unclaimed(by_filename[fn_key], claimed_ids, prefer_corrective=False)

            if existing_nemov is not None:
                existing_nemov.name_fa = name_fa
                existing_nemov.name_en = str(item.get("name_en") or "").strip()
                existing_nemov.primary_muscle = str(item.get("primary_muscle") or "abs").strip()
                existing_nemov.secondary_muscles = str(item.get("secondary_muscles") or "").strip()
                existing_nemov.equipment = str(item.get("equipment") or "bodyweight").strip()
                existing_nemov.media_type = "video"
                existing_nemov.video_url = video_url
                existing_nemov.video_cloud_url = video_url
                existing_nemov.is_corrective = False
                existing_nemov.is_custom = False
                existing_nemov.is_unlisted = False
                existing_nemov.updated_at = now_utc
                claimed_ids.add(existing_nemov.id)
                surviving_nemov[existing_nemov.id] = existing_nemov
                result["updated_nemov"] += 1
            else:
                new_ex = Exercise(
                    name_fa=name_fa,
                    name_en=str(item.get("name_en") or "").strip(),
                    primary_muscle=str(item.get("primary_muscle") or "abs").strip(),
                    secondary_muscles=str(item.get("secondary_muscles") or "").strip(),
                    equipment=str(item.get("equipment") or "bodyweight").strip(),
                    media_path="",
                    media_type="video",
                    video_url=video_url,
                    video_cloud_url=video_url,
                    is_corrective=False,
                    thumbnail_path="",
                    contraindications=str(item.get("contraindications") or "").strip(),
                    description=str(item.get("description") or "").strip(),
                    is_custom=False,
                    is_unlisted=False,
                    updated_at=now_utc,
                )
                session.add(new_ex)
                session.flush()
                claimed_ids.add(new_ex.id)
                surviving_nemov[new_ex.id] = new_ex
                result["inserted_nemov"] += 1

        # 3. Collect all non-custom legacy Fitamin / Pulse rows NOT in surviving sets
        surviving_ids = set(surviving_corrective.keys()) | set(surviving_nemov.keys())
        to_delete: list[Exercise] = []
        for row in all_rows:
            if row.id in surviving_ids:
                continue
            if bool(row.is_custom):
                continue
            if _is_legacy_row(row.video_url, row.video_cloud_url):
                to_delete.append(row)

        to_delete_ids = {r.id for r in to_delete}
        to_delete_by_id = {r.id: r for r in to_delete}

        # 4. Repoint workout_exercises referencing deleted rows (preserving old name_fa)
        if has_workouts and to_delete_ids:
            nemov_list = list(surviving_nemov.values())
            surviving_pool = nemov_list + list(surviving_corrective.values())
            if not surviving_pool:
                # Safety guard: never delete rows referenced by workouts if no replacement exists
                raise RuntimeError("No surviving exercises available to repoint workout_exercises")

            surv_by_norm_fa: dict[str, list[Exercise]] = {}
            surv_by_muscle: dict[str, list[Exercise]] = {}
            for s_ex in surviving_pool:
                nf = _norm_fa(s_ex.name_fa)
                if nf:
                    surv_by_norm_fa.setdefault(nf, []).append(s_ex)
                pm = str(s_ex.primary_muscle or "").strip().lower()
                if pm:
                    surv_by_muscle.setdefault(pm, []).append(s_ex)

            default_replacement = nemov_list[0] if nemov_list else surviving_pool[0]

            affected_workouts = session.execute(
                text("SELECT id, exercise_id, custom_exercise_name FROM workout_exercises")
            ).fetchall()
            for we_id, we_ex_id, we_custom_name in affected_workouts:
                if we_ex_id not in to_delete_ids:
                    continue
                old_ex = to_delete_by_id[we_ex_id]
                new_custom_name = we_custom_name
                if not new_custom_name or not str(new_custom_name).strip():
                    new_custom_name = (old_ex.name_fa or "")[:100]

                replacement: Optional[Exercise] = None
                old_norm = _norm_fa(old_ex.name_fa)
                if old_norm and old_norm in surv_by_norm_fa:
                    cands = surv_by_norm_fa[old_norm]
                    # Prefer matching corrective flag when names collide
                    for c in cands:
                        if bool(c.is_corrective) == bool(old_ex.is_corrective):
                            replacement = c
                            break
                    if replacement is None:
                        replacement = cands[0]

                if replacement is None:
                    old_pm = str(old_ex.primary_muscle or "").strip().lower()
                    if old_pm in surv_by_muscle:
                        replacement = surv_by_muscle[old_pm][0]
                    elif old_pm in _LEGACY_MUSCLE_EQUIVALENTS:
                        for eq_pm in _LEGACY_MUSCLE_EQUIVALENTS[old_pm]:
                            if eq_pm in surv_by_muscle:
                                replacement = surv_by_muscle[eq_pm][0]
                                break

                if replacement is None:
                    replacement = default_replacement

                session.execute(
                    text(
                        "UPDATE workout_exercises "
                        "SET exercise_id = :new_eid, custom_exercise_name = :cname "
                        "WHERE id = :wid"
                    ),
                    {"new_eid": replacement.id, "cname": new_custom_name, "wid": we_id},
                )
                result["repointed_workouts"] += 1

        # 5. Delete legacy non-custom Fitamin / Pulse rows
        for old_ex in to_delete:
            session.delete(old_ex)
            result["deleted_legacy"] += 1

        # 6. Persist catalog version flag
        if has_settings:
            setting = (
                session.query(SystemSetting)
                .filter(SystemSetting.key == CATALOG_VERSION_KEY)
                .first()
            )
            if setting is None:
                session.add(SystemSetting(key=CATALOG_VERSION_KEY, value=target_version))
            else:
                setting.value = target_version

        session.commit()
        return result
    except Exception:
        session.rollback()
        logger.exception("Failed to sync Nemov exercise catalog v2")
        raise
    finally:
        session.close()
