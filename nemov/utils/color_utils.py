#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Color & Contrast Utilities for Nemov Sports Management Desktop.
Provides WCAG 2.1 contrast calculation helpers and brand-color matching utilities.
"""

from typing import Tuple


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
