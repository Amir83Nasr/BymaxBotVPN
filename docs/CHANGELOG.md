# Changelog

## Unreleased

### Added

- Run the platforms as separate processes: `PLATFORM=all|telegram|soroush`
  and `METER_ENABLED=0|1` (CLI shortcuts `--platform` / `--no-meter`).
  `make dev-telegram`, `make dev-soroush`, `make production-telegram` and
  `make production-soroush` were added; the split dev targets share a
  git-ignored `.devdata/` DB via `DEV_DIR`. `SPLIT_PLATFORMS=1` installs an
  optional `deploy/vpn-metering-soroush.service` unit. Only one process
  should keep `METER_ENABLED=1` so billing notices are never duplicated.

### Changed

- **Env naming:** platform-specific variables are now prefixed so the two
  platforms are unambiguous — `BOT_TOKEN`, `ADMIN_IDS`, `PROXY_URL`,
  `SUPPORT_HANDLE` and `STATE_PATH` become `TELEGRAM_BOT_TOKEN`,
  `TELEGRAM_ADMIN_IDS`, `TELEGRAM_PROXY_URL`, `TELEGRAM_SUPPORT_HANDLE` and
  `TELEGRAM_STATE_PATH`, matching the existing `SOROUSH_*` names. The old
  names are still read as fallbacks, so existing `.env` files keep working;
  the prefixed name wins when both are set.
- `deploy/env.example` is now the single annotated env template, grouped into
  Telegram / Soroush / shared / paths sections. The duplicate root
  `.env.example` is gone; `scripts/install.sh` validates the new names (and
  still accepts the old ones).
