# Deployment Guide

This document summarizes installation and operational setup for Bymax Bot VPN on a server running PiVPN/WireGuard.

## Prerequisites

- A Linux server with PiVPN/WireGuard installed and configured
- Python 3.10+ and internet access during installation (for dependencies)
- A service user with restricted `sudo` access as defined in `deploy/50-vpn-metering-sudoers`
- Bot token(s) and admin ID(s)

## Installation (Recommended)

From the repository root:

```bash
./scripts/install.sh
```

The installer is idempotent and typically:
- Creates the data directory (default: `/var/lib/vpn-metering`)
- Syncs code to `/opt/vpn-metering`
- Prepares the virtual environment/dependencies with `uv`
- Installs sudoers and systemd unit files
- Creates `/opt/vpn-metering/.env` from `deploy/env.example` on first run (if missing)
- Enables and starts the service

To use a different service user:

```bash
SERVICE_USER=<user> ./scripts/install.sh
```

## Environment Configuration

- Reference template: `deploy/env.example`
- Runtime env file on the server (default install path): `/opt/vpn-metering/.env`

Important variables:
- `PLATFORM`: `all` | `telegram` | `soroush`
- `METER_ENABLED`: run metering/billing thread (in split mode, set to `1` on exactly one service)
- Tokens and admins: `TELEGRAM_*` and, if used, `SOROUSH_*`
- Data/DB/state paths: `DATA_DIR`, `DB_PATH`, `TELEGRAM_STATE_PATH`, `SOROUSH_STATE_PATH`

> Legacy unprefixed Telegram env names are still read as fallbacks for compatibility, but `TELEGRAM_*` names are canonical.

## Running Telegram and Soroush Separately

To run two services sharing one database:

```bash
SPLIT_PLATFORMS=1 ./scripts/install.sh
```

Behavior:
- `vpn-metering.service`: Telegram + metering
- `vpn-metering-soroush.service`: Soroush without metering

Note: keep `METER_ENABLED=1` on exactly one process to avoid duplicate sampling/periodic notices.

## Services and Logs

Check service status and logs:

```bash
sudo systemctl status vpn-metering
sudo journalctl -u vpn-metering -f

# in split mode
sudo systemctl status vpn-metering-soroush
sudo journalctl -u vpn-metering-soroush -f
```

Restart the relevant service after changing `.env` or deployed code.

## Security and Permissions

- The security model relies on the audited `vpnmeter/pivpn.py` wrapper and the restricted sudoers policy (`deploy/50-vpn-metering-sudoers`).
- The service runs as an unprivileged user; systemd sandbox options incompatible with `sudo -n` are not used.
- `.env` and the SQLite database contain sensitive data; restrict filesystem permissions accordingly.

## Backup and Maintenance

- Back up the SQLite database regularly (default location under `DATA_DIR`).
- Back up `.env` and the database before upgrades.
- Old usage audit points are periodically pruned by the project's internal metering/maintenance logic.

## Troubleshooting

- Service fails to start: inspect `sudo journalctl -u vpn-metering -n 100`.
- Token/admin errors: verify `TELEGRAM_*` / `SOROUSH_*` values in `.env`.
- Metering/cap enforcement not running: verify `METER_ENABLED` and split-service placement.
- PiVPN/wg issues: verify sudoers installation, binary paths, and service-user permissions.