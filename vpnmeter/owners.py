"""Account grouping for PiVPN configuration names.

One account can own several WireGuard configurations, for example
``amir.mobile`` and ``amir.laptop``. The bot keeps each WireGuard peer as an
independent configuration (usage, cap, file) while grouping them under one
account identity for binding, notices, and account-level views.
"""

from __future__ import annotations

import re

_DEVICE_SUFFIX_RE = re.compile(
    r"(?i)(?:[._-](?:mob|mobile|m|lap|laptop|tab|tablet|pc|phone|iphone|android|"
    r"d|o|c|vm|lab)[._-]?\d*)$"
)
_SEPARATORS_RE = re.compile(r"[._-]+")

_OWNER_ALIASES: dict[str, str] = {}


def owner_id_for_peer(name: str) -> str:
    """Infer a stable account id from a PiVPN configuration name."""
    base = _DEVICE_SUFFIX_RE.sub("", name)
    base = _SEPARATORS_RE.sub(".", base).strip(".")
    return normalize_owner_id(base or name)


def normalize_owner_id(owner_id: str) -> str:
    """Normalize separators and apply the (optional) legacy alias map."""
    owner_id = _SEPARATORS_RE.sub(".", owner_id).strip(".")
    return _OWNER_ALIASES.get(owner_id, owner_id)
