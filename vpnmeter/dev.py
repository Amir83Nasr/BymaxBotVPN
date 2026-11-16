"""Dev server: real Telegram/Soroush transports, everything else mocked.

Run: `python -m vpnmeter dev` — same handlers as production, but Pivpn is
the in-memory FakePivpn seeded with demo peers/usage/payments and the DB
lives in a scratch dir (never the production DB), so nothing real is
touched: no `pivpn`/`wg` subprocess, no sudo, no `/var/lib/vpn-metering`.

Env still comes from `.env` (TELEGRAM_BOT_TOKEN, TELEGRAM_ADMIN_IDS,
TELEGRAM_PROXY_URL, SOROUSH_BOT_TOKEN, SOROUSH_ADMIN_IDS). SEED_USERS binds
the given raw ids to the demo owners so both platforms are usable
immediately without invite links:
`SEED_USERS=<raw_id>:dev.alice,<raw_id>:dev.sara` (soroush owners are
stored negative — see `_SOROUSH_OWNERS`).

Demo dataset (covers every UI path):

- dev.alice: 3 profiles, high usage, capped (10G), partial payment,
  renamed profile label, two months of history.
- dev.bob: single profile (soroush + telegram), unlimited, partial payment.
- dev.karim: heavy user over cap (20G), auto-blocked (cap), unpaid.
- dev.mina: brand-new user, zero usage (empty history / zero status).
- dev.omid: settled in full (due == 0), capped (30G), two months history.
- dev.sara: 2 profiles on soroush, capped (15G), partial payment.
- dev.reza: admin-blocked single profile.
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
    ("dev-alice-m1", "K1", "10.164.29.10", int(2.5 * _GB), 1 * _GB, 3 * _GB, int(1.2 * _GB)),
    ("dev-alice-m2", "K2", "10.164.29.11", int(0.8 * _GB), int(0.2 * _GB), 1 * _GB, int(0.4 * _GB)),
    ("dev-alice-lap1", "K4", "10.164.29.13", int(0.15 * _GB), int(0.05 * _GB), int(0.3 * _GB), int(0.1 * _GB)),
    ("dev-bob-m1", "K3", "10.164.29.12", int(2.5 * _GB), 1 * _GB, int(1.5 * _GB), int(0.5 * _GB)),
    ("dev-karim-m1", "K5", "10.164.29.14", 18 * _GB, 6 * _GB, 10 * _GB, 4 * _GB),
    ("dev-karim-m2", "K6", "10.164.29.15", 4 * _GB, 1 * _GB, 2 * _GB, 1 * _GB),
    ("dev-mina-m1", "K7", "10.164.29.16", 0, 0, 0, 0),
    ("dev-omid-m1", "K8", "10.164.29.17", 3 * _GB, 1 * _GB, 2 * _GB, 1 * _GB),
    ("dev-sara-m1", "K9", "10.164.29.18", int(1.2 * _GB), int(0.4 * _GB), int(0.8 * _GB), int(0.2 * _GB)),
    ("dev-sara-mob1", "K10", "10.164.29.19", int(0.5 * _GB), int(0.2 * _GB), int(0.3 * _GB), int(0.1 * _GB)),
    ("dev-reza-m1", "K11", "10.164.29.20", int(0.6 * _GB), int(0.2 * _GB), int(0.4 * _GB), int(0.1 * _GB)),
)

# owner -> cap GB (0 = unlimited, omitted = unlimited)
_DEV_CAPS: dict[str, int] = {
    "dev.alice": 10,
    "dev.karim": 20,
    "dev.omid": 30,
    "dev.sara": 15,
}

# (telegram_id, owner, display). Negative = soroush namespace.
_DEV_USERS: tuple[tuple[int, str, str], ...] = (
    (100, "dev.alice", "آلیس (تلگرام)"),
    (-200, "dev.bob", "باب (سروش)"),
    (101, "dev.karim", "کریم"),
    (102, "dev.mina", "مینا (تازه‌وارد)"),
    (103, "dev.omid", "امید"),
    (-201, "dev.sara", "سارا (سروش)"),
    (105, "dev.reza", "رضا"),
)

# Owners reached over soroush (stored negative). SEED_USERS raw ids for
# these owners are negated the same way the platform namespace does.
_SOROUSH_OWNERS = frozenset({"dev.bob", "dev.sara"})


def make_dev_bot(cfg: Config) -> tuple[Bot, FakePivpn]:
    """Build a production-shaped Bot on fakes. Shared by `dev` and tests."""
    if not cfg.soroush_state_path:
        raise SystemExit("SOROUSH_STATE_PATH is required")
    bot = Bot(cfg, dry_run_pivpn=True)
    fake = FakePivpn()
    bot.pivpn = fake
    bot.meter._pivpn = fake
    for name, pubkey, ip, _crx, _ctx, _prx, _ptx in _DEV_PEERS:
        fake.add_test_peer(name, pubkey, ip, cfg=f"Address = {ip}/32\n")
    bot._reload_peers()
    # Reused DEV_DIR (two dev processes sharing one DB): seed once.
    if bot.db.get_meta("dev_seeded") == "1":
        return bot, fake
    bot.db.bind_user(1, "dev.alice", "ادمین (تلگرام)", True)
    bot.db.bind_user(-300, "dev.bob", "ادمین (سروش)", True)
    # Every configured admin gets a demo owner binding too, so the real
    # admin account can preview the user menu (toggle button in admin
    # menu) instead of being stuck on the admin menu in dev mode.
    for aid in cfg.telegram_admin_ids:
        if not bot.db.get_user(int(aid)):
            bot.db.bind_user(int(aid), "dev.alice", "ادمین (تلگرام)", True)
    for said in cfg.soroush_admin_ids:
        if not bot.db.get_user(-abs(int(said))):
            bot.db.bind_user(-abs(int(said)), "dev.bob", "ادمین (سروش)", True)
    for uid, owner, display in _DEV_USERS:
        if not bot.db.get_user(uid):
            bot.db.bind_user(uid, owner, display, False)
    period = timeutil.current_period()
    prev = timeutil.previous_period(period)
    for name, _pk, _ip, crx, ctx, prx, ptx in _DEV_PEERS:
        if crx or ctx:
            bot.db.add_month_delta(name, period, crx, ctx)
        if prx or ptx:
            bot.db.add_month_delta(name, prev, prx, ptx)
        if crx or ctx:
            fake.set_counters(name, crx, ctx)
    for owner, cap in _DEV_CAPS.items():
        bot.db.set_owner_cap(owner, period, cap)
    # Payment states: partial (bob/alice/sara), settled-in-full (omid),
    # none (karim/mina/reza — karim owes, mina is new, reza blocked).
    bot.db.add_payment("dev-bob-m1", period, 10_000, 1, 1, "dev partial")
    bot.db.add_payment("dev-alice-m1", period, 20_000, 2, 1, "dev partial")
    bot.db.add_payment("dev-sara-m1", period, 10_000, 1, 1, "dev partial")
    omid_rx, omid_tx = bot.db.owner_lifetime_usage("dev.omid")
    omid_gb = (omid_rx + omid_tx + _GB - 1) // _GB
    bot.db.add_owner_payment(
        "dev.omid", prev, omid_gb * cfg.price_per_gb_toman // 2, omid_gb // 2, 1, "dev settled"
    )
    bot.db.add_owner_payment(
        "dev.omid",
        period,
        omid_gb * cfg.price_per_gb_toman - omid_gb * cfg.price_per_gb_toman // 2,
        omid_gb - omid_gb // 2,
        1,
        "dev settled",
    )
    # Block states: karim over cap (auto), reza by admin (manual).
    for peer in ("dev-karim-m1", "dev-karim-m2"):
        fake.disable(peer)
        bot.db.set_peer_blocked(peer, True, "cap")
    fake.disable("dev-reza-m1")
    bot.db.set_peer_blocked("dev-reza-m1", True, "admin")
    # Renamed profile label (rename flow result).
    bot.db.set_peer_display_name("dev-alice-m1", "گوشی آلیس")
    for chunk in os.environ.get("SEED_USERS", "").split(","):
        raw, _, owner = chunk.partition(":")
        raw, owner = raw.strip(), owner.strip()
        if not raw.isdigit() or not owner:
            continue
        uid = -int(raw) if owner in _SOROUSH_OWNERS else int(raw)
        is_admin = uid in (1, -300) or abs(uid) in set(cfg.telegram_admin_ids) | set(
            cfg.soroush_admin_ids
        )
        bot.db.bind_user(uid, owner, f"dev {owner}", is_admin)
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
