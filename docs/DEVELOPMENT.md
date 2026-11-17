# Development Guide

This document covers practical local development for Bymax Bot VPN. For contribution workflow, coding rules, and review expectations, see [CONTRIBUTING.md](../CONTRIBUTING.md).

## Prerequisites

- Python 3.10+
- [uv](https://docs.astral.sh/uv/)
- Git

## Quick Setup

```bash
uv sync
./scripts/setup-hooks.sh
```

Hooks:
- `pre-commit`: runs `uv run ruff check --fix .`
- `pre-push`: runs tests and shell syntax checks for scripts (`bash -n`)

## Running Locally

### Development mode (no real PiVPN/wg)

```bash
make dev-telegram
make dev-soroush
```

- `make dev*` uses `scripts/dev_watch.py` for hot reload.
- Dev mode uses fake PiVPN/wg integration and scratch/local data (`DEV_DIR`, defaults to `data/dev/`).
- Without `make`: `uv run python -m vpnmeter dev` (per project CLI behavior).

### Local "production-like" runs

```bash
make production-telegram
make production-soroush
# or directly
uv run python -m vpnmeter --platform telegram
uv run python -m vpnmeter --platform soroush --no-meter
```

These runs read `.env` and require real dependencies/credentials (tokens, system access, PiVPN/wg as applicable).

## Tests and Linting

```bash
uv run pytest -q
uv run ruff check .
```

Notes:
- Tests must run offline without `sudo` or network access.
- Use the fakes and temporary SQLite databases provided in `tests/` for PiVPN/wg and bot scenarios.

## Key Code Areas

- `vpnmeter/bot/`: bot UI/flows (core, users, admin, flows, payments, profiles, helpers, callbacks)
- `vpnmeter/db.py`: SQLite schema and thread-safe data access
- `vpnmeter/pivpn.py`: the only allowed layer for system command execution (no `shell=True`, fixed allowlist)
- `vpnmeter/meter.py`: usage sampling, delta/billing calculations, cap/unpaid enforcement
- `vpnmeter/i18n.py`: all Persian UI strings
- `vpnmeter/timeutil.py`: Jalali periods, number/byte formatting, and time helpers

## Implementation Notes

- Keep user-facing message/caption layout consistent (branded header when appropriate, sections separated by a single blank line, no line separators like `────`).
- All monetary calculations must use integer toman values (no floats).
- Any new system access must go through `vpnmeter/pivpn.py` with appropriate security/sudoers considerations.
- When changing callback flows, respect Telegram's 64-byte `callback_data` limit.