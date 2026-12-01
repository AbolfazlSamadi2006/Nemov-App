#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Color & Contrast Utilities for Nemov Sports Management Desktop.
Provides WCAG 2.1 contrast calculation helpers and brand-color matching utilities.
"""

import colorsys
from pathlib import Path
from typing import Optional, Tuple


def hex_to_rgb(hex_color: str) -> Tuple[int, int, int]:
    """Converts '#RRGGBB' or '#RGB' string to (r, g, b) integers in 0..255."""
    s = (hex_color or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) != 6:
        raise ValueError(f"Invalid hex color: {hex_color!r}")
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def relative_luminance(hex_color: str) -> float:
    """Computes WCAG 2.1 relative luminance in [0.0, 1.0]."""
    def _channel(val: int) -> float:
        c = val / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = hex_to_rgb(hex_color)
    return 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)


def contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    """Computes WCAG 2.1 contrast ratio in [1.0, 21.0]."""
    l1 = relative_luminance(fg_hex)
    l2 = relative_luminance(bg_hex)
    lighter = max(l1, l2)
    darker = min(l1, l2)
    return (lighter + 0.05) / (darker + 0.05)


def extract_dominant_brand_color(image_path: str) -> Optional[str]:
    """Extracts a representative dominant brand '#RRGGBB' color from a club logo image."""
    if not image_path:
        return None
    p = Path(image_path)
    if not p.exists() or not p.is_file() or p.stat().st_size == 0:
        return None

    try:
        from PIL import Image
        with Image.open(p) as raw:
            img = raw.convert("RGBA").resize((64, 64))
            pixel_iter = img.get_flattened_data() if hasattr(img, "get_flattened_data") else img.getdata()
            pixels = list(pixel_iter)
    except Exception:
        return None

    opaque = [(r, g, b) for (r, g, b, a) in pixels if a >= 128]
    if not opaque:
        return None

    buckets = {}
    for r, g, b in opaque:
        h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
        if s >= 0.20 and 0.12 <= v <= 0.96:
            idx = int(h * 24) % 24
            w = s * (0.4 + 0.6 * v)
            cur_w, sr, sg, sb = buckets.get(idx, (0.0, 0.0, 0.0, 0.0))
            buckets[idx] = (cur_w + w, sr + r * w, sg + g * w, sb + b * w)

    if buckets:
        best_w, sr, sg, sb = max(buckets.values(), key=lambda x: x[0])
        ar = max(0, min(255, round(sr / best_w)))
        ag = max(0, min(255, round(sg / best_w)))
        ab = max(0, min(255, round(sb / best_w)))
        return f"#{ar:02X}{ag:02X}{ab:02X}"

    mid_opaque = [
        (r, g, b)
        for (r, g, b) in opaque
        if not ((r > 246 and g > 246 and b > 246) or (r < 12 and g < 12 and b < 12))
    ]
    sample = mid_opaque or opaque
    n = len(sample)
    ar = round(sum(c[0] for c in sample) / n)
    ag = round(sum(c[1] for c in sample) / n)
    ab = round(sum(c[2] for c in sample) / n)
    return f"#{ar:02X}{ag:02X}{ab:02X}"


def find_closest_theme_for_color(hex_color: str, is_dark: Optional[bool] = None) -> Optional[str]:
    """Finds the closest ThemeManager palette key matching a given dominant logo hex color."""
    try:
        r1, g1, b1 = hex_to_rgb(hex_color)
    except ValueError:
        return None

    from nemov.utils.theme_manager import ThemeManager

    candidates = [
        (key, pal)
        for key, pal in ThemeManager.PALETTES.items()
        if is_dark is None or pal.is_dark == is_dark
    ]
    if not candidates:
        return None

    h1, s1, v1 = colorsys.rgb_to_hsv(r1 / 255.0, g1 / 255.0, b1 / 255.0)
    if s1 < 0.14:
        preferred = "slate_light" if is_dark is False else "stealth_silver"
        if any(k == preferred for k, _ in candidates):
            return preferred

    best_key = candidates[0][0]
    best_score = float("inf")
    for key, pal in candidates:
        ra, ga, ba = hex_to_rgb(pal.primary)
        rb, gb, bb = hex_to_rgb(pal.primary_hover or pal.primary)
        r2, g2, b2 = (ra + rb) / 2.0, (ga + gb) / 2.0, (ba + bb) / 2.0
        h2, s2, v2 = colorsys.rgb_to_hsv(r2 / 255.0, g2 / 255.0, b2 / 255.0)
        dh = min(abs(h1 - h2), 1.0 - abs(h1 - h2)) * 2.0
        rgb_d = (((r1 - r2) / 255.0) ** 2 + ((g1 - g2) / 255.0) ** 2 + ((b1 - b2) / 255.0) ** 2) ** 0.5
        neutral_penalty = 0.65 if s2 < 0.12 else 0.0
        score = 3.6 * dh + 0.5 * abs(s1 - s2) + 0.4 * abs(v1 - v2) + 0.5 * rgb_d + neutral_penalty
        if score < best_score:
            best_score = score
            best_key = key

    return best_key
