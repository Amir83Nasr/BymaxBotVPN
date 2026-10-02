"""Dev server: real Telegram/Soroush transports, everything else mocked.

Run: `python -m vpnmeter dev` — same handlers as production, but Pivpn is
the in-memory FakePivpn seeded with demo peers/usage/payments and the DB
lives in a scratch dir (never the production DB), so nothing real is
touched: no `pivpn`/`wg` subprocess, no sudo, no `/var/lib/vpn-metering`.

Env still comes from `.env` (BOT_TOKEN, SOROUSH_BOT_TOKEN, *_ADMIN_IDS,
PROXY_URL). SEED_USERS binds the given raw ids to the demo owners so both
platforms are usable immediately without invite links:
`SEED_USERS=<raw_id>:dev.alice,<raw_id>:dev.bob` (soroush ids separate).
"""

from __future__ import annotations

import logging
import os
import tempfile

from tests.fakes import FakePivpn

from . import timeutil
from .bot import Bot
from .config import Config

log = logging.getLogger(__name__)


def make_dev_bot(cfg: Config) -> tuple[Bot, FakePivpn]:
    """Build a production-shaped Bot on fakes. Shared by `dev` and tests."""
    if not cfg.soroush_state_path:
        raise SystemExit("SOROUSH_STATE_PATH is required")
    bot = Bot(cfg, dry_run_pivpn=True)
    fake = FakePivpn()
    bot.pivpn = fake
    bot.meter._pivpn = fake
    fake.add_test_peer(
        "dev-alice-m1", "K1", "10.164.29.10", cfg="Address = 10.164.29.10/32\n"
    )
    fake.add_test_peer(
        "dev-alice-m2", "K2", "10.164.29.11", cfg="Address = 10.164.29.11/32\n"
    )
    fake.add_test_peer(
        "dev-bob-m1", "K3", "10.164.29.12", cfg="Address = 10.164.29.12/32\n"
    )
    bot._reload_peers()
    bot.db.bind_user(1, "dev.alice", "ادمین (تلگرام)", True)
    bot.db.bind_user(-300, "dev.bob", "ادمین (سروش)", True)
    # Every configured admin gets a demo owner binding too, so the real
    # admin account can preview the user menu (toggle button in admin
    # menu) instead of being stuck on the admin menu in dev mode.
    for aid in cfg.admin_ids:
        if not bot.db.get_user(int(aid)):
            bot.db.bind_user(int(aid), "dev.alice", "ادمین (تلگرام)", True)
    for said in cfg.soroush_admin_ids:
        if not bot.db.get_user(-abs(int(said))):
            bot.db.bind_user(-abs(int(said)), "dev.bob", "ادمین (سروش)", True)
    period = timeutil.current_period()
    bot.db.add_month_delta("dev-alice-m1", period, int(2.5 * 1024**3), int(1024**3))
    bot.db.add_month_delta("dev-bob-m1", period, int(2.5 * 1024**3), int(1024**3))
    bot.db.set_owner_cap("dev.alice", period, 10)
    bot.db.add_payment("dev-bob-m1", period, 10_000, 1, 1, "dev partial")
    fake.set_counters("dev-alice-m1", int(2.5 * 1024**3), int(1024**3))
    fake.set_counters("dev-bob-m1", int(2.5 * 1024**3), int(1024**3))
    for chunk in os.environ.get("SEED_USERS", "").split(","):
        raw, _, owner = chunk.partition(":")
        raw, owner = raw.strip(), owner.strip()
        if not raw.isdigit() or not owner:
            continue
        uid = -int(raw) if owner == "dev.bob" else int(raw)
        is_admin = uid in (1, -300) or abs(uid) in set(cfg.admin_ids) | set(
            cfg.soroush_admin_ids
        )
        bot.db.bind_user(uid, owner, f"dev {owner}", is_admin)
    return bot, fake


def run(cfg: Config) -> int:
    d = tempfile.mkdtemp(prefix="bymax-dev-")
    cfg = Config(
        bot_token=cfg.bot_token,
        admin_ids=cfg.admin_ids,
        proxy_url=cfg.proxy_url,
        poll_timeout=cfg.poll_timeout,
        support_handle=cfg.support_handle,
        data_dir=d,
        db_path=os.path.join(d, "dev.db"),
        state_path=os.path.join(d, "offset.state"),
        soroush_state_path=os.path.join(d, "offset.soroush.state"),
        pivpn_bin=cfg.pivpn_bin,
        wg_bin=cfg.wg_bin,
        configs_dir=cfg.configs_dir,
        price_per_gb_toman=cfg.price_per_gb_toman,
        billing_day=cfg.billing_day,
        enforce_pay_before_use=cfg.enforce_pay_before_use,
        block_exempt_owner_prefixes=cfg.block_exempt_owner_prefixes,
        cap_default_gb=cfg.cap_default_gb,
        meter_interval_sec=cfg.meter_interval_sec,
        ephemeral_ttl_hours=cfg.ephemeral_ttl_hours,
        brand_logo_path=cfg.brand_logo_path,
        log_level=cfg.log_level,
        soroush_bot_token=cfg.soroush_bot_token,
        soroush_admin_ids=cfg.soroush_admin_ids,
        soroush_proxy_url=cfg.soroush_proxy_url,
    )
    bot, _fake = make_dev_bot(cfg)
    log.info("dev mode: mock pivpn, scratch db at %s", d)
    bot.start()
    return 0
