<img alt="Bymax banner" src="public/icons/banner.svg" width="640">

# Bymax Bot VPN

A safe, single-process Python Telegram bot for managing a **PiVPN/WireGuard**
server (بایمکس | Bymax branding).

Persian-language UI using `getUpdates` long-polling.

## Features

- **User management**: add/remove WireGuard peers via `pivpn`, with per-peer
  monthly volume caps (GB).
- **Metering**: samples `wg show all dump` every minute, converts cumulative
  counters into per-month deltas (handles counter resets), stores in SQLite.
- **Billing**: 10,000 Toman per GiB (configurable), monthly cycle on day 1
  (configurable). The account view splits month → monthly usage → monthly cost,
  then a separator, then total cost (this month + carried over), payments and
  current debt with the last payment. The same report is sent in the monthly
  notice; it updates as soon as usage or payments change.
- **Pay-before-continue** (optional): users with unpaid lifetime dues can be
  auto-blocked until a payment is recorded.
- **Admin panel** (Persian): review join requests, list users, add user; per
  user: record payment, set cap, block/unblock, issue invite link.
- **Self-service join**: an unbound user taps one button; the bot derives a peer
  name from their id and an admin approves or rejects it.
- **User panel**: two buttons — config file + QR, and account (usage, debt,
  one-tap payment confirmation). Support handle is shown in the home summary.
- **Ephemeral access links**: admin generates a single-use `https://t.me/<bot>?start=<token>`;
  the user opens it once to bind their Telegram account to their peer.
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
    users.py      # home summary, config picker, account view
    profiles.py   # config + QR delivery with ownership guard
    payments.py   # one-tap self-confirm payment
    admin.py      # users, caps, payments, blocks, configs, links
    flows.py      # text-input state machine
    helpers.py    # billing math, peer sync, offset persistence
    callbacks.py  # callback prefixes + conversation states
  i18n.py         # all Persian strings
  timeutil.py     # Asia/Tehran periods, byte formatting
  links.py        # ephemeral token issuance
  owners.py       # peer name -> owner grouping
docs/             # ARCHITECTURE.md, CHANGELOG.md, deploy/ (systemd unit, sudoers)
scripts/          # install.sh / uninstall.sh / generate_links.py / setup-hooks.sh
tests/            # offline tests (no network, no sudo)
public/           # brand assets (icons/ SVG + images/ PNG: logo, icon, banner)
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
4. Create `/opt/vpn-metering/.env` on first run
   (edit `ADMIN_IDS` then re-run).
5. Enable + start `vpn-metering.service`.

Logs: `sudo journalctl -u vpn-metering -f`.

## Local development

```bash
make dev         # dev bot with hot reload: real Telegram, fake pivpn + scratch DB
make production  # production bot: real pivpn/wg, reads .env
```

Or without make:

```bash
uv sync && uv run pytest -q
```

Tests are fully offline (fakes for pivpn/wg, temp SQLite).

Demo seed (`python -m vpnmeter dev`, `SEED_USERS=<raw_id>:<owner>`):

| Owner         | Profiles | Scenario                                            |
| ------------- | -------- | --------------------------------------------------- |
| `dev.alice` | 3        | high usage, cap 10G, partial payment, renamed label |
| `dev.bob`   | 1        | unlimited, partial payment (soroush + telegram)     |
| `dev.karim` | 2        | heavy user over cap 20G, auto-blocked, unpaid       |
| `dev.mina`  | 1        | brand-new, zero usage                               |
| `dev.omid`  | 1        | settled in full, cap 30G                            |
| `dev.sara`  | 2        | cap 15G, partial payment (soroush)                  |
| `dev.reza`  | 1        | admin-blocked                                       |

## Configuration (env)

See the env table below (no `env.example` ships yet — create `/opt/vpn-metering/.env` by hand). Key vars:

| Var                        | Default                    | Meaning                                                 |
| -------------------------- | -------------------------- | ------------------------------------------------------- |
| `BOT_TOKEN`              | —                         | Telegram bot token (required)                           |
| `ADMIN_IDS`              | —                         | Comma-separated numeric Telegram IDs (required)         |
| `PROXY_URL`              | empty                      | Optional HTTP proxy                                     |
| `PRICE_PER_GB_TOMAN`     | `10000`                  | Per-GiB price                                           |
| `BILLING_DAY`            | `1`                      | Cycle rollover day (1..28)                              |
| `ENFORCE_PAY_BEFORE_USE` | `0`                      | Auto-disable users with lifetime dues                   |
| `CAP_DEFAULT_GB`         | `0`                      | Default cap (0 = unlimited)                             |
| `METER_INTERVAL_SEC`     | `60`                     | wg sampling cadence                                     |
| `EPHEMERAL_TTL_HOURS`    | `168`                    | Start-link validity                                     |
| `BRAND_LOGO_PATH`        | `public/images/logo.png` | Logo photo sent with /start welcome (empty = text only) |

Brand assets live in `public/` (`icons/` SVG + `images/` PNG: logo, icon, banner).

## Docs

- [Architecture](docs/ARCHITECTURE.md)
- [Changelog](docs/CHANGELOG.md)
- [Licence](licence.md)
