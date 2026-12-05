"""Turn the many ways people write numbers, amounts and dates into one form."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher

def _is_fy(a: str, b: str) -> bool:
    ya, yb = int(a[-2:]), int(b[-2:])
    return (ya + 1) % 100 == yb


def _tokens(number: str) -> list[str]:
    return re.findall(r"[A-Z]+|\d+", str(number or "").upper())


def _drop_fy(tokens: list[str]) -> tuple[list[str], bool]:
    """Remove a financial year (two consecutive years such as 26 27 or 2026 27) anywhere in the number."""
    for i in range(len(tokens) - 1):
        a, b = tokens[i], tokens[i + 1]
        if a.isdigit() and b.isdigit() and len(a) in (2, 4) and len(b) in (2, 4) and _is_fy(a, b):
            if len(a) == 4 and not a.startswith("20"):
                continue
            rest = tokens[:i] + tokens[i + 2:]
            if rest and rest[i - 1 if i > 0 else 0:] and any(t.isdigit() for t in rest):
                if i > 0 and tokens[i - 1] == "FY":
                    rest = tokens[:i - 1] + tokens[i + 2:]
                return rest, True
    return tokens, False


def strip_fy(number: str) -> str:
    """The number without its financial year part, as letters and digits only."""
    return "".join(_drop_fy(_tokens(number))[0])


def alnum(number: str) -> str:
    return re.sub(r"[^0-9A-Z]", "", str(number or "").upper())


def core_digits(number: str) -> str:
    """The last group of digits after removing the year, without leading zeros."""
    groups = [t for t in _drop_fy(_tokens(number))[0] if t.isdigit()]
    if not groups:
        return ""
    return groups[-1].lstrip("0") or "0"


def number_similarity(a: str, b: str) -> tuple[float, str]:
    """Score 0..1 and a short label for how two invoice numbers relate."""
    if not a or not b:
        return 0.0, "missing"
    if str(a).strip().upper() == str(b).strip().upper():
        return 1.0, "same"
    na, nb = alnum(a), alnum(b)
    if na and na == nb:
        return 1.0, "format"          # only separators, spaces or case differ
    ta, fya = _drop_fy(_tokens(a))
    tb, fyb = _drop_fy(_tokens(b))
    if ta and ta == tb:
        return 0.92, "year"           # same once the financial year is removed
    za = [t.lstrip("0") or "0" if t.isdigit() else t for t in ta]
    zb = [t.lstrip("0") or "0" if t.isdigit() else t for t in tb]
    if za and za == zb:
        return 0.9, "zeros" if fya == fyb else "year+zeros"
    da, db = core_digits(a), core_digits(b)
    pa = [t for t in ta if not t.isdigit()]
    pb = [t for t in tb if not t.isdigit()]
    if da and da == db:
        if not pa or not pb or pa == pb:
            return 0.85, "prefix"     # letters (or other parts) in front left out on one side
        return 0.6, "digits"          # same digits, different letters
    if da and db and min(len(da), len(db)) >= 2 and (da.endswith(db) or db.endswith(da)):
        return 0.7, "tail"            # only the last digits written on one side
    ratio = SequenceMatcher(None, "".join(za) or na, "".join(zb) or nb).ratio()
    return round(0.6 * ratio, 3), "different"


NUMBER_WORDS = {
    "same": "same number",
    "format": "same number written with different separators or case",
    "year": "same number once the financial year part is removed",
    "zeros": "same number apart from leading zeros",
    "year+zeros": "same number apart from the year part and leading zeros",
    "prefix": "same number, but the letters in front are left out on one side",
    "digits": "same digits, different letters",
    "tail": "one side has only the last digits of the number",
    "different": "numbers are different",
    "missing": "number missing",
}

_AMOUNT_JUNK = re.compile(r"(₹|RS\.?|INR|/-)", re.I)


def amount(value) -> float | None:
    """Parse 1,23,456.00 / (1,234.50) / 1234.5 Cr / '-' into a float. None if empty."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return round(float(value), 2)
    s = str(value).strip()
    if s in ("", "-", "--", "nil", "NIL", "Nil"):
        return None
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg, s = True, s[1:-1]
    s = _AMOUNT_JUNK.sub("", s).strip()
    m = re.search(r"\s*(CR|DR)\.?$", s, re.I)
    if m:
        s = s[: m.start()]
    s = s.replace(",", "").replace(" ", "")
    if s.startswith("-"):
        neg, s = not neg, s[1:]
    try:
        v = float(s)
    except ValueError:
        raise ValueError(f"not an amount: {value!r}") from None
    return round(-v if neg else v, 2)


_DATE_FORMATS = ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%d-%m-%y", "%d/%m/%y", "%d.%m.%y", "%d-%b-%Y", "%d-%b-%y",
                 "%d %b %Y", "%d %b %y", "%d-%B-%Y", "%d %B %Y", "%Y-%m-%d", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S",
                 "%d-%m-%Y %H:%M:%S", "%d/%m/%Y %H:%M:%S")


def parse_date(value, month_first: bool = False) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, (int, float)) and 20000 < float(value) < 80000:  # Excel serial day number
        return date(1899, 12, 30) + timedelta(days=int(value))
    s = str(value).strip()
    fmts = _DATE_FORMATS
    if month_first:
        fmts = tuple(f.replace("%d", "@").replace("%m", "%d").replace("@", "%m") for f in fmts)
    for f in fmts:
        try:
            return datetime.strptime(s, f).date()
        except ValueError:
            continue
    raise ValueError(f"not a date: {value!r}")


def money(v: float | None) -> str:
    """Indian grouping: 12,34,567.89"""
    if v is None:
        return ""
    neg = v < 0
    v = abs(round(v, 2))
    whole, frac = f"{v:.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        whole = ",".join(parts + [tail])
    return ("-" if neg else "") + whole + "." + frac
