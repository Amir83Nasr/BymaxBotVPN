#!/usr/bin/env bash
# Removes the vpn-metering service but keeps /var/lib data + /opt/vpn-metering/.env.
set -euo pipefail
log() { printf '\033[1;34m[uninstall]\033[0m %s\n' "$*"; }
sudo systemctl stop vpn-metering 2>/dev/null || true
sudo systemctl disable vpn-metering 2>/dev/null || true
sudo rm -f /etc/systemd/system/vpn-metering.service /etc/sudoers.d/50-vpn-metering
sudo systemctl daemon-reload
log "removed service + sudoers. Data kept in /var/lib/vpn-metering. Code kept in /opt/vpn-metering."
