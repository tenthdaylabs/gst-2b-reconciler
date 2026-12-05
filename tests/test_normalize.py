from datetime import date

import pytest

from gst2b.gstin import check_char, is_valid, problem
from gst2b.normalize import amount, core_digits, money, number_similarity, parse_date, strip_fy


@pytest.mark.parametrize("g,ok", [("27AAPFU0939F1ZV", True), ("29AAGCB7383J1Z4", True), ("27AAPFU0939F1ZW", False),
                                  ("27AAPFU0939F1Z", False), ("", False)])
def test_gstin_check_character(g, ok):
    assert is_valid(g) is ok


def test_gstin_problem_in_words():
    assert "check character" in problem("27AAPFU0939F1ZW")
    assert "15" in problem("27AAPFU0939")
    assert check_char("27AAPFU0939F1Z") == "V"


@pytest.mark.parametrize("a,b,kind", [
    ("INV/0012/25-26", "INV-0012-25-26", "format"),
    ("INV/0012/25-26", "inv/0012/25-26", "same"),
    ("INV/0012/25-26", "INV/0012", "year"),
    ("2026-27/0412", "0412", "year"),
    ("INV/0012/25-26", "INV/12/25-26", "zeros"),
    ("INV/12", "INV/0012/26-27", "year+zeros"),
    ("SKS-1043", "1043", "prefix"),
    ("TX12345", "345", "tail"),
    ("A1", "B7", "different"),
])
def test_number_kinds(a, b, kind):
    assert number_similarity(a, b)[1] == kind


def test_number_scores_order():
    s = lambda a, b: number_similarity(a, b)[0]  # noqa: E731
    assert s("INV-1", "INV/1") > s("INV/0001/26-27", "1") > s("INV/1234", "34") > s("INV/1234", "INV/9999")


def test_fy_not_confused_with_a_year_and_a_number():
    assert strip_fy("2026/1043") == "20261043"
    assert core_digits("2026/1043") == "1043"
    assert core_digits("GST/26-27/0456") == "456"


@pytest.mark.parametrize("raw,val", [("1,23,456.00", 123456.0), ("(1,234.50)", -1234.5), ("1234.5 Cr", 1234.5),
                                     ("Rs. 99", 99.0), ("₹ 1,000", 1000.0), ("-", None), ("", None), (12.345, 12.35)])
def test_amounts(raw, val):
    assert amount(raw) == val


def test_bad_amount_is_an_error():
    with pytest.raises(ValueError):
        amount("twelve")


@pytest.mark.parametrize("raw", ["05-11-2026", "05/11/2026", "05.11.2026", "5-Nov-26", "2026-11-05", 46331])
def test_dates_day_first(raw):
    assert parse_date(raw) == date(2026, 11, 5)


def test_month_first_option():
    assert parse_date("11/05/2026", month_first=True) == date(2026, 11, 5)


def test_money_indian_grouping():
    assert money(1234567.891) == "12,34,567.89"
    assert money(-999) == "-999.00"
