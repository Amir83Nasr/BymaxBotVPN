"""Owner grouping for PiVPN profile names.

Many people have several WireGuard profiles, for example
`a.ayyouman-m1` and `a.ayyouman-m2`. The bot bills and reports these as one
owner account while leaving each profile as its own WireGuard peer.
"""

from __future__ import annotations

import re

_DEVICE_SUFFIX_RE = re.compile(
    r"(?i)(?:[._-](?:mob|mobile|m|lap|laptop|tab|tablet|pc|phone|iphone|android|d|o|c|vm|lab)[._-]?\d+)$"
)
_SEPARATORS_RE = re.compile(r"[._-]+")

_OWNER_ALIASES: dict[str, str] = {}


def owner_id_for_peer(name: str) -> str:
    """Infer a stable owner id from an existing PiVPN peer name."""
    base = _DEVICE_SUFFIX_RE.sub("", name)
    base = _SEPARATORS_RE.sub(".", base).strip(".")
    return normalize_owner_id(base or name)


def normalize_owner_id(owner_id: str) -> str:
    owner_id = _SEPARATORS_RE.sub(".", owner_id).strip(".")
    return _OWNER_ALIASES.get(owner_id, owner_id)
