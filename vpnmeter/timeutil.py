"""Time helpers. All billing periods are 'YYYY-MM' in Asia/Tehran.

We do NOT depend on zoneinfo having the tzdata package: if 'Iran' is missing,
we fall back to a fixed +03:30 offset (IRST is non-DST since 2022, so this is
correct indefinitely).
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, tzinfo

try:  # Python 3.9+
    from zoneinfo import ZoneInfo

    _TEHRAN: tzinfo | None = ZoneInfo("Asia/Tehran")
except Exception:  # pragma: no cover - fallback only
    _TEHRAN = None


class _FixedOffset(tzinfo):
    _OFF = timedelta(hours=3, minutes=30)

    def utcoffset(self, dt):  # noqa: D401
        return self._OFF

    def tzname(self, dt):  # noqa: D401
        return "+0330"

    def dst(self, dt):  # noqa: D401
        return timedelta(0)


def tehran_tz() -> tzinfo:
    return _TEHRAN if _TEHRAN is not None else _FixedOffset()


def now_ts() -> int:
    return int(time.time())


def to_tehran(ts: int) -> datetime:
    return datetime.fromtimestamp(ts, tz=tehran_tz())


def period_for(ts: int) -> str:
    """'YYYY-MM' for the given unix timestamp in Asia/Tehran."""
    dt = to_tehran(ts)
    return f"{dt.year:04d}-{dt.month:02d}"


def current_period() -> str:
    return period_for(now_ts())


def parse_period(p: str) -> tuple[int, int]:
    y, m = p.split("-")
    return int(y), int(m)


def period_bounds(period: str) -> tuple[int, int]:
    """(start_ts, end_ts) of the given 'YYYY-MM' in Tehran time (end exclusive)."""
    y, m = parse_period(period)
    start_dt = datetime(y, m, 1, tzinfo=tehran_tz())
    start_ts = int(start_dt.timestamp())
    if m == 12:
        end_dt = datetime(y + 1, 1, 1, tzinfo=tehran_tz())
    else:
        end_dt = datetime(y, m + 1, 1, tzinfo=tehran_tz())
    end_ts = int(end_dt.timestamp())
    return start_ts, end_ts


def previous_period(period: str) -> str:
    y, m = parse_period(period)
    if m == 1:
        return f"{y - 1:04d}-12"
    return f"{y:04d}-{m - 1:02d}"


def period_label_fa(period: str) -> str:
    """Persian (Gregorian) month label, e.g. 'ژوئیه ۲۰۲۶'.

    Uses Persian digits and Iranian month names (Gregorian, not Jalali, because
    the billing cycle is anchored to the Gregorian month for simplicity).
    """
    y, m = parse_period(period)
    names = [
        "ژانویه",
        "فوریه",
        "مارس",
        "آوریل",
        "مه",
        "ژوئن",
        "ژوئیه",
        "اوت",
        "سپتامبر",
        "اکتبر",
        "نوامبر",
        "دسامبر",
    ]
    return f"{names[m - 1]} {to_fa_digits(str(y))}"


_FA_DIGITS = "۰۱۲۳۴۵۶۷۸۹"


def to_fa_digits(s: str) -> str:
    return "".join(_FA_DIGITS[int(c)] if c.isdigit() else c for c in s)


def format_bytes_fa(n: int) -> str:
    """Human bytes in Persian with 2 decimals. Uses binary (GiB/MiB) units."""
    n = int(n)
    units = [("گیگ", 1024**3), ("مگ", 1024**2), ("کیلو", 1024)]
    for label, size in units:
        if n >= size:
            v = n / size
            return f"{to_fa_digits(f'{v:.2f}')} {label}ابایت"
    return f"{to_fa_digits(str(n))} بایت"
