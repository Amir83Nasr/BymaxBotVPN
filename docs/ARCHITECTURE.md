# Architecture

Single-process Python bot by default. One Telegram polling loop + one
metering thread. SQLite is the state. PiVPN/WireGuard is the truth for peers
and counters. `PLATFORM=telegram|soroush` runs either side as its own process
(split deployment); the unselected transport is never constructed.

## Runtime

`python -m vpnmeter` (`vpnmeter/__main__.py`):

- `Bot.start()` (`vpnmeter/bot/core.py`): `getMe` + `setMyCommands` per
  selected platform, `_reload_peers()`, spawn `meter` thread when
  `METER_ENABLED=1`, then run the blocking poll loop (second platform, if
  any, runs in a daemon thread).
- `Bot._meter_loop()`: every `METER_INTERVAL_SEC` runs `Meter.tick()`, cap/unpaid enforcement, weekly `usage_points` prune, monthly billing notice, ephemeral cleanup. Sleeps in 1s slices so `stop()` is responsive.
- `ExecStop=snapshot` (`deploy/vpn-metering.service`): one final `Meter.tick()` before shutdown so deltas are not lost.
- `getUpdates` offset persisted to `TELEGRAM_STATE_PATH` (`helpers._load_offset/_save_offset`); Soroush uses `SOROUSH_STATE_PATH`.

## Layers

| Path | Role |
| --- | --- |
| `vpnmeter/bot/__init__.py` | `Bot` facade, composes mixins |
| `vpnmeter/bot/core.py` | lifecycle, poll, dispatch, menus |
| `vpnmeter/bot/users.py` | account home, Configurations section, per-config billing/history |
| `vpnmeter/bot/profiles.py` | per-config file + QR delivery, account ownership guard |
| `vpnmeter/bot/payments.py` | one-tap self-confirm payment for the selected configuration |
| `vpnmeter/bot/admin.py` | join approval, account/config list and detail, caps, blocks, links |
| `vpnmeter/bot/flows.py` | text-input state machine (`State`), add-account/add-config flows |
| `vpnmeter/bot/helpers.py` | per-config and account billing math, peer sync, offset IO |
| `vpnmeter/bot/callbacks.py` | callback prefixes (64-byte limit), `State` |
| `vpnmeter/bot/context.py` | per-callback `ScreenCtx` (edit target, toast, ack) |
| `vpnmeter/config.py` | frozen `Config` from env, safe defaults |
| `vpnmeter/db.py` | thread-safe SQLite wrapper (`RLock`, one connection, WAL) |
| `vpnmeter/pivpn.py` | audited subprocess wrapper, pure parsers |
| `vpnmeter/meter.py` | sampling, deltas, rollover, blocking |
| `vpnmeter/tg.py` | thin Bot API client (`requests` only) |
| `vpnmeter/timeutil.py` | Jalali `Asia/Tehran` periods `YYYY-MM`, FA formatting |
| `vpnmeter/links.py` | opaque single-use `?start=<token>` |
| `vpnmeter/i18n.py` | all Persian strings |

No layer bypass: bot code never calls `subprocess` directly, only `Pivpn`. All money in integer toman. All periods are Jalali months in Tehran time.

## Data flow

1. Telegram update → `CoreMixin._dispatch` → `/start` (or callback) → mixin handler. User menu has two actions: Configurations and Account; the support handle is shown in the account home. The Configurations section lists every config of the account, lets the user open one directly (no selected-config marker), and scopes file, QR, and history actions to that config. Opening a config shows its own usage report inline; the Account section shows account-wide totals.
   Callbacks carry a `ScreenCtx` (`bot/context.py`) built from `callback_query.message`: menu renderers use `CoreMixin._screen()` to call `Telegram.show_screen()`, which edits that message in place (clearing the keyboard when needed) and falls back to a fresh `sendMessage` when the message cannot be edited. `_screen()` records the chat's current screen id in memory; slash commands build a non-callback `ScreenCtx` from it so `/menu`, `/config`, `/account`, `/help` and `/support` reuse the same message instead of stacking new ones. When an edit fails and a replacement is sent, the superseded bot message is deleted. Short one-tap results use `_notice_or_toast()` and a single deferred `answerCallbackQuery`. `/start` welcomes, file/QR deliveries, notices, prompts and cross-chat notifications stay fresh. `_screens` also caches the rendered text, keyboard and parse mode: after a dispatch (or a meter notice), `_resurface_menus()` compares the transport's `sent_ids` with the tracked menu id and re-posts the menu as the last chat message, deleting the old copy, so fresh messages do not strand it higher in the chat. Multi-step admin flows (add user/config, join approval, cap change) hold the menu in place through intermediate steps: `_flow_step()` records each prompt, `_flow_finish()` deletes those prompts and the previous operation's result once the operation succeeds, and only then does the menu move back to the bottom. Cancel or abort releases the hold without cleanup. Config files and QR images are tracked per chat; each new delivery removes the older message of the same kind and any message for a different configuration, leaving only the current pair. Admin queue cards stay separate messages; handled cards (and a card's back button) are deleted, and that back button refreshes the queue freshly rather than overwriting a card. Invite links issued from an admin account or configuration view are sent standalone with `track=False`, so the tracked detail menu survives and is re-posted below the link instead of being replaced by it. Revoking edits that standalone message into a button-free notice and marks it with `_mark_standalone()` so the menu is re-posted underneath instead of being deleted.
2. Meter tick → `Pivpn.wg_show()` (`wg show all dump`) → join live counters to `peers` by `public_key` → `_safe_delta` per peer → `record_usage_point` + `add_month_delta(period)`.
3. `_maybe_rollover`: any `months` row with `period < current` and `finalized=0` gets `finalize_period`.
4. Enforcement (`maybe_block_over_cap`, only if `ENFORCE_PAY_BEFORE_USE=1`): per configuration, block on cap breach, else on lifetime unpaid. Block = `pivpn -off` + `set_peer_blocked(reason)`. When an account settles, `_unblock_if_settled` clears `unpaid`/`cap` reasons on all of its configurations, never `admin`.
5. Billing notice: on day 1 of the Jalali month (Tehran), once per period (`billing_notice_<period>` meta key). If day 1 was missed (bot down), the first run after it catches up and sends. Each account with lifetime usage and `lifetime_due > 0` gets one aggregate message: month, monthly usage, monthly cost, debt, current rate, and a pay-confirm button.

## SQLite schema (`vpnmeter/db.py`)

- `peers(name, owner_id, public_key, allowed_ip, created_at, disabled, display_name, blocked_reason)` — one row per WireGuard configuration, synced from `pivpn -l` via `_reload_peers()`. `owner_id` is the parent account id (inferred from the name, or set explicitly when an admin adds a config to an account).
- `users(telegram_id, peer_name, selected_peer, display_name, bound_at, is_admin)` — one Telegram user binds to one account (`peer_name` retains the legacy column name). `selected_peer` is only a fallback for the legacy `uh` callback; the UI no longer marks or changes a selected configuration.
- `join_requests(telegram_id, display_name, want_name, status, requested_at)` — self-service request; name derived from sender id, admin approves/rejects.
- `config_requests(id, telegram_id, account_id, display_name, status, requested_at)` — extra-configuration request; one pending request per user/account, admin approves (opens the add-config flow) or rejects.
- `usage_points(peer_name, ts, rx_bytes, tx_bytes)` — raw cumulative samples, audit only. Pruned weekly, keeps 7 days + latest per peer (`prune_usage_points` rebuilds table).
- `months(peer_name, period, rx_bytes, tx_bytes, cap_gb, finalized)` — metered deltas, the billing truth (per peer).
- `payments(peer_name, period, amount_toman, gb_paid, note, recorded_by, recorded_at)` — admin or self-confirm records (per peer).
- `ephemeral_links(token, peer_name, created_at, expires_at, used)` — single-use, TTL'd (`EPHEMERAL_TTL_HOURS`), nightly `cleanup_expired_ephemeral`.
- `meta(key, value)` — meter health (`last_meter_*`), prune cursor, billing-notice sent flags.

## Billing rule

One `ceil()` over lifetime bytes, no per-month rounding. The same rule is applied at two scopes: `helpers._debt_breakdown(peer_name)` for one configuration and `helpers._owner_debt_breakdown(account_id)` for the aggregate of all its configurations:

```text
due = ceil(lifetime_rx + lifetime_tx / GiB) * PRICE_PER_GB_TOMAN - total_paid
```

`helpers._account_report` (per config) and `_owner_report` (per account) turn those breakdowns into reports: month, monthly usage, monthly cost, current debt and rate. Reported usage is formatted from exact bytes with one decimal (`timeutil.format_gb_fa`), so 3.5 GiB shows as `۳.۵` rather than a rounded-up `۴`; the `ceil` above applies only to billed GB and money. Per-config reports appear inline in each configuration's view; account aggregates appear in home, account view, admin, and monthly notices. Self-confirm (`payments._pay_confirm`) settles the account's whole due, splitting it across configurations by their outstanding share against each one's oldest unpaid period, then `_unblock_if_settled` re-enables the account's auto-blocked configurations when appropriate. `meter.billing_due_toman` is the per-row variant (gross only, payments subtracted at call site).

## Account model

An account is the parent entity; each WireGuard peer is one of its configurations. A Telegram user binds to the account and opens a configuration directly, without a persistent selection. Usage (`usage_points`, `months`), caps, payments, file delivery, QR codes, history, and reports are all keyed by configuration; the account view aggregates them through `owner_id`. The admin can add a configuration to an existing account from that account's detail view.

On a schema v2 database, the v3 migration restores grouping: `owner_id` is re-derived from configuration names, and users bound to a configuration are rebound to its account with that configuration recorded in the legacy `selected_peer` field. Grouping is only recalculated during that migration, so explicit owner assignments stay stable across restarts.

## PiVPN wrapper (`pivpn.py`)

- No `shell=True`. Fixed argv allowlist: `-l`, `-c`, `show all dump`, `-a -n <NAME>`, `-r -n <NAME> -y`, `-off/-on -n <NAME>` (via `sudo -n` when not dry-run).
- `<NAME>` validated `^[A-Za-z0-9._-]{1,15}$` (`assert_name`) before argv placement.
- Secrets stripped: parsers keep public keys / AllowedIPs / counters only; `.conf` relayed verbatim to owner alone, never logged.
- `wg show all dump` is the metering source (exact bytes). `pivpn -c` is display-only (human-rounded). `pivpn -l` is the peer roster source.
- Counter resets (`cur < prev` after wg restart/re-handshake) count as `cur`, never negative (`meter._safe_delta`).
- Sudo boundary is `deploy/50-vpn-metering-sudoers`: only the exact commands above. Systemd unit sets no sandbox flags that imply `no-new-privileges`, else `sudo -n` breaks.

## Telegram UI

- `getUpdates` long-poll through `TELEGRAM_PROXY_URL` (gluetun); Soroush needs no proxy. One runtime dep (`requests`; `segno` only for QR).
- Callback data capped at 64 bytes (`tg.btn` enforces). Callback tokens are truncated to fit and resolved by exact/prefix match (`_resolve_admin_peer_name`, `_resolve_admin_account`, `_resolve_config_for_user`); pick lists capped at 50 rows.
- Text-input flows (`flows.py`) are per-chat `self._state[chat_id]`; non-admin input in an admin state clears state and falls through. There are no user text-input states (join is one tap, payment is one tap).
- The Configurations section (`cfgs`) lists the account's configs with the count below the account line; `cf<name>` opens one with its report inline, and `cnx<`, `cnq<`, `cfh<` deliver that config's file, QR, and history. The old `cfr<` report callback still works for existing inline buttons. `cqr` stores a pending config request and notifies admins; it appears in the admin requests queue beside join requests, where approve opens the add-config flow (the user is notified when the config is created) and reject declines it. The queue shows up to 10 rows with reserved slots for both kinds, unique action buttons per request; join rows also carry a back button that refreshes the queue. Config delivery sends `.conf` as a document with a QR button (no back button) plus a QR follow-up (`segno`, `send_photo`); history output has no back button either. Unbound users tap «درخواست عضویت» and wait for admin approval.

## Soroush Plus (second platform)

`Soroush` (`vpnmeter/tg.py`) reuses the whole Telegram handler tree by
swapping only the base URL (`api.splus.ir`) — one poll thread per platform,
one shared dispatch (`CoreMixin._dispatch_on` swaps `self.tg` per update).
Soroush ids are stored negative (`_namespaced`), so one `users` row works on
either platform. The edit and delete methods also convert ids with `abs()` at
the send boundary; if Soroush rejects an edit, `show_screen()` falls back to a
fresh message. Invite = `https://splus.ir/<bot>` + `/start <token>` text
(`links.build_soroush_invite`) — no deep-link payload exists.

Split deployment: `PLATFORM=telegram` and `PLATFORM=soroush` processes share
the SQLite DB (WAL, 30s busy timeout) and the sudoers allowlist, but keep
separate offset files. `METER_ENABLED=1` belongs to exactly one process —
sampling, cap enforcement and monthly notices live in that thread.
`_notify()` drops cross-platform messages this process cannot deliver; the
owning process sends them.

## Deploy

`scripts/install.sh` (idempotent): creates `/var/lib/vpn-metering`, syncs code to `/opt/vpn-metering`, `uv sync`, installs sudoers + unit from `deploy/`, writes `.env` from example on first run, enables + starts service. Logs via `journalctl -u vpn-metering`. Tests (`tests/`, fakes for pivpn/wg, temp SQLite) run fully offline: `uv sync && uv run pytest -q`.
