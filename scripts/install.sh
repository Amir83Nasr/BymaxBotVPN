#!/usr/bin/env bash
# Idempotent installer for vpn-metering.
# Safe to re-run. Requires sudo for: installing sudoers, systemd unit, creating /opt.
set -euo pipefail

INSTALL_DIR="/opt/vpn-metering"
DATA_DIR="/var/lib/vpn-metering"
SERVICE_USER="${SERVICE_USER:-ubuntu}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

log() { printf '\033[1;34m[install]\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m[error]\033[0m %s\n' "$*" >&2; exit 1; }

[[ "$(id -un)" == "$SERVICE_USER" ]] || die "run as user '$SERVICE_USER' (you are $(id -un))"
command -v python3 >/dev/null || die "python3 not found"

# 1. Data dir
log "ensuring $DATA_DIR"
sudo mkdir -p "$DATA_DIR"
sudo chown "$SERVICE_USER:$SERVICE_USER" "$DATA_DIR"

# 2. Install code
log "installing code to $INSTALL_DIR"
sudo mkdir -p "$INSTALL_DIR"
sudo rsync -a --delete \
  --exclude '.env' --exclude '.venv' --exclude '__pycache__' --exclude '.git' \
  --exclude 'tests' --exclude '.pytest_cache' \
  "$SCRIPT_DIR/" "$INSTALL_DIR/"
sudo chown -R "$SERVICE_USER:$SERVICE_USER" "$INSTALL_DIR"

# 3. venv + deps (only if missing or lock changed)
if ! command -v uv >/dev/null; then
  log "installing uv"
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi
if [[ ! -x "$INSTALL_DIR/.venv/bin/python" ]] || ! diff -q "$INSTALL_DIR/uv.lock" "$INSTALL_DIR/.venv/uv.lock.installed" >/dev/null 2>&1; then
  log "(re)creating venv"
  (cd "$INSTALL_DIR" && uv sync --frozen --no-dev)
  cp "$INSTALL_DIR/uv.lock" "$INSTALL_DIR/.venv/uv.lock.installed"
fi

# 4. .env (preserve existing)
if [[ ! -f "$INSTALL_DIR/.env" ]]; then
  if [[ -f "$INSTALL_DIR/docs/deploy/env.example" ]]; then
    cp "$INSTALL_DIR/docs/deploy/env.example" "$INSTALL_DIR/.env"
    log "IMPORTANT: edit $INSTALL_DIR/.env (set ADMIN_IDS) then re-run."
  fi
else
  log ".env already exists, preserving"
fi

# 5. sudoers (tight allowlist)
log "installing sudoers"
sudo sed "s/\bvpnbot\b/$SERVICE_USER/g" "$INSTALL_DIR/docs/deploy/50-vpn-metering-sudoers" | sudo tee /etc/sudoers.d/50-vpn-metering >/dev/null
sudo chmod 440 /etc/sudoers.d/50-vpn-metering
sudo visudo -cf /etc/sudoers.d/50-vpn-metering >/dev/null

# 6. systemd unit
log "installing systemd unit"
sed "s/^# *User=.*/User=$SERVICE_USER/;s/^# *Group=.*/Group=$SERVICE_USER/" "$INSTALL_DIR/docs/deploy/vpn-metering.service" | sudo tee /etc/systemd/system/vpn-metering.service >/dev/null
sudo systemctl daemon-reload

# 7. Validate env before enabling
grep -q '^BOT_TOKEN=[^[:space:]]' "$INSTALL_DIR/.env" || die "BOT_TOKEN missing in $INSTALL_DIR/.env"
grep -qE '^ADMIN_IDS=[0-9]' "$INSTALL_DIR/.env" || die "ADMIN_IDS missing/invalid in $INSTALL_DIR/.env (must start with a digit)"

log "enable + (re)start"
sudo systemctl enable vpn-metering
sudo systemctl restart vpn-metering
sleep 2
if systemctl is-active --quiet vpn-metering; then
  log "✅ service is running. 'sudo journalctl -u vpn-metering -f' to follow."
else
  die "service failed to start. Check: sudo journalctl -u vpn-metering -n 50"
fi
