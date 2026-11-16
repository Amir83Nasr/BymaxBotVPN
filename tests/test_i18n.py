"""Guard Persian copy against missing ZWNJ (نیم‌فاصله)."""

from __future__ import annotations

import re

import pytest

from vpnmeter import i18n

# Words that legitimately contain a plain "ها" ending (no ZWNJ).
_PLAIN_HAA = {"تنها", "رها", "بها", "گیاه"}

# Attached "ها"/"های" plural, e.g. "درخواستها" instead of "درخواست‌ها".
_BAD_PLURAL = re.compile(r"(?<![\u200c])([\u0600-\u06FF]+)(ها|های)$")

# Verb forms where the "می"/"نمی" prefix must carry a ZWNJ, e.g. "میشود".
_BAD_MI = re.compile(
    r"(?<![\u200c\u0600-\u06FF])ن?می"
    r"(شود|شوند|کند|کنند|کنید|شد|شدند|آید|آیند|دهد|دهند|گیرد|گیرند|بیند|"
    r"رود|روند|خورد|خواهد|توان|تواند|گردد|یابد|ماند|زد|زنید|نماید|پردازد|"
    r"رسد|افتد|سازد|سازند|فرستد|برد)"
)

# Compounds that must be written with ZWNJ or a space.
_BAD_COMPOUNDS = (
    "صورتحساب",
    "بهروز",
    "همینجا",
    "تازهوارد",
    "موردنظر",
    "هنگامیکه",
    "بهعنوان",
    "بهموقع",
)


def _issues(text: str) -> list[str]:
    problems = []
    for match in _BAD_PLURAL.finditer(text):
        word = match.group(0)
        if word not in _PLAIN_HAA:
            problems.append(f"«{word}» باید با نیم‌فاصله نوشته شود")
    for match in _BAD_MI.finditer(text):
        problems.append(f"«{match.group(0)}» باید با نیم‌فاصله نوشته شود")
    for word in _BAD_COMPOUNDS:
        if word in text:
            problems.append(f"«{word}» باید با نیم‌فاصله/فاصله نوشته شود")
    return problems


@pytest.mark.parametrize("key", sorted(i18n.STR))
def test_string_uses_zwnj(key: str) -> None:
    problems = _issues(i18n.STR[key])
    assert not problems, f"{key}: " + "؛ ".join(problems)
