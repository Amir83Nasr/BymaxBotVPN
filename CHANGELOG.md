# Changelog

## [1.0.0] - 2026-12-19

### Added

- Run the platforms as separate processes: `PLATFORM=all|telegram|soroush`
  and `METER_ENABLED=0|1` (CLI shortcuts `--platform` / `--no-meter`).
  `make dev-telegram`, `make dev-soroush`, `make production-telegram` and
  `make production-soroush` were added; the split dev targets share a
  git-ignored `data/dev/` DB via `DEV_DIR`. `SPLIT_PLATFORMS=1` installs an
  optional `deploy/vpn-metering-soroush.service` unit. Only one process
  should keep `METER_ENABLED=1` so billing notices are never duplicated.
- `make clean` removes caches and build artifacts (`.pytest_cache`,
  `.ruff_cache`, `.mypy_cache`, `__pycache__`, `*.py[co]`, `build/`, `dist/`)
  without touching `data/`.
- **GitLab CI:** `.gitlab-ci.yml` runs the same gates as the GitHub Actions
  workflow (ruff, pytest, `bash -n` on the deploy scripts) for the GitLab
  remote, and publishes a release from `CHANGELOG.md` on `v*` tags.
- **Release notes:** `scripts/changelog_notes.sh <tag>` extracts the section
  for a tag from `CHANGELOG.md` (both CI systems use it), so the notes can be
  previewed locally before tagging.
- **Monthly usage history:** users can view month-by-month usage (up to the
  last 6 recorded months) from **حساب من**, and admins can view the same
  history for a user from the user detail view.
- **Configurations section:** an account's configurations are listed in one
  place; selecting one scopes file/QR delivery, usage history, statistics, and
  the individual report to that configuration. Users can request another
  configuration from that section; admins add it from the account detail view
  or directly from the request notification. Pending configuration requests
  also appear in the admin's **درخواست‌ها** queue beside join requests, with
  approve/reject actions; the requester is notified when their config is
  created or the request is declined.

### Changed

- **In-place menu navigation:** menu buttons now edit the previous bot message
  instead of sending a new one, so text and keyboards update in place. Slash
  commands (`/menu`, `/config`, `/account`, `/help`, `/support`) reuse that same
  message; when an edit fails the superseded message is deleted. Short one-tap
  results appear as callback toasts. Files, QR images, `/start` welcomes and
  monthly notices stay as separate messages, and edits fall back to a new
  message if the platform cannot edit the original. After standalone messages
  (config file, QR, notices), the menu is re-posted as the last chat message
  and its previous copy is deleted, so it no longer drifts upward while the
  other messages remain in the chat. Multi-step operations (add user/config,
  join approval, cap change) now hold the menu in place until the operation
  completes: intermediate prompts and the previous operation's result are
  deleted on success, and only the newest config file / QR pair is kept.
  Invite links issued from an admin account or configuration view are standalone
  too: the link stays above the freshly re-posted menu instead of replacing it.
  Revoking a link turns the invite message into a button-free notice and keeps
  the account menu at the bottom of the chat.
- **Tidier navigation:** history, billing, help, support and empty-state screens
  keep a working back button; expired invite links offer the join button again.
  Handled admin request cards are removed instead of leaving stale buttons.
- **GB usage precision:** all usage reports now show one decimal (e.g. `۳.۵`
  instead of `۴` for 3.5 GiB) in the home, configuration, account, admin and
  history views. Billing still uses whole billed GiB, so prices and dues are
  unchanged.
- **Account view:** the account view now reports account-wide monthly usage,
  cost and due across all configurations, with no configuration name line.
  The green selected-configuration marker was removed, and one-tap payment
  settles the whole account balance, split across configurations.
- **Configuration view:** opening a configuration shows its own usage report
  inline — account, configuration, status and due above the monthly breakdown,
  with no separate "this month" line — so the report button is gone. The
  configuration count sits directly under the account line in the list, history
  and file outputs no longer add a back button, and file/QR captions include
  both the account and configuration names followed by a blank line.
- **Account model restored:** one account owns multiple configurations again.
  Users bind to the account and open any of its configurations; usage, caps,
  payments, and history stay per configuration, while account views aggregate
  them.
  Schema v3 migrates one-to-one databases back to account grouping.

- **Local run targets:** the combined `make dev` / `make production` targets
  are gone; only the per-platform ones remain, grouped under Development /
  Production / Maintenance in `make help`. Local state now lives under a single
  `data/` root split by role — `data/dev/` for the dev targets and
  `data/prod/` for the `make production-*` targets — instead of a separate
  `.devdata/` directory.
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
- **Usage history display:** clarified history scope as recorded months, show
  cap/unlimited per month, and append a total for the displayed range.
- **Docs:** refreshed `README.md` and added `CONTRIBUTING.md`.

### Fixed

- **Adding configurations:** a config added by an admin (directly from the
  account view or by approving a request) now reaches the account's users with
  its `.conf` file. In dev mode the fake PiVPN backend actually registers new
  peers, so they are downloadable instead of existing only in the database.
- **Temporary bot API outages:** a `502 Bad Gateway` from `getMe` no longer
  kills a single-platform process at startup. Transient (5xx/network) errors
  keep the poll loop alive with exponential backoff, and the bot username is
  refreshed once the API answers. Permanent errors (e.g. an invalid token)
  still fail fast.
- **Dev logging:** `make dev-*` no longer tries to create
  `/var/lib/vpn-metering/errors.log` before dev mode switches logging to
  `DEV_DIR` (no more `event=log-file-error` warning on a developer machine).
- **Release workflow:** `.github/workflows/release.yml` read notes from
  `docs/CHANGELOG.md`, a path that disappeared when the changelog moved to the
  repo root, so every `v*` tag release failed. Notes now come from
  `scripts/changelog_notes.sh` against `CHANGELOG.md`, and fall back to the
  `## Unreleased` section (with a warning) when no per-version section exists.
- **Usage history queries:** fetch month history with a DB-level `LIMIT`
  instead of loading all months first.
- **Admin callbacks:** build per-user callback data within Telegram's 64-byte
  limit and safely resolve truncated/short peer tokens to the correct user.
