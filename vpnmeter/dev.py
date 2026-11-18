"""Dev server: real Telegram/Soroush transports, everything else mocked.

Run: `python -m vpnmeter dev` — same handlers as production, but Pivpn is
the in-memory FakePivpn seeded with demo peers/usage/payments and the DB
lives in a scratch dir (never the production DB), so nothing real is
touched: no `pivpn`/`wg` subprocess, no sudo, no `/var/lib/vpn-metering`.

Env still comes from `.env` (TELEGRAM_BOT_TOKEN, TELEGRAM_ADMIN_IDS,
TELEGRAM_PROXY_URL, SOROUSH_BOT_TOKEN, SOROUSH_ADMIN_IDS). SEED_USERS binds
the given raw ids to demo peers (1:1 account=config) so both platforms are
usable immediately without invite links:
`SEED_USERS=<raw_id>:dev.ali,<raw_id>:dev.sara` (soroush peers are stored
negative — see `_SOROUSH_PEERS`).

Demo dataset: accounts own one or more configurations. dev.ali has two
configurations so the Configurations section can be exercised end to end.

- dev.ali: capped (10G), partial payment, renamed label.
- dev.amir: unlimited, partial payment (soroush).
- dev.sara: capped (15G), partial payment (soroush).
- dev.mina: brand-new, zero usage.
- dev.omid: settled in full (due == 0), capped (30G).
- dev.reza: admin-blocked.
- dev.nima: over cap (20G), auto-blocked (cap), unpaid.
- dev.hadi: active, some usage.
- dev.tara: active, some usage.
- dev.aria: active, some usage.
"""

from __future__ import annotations

import logging
import os
import tempfile

from tests.fakes import FakePivpn

from . import timeutil
from .bot import Bot
from .config import Config
from .log import setup_logging

log = logging.getLogger(__name__)

_GB = 1024**3
_MB = 1024**2

# (peer, pubkey, ip, cur_rx, cur_tx, prev_rx, prev_tx)
_DEV_PEERS: tuple[tuple[str, str, str, int, int, int, int], ...] = (
    ("dev.ali", "K1", "10.164.29.10", int(2.5 * _GB), 1 * _GB, 3 * _GB, int(1.2 * _GB)),
    ("dev.ali-laptop", "K1b", "10.164.29.20", int(0.5 * _GB), 0, int(0.2 * _GB), 0),
    ("dev.amir", "K2", "10.164.29.11", int(2.5 * _GB), 1 * _GB, int(1.5 * _GB), int(0.5 * _GB)),
    ("dev.sara", "K3", "10.164.29.12", int(1.2 * _GB), int(0.4 * _GB), int(0.8 * _GB), int(0.2 * _GB)),
    ("dev.mina", "K4", "10.164.29.13", 0, 0, 0, 0),
    ("dev.omid", "K5", "10.164.29.14", 3 * _GB, 1 * _GB, 2 * _GB, 1 * _GB),
    ("dev.reza", "K6", "10.164.29.15", int(0.6 * _GB), int(0.2 * _GB), int(0.4 * _GB), int(0.1 * _GB)),
    ("dev.nima", "K7", "10.164.29.16", 18 * _GB, 6 * _GB, 10 * _GB, 4 * _GB),
    ("dev.hadi", "K8", "10.164.29.17", int(1.1 * _GB), int(0.3 * _GB), int(0.6 * _GB), int(0.2 * _GB)),
    ("dev.tara", "K9", "10.164.29.18", int(0.9 * _GB), int(0.2 * _GB), int(0.5 * _GB), int(0.1 * _GB)),
    ("dev.aria", "K10", "10.164.29.19", int(0.7 * _GB), int(0.2 * _GB), int(0.4 * _GB), int(0.1 * _GB)),
)

# peer -> cap GB (0 = unlimited, omitted = unlimited)
_DEV_CAPS: dict[str, int] = {
    "dev.ali": 10,
    "dev.ali-laptop": 5,
    "dev.sara": 15,
    "dev.omid": 30,
    "dev.nima": 20,
}

# (telegram_id, peer, display). Negative = soroush namespace.
_DEV_USERS: tuple[tuple[int, str, str], ...] = (
    (100, "dev.ali", "علی (تلگرام)"),
    (-200, "dev.amir", "امیر (سروش)"),
    (-201, "dev.sara", "سارا (سروش)"),
    (101, "dev.mina", "مینا (تازه‌وارد)"),
    (102, "dev.omid", "امید"),
    (103, "dev.reza", "رضا"),
    (104, "dev.nima", "نیما"),
    (105, "dev.hadi", "هادی"),
    (106, "dev.tara", "تارا"),
    (107, "dev.aria", "آریا"),
)

# Peers reached over soroush (stored negative). SEED_USERS raw ids for
# these peers are negated the same way the platform namespace does.
_SOROUSH_PEERS = frozenset({"dev.amir", "dev.sara"})


def make_dev_bot(cfg: Config) -> tuple[Bot, FakePivpn]:
    """Build a production-shaped Bot on fakes. Shared by `dev` and tests."""
    if not cfg.soroush_state_path:
        raise SystemExit("SOROUSH_STATE_PATH is required")
    # FakePivpn implements the mutating API safely, so let creation flows run
    # for real: a dry run would skip adding the peer and leave no config file.
    bot = Bot(cfg, dry_run_pivpn=False)
    fake = FakePivpn()
    bot.pivpn = fake
    bot.meter._pivpn = fake
    for name, pubkey, ip, _crx, _ctx, _prx, _ptx in _DEV_PEERS:
        fake.add_test_peer(name, pubkey, ip, cfg=f"Address = {ip}/32\n")
    bot._reload_peers()
    # Reused DEV_DIR (two dev processes sharing one DB): seed once.
    if bot.db.get_meta("dev_seeded") == "1":
        # Fixup: keep bound user display aligned with the single account name.
        for uid, peer_name, _display in _DEV_USERS:
            if bot.db.get_user(uid):
                bot.db.bind_user(uid, peer_name, peer_name, False)
        bot.db.bind_user(1, "dev.ali", "dev.ali", True)
        bot.db.bind_user(-300, "dev.amir", "dev.amir", True)
        for aid in cfg.telegram_admin_ids:
            if bot.db.get_user(int(aid)):
                bot.db.bind_user(int(aid), "dev.ali", "dev.ali", True)
        for said in cfg.soroush_admin_ids:
            if bot.db.get_user(-abs(int(said))):
                bot.db.bind_user(-abs(int(said)), "dev.amir", "dev.amir", True)
        return bot, fake
    bot.db.bind_user(1, "dev.ali", "dev.ali", True)
    bot.db.bind_user(-300, "dev.amir", "dev.amir", True)
    # Every configured admin gets a demo peer binding too, so the real admin
    # account can preview the user menu in dev mode.
    for aid in cfg.telegram_admin_ids:
        if not bot.db.get_user(int(aid)):
            bot.db.bind_user(int(aid), "dev.ali", "dev.ali", True)
    for said in cfg.soroush_admin_ids:
        if not bot.db.get_user(-abs(int(said))):
            bot.db.bind_user(-abs(int(said)), "dev.amir", "dev.amir", True)
    for uid, peer_name, display in _DEV_USERS:
        if not bot.db.get_user(uid):
            bot.db.bind_user(uid, peer_name, display, False)
    period = timeutil.current_period()
    prev = timeutil.previous_period(period)
    for name, _pk, _ip, crx, ctx, prx, ptx in _DEV_PEERS:
        if crx or ctx:
            bot.db.add_month_delta(name, period, crx, ctx)
        if prx or ptx:
            bot.db.add_month_delta(name, prev, prx, ptx)
        if crx or ctx:
            fake.set_counters(name, crx, ctx)
    for peer_name, cap in _DEV_CAPS.items():
        bot.db.set_cap(peer_name, period, cap)
    # Payment states: partial (ali/amir/sara), settled-in-full (omid),
    # none (nima owes, mina new, reza blocked, others active).
    bot.db.add_payment("dev.ali", period, 20_000, 2, 1, "dev partial")
    bot.db.add_payment("dev.amir", period, 10_000, 1, 1, "dev partial")
    bot.db.add_payment("dev.sara", period, 10_000, 1, 1, "dev partial")
    omid_rx, omid_tx = bot.db.lifetime_usage("dev.omid")
    omid_gb = (omid_rx + omid_tx + _GB - 1) // _GB
    bot.db.add_payment(
        "dev.omid", prev, omid_gb * cfg.price_per_gb_toman // 2, omid_gb // 2, 1, "dev settled"
    )
    bot.db.add_payment(
        "dev.omid",
        period,
        omid_gb * cfg.price_per_gb_toman - omid_gb * cfg.price_per_gb_toman // 2,
        omid_gb - omid_gb // 2,
        1,
        "dev settled",
    )
    # Block states: nima over cap (auto), reza by admin (manual).
    fake.disable("dev.nima")
    bot.db.set_peer_blocked("dev.nima", True, "cap")
    fake.disable("dev.reza")
    bot.db.set_peer_blocked("dev.reza", True, "admin")
    for chunk in os.environ.get("SEED_USERS", "").split(","):
        raw, _, peer_name = chunk.partition(":")
        raw, peer_name = raw.strip(), peer_name.strip()
        if not raw.isdigit() or not peer_name:
            continue
        uid = -int(raw) if peer_name in _SOROUSH_PEERS else int(raw)
        is_admin = uid in (1, -300) or abs(uid) in set(cfg.telegram_admin_ids) | set(
            cfg.soroush_admin_ids
        )
        bot.db.bind_user(uid, peer_name, f"dev {peer_name}", is_admin)
    bot.db.set_meta("dev_seeded", "1")
    return bot, fake


def run(cfg: Config) -> int:
    # DEV_DIR lets two dev processes (telegram + soroush) share one scratch
    # DB; without it every run gets a throwaway dir.
    d = os.environ.get("DEV_DIR") or tempfile.mkdtemp(prefix="bymax-dev-")
    os.makedirs(d, exist_ok=True)
    setup_logging(cfg.log_level, os.path.join(d, "errors.log"))
    cfg = Config(
        telegram_bot_token=cfg.telegram_bot_token,
        telegram_admin_ids=cfg.telegram_admin_ids,
        telegram_proxy_url=cfg.telegram_proxy_url,
        poll_timeout=cfg.poll_timeout,
        telegram_support_handle=cfg.telegram_support_handle,
        data_dir=d,
        db_path=os.path.join(d, "dev.db"),
        telegram_state_path=os.path.join(d, "offset.state"),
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
        platform=cfg.platform,
        meter_enabled=cfg.meter_enabled,
    )
    bot, _fake = make_dev_bot(cfg)
    log.info("event=dev-mode db=%s", d)
    bot.start()
    return 0
