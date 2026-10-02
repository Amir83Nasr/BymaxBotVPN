"""Ephemeral access links.

Telegram: `https://t.me/<bot>?start=<token>` where <token> is a 24-byte
URL-safe random string. The token is stored in SQLite (single-use, TTL'd).

Soroush: no documented deep-link-with-payload exists, so the invite text
gives `https://splus.ir/<bot>` plus an explicit `/start <token>` command
the user sends to the bot. The same token row works on either platform.

We do NOT encode the peer name in the token (that would be forgeable without
a secret). The token is an opaque reference into server-side state.
"""

from __future__ import annotations

import secrets

from .db import DB


def make_token() -> str:
    # 18 bytes -> 24 url-safe base64 chars, ~144 bits entropy.
    return secrets.token_urlsafe(18)


def build_link(bot_username: str, token: str) -> str:
    bot_username = bot_username.lstrip("@")
    return f"https://t.me/{bot_username}?start={token}"


def build_soroush_invite(bot_username: str, token: str) -> str:
    # ponytail: docs expose no splus.ir deep-link payload; if one appears
    # (e.g. ?start=), collapse this into build_link with a scheme switch.
    bot_username = bot_username.lstrip("@")
    return f"https://splus.ir/{bot_username}\n/start {token}"


def issue(db: DB, peer_name: str, ttl_hours: int) -> tuple[str, str]:
    """Return (token, full_link)."""
    token = make_token()
    db.create_ephemeral(token, peer_name, ttl_hours)
    return token, token  # caller builds the full link once bot username is known
