"""GSTIN shape and check digit.

A GSTIN is 15 characters: 2 digit state code, 10 character PAN, entity number, 'Z' (by default), check character.
The check character is a Luhn mod 36 over the first 14 characters.
"""
from __future__ import annotations

import re

CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
SHAPE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z][A-Z0-9][0-9A-Z]$")


def check_char(first14: str) -> str:
    total, factor = 0, 1
    for ch in first14:
        d = factor * CHARS.index(ch)
        total += d // 36 + d % 36
        factor = 2 if factor == 1 else 1
    return CHARS[(36 - total % 36) % 36]


def clean(value) -> str:
    return re.sub(r"[^0-9A-Za-z]", "", str(value or "")).upper()


def is_valid(gstin: str) -> bool:
    g = clean(gstin)
    if len(g) != 15 or not SHAPE.match(g):
        return False
    return check_char(g[:14]) == g[14]


def problem(gstin: str) -> str:
    """Empty if fine, else a short reason in words."""
    g = clean(gstin)
    if not g:
        return "no GSTIN"
    if len(g) != 15:
        return f"GSTIN has {len(g)} characters, a GSTIN has 15"
    if not SHAPE.match(g):
        return "GSTIN does not have the usual shape (2 digits, PAN, entity, Z, check)"
    if check_char(g[:14]) != g[14]:
        return "GSTIN check character is wrong (likely a typing mistake)"
    return ""


def pan(gstin: str) -> str:
    g = clean(gstin)
    return g[2:12] if len(g) >= 12 else ""


def distance(a: str, b: str) -> int:
    """Positions that differ (both 15 characters), else a large number."""
    a, b = clean(a), clean(b)
    if len(a) != len(b):
        return 99
    return sum(1 for x, y in zip(a, b) if x != y)
