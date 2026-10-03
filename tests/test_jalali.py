"""Jalali time helpers: conversion vectors, period edges, labels (offline)."""

from __future__ import annotations

from vpnmeter import timeutil


def test_known_gregorian_to_jalali():
    assert timeutil.gregorian_to_jalali(2024, 3, 20) == (1403, 1, 1)
    assert timeutil.gregorian_to_jalali(2025, 3, 21) == (1404, 1, 1)
    assert timeutil.gregorian_to_jalali(2026, 3, 21) == (1405, 1, 1)
    assert timeutil.gregorian_to_jalali(2026, 9, 23) == (1405, 7, 1)
    assert timeutil.gregorian_to_jalali(2026, 10, 2) == (1405, 7, 10)


def test_roundtrip_both_ways():
    for g in [(2023, 3, 21), (2024, 3, 19), (2025, 3, 20), (2026, 10, 2)]:
        assert timeutil.jalali_to_gregorian(*timeutil.gregorian_to_jalali(*g)) == g
    for j in [(1405, 7, 10), (1405, 6, 31), (1403, 12, 30), (1405, 12, 29)]:
        assert timeutil.gregorian_to_jalali(*timeutil.jalali_to_gregorian(*j)) == j


def test_month_lengths():
    assert timeutil.jalali_month_length(1405, 6) == 31
    assert timeutil.jalali_month_length(1405, 7) == 30
    assert timeutil.jalali_month_length(1403, 12) == 30  # leap Esfand
    assert timeutil.jalali_month_length(1404, 12) == 29


def test_period_edges_use_jalali_month():
    # 1405-07-01 00:00 Tehran == 2026-09-23 00:00+0330; one second before is Shahrivar.
    start, end = timeutil.period_bounds("1405-07")
    assert timeutil.period_for(start) == "1405-07"
    assert timeutil.period_for(start - 1) == "1405-06"
    assert timeutil.period_for(end) == "1405-08"
    assert timeutil.period_for(end - 1) == "1405-07"
    assert timeutil.previous_period("1405-07") == "1405-06"
    assert timeutil.previous_period("1405-01") == "1404-12"


def test_period_label_is_jalali():
    assert timeutil.period_label_fa("1405-07") == "مهر ۱۴۰۵"
    assert timeutil.period_label_fa("1405-01") == "فروردین ۱۴۰۵"
    assert timeutil.period_label_fa("1404-12") == "اسفند ۱۴۰۴"
