"""Account naming helpers.

Each WireGuard peer/config is exactly one account (1:1). This module keeps a
small normalization helper for backward-compatible imports; it no longer groups
multiple device profiles into a shared owner.
"""

from __future__ import annotations


def owner_id_for_peer(name: str) -> str:
    """Compatibility alias: account id is the peer/config name itself."""
    return name


def normalize_owner_id(account_id: str) -> str:
    """Compatibility alias: keep the account id unchanged."""
    return account_id
