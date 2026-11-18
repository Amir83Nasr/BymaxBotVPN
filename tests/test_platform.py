"""Platform selection in the runtime: one process, or one process per platform."""

from __future__ import annotations

import os
import tempfile

import pytest

from vpnmeter.__main__ import _parse_args
from vpnmeter.bot import Bot
from vpnmeter.config import Config
from vpnmeter.tg import Soroush, TelegramError


def _cfg(**overrides) -> Config:
    d = tempfile.mkdtemp(prefix="bymax-platform-test-")
    kw: dict = dict(
        telegram_bot_token="123:abc",
        telegram_admin_ids=(1,),
        telegram_proxy_url="",
        poll_timeout=1,
        telegram_support_handle="support",
        data_dir=d,
        db_path=os.path.join(d, "test.db"),
        telegram_state_path=os.path.join(d, "offset.tg"),
        pivpn_bin="/bin/true",
        wg_bin="/bin/true",
        configs_dir=d,
        price_per_gb_toman=10_000,
        billing_day=1,
        enforce_pay_before_use=False,
        block_exempt_owner_prefixes=(),
        cap_default_gb=0,
        meter_interval_sec=1,
        ephemeral_ttl_hours=168,
        log_level="DEBUG",
        soroush_bot_token="456:def",
        soroush_admin_ids=(2,),
        soroush_proxy_url="",
        soroush_state_path=os.path.join(d, "offset.so"),
    )
    kw.update(overrides)
    return Config(**kw)


def test_both_platforms_build_both_transports():
    bot = Bot(_cfg())
    try:
        assert isinstance(bot.soroush, Soroush)
        assert bot.tg is not bot.soroush
        assert bot._platforms == frozenset({"telegram", "soroush"})
        assert bot._sender_for(5) is bot.tg
        assert bot._sender_for(-5) is bot.soroush
    finally:
        bot.db.close()


def test_telegram_only_never_builds_soroush():
    bot = Bot(_cfg(platform="telegram"))
    try:
        assert bot.soroush is None
        assert bot._platforms == frozenset({"telegram"})
        assert bot._sender_for(5) is bot.tg
        assert bot._sender_for(-5) is None
        assert bot._notify(-5, "salam") is False
    finally:
        bot.db.close()


def test_soroush_only_never_builds_telegram():
    bot = Bot(
        _cfg(platform="soroush", telegram_bot_token="", telegram_admin_ids=())
    )
    try:
        assert isinstance(bot.soroush, Soroush)
        assert bot.tg is bot.soroush
        assert bot._platforms == frozenset({"soroush"})
        assert bot._sender_for(-5) is bot.soroush
        assert bot._sender_for(5) is None
        assert bot._notify(5, "salam") is False
    finally:
        bot.db.close()


def test_no_usable_platform_exits():
    with pytest.raises(SystemExit, match="no platform to run"):
        Bot(_cfg(platform="telegram", telegram_bot_token="", soroush_bot_token=""))


def test_dev_seeding_is_idempotent_for_shared_dev_dir():
    """Two split dev processes use one DEV_DIR DB without double-seeding."""
    from vpnmeter.dev import make_dev_bot

    d = tempfile.mkdtemp(prefix="bymax-dev-share-")
    cfg = _cfg(
        data_dir=d,
        db_path=os.path.join(d, "dev.db"),
        telegram_state_path=os.path.join(d, "offset.tg"),
        soroush_state_path=os.path.join(d, "offset.so"),
    )
    first, _ = make_dev_bot(cfg)
    usage = first.db.lifetime_usage("dev.ali")
    first.db.close()

    second, _ = make_dev_bot(cfg)
    try:
        assert second.db.get_meta("dev_seeded") == "1"
        assert second.db.lifetime_usage("dev.ali") == usage
    finally:
        second.db.close()


def test_cli_platform_flags():
    args = _parse_args(["--platform", "soroush", "--no-meter"])
    assert args.command == "run"
    assert args.platform == "soroush"
    assert args.no_meter is True

    args = _parse_args(["dev", "--platform", "telegram"])
    assert args.command == "dev"
    assert args.platform == "telegram"


def _stub_start(bot, monkeypatch):
    """Skip network + DB/file work; record which poll loops start()."""
    for transport in (bot.soroush, bot.tg if bot.soroush is not bot.tg else None):
        if transport is not None:
            transport.me = lambda: {"username": "fake"}
            transport.set_my_commands = lambda _cmds: None
    calls: list[str] = []
    monkeypatch.setattr(bot, "_poll_loop", calls.append)
    monkeypatch.setattr(bot, "_reload_peers", lambda: None)
    return calls


def test_start_polls_telegram_only(monkeypatch):
    bot = Bot(_cfg(platform="telegram", meter_enabled=False))
    try:
        calls = _stub_start(bot, monkeypatch)
        bot.start()
        assert calls == ["telegram"]
    finally:
        bot.db.close()


def test_start_polls_soroush_only(monkeypatch):
    bot = Bot(_cfg(platform="soroush", telegram_bot_token="", meter_enabled=False))
    try:
        calls = _stub_start(bot, monkeypatch)
        bot.start()
        assert calls == ["soroush"]
    finally:
        bot.db.close()


def test_start_survives_transient_getme_error(monkeypatch):
    """A 502 at boot is an outage, not a reason to kill a single-platform bot."""
    bot = Bot(_cfg(platform="soroush", telegram_bot_token="", meter_enabled=False))
    try:
        calls = _stub_start(bot, monkeypatch)

        def down():
            raise TelegramError("api error: Bad Gateway (502)", status_code=502)

        bot.soroush.me = down
        bot.start()
        assert calls == ["soroush"]
    finally:
        bot.db.close()


def test_start_still_fails_on_bad_token(monkeypatch):
    bot = Bot(_cfg(platform="soroush", telegram_bot_token="", meter_enabled=False))
    try:
        _stub_start(bot, monkeypatch)

        def unauthorized():
            raise TelegramError("api error: Not Found (404)", status_code=404)

        bot.soroush.me = unauthorized
        with pytest.raises(TelegramError, match="Not Found"):
            bot.start()
    finally:
        bot.db.close()
