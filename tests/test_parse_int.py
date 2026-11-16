"""Admin numeric input parsing: Persian/Arabic digits and separators."""

from __future__ import annotations

from vpnmeter import timeutil


def test_parse_ascii_and_persian_digits():
    assert timeutil.parse_int_fa("50") == 50
    assert timeutil.parse_int_fa("۵۰") == 50
    assert timeutil.parse_int_fa("٥٠") == 50  # Arabic-Indic
    assert timeutil.parse_int_fa(" ۵۰ ") == 50


def test_parse_separators_and_signs():
    assert timeutil.parse_int_fa("۱۲٬۰۰۰") == 12_000
    assert timeutil.parse_int_fa("12,000") == 12_000
    assert timeutil.parse_int_fa("1 200") == 1_200
    assert timeutil.parse_int_fa("+۵") == 5
    assert timeutil.parse_int_fa("-5") == -5


def test_parse_rejects_non_numbers():
    assert timeutil.parse_int_fa("") is None
    assert timeutil.parse_int_fa("abc") is None
    assert timeutil.parse_int_fa("۵۰ گیگ") is None
    assert timeutil.parse_int_fa("1.5") is None
    assert timeutil.parse_int_fa(None) is None
