"""Time helpers. All billing periods are Jalali 'YYYY-MM' in Asia/Tehran.

We do NOT depend on zoneinfo having the tzdata package: if 'Iran' is missing,
we fall back to a fixed +03:30 offset (IRST is non-DST since 2022, so this is
correct indefinitely).

Jalali conversion is stdlib-only (ported from the well-tested jalaali-js
algorithm). No new dependency.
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


# Jalali conversion (integer arithmetic on day numbers; all inputs positive,
# so int(a / b) truncation matches the reference algorithm).
_JALALI_BREAKS = (
    -61, 9, 38, 199, 426, 686, 756, 818, 1111, 1181, 1210,
    1635, 2060, 2097, 2192, 2262, 2324, 2394, 2456, 3178,
)


def _div(a: int, b: int) -> int:
    return int(a / b)


def _mod(a: int, b: int) -> int:
    return a - int(a / b) * b


def _jal_cal(jy: int) -> tuple[int, int, int]:
    """(leap, gregorian year of Farvardin 1, March day of Farvardin 1)."""
    bl = len(_JALALI_BREAKS)
    gy = jy + 621
    leap_j = -14
    jp = _JALALI_BREAKS[0]
    jump = 0
    for i in range(1, bl):
        jm = _JALALI_BREAKS[i]
        jump = jm - jp
        if jy < jm:
            break
        leap_j += _div(jump, 33) * 8 + _div(_mod(jump, 33), 4)
        jp = jm
    n = jy - jp
    leap_j += _div(n, 33) * 8 + _div(_mod(n, 33) + 3, 4)
    if _mod(jump, 33) == 4 and jump - n == 4:
        leap_j += 1
    leap_g = _div(gy, 4) - _div((_div(gy, 100) + 1) * 3, 4) - 150
    march = 20 + leap_j - leap_g
    if jump - n < 6:
        n = n - jump + _div(jump + 4, 33) * 33
    leap = _mod(_mod(n + 1, 33) - 1, 4)
    if leap == -1:
        leap = 4
    return leap, gy, march


def _g2d(gy: int, gm: int, gd: int) -> int:
    d = (
        _div((gy + _div(gm - 8, 6) + 100100) * 1461, 4)
        + _div(153 * _mod(gm + 9, 12) + 2, 5)
        + gd
        - 34840408
    )
    return d - _div(_div(gy + 100100 + _div(gm - 8, 6), 100) * 3, 4) + 752


def _d2g(jdn: int) -> tuple[int, int, int]:
    j = 4 * jdn + 139361631
    j = j + _div(_div(4 * jdn + 183187720, 146097) * 3, 4) * 4 - 3908
    i = _div(_mod(j, 1461), 4) * 5 + 308
    gd = _div(_mod(i, 153), 5) + 1
    gm = _mod(_div(i, 153), 12) + 1
    gy = _div(j, 1461) - 100100 + _div(8 - gm, 6)
    return gy, gm, gd


def _j2d(jy: int, jm: int, jd: int) -> int:
    _, gy, march = _jal_cal(jy)
    return _g2d(gy, 3, march) + (jm - 1) * 31 - _div(jm, 7) * (jm - 7) + jd - 1


def _d2j(jdn: int) -> tuple[int, int, int]:
    gy, _gm, _gd = _d2g(jdn)
    jy = gy - 621
    leap, _, march = _jal_cal(jy)
    jdn1f = _g2d(gy, 3, march)
    k = jdn - jdn1f
    if k >= 0:
        if k <= 185:
            return jy, 1 + _div(k, 31), _mod(k, 31) + 1
        k -= 186
    else:
        jy -= 1
        k += 179
        if leap == 1:
            k += 1
    return jy, 7 + _div(k, 30), _mod(k, 30) + 1


def gregorian_to_jalali(gy: int, gm: int, gd: int) -> tuple[int, int, int]:
    """Gregorian (y, m, d) -> Jalali (y, m, d)."""
    return _d2j(_g2d(gy, gm, gd))


def jalali_to_gregorian(jy: int, jm: int, jd: int) -> tuple[int, int, int]:
    """Jalali (y, m, d) -> Gregorian (y, m, d)."""
    return _d2g(_j2d(jy, jm, jd))


def jalali_month_length(jy: int, jm: int) -> int:
    """Days in the given Jalali month (29, 30, or 31)."""
    ny, nm = (jy + 1, 1) if jm == 12 else (jy, jm + 1)
    return _j2d(ny, nm, 1) - _j2d(jy, jm, 1)


def period_for(ts: int) -> str:
    """Jalali 'YYYY-MM' for the given unix timestamp in Asia/Tehran."""
    dt = to_tehran(ts)
    jy, jm, _jd = gregorian_to_jalali(dt.year, dt.month, dt.day)
    return f"{jy:04d}-{jm:02d}"


def current_period() -> str:
    return period_for(now_ts())


def is_month_start(ts: int) -> bool:
    """True when the Tehran date is day 1 of its Jalali month."""
    dt = to_tehran(ts)
    _jy, _jm, jd = gregorian_to_jalali(dt.year, dt.month, dt.day)
    return jd == 1


def parse_period(p: str) -> tuple[int, int]:
    y, m = p.split("-")
    return int(y), int(m)


def period_bounds(period: str) -> tuple[int, int]:
    """(start_ts, end_ts) of the given Jalali 'YYYY-MM' in Tehran time (end exclusive)."""
    jy, jm = parse_period(period)
    gy, gm, gd = jalali_to_gregorian(jy, jm, 1)
    start_ts = int(datetime(gy, gm, gd, tzinfo=tehran_tz()).timestamp())
    ny, nm = (jy + 1, 1) if jm == 12 else (jy, jm + 1)
    egy, egm, egd = jalali_to_gregorian(ny, nm, 1)
    end_ts = int(datetime(egy, egm, egd, tzinfo=tehran_tz()).timestamp())
    return start_ts, end_ts


def previous_period(period: str) -> str:
    jy, jm = parse_period(period)
    if jm == 1:
        return f"{jy - 1:04d}-12"
    return f"{jy:04d}-{jm - 1:02d}"


_MONTHS = [
    "فروردین",
    "اردیبهشت",
    "خرداد",
    "تیر",
    "مرداد",
    "شهریور",
    "مهر",
    "آبان",
    "آذر",
    "دی",
    "بهمن",
    "اسفند",
]


def period_label_fa(period: str) -> str:
    """Jalali month label, e.g. 'مهر ۱۴۰۵'."""
    jy, jm = parse_period(period)
    return f"{_MONTHS[jm - 1]} {to_fa_digits(str(jy))}"


def month_name_fa(period: str) -> str:
    """Jalali month name only, e.g. 'مهر'."""
    _jy, jm = parse_period(period)
    return _MONTHS[jm - 1]


_FA_DIGITS = "۰۱۲۳۴۵۶۷۸۹"


def to_fa_digits(s: str) -> str:
    return "".join(_FA_DIGITS[int(c)] if c.isdigit() else c for c in s)


_ASCII_DIGITS = str.maketrans(
    "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"
)


def parse_int_fa(text: str) -> int | None:
    """Parse an admin-typed integer that may use Persian/Arabic digits.

    Accepts thousands separators (٬, comma, space) and an optional sign.
    Returns None when the text is not a whole number.
    """
    if not isinstance(text, str):
        return None
    s = text.strip().translate(_ASCII_DIGITS)
    for junk in ("٬", ",", " ", "\u200c", "\u200e", "\u200f", "\u202f"):
        s = s.replace(junk, "")
    if s.startswith("+"):
        s = s[1:]
    sign = -1 if s.startswith("-") else 1
    digits = s[1:] if sign < 0 else s
    if not (digits.isascii() and digits.isdigit()):
        return None
    return sign * int(digits)


def format_toman_fa(n: int) -> str:
    """Integer toman -> Persian digits grouped with the ٬ thousands separator."""
    grouped = f"{int(n):,}".replace(",", "٬")
    return to_fa_digits(grouped)


def day_label_fa(ts: int) -> str:
    """Jalali day-month label from a unix timestamp, e.g. '۵ مهر'."""
    dt = to_tehran(ts)
    _jy, jm, jd = gregorian_to_jalali(dt.year, dt.month, dt.day)
    return f"{to_fa_digits(str(jd))} {_MONTHS[jm - 1]}"


def format_gb_fa(n_bytes: int, *, decimals: int = 1) -> str:
    """Bytes -> Persian-digit GB string with fixed decimals, e.g. '۸.۴'."""
    gb = int(n_bytes) / (1024**3)
    return to_fa_digits(f"{gb:.{decimals}f}")


def usage_bar(fraction: float, width: int = 10) -> str:
    """Simple block progress bar, clamped to [0, 1]."""
    frac = max(0.0, min(1.0, fraction))
    filled = int(round(frac * width))
    return "█" * filled + "░" * (width - filled)


def format_bytes_fa(n: int) -> str:
    """Human bytes in Persian with 2 decimals. Uses binary (GiB/MiB) units."""
    n = int(n)
    units = [("گیگ", 1024**3), ("مگ", 1024**2), ("کیلو", 1024)]
    for label, size in units:
        if n >= size:
            v = n / size
            return f"{to_fa_digits(f'{v:.2f}')} {label}ابایت"
    return f"{to_fa_digits(str(n))} بایت"
