# vpn-metering

Persian-language Telegram bot that manages a PiVPN/WireGuard server.

## Layout
- `vpnmeter/` — all source code (single importable package)
- `tests/` — pytest tests, safe to run offline (no network, no sudo)
- `scripts/` — deployment + maintenance helpers
- `deploy/` — systemd unit, sudoers, install script

## Conventions
- Python 3.10+ (matches head server). No runtime deps beyond `requests`.
- Never shell out without going through `vpnmeter.pivpn` (the audited wrapper).
- Never log or return private keys / PreSharedKeys to users.
- All Persian strings live in `vpnmeter/i18n.py`.
- All money math uses integer toman (no floats).
- All subprocess calls use a fixed allowlist of args (no `shell=True`).
