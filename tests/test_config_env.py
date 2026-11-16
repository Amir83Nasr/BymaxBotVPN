"""Env naming: prefixed TELEGRAM_* vars, legacy fallbacks, proxy defaults."""

from __future__ import annotations

import pytest

from vpnmeter.config import Config

_ENV_KEYS = (
    "TELEGRAM_BOT_TOKEN",
    "BOT_TOKEN",
    "TELEGRAM_ADMIN_IDS",
    "ADMIN_IDS",
    "TELEGRAM_PROXY_URL",
    "PROXY_URL",
    "TELEGRAM_SUPPORT_HANDLE",
    "SUPPORT_HANDLE",
    "TELEGRAM_STATE_PATH",
    "STATE_PATH",
    "SOROUSH_BOT_TOKEN",
    "SOROUSH_ADMIN_IDS",
    "SOROUSH_PROXY_URL",
    "SOROUSH_STATE_PATH",
    "PLATFORM",
    "METER_ENABLED",
    "DEV_DIR",
    "DATA_DIR",
    "DB_PATH",
)


@pytest.fixture
def env(monkeypatch, tmp_path):
    """Clean env and an empty cwd (so no repo `.env` leaks into the test)."""
    for key in _ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.chdir(tmp_path)
    return monkeypatch


def test_prefixed_telegram_vars_are_read(env):
    env.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    env.setenv("TELEGRAM_ADMIN_IDS", "1, 2")
    env.setenv("TELEGRAM_SUPPORT_HANDLE", "bymax_support")

    cfg = Config.from_env()

    assert cfg.telegram_bot_token == "123:abc"
    assert cfg.telegram_admin_ids == (1, 2)
    assert cfg.telegram_support_handle == "bymax_support"


def test_legacy_names_still_work(env):
    env.setenv("BOT_TOKEN", "123:legacy")
    env.setenv("ADMIN_IDS", "7")
    env.setenv("SUPPORT_HANDLE", "old_handle")
    env.setenv("STATE_PATH", "/tmp/old.state")

    cfg = Config.from_env()

    assert cfg.telegram_bot_token == "123:legacy"
    assert cfg.telegram_admin_ids == (7,)
    assert cfg.telegram_support_handle == "old_handle"
    assert cfg.telegram_state_path == "/tmp/old.state"


def test_prefixed_name_wins_over_legacy(env):
    env.setenv("TELEGRAM_BOT_TOKEN", "123:new")
    env.setenv("BOT_TOKEN", "123:old")
    env.setenv("TELEGRAM_ADMIN_IDS", "3")
    env.setenv("ADMIN_IDS", "9")
    env.setenv("TELEGRAM_PROXY_URL", "")
    env.setenv("PROXY_URL", "http://127.0.0.1:9940")

    cfg = Config.from_env()

    assert cfg.telegram_bot_token == "123:new"
    assert cfg.telegram_admin_ids == (3,)
    # An explicit empty TELEGRAM_PROXY_URL means "direct", no legacy fallback.
    assert cfg.telegram_proxy_url == ""


def test_proxy_defaults_and_legacy_fallback(env):
    env.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    env.setenv("TELEGRAM_ADMIN_IDS", "1")
    assert Config.from_env().telegram_proxy_url == "http://127.0.0.1:9940"

    env.setenv("PROXY_URL", "socks5://127.0.0.1:1080")
    assert Config.from_env().telegram_proxy_url == "socks5://127.0.0.1:1080"


def test_state_paths_default_under_data_dir(env):
    env.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    env.setenv("TELEGRAM_ADMIN_IDS", "1")
    env.setenv("DATA_DIR", "/var/lib/example")

    cfg = Config.from_env()

    assert cfg.telegram_state_path == "/var/lib/example/offset.state"
    assert cfg.soroush_state_path == "/var/lib/example/offset.soroush.state"


def test_missing_telegram_token_exits(env):
    env.setenv("TELEGRAM_ADMIN_IDS", "1")
    with pytest.raises(SystemExit, match="TELEGRAM_BOT_TOKEN"):
        Config.from_env()


def test_missing_telegram_admin_ids_exits(env):
    env.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    with pytest.raises(SystemExit, match="TELEGRAM_ADMIN_IDS"):
        Config.from_env()


# ─── PLATFORM SELECTION ──────────────────────────────────────────


def test_platform_all_is_default(env):
    env.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    env.setenv("TELEGRAM_ADMIN_IDS", "1")

    cfg = Config.from_env()

    assert cfg.platform == "all"
    assert cfg.platforms == frozenset({"telegram", "soroush"})


def test_telegram_platform_needs_no_soroush_token(env):
    env.setenv("PLATFORM", "telegram")
    env.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    env.setenv("TELEGRAM_ADMIN_IDS", "1")

    cfg = Config.from_env()

    assert cfg.platforms == frozenset({"telegram"})
    assert cfg.soroush_bot_token == ""


def test_soroush_platform_needs_no_telegram_token(env):
    env.setenv("PLATFORM", "soroush")
    env.setenv("SOROUSH_BOT_TOKEN", "456:def")
    env.setenv("SOROUSH_ADMIN_IDS", "2")

    cfg = Config.from_env()

    assert cfg.platforms == frozenset({"soroush"})
    assert cfg.telegram_bot_token == ""
    assert cfg.telegram_admin_ids == ()


def test_soroush_platform_requires_soroush_token_and_admins(env):
    env.setenv("PLATFORM", "soroush")
    env.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    env.setenv("TELEGRAM_ADMIN_IDS", "1")
    with pytest.raises(SystemExit, match="SOROUSH_BOT_TOKEN"):
        Config.from_env()
    env.setenv("SOROUSH_BOT_TOKEN", "456:def")
    with pytest.raises(SystemExit, match="SOROUSH_ADMIN_IDS"):
        Config.from_env()


def test_invalid_platform_exits(env):
    env.setenv("PLATFORM", "signal")
    with pytest.raises(SystemExit, match="PLATFORM"):
        Config.from_env()


def test_meter_enabled_flag(env):
    env.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    env.setenv("TELEGRAM_ADMIN_IDS", "1")
    assert Config.from_env().meter_enabled is True
    env.setenv("METER_ENABLED", "0")
    assert Config.from_env().meter_enabled is False
