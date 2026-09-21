"""Typed configuration loaded from environment with safe defaults.

No file is ever read with elevated privileges
everything the bot needs comes
from the process environment (set by the systemd unit / EnvironmentFile).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any


def _env(name: str, default: str) -> str:
    val = os.environ.get(name)
    return val if val is not None and val != "" else default


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise SystemExit(f"invalid int for {name}: {raw!r}") from exc


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise SystemExit(f"invalid float for {name}: {raw!r}") from exc


@dataclass(frozen=True)
class Config:
    # Telegram
    bot_token: str
    admin_ids: tuple[int, ...]
    # Optional HTTP proxy. Empty => direct.
    proxy_url: str
    # Telegram long-polling
    poll_timeout: int
    support_handle: str  # admin Telegram handle shown in the support button

    # Paths
    data_dir: str
    db_path: str
    state_path: str  # getUpdates offset persistence

    # pivpn / wg
    pivpn_bin: str
    wg_bin: str
    configs_dir: str  # where client .conf files live

    # Billing
    price_per_gb_toman: int  # integer toman per GiB
    billing_day: int  # day-of-month when the cycle rolls (1..28)
    enforce_pay_before_use: bool  # block users who owe for the finished month
    block_exempt_owner_prefixes: tuple[str, ...]
    cap_default_gb: int  # 0 means "no cap"

    # Metering
    meter_interval_sec: int

    # Ephemeral link
    ephemeral_ttl_hours: int

    # Maintenance
    log_level: str

    # Branding (Bymax logo sent on /start; empty disables photo)
    brand_logo_path: str = ""

    @classmethod
    def from_env(cls) -> Config:
        token = _env("BOT_TOKEN", "")
        if not token:
            raise SystemExit("BOT_TOKEN is required")

        admin_raw = _env("ADMIN_IDS", "")
        admins: tuple[int, ...] = tuple(
            int(x.strip()) for x in admin_raw.split(",") if x.strip().isdigit()
        )
        if not admins:
            raise SystemExit("ADMIN_IDS must contain at least one numeric telegram id")

        data_dir = _env("DATA_DIR", "/var/lib/vpn-metering")
        return cls(
            bot_token=token,
            admin_ids=admins,
            proxy_url=_env("PROXY_URL", "http://127.0.0.1:9940"),
            poll_timeout=_env_int("POLL_TIMEOUT", 50),
            support_handle=_env("SUPPORT_HANDLE", ""),
            data_dir=data_dir,
            db_path=_env("DB_PATH", os.path.join(data_dir, "vpn_metering.db")),
            state_path=_env("STATE_PATH", os.path.join(data_dir, "offset.state")),
            pivpn_bin=_env("PIVPN_BIN", "/usr/local/bin/pivpn"),
            wg_bin=_env("WG_BIN", "/usr/bin/wg"),
            configs_dir=_env("CONFIGS_DIR", ""),
            price_per_gb_toman=_env_int("PRICE_PER_GB_TOMAN", 10_000),
            billing_day=max(1, min(28, _env_int("BILLING_DAY", 1))),
            enforce_pay_before_use=_env("ENFORCE_PAY_BEFORE_USE", "0") == "1",
            block_exempt_owner_prefixes=tuple(
                x.strip()
                for x in _env(
                    "BLOCK_EXEMPT_OWNER_PREFIXES",
                    "",
                ).split(",")
                if x.strip()
            ),
            cap_default_gb=_env_int("CAP_DEFAULT_GB", 0),
            meter_interval_sec=_env_int("METER_INTERVAL_SEC", 60),
            ephemeral_ttl_hours=_env_int("EPHEMERAL_TTL_HOURS", 168),
            brand_logo_path=_env("BRAND_LOGO_PATH", "public/images/logo.png"),
            log_level=_env("LOG_LEVEL", "INFO").upper(),
        )


def _env_json(name: str, default: Any) -> Any:
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default
