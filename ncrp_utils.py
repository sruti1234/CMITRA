"""Shared NCRP identifier helpers for C-Mitra.

Kept separate from create_db.py so Google Sheets / action-server imports
do not execute database import side effects.
"""

from __future__ import annotations

import re
from typing import Optional


def normalize_ncrp_id(value: object) -> Optional[str]:
    """Normalize an NCRP identifier to an exact 14-digit string.

    Returns None when the value is empty or cannot be safely recovered as
    exactly 14 numeric digits. Does not perform partial or fuzzy matching.
    """
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in {"none", "null", "nan"}:
        return None

    if re.fullmatch(r"\d+\.0+", text):
        text = text.split(".", 1)[0]

    if re.fullmatch(r"[+-]?\d+(?:\.\d+)?[eE][+-]?\d+", text):
        try:
            number = float(text)
        except ValueError:
            return None
        as_int = int(round(number))
        # 14-digit integers are within float64 exact integer range.
        if abs(number - as_int) > 1e-6 or as_int < 0:
            return None
        text = str(as_int)

    digits = re.sub(r"\D+", "", text)
    if len(digits) != 14:
        return None
    return digits
