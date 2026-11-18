"""Tests for user-facing number formatting helpers."""

from __future__ import annotations

from vpnmeter import timeutil

GIB = 1024**3


def test_format_gb_fa_keeps_tenths_instead_of_rounding_to_whole_gb():
    assert timeutil.format_gb_fa(int(3.5 * GIB)) == "۳.۵"
    assert timeutil.format_gb_fa(GIB // 2) == "۰.۵"
    assert timeutil.format_gb_fa(GIB) == "۱.۰"
    assert timeutil.format_gb_fa(0) == "۰.۰"
