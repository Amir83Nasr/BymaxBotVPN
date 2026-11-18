<img alt="Bymax banner" src="assets/icons/banner.svg" width="640">

# Bymax Bot VPN

A safe, single-process Python Telegram bot for managing a **PiVPN/WireGuard**
server (بایمکس | Bymax branding).

Persian-language UI using `getUpdates` long-polling.

## Features

- **Accounts and configurations**: one account owns multiple WireGuard
  configurations. Users can request another configuration from the bot; an
  admin approves it by adding it to the account. Each configuration has its
  own monthly volume cap (GB).
- **Metering**: samples `wg show all dump` every minute, converts cumulative
  counters into per-month deltas (handles counter resets), stores in SQLite.
- **Billing**: 10,000 Toman per GiB (configurable), monthly cycle on day 1
  (configurable). The account view shows current-month usage/cost and the
  lifetime due, with one-tap payment confirmation. A monthly notice is sent with
  the same account summary.
- **Usage history**: each configuration has its own month-by-month history
  (up to the last 6 recorded months) and report, available in **کانفیگ‌ها**;
  admins can open the same history from a configuration's detail view.
- **Pay-before-continue** (optional): users with unpaid lifetime dues can be
  auto-blocked until a payment is recorded.
- **Admin panel** (Persian): review join requests and extra-configuration
  requests in one queue, list accounts, add account,
  add a configuration to an account; per configuration: set cap, block/unblock,
  view usage history; per account: issue/revoke invite link.
- **Self-service join**: an unbound user taps one button; the bot derives a peer
  name from their id and an admin approves or rejects it.
- **User panel**: two main actions — **کانفیگ‌ها** (open a configuration to see
  its own usage report, download a file or QR, and view its history) and
  **حساب من** (account-wide totals across every configuration, plus one-tap
  payment confirmation). Support handle is shown in the account home.
- **Ephemeral access links**: admin generates a single-use `https://t.me/<bot>?start=<token>`;
  the user opens it once to bind their Telegram account to the owning account.
- **Bounded DB**: usage audit points older than 7 days are pruned weekly.
- **Lifetime billing**: dues include all usage since the first month, with
  all recorded payments subtracted.

## Layout

```
vpnmeter/         # all source (one package; runtime deps: requests + segno)
  config.py       # typed env-driven config
  db.py           # SQLite schema + thread-safe access
  pivpn.py        # AUDITED subprocess wrapper (no shell, name allowlist)
  meter.py        # counter sampling + billing + cap enforcement
  tg.py           # thin Telegram Bot API client (getUpdates)
  bot/            # Telegram UI: Bot facade + one mixin per area
    core.py       # polling loop, metering thread, dispatch
    users.py      # account home, Configurations section, per-config views
    profiles.py   # per-config file + QR delivery with account guard
    payments.py   # one-tap self-confirm payment for the selected config
    admin.py      # accounts, configs, caps, blocks, links, join approval
    flows.py      # text-input state machine, add account/config
    helpers.py    # per-config + account billing math, peer sync, offsets
    callbacks.py  # callback prefixes + conversation states
  i18n.py         # all Persian strings
  timeutil.py     # Asia/Tehran periods, byte formatting
  links.py        # ephemeral token issuance
  log.py          # logging setup
  dev.py          # local dev helpers / fake wiring
docs/             # architecture and development docs
scripts/          # install/uninstall, dev watch, link generation, hooks
tests/            # offline tests (no network, no sudo)
deploy/           # systemd units, sudoers, env example
assets/          # brand assets (icons/ SVG + images/ PNG: logo, icon, banner)
```

Architecture: see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Security model

- **No `shell=True`** anywhere. Every subprocess argv is built from a fixed
  allowlist of flags in `vpnmeter/pivpn.py`.
- **Peer-name validation**: `^[A-Za-z0-9._-]{1,15}$` before any argv placement.
- **Sudoers allowlist** (`deploy/50-vpn-metering-sudoers`): the bot user can run
  *only* the exact `pivpn`/`wg` read + state commands, nothing else.
- **Systemd model**: the service runs as an unprivileged service user. Systemd
  sandbox options are intentionally avoided because they set no-new-privileges
  and break the audited `sudo -n` calls for `pivpn`/`wg`. The privilege
  boundary is `/etc/sudoers.d/50-vpn-metering`, which allows only the exact
  `pivpn` and `wg show all dump` commands used by the wrapper.
- **No secrets in code**: token + admin IDs come from the env file, git-ignored.
- **Client configs** are returned only to the bound user (and admins never see
  another user's private key — the bot only relays the on-disk `.conf` to its
  owner).

## Deployment

```bash
./scripts/install.sh
```

Set `SERVICE_USER` before running if your login user is not `ubuntu`.

The installer is idempotent. It will:

1. Create `/var/lib/vpn-metering` (SQLite home).
2. Sync code to `/opt/vpn-metering`, run `uv sync` (`requests` + `segno`).
3. Install the sudoers allowlist and systemd unit.
4. Create `/opt/vpn-metering/.env` on first run from
   `deploy/env.example` (edit `TELEGRAM_ADMIN_IDS` then re-run).
5. Enable + start `vpn-metering.service` (both platforms).
6. With `SPLIT_PLATFORMS=1 ./scripts/install.sh`, also install the
   `vpn-metering-soroush.service` front-end and pin the main unit to Telegram.

Logs: `sudo journalctl -u vpn-metering -f`.

## Running Telegram and Soroush separately

By default one process serves both platforms. To run them as two services
(sharing one SQLite DB and one sudoers allowlist):

```bash
# .env holds both tokens; PLATFORM/METER_ENABLED in it are safe defaults
SPLIT_PLATFORMS=1 ./scripts/install.sh
```

The installer pins `vpn-metering.service` to `--platform telegram` (it keeps
the metering thread) and installs `vpn-metering-soroush.service` with
`--platform soroush --no-meter`. Keep `METER_ENABLED=1` in exactly one
process: wg sampling, cap enforcement and monthly notices all live in that
thread, and running it twice would double-send notices. Offsets live in
separate files (`TELEGRAM_STATE_PATH`, `SOROUSH_STATE_PATH`), so the two
pollers don't collide. Notices aimed at a platform this process does not
serve are skipped here and sent by the process that does serve it.

CLI shortcuts for ad-hoc runs / local checks:

```bash
uv run python -m vpnmeter --platform telegram
uv run python -m vpnmeter --platform soroush --no-meter
```

## Local development

```bash
make dev-telegram       # Telegram only (hot reload, fake pivpn, metering on)
make dev-soroush        # Soroush only (hot reload, fake pivpn, no metering)
make production-telegram  # Telegram only, real pivpn/wg, reads .env
make production-soroush   # Soroush only, real pivpn/wg, reads .env
make clean              # drop caches (pytest/ruff/__pycache__), keeps data/
```

There is no combined "both platforms" target: each platform runs in its own
process. All local state lives in the git-ignored `data/` root, split by role:

- `data/dev/` — dev DB + offset state, shared by both dev targets (`DEV_DIR`)
  so the Telegram and Soroush processes see the same seeded users/peers.
- `data/prod/` — production-like DB + offset state for the `make production-*`
  targets (`DATA_DIR`, overridable from the shell for a server-side run).

The systemd service keeps using `DATA_DIR` from `.env`
(`/var/lib/vpn-metering` by default), and `make clean` never touches `data/`.

Or without make:

```bash
uv sync
uv run pytest -q
uv run ruff check .
```

Tests are fully offline (fakes for pivpn/wg, temp SQLite). For contribution
workflow and coding rules, see [CONTRIBUTING.md](CONTRIBUTING.md).

Demo seed (`python -m vpnmeter dev`, `SEED_USERS=<raw_id>:<peer>`):

| Peer            | Scenario                                      |
| --------------- | --------------------------------------------- |
| `dev.ali`       | account with two configs; cap 10G, partial payment |
| `dev.ali-laptop`| second config of `dev.ali`, cap 5G            |
| `dev.amir` | unlimited, partial payment (soroush)          |
| `dev.sara` | cap 15G, partial payment (soroush)            |
| `dev.mina` | brand-new, zero usage                         |
| `dev.omid` | settled in full, cap 30G                      |
| `dev.reza` | admin-blocked                                 |
| `dev.nima` | over cap 20G, auto-blocked (cap), unpaid      |
| `dev.hadi` | active, some usage                            |
| `dev.tara` | active, some usage                            |
| `dev.aria` | active, some usage                            |

## Configuration (env)

`deploy/env.example` is the canonical, fully annotated example — copy it to
`.env` next to the code. Platform-specific variables are prefixed with the
platform they belong to (`TELEGRAM_*`, `SOROUSH_*`); unprefixed variables are
shared by both platforms. The legacy unprefixed Telegram names (`BOT_TOKEN`,
`ADMIN_IDS`, `PROXY_URL`, `SUPPORT_HANDLE`, `STATE_PATH`) are still read as
fallbacks, so an existing `.env` keeps working — the prefixed name wins when
both are set.

| Var                        | Default                    | Meaning                                                 |
| -------------------------- | -------------------------- | ------------------------------------------------------- |
| `PLATFORM`               | `all`                    | `all`, `telegram` or `soroush` — what this process polls |
| `METER_ENABLED`          | `1`                      | Run the wg/billing thread here (one process only)       |
| `TELEGRAM_BOT_TOKEN`     | —                         | Telegram bot token (required for `all`/`telegram`)      |
| `TELEGRAM_ADMIN_IDS`     | —                         | Telegram admin IDs (required for `all`/`telegram`)      |
| `TELEGRAM_PROXY_URL`     | `http://127.0.0.1:9940`  | Optional HTTP proxy for Telegram only (empty = direct)  |
| `TELEGRAM_SUPPORT_HANDLE`| empty                      | Support handle shown to users (without `@`)             |
| `SOROUSH_BOT_TOKEN`      | empty                      | Soroush Plus token (required for `soroush`)             |
| `SOROUSH_ADMIN_IDS`      | empty                      | Soroush admin IDs (required for `soroush`)              |
| `SOROUSH_PROXY_URL`      | empty                      | Optional Soroush proxy (not filtered, usually empty)    |
| `POLL_TIMEOUT`           | `50`                     | Long-poll timeout in seconds (both platforms)           |
| `PRICE_PER_GB_TOMAN`     | `10000`                  | Per-GiB price                                           |
| `BILLING_DAY`            | `1`                      | Cycle rollover day (1..28)                              |
| `ENFORCE_PAY_BEFORE_USE` | `0`                      | Auto-disable users with lifetime dues                   |
| `CAP_DEFAULT_GB`         | `0`                      | Default cap (0 = unlimited)                             |
| `METER_INTERVAL_SEC`     | `60`                     | wg sampling cadence                                     |
| `EPHEMERAL_TTL_HOURS`    | `168`                    | Start-link validity                                     |
| `DATA_DIR`               | `/var/lib/vpn-metering`  | SQLite + offset state home                              |
| `DB_PATH`                | `$DATA_DIR/vpn_metering.db` | SQLite database                                       |
| `TELEGRAM_STATE_PATH`    | `$DATA_DIR/offset.state` | Telegram `getUpdates` offset                            |
| `SOROUSH_STATE_PATH`     | `$DATA_DIR/offset.soroush.state` | Soroush offset                                   |
| `BRAND_LOGO_PATH`        | `assets/images/logo.png` | Logo photo sent with /start welcome (empty = text only) |

Brand assets live in `assets/` (`icons/` SVG + `images/` PNG: logo, icon, banner).

## Docs

- [Architecture](docs/ARCHITECTURE.md)
- [Development](docs/DEVELOPMENT.md)
- [Deployment](docs/DEPLOYMENT.md)
- [Changelog](CHANGELOG.md)
- [Contributing](CONTRIBUTING.md)
- [License](LICENSE.md)
