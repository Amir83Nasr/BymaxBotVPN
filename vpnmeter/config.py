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

# Values accepted by PLATFORM: "all" runs both transports in one process.
_PLATFORMS = ("all", "telegram", "soroush")


def _load_dotenv() -> None:
    # ponytail: minimal KEY=VALUE loader (no quotes nesting/multiline);
    # upgrade to python-dotenv only if .env syntax outgrows this.
    import pathlib

    path = pathlib.Path(".env")
    if not path.is_file():
        return
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        if s.startswith("export "):
            s = s[len("export ") :].strip()
        key, _, val = s.partition("=")
        key = key.strip()
        val = val.strip().strip("'\"")
        if key and key not in os.environ:
            os.environ[key] = val


def _env(name: str, default: str) -> str:
    val = os.environ.get(name)
    return val if val is not None and val != "" else default


def _env_alias(name: str, legacy: str, default: str = "") -> str:
    """Read the platform-prefixed `name`, falling back to the old `legacy` one.

    The prefixed name always wins; an empty value counts as unset (same
    rule as `_env`). Kept so existing deployments with the old, unprefixed
    Telegram variables keep working without edits.
    """
    return _env(name, _env(legacy, default))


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
    # Telegram (primary platform)
    telegram_bot_token: str
    telegram_admin_ids: tuple[int, ...]
    # Optional HTTP proxy. Empty => direct.
    telegram_proxy_url: str
    # Telegram long-polling (shared with Soroush)
    poll_timeout: int
    telegram_support_handle: str  # admin Telegram handle shown in the support button
    # Paths
    data_dir: str
    db_path: str
    telegram_state_path: str  # getUpdates offset persistence (Telegram)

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

    # Soroush Plus (optional second platform; empty token disables it).
    # Soroush user ids live in the same `users` table under negative
    # namespace (see bot/core.py `_uid`); admin ids below are raw Soroush
    # numeric ids (positive, as BotFather reports them).
    soroush_bot_token: str = ""
    soroush_admin_ids: tuple[int, ...] = ()
    soroush_proxy_url: str = ""
    soroush_state_path: str = ""

    # Which platform(s) this process serves. "all" = one process with two
    # poll threads; "telegram"/"soroush" = a single-platform process, where
    # the other transport is never built (so its token is not required).
    platform: str = "all"
    # Run the wg sampling + billing thread in this process. When platforms
    # run as two services, exactly one of them must keep this on.
    meter_enabled: bool = True

    @property
    def platforms(self) -> frozenset[str]:
        if self.platform == "all":
            return frozenset({"telegram", "soroush"})
        return frozenset({self.platform})

    @classmethod
    def from_env(cls) -> Config:
        _load_dotenv()
        platform = _env("PLATFORM", "all").strip().lower()
        if platform not in _PLATFORMS:
            raise SystemExit(
                f"PLATFORM must be one of {', '.join(_PLATFORMS)}: {platform!r}"
            )
        token = _env_alias("TELEGRAM_BOT_TOKEN", "BOT_TOKEN")
        admin_raw = _env_alias("TELEGRAM_ADMIN_IDS", "ADMIN_IDS")
        soroush_token = _env("SOROUSH_BOT_TOKEN", "")
        admins: tuple[int, ...] = tuple(
            int(x.strip()) for x in admin_raw.split(",") if x.strip().isdigit()
        )
        if platform in ("all", "telegram"):
            if not token:
                raise SystemExit(
                    "TELEGRAM_BOT_TOKEN is required (legacy alias: BOT_TOKEN)"
                )
            if not admins:
                raise SystemExit(
                    "TELEGRAM_ADMIN_IDS must contain at least one numeric telegram id"
                    " (legacy alias: ADMIN_IDS)"
                )
        if platform == "soroush" and not soroush_token:
            raise SystemExit("SOROUSH_BOT_TOKEN is required when PLATFORM=soroush")

        data_dir = _env("DATA_DIR", "/var/lib/vpn-metering")
        soroush_admin_raw = _env("SOROUSH_ADMIN_IDS", "")
        soroush_admins: tuple[int, ...] = tuple(
            int(x.strip())
            for x in soroush_admin_raw.split(",")
            if x.strip().isdigit()
        )
        if platform == "soroush" and not soroush_admins:
            raise SystemExit("SOROUSH_ADMIN_IDS is required when PLATFORM=soroush")
        return cls(
            telegram_bot_token=token,
            telegram_admin_ids=admins,
            # Empty is meaningful here: it means "no proxy, direct connection".
            telegram_proxy_url=os.environ.get(
                "TELEGRAM_PROXY_URL",
                os.environ.get("PROXY_URL", "http://127.0.0.1:9940"),
            ),
            poll_timeout=_env_int("POLL_TIMEOUT", 50),
            telegram_support_handle=_env_alias(
                "TELEGRAM_SUPPORT_HANDLE", "SUPPORT_HANDLE"
            ),
            soroush_bot_token=soroush_token,
            soroush_admin_ids=soroush_admins,
            soroush_proxy_url=_env("SOROUSH_PROXY_URL", ""),
            soroush_state_path=_env(
                "SOROUSH_STATE_PATH", os.path.join(data_dir, "offset.soroush.state")
            ),
            data_dir=data_dir,
            db_path=_env("DB_PATH", os.path.join(data_dir, "vpn_metering.db")),
            telegram_state_path=_env_alias(
                "TELEGRAM_STATE_PATH",
                "STATE_PATH",
                os.path.join(data_dir, "offset.state"),
            ),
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
            platform=platform,
            meter_enabled=_env("METER_ENABLED", "1") == "1",
        )


def _env_json(name: str, default: Any) -> Any:
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default
