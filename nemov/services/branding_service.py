#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Centralized Branding Service for Nemov Sports Management Desktop.
Handles club profile data, logo upload/reset, active theme persistence,
and fallback logic for active logo & club name.
"""

import json
import os
import shutil
import uuid
from pathlib import Path
from typing import Dict, Any, Optional

import config
from nemov.database.connection import get_session, mark_data_changed
from nemov.models.database_models import SystemSetting
from nemov.utils.image_utils import resolve_image_path

LIGHT_PALETTES = {
    "olympic_white",
    "clinical_cyan",
    "fresh_mint",
    "champagne_gold",
    "soft_orchid",
    "crimson_light",
    "solar_light",
    "rose_light",
    "slate_light",
    "bronze_light",
}

DEFAULT_CLUB_NAME = "نرم‌افزار مدیریت ورزشی نِمُو"
DEFAULT_THEME_ID = "crimson_fury"


class BrandingService:
    """Centralized manager for club branding, logo assets, and visual appearance settings."""

    @staticmethod
    def get_club_info() -> Dict[str, Any]:
        """
        Retrieves all branding settings from the SQLite SystemSetting table.
        Returns a dictionary containing:
        - club_name
        - club_phone
        - club_address
        - club_logo_path
        - selected_theme_id
        - app_theme
        - theme_mode
        """
        info = {
            "club_name": "",
            "club_phone": "",
            "club_address": "",
            "club_logo_path": "",
            "selected_theme_id": DEFAULT_THEME_ID,
            "app_theme": DEFAULT_THEME_ID,
            "theme_mode": "dark",
        }

        try:
            session = get_session()
            try:
                target_keys = [
                    "club_name",
                    "club_phone",
                    "club_address",
                    "club_logo_path",
                    "selected_theme_id",
                    "app_theme",
                    "theme_mode",
                ]
                rows = session.query(SystemSetting).filter(SystemSetting.key.in_(target_keys)).all()
                for r in rows:
                    if r.key in info:
                        info[r.key] = r.value or ""

                # Synchronize theme id if one was stored
                theme = info["selected_theme_id"] or info["app_theme"] or DEFAULT_THEME_ID
                info["selected_theme_id"] = theme
                info["app_theme"] = theme
                if not info["theme_mode"]:
                    info["theme_mode"] = "light" if theme in LIGHT_PALETTES else "dark"

                return info
            finally:
                session.close()
        except Exception:
            # Safe fallback dictionary if database connection or lock fails
            return info

    @staticmethod
    def save_club_info(name: Optional[str] = None, phone: Optional[str] = None, address: Optional[str] = None, app_theme: Optional[str] = None) -> bool:
        """
        Persists club name, phone, address, and optionally app_theme into the SQLite SystemSetting table.
        """
        session = get_session()
        try:
            data = {}
            if name is not None:
                data["club_name"] = name.strip()
            if phone is not None:
                data["club_phone"] = phone.strip()
            if address is not None:
                data["club_address"] = address.strip()
            if app_theme is not None:
                tid = app_theme.strip()
                data["app_theme"] = tid
                data["selected_theme_id"] = tid
                data["theme_mode"] = "light" if tid in LIGHT_PALETTES else "dark"

            for k, v in data.items():
                setting = session.query(SystemSetting).filter(SystemSetting.key == k).first()
                if not setting:
                    setting = SystemSetting(key=k, value=v)
                    session.add(setting)
                else:
                    setting.value = v

            session.commit()
            # Only flag unsaved session data when actual club identity fields change;
            # theme selection alone is a local UI preference and shouldn't prompt backup on exit.
            if any(k in data for k in ("club_name", "club_phone", "club_address")):
                mark_data_changed()
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @staticmethod
    def save_custom_logo(source_image_path: str) -> str:
        """
        Validates and copies source image into config.BRANDING_DIR with a UUID filename,
        mirrors to AppData branding directory, updates club_logo_path in SystemSetting,
        and returns the stored relative filename.
        """
        src = Path(source_image_path)
        if not src.exists() or not src.is_file():
            raise FileNotFoundError(f"Source logo image not found: {source_image_path}")
        if src.stat().st_size == 0:
            raise ValueError("Source logo image file is empty (0 bytes).")
        try:
            from PIL import Image
            with Image.open(src) as img:
                img.verify()
        except Exception as e:
            raise ValueError(f"Source logo image is corrupted or invalid: {e}")

        ext = src.suffix.lower() if src.suffix else ".png"
        if ext not in [".png", ".jpg", ".jpeg", ".bmp", ".webp"]:
            ext = ".png"

        unique_filename = f"club_logo_{uuid.uuid4().hex[:12]}{ext}"

        # Ensure branding directory in runtime data
        branding_dir = getattr(config, "BRANDING_DIR", config.DATA_DIR / "branding")
        branding_dir.mkdir(parents=True, exist_ok=True)
        dest_runtime = branding_dir / unique_filename
        shutil.copy2(str(src), str(dest_runtime))

        # Mirror to AppData for persistent storage across updates
        try:
            appdata_branding = config.APPDATA_DATA_DIR / "branding"
            appdata_branding.mkdir(parents=True, exist_ok=True)
            dest_appdata = appdata_branding / unique_filename
            shutil.copy2(str(src), str(dest_appdata))
        except Exception:
            pass

        # Update database setting
        session = get_session()
        try:
            setting = session.query(SystemSetting).filter(SystemSetting.key == "club_logo_path").first()
            if not setting:
                setting = SystemSetting(key="club_logo_path", value=unique_filename)
                session.add(setting)
            else:
                setting.value = unique_filename
            session.commit()
            mark_data_changed()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        return unique_filename

    @staticmethod
    def reset_to_default_logo() -> bool:
        """
        Clears club_logo_path in SystemSetting (sets to empty string ""),
        reverting active logo to official bundled Nemov logo.
        """
        session = get_session()
        try:
            setting = session.query(SystemSetting).filter(SystemSetting.key == "club_logo_path").first()
            if setting:
                setting.value = ""
            else:
                setting = SystemSetting(key="club_logo_path", value="")
                session.add(setting)
            session.commit()
            mark_data_changed()
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @staticmethod
    def get_active_logo_path(for_light_bg: bool | None = None) -> str:
        """
        Returns resolved absolute path to custom logo if set and exists on disk;
        otherwise safely falls back to the dark-bg or light-bg official Nemov logo.
        """
        info = BrandingService.get_club_info()
        custom_logo = (info.get("club_logo_path") or "").strip()
        if custom_logo:
            resolved = resolve_image_path(custom_logo)
            if resolved and os.path.exists(resolved) and os.path.isfile(resolved):
                try:
                    if os.path.getsize(resolved) > 0:
                        from PIL import Image
                        with Image.open(resolved) as img:
                            img.verify()
                        return str(Path(resolved).resolve())
                except Exception:
                    # Corrupted, unreadable, or 0-byte image file; fall back to official Nemov logo
                    pass

        if for_light_bg is None:
            for_light_bg = False
            try:
                from nemov.utils.theme_manager import ThemeManager
                palette = ThemeManager.get_current_palette()
                for_light_bg = not bool(getattr(palette, "is_dark", True))
            except Exception:
                pass

        # Fallback to official Nemov logos (dark-text variant for PDFs / light themes)
        if for_light_bg:
            candidates = [
                config.BASE_DIR / "resources" / "images" / "nemov_logo_light.png",
                config.BASE_DIR / "resources" / "images" / "nemov_logo.png",
                config.BASE_DIR / "resources" / "icons" / "nemov.ico",
                config.BASE_DIR / "resources" / "images" / "app_icon.png",
                config.BASE_DIR / "resources" / "images" / "logo.png",
            ]
        else:
            candidates = [
                config.BASE_DIR / "resources" / "images" / "nemov_logo.png",
                config.BASE_DIR / "resources" / "icons" / "nemov.ico",
                config.BASE_DIR / "resources" / "images" / "app_icon.png",
                config.BASE_DIR / "resources" / "images" / "logo.png",
            ]
        for cand in candidates:
            if cand.exists() and cand.is_file():
                return str(cand.resolve())

        # Return empty string if no file exists
        return ""

    @staticmethod
    def get_active_club_name() -> str:
        """
        Returns custom club name if non-empty; otherwise returns default
        'نرم‌افزار مدیریت ورزشی نِمُو'.
        """
        info = BrandingService.get_club_info()
        name = (info.get("club_name") or "").strip()
        return name if name else DEFAULT_CLUB_NAME

    @classmethod
    def get_club_name(cls) -> str:
        """Convenience alias for get_active_club_name."""
        return cls.get_active_club_name()

    @classmethod
    def get_club_logo_path(cls, for_light_bg: bool | None = None) -> str:
        """Convenience alias for get_active_logo_path."""
        return cls.get_active_logo_path(for_light_bg=for_light_bg)

    @staticmethod
    def get_pdf_logo_path() -> str:
        """Returns custom club logo if configured; otherwise dark-slate Nemov logo for white PDF paper."""
        return BrandingService.get_active_logo_path(for_light_bg=True)

    @staticmethod
    def get_selected_theme_id() -> str:
        """
        Returns stored theme ID from SystemSetting, defaulting to 'crimson_fury'.
        """
        info = BrandingService.get_club_info()
        theme_id = (info.get("selected_theme_id") or info.get("app_theme") or "").strip()
        return theme_id if theme_id else DEFAULT_THEME_ID

    @staticmethod
    def save_selected_theme_id(theme_id: str) -> bool:
        """
        Persists selected_theme_id and app_theme in SystemSetting,
        and computes corresponding theme_mode ('dark' or 'light').
        """
        tid = (theme_id or DEFAULT_THEME_ID).strip()
        mode = "light" if tid in LIGHT_PALETTES else "dark"

        session = get_session()
        try:
            for k, v in [("selected_theme_id", tid), ("app_theme", tid), ("theme_mode", mode)]:
                setting = session.query(SystemSetting).filter(SystemSetting.key == k).first()
                if not setting:
                    setting = SystemSetting(key=k, value=v)
                    session.add(setting)
                else:
                    setting.value = v
            session.commit()
            # UI theme preference saves directly and silently to local SQLite;
            # it must not mark session data dirty or trigger ExitBackupDialog on exit.
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @staticmethod
    def _get_setting_value(key: str, default: str = "") -> str:
        session = get_session()
        try:
            row = session.query(SystemSetting).filter(SystemSetting.key == key).first()
            return (row.value or default) if row else default
        except Exception:
            return default
        finally:
            session.close()

    @staticmethod
    def _set_setting_value(key: str, value: str) -> bool:
        """Stores a UI preference setting cleanly without flagging data dirty for exit backup."""
        session = get_session()
        try:
            row = session.query(SystemSetting).filter(SystemSetting.key == key).first()
            if not row:
                row = SystemSetting(key=key, value=value)
                session.add(row)
            else:
                row.value = value
            session.commit()
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @staticmethod
    def get_theme_pair_overrides() -> Dict[str, str]:
        raw = BrandingService._get_setting_value("theme_pair_overrides", "{}")
        try:
            data = json.loads(raw or "{}")
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    @staticmethod
    def get_light_pair_for_dark(dark_theme_id: str) -> str:
        from nemov.utils.theme_manager import ThemeManager
        overrides = BrandingService.get_theme_pair_overrides()
        custom_light = (overrides.get(dark_theme_id) or "").strip()
        if custom_light in ThemeManager.PALETTES and not ThemeManager.PALETTES[custom_light].is_dark:
            return custom_light
        return ThemeManager.DEFAULT_DARK_TO_LIGHT_PAIR.get(dark_theme_id, "crimson_light")

    @staticmethod
    def set_light_pair_for_dark(dark_theme_id: str, light_theme_id: str) -> bool:
        from nemov.utils.theme_manager import ThemeManager
        if dark_theme_id not in ThemeManager.PALETTES or not ThemeManager.PALETTES[dark_theme_id].is_dark:
            return False
        if light_theme_id not in ThemeManager.PALETTES or ThemeManager.PALETTES[light_theme_id].is_dark:
            return False
        overrides = BrandingService.get_theme_pair_overrides()
        overrides[dark_theme_id] = light_theme_id
        return BrandingService._set_setting_value("theme_pair_overrides", json.dumps(overrides, ensure_ascii=False))

    @staticmethod
    def reset_light_pair_for_dark(dark_theme_id: str) -> bool:
        overrides = BrandingService.get_theme_pair_overrides()
        if dark_theme_id in overrides:
            overrides.pop(dark_theme_id, None)
            return BrandingService._set_setting_value("theme_pair_overrides", json.dumps(overrides, ensure_ascii=False))
        return True

    @staticmethod
    def get_last_dark_theme_id() -> str:
        from nemov.utils.theme_manager import ThemeManager
        val = (BrandingService._get_setting_value("last_dark_theme_id", DEFAULT_THEME_ID) or "").strip()
        if val in ThemeManager.PALETTES and ThemeManager.PALETTES[val].is_dark:
            return val
        return DEFAULT_THEME_ID

    @staticmethod
    def set_last_dark_theme_id(dark_theme_id: str) -> bool:
        from nemov.utils.theme_manager import ThemeManager
        if dark_theme_id not in ThemeManager.PALETTES or not ThemeManager.PALETTES[dark_theme_id].is_dark:
            return False
        return BrandingService._set_setting_value("last_dark_theme_id", dark_theme_id)

    @staticmethod
    def get_toggle_target_theme(current_theme_id: str) -> str:
        """Resolves the Day/Night toggle target preserving per-dark-theme light pair memory."""
        from nemov.utils.theme_manager import ThemeManager
        pal = ThemeManager.PALETTES.get(current_theme_id)
        if pal is None or pal.is_dark:
            dark_id = current_theme_id if (pal and pal.is_dark) else DEFAULT_THEME_ID
            try:
                BrandingService.set_last_dark_theme_id(dark_id)
            except Exception:
                pass
            return BrandingService.get_light_pair_for_dark(dark_id)
        raw_last = (BrandingService._get_setting_value("last_dark_theme_id", "") or "").strip()
        if raw_last in ThemeManager.PALETTES and ThemeManager.PALETTES[raw_last].is_dark:
            return raw_last
        return ThemeManager.DEFAULT_LIGHT_TO_DARK_PAIR.get(current_theme_id, DEFAULT_THEME_ID)


# Module-level convenience bindings
get_club_info = BrandingService.get_club_info
save_club_info = BrandingService.save_club_info
save_custom_logo = BrandingService.save_custom_logo
reset_to_default_logo = BrandingService.reset_to_default_logo
get_active_logo_path = BrandingService.get_active_logo_path
get_active_club_name = BrandingService.get_active_club_name
get_club_name = BrandingService.get_active_club_name
get_club_logo_path = BrandingService.get_club_logo_path
get_pdf_logo_path = BrandingService.get_pdf_logo_path
get_selected_theme_id = BrandingService.get_selected_theme_id
save_selected_theme_id = BrandingService.save_selected_theme_id
