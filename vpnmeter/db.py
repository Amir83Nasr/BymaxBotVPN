"""SQLite persistence layer.

Schema (versioned in the `schema_version` pragma):
  - peers:        one row per pivpn configuration, owned by an account
  - users:        one telegram user bound to an account, with a selected config
  - usage_points: raw cumulative wg counters sampled each tick (audit)
  - months:       billing period aggregates per configuration (metered truth)
  - payments:     admin/self-confirm payments per configuration per month
  - ephemeral_links: signed tokens mapping -> (config, expiry)
  - join_requests:  pending/approved/rejected account join requests
  - config_requests: pending/approved/rejected extra-configuration requests
"""

from __future__ import annotations

import os
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from .owners import normalize_owner_id, owner_id_for_peer

SCHEMA_VERSION = 3

_SCHEMA = """
CREATE TABLE IF NOT EXISTS peers (
    name            TEXT PRIMARY KEY,          -- pivpn client / configuration name
    owner_id        TEXT NOT NULL DEFAULT '',  -- owning account id
    public_key      TEXT NOT NULL,
    allowed_ip      TEXT NOT NULL,             -- e.g. 10.164.29.4
    created_at      INTEGER NOT NULL,          -- unix seconds (pivpn creation)
    disabled        INTEGER NOT NULL DEFAULT 0, -- 0 enabled, 1 disabled
    display_name    TEXT,                      -- user-chosen label (defaults to name)
    blocked_reason  TEXT NOT NULL DEFAULT ''   -- 'admin' | 'cap' | 'unpaid' | ''
);

CREATE TABLE IF NOT EXISTS users (
    telegram_id     INTEGER PRIMARY KEY,
    peer_name       TEXT NOT NULL,             -- bound account id (legacy column name)
    selected_peer   TEXT NOT NULL DEFAULT '',  -- currently selected configuration
    display_name    TEXT,
    bound_at        INTEGER NOT NULL,
    is_admin        INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS ephemeral_links (
    token           TEXT PRIMARY KEY,
    peer_name       TEXT NOT NULL REFERENCES peers(name),
    created_at      INTEGER NOT NULL,
    expires_at      INTEGER NOT NULL,
    used            INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS usage_points (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    peer_name       TEXT NOT NULL REFERENCES peers(name),
    ts              INTEGER NOT NULL,
    rx_bytes        INTEGER NOT NULL,          -- cumulative wg bytes received
    tx_bytes        INTEGER NOT NULL           -- cumulative wg bytes sent
);
CREATE INDEX IF NOT EXISTS idx_usage_peer_ts ON usage_points(peer_name, ts);

CREATE TABLE IF NOT EXISTS months (
    peer_name       TEXT NOT NULL REFERENCES peers(name),
    period          TEXT NOT NULL,             -- Jalali 'YYYY-MM' (Asia/Tehran)
    rx_bytes        INTEGER NOT NULL DEFAULT 0,-- metered delta this period
    tx_bytes        INTEGER NOT NULL DEFAULT 0,
    cap_gb          INTEGER NOT NULL DEFAULT 0,-- 0 = unlimited
    carried_over    INTEGER NOT NULL DEFAULT 0,-- ms since last finalize
    finalized       INTEGER NOT NULL DEFAULT 0,-- 1 once rolled into next period
    PRIMARY KEY (peer_name, period)
);

CREATE TABLE IF NOT EXISTS payments (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    peer_name       TEXT NOT NULL REFERENCES peers(name),
    period          TEXT NOT NULL,
    amount_toman    INTEGER NOT NULL,
    gb_paid         INTEGER NOT NULL,          -- how many GB this payment covers
    note            TEXT,
    recorded_by     INTEGER NOT NULL,          -- telegram admin id
    recorded_at     INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_payments_peer ON payments(peer_name, period);

CREATE TABLE IF NOT EXISTS meta (
    key             TEXT PRIMARY KEY,
    value           TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS join_requests (
    telegram_id     INTEGER PRIMARY KEY,
    display_name    TEXT,
    want_name       TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'pending',
    requested_at    INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS config_requests (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    telegram_id     INTEGER NOT NULL,
    account_id      TEXT NOT NULL,
    display_name    TEXT,
    status          TEXT NOT NULL DEFAULT 'pending',
    requested_at    INTEGER NOT NULL
);
"""


@dataclass
class Peer:
    name: str  # configuration / pivpn client name
    owner_id: str  # owning account id
    public_key: str
    allowed_ip: str
    created_at: int
    disabled: bool
    display_name: str = ""
    blocked_reason: str = ""


@dataclass
class User:
    telegram_id: int
    account_id: str  # bound account id (users.peer_name for compatibility)
    selected_peer: str  # currently selected configuration of that account
    display_name: str | None
    bound_at: int
    is_admin: bool


@dataclass
class MonthRow:
    peer_name: str
    period: str
    rx_bytes: int
    tx_bytes: int
    cap_gb: int
    finalized: bool


class DB:
    """Thread-safe wrapper. One writer connection (guarded by a lock)."""

    def __init__(self, path: str) -> None:
        self._path = path
        self._lock = threading.RLock()
        parent = os.path.dirname(os.path.abspath(path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False, timeout=30.0)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._migrate()

    def _migrate(self) -> None:
        with self._lock:
            old_version = self._conn.execute("PRAGMA user_version").fetchone()[0]
            self._conn.executescript(_SCHEMA)
            self._ensure_users_owner_schema()
            self._ensure_column("users", "selected_peer", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column("peers", "owner_id", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column("peers", "display_name", "TEXT")
            self._ensure_column("peers", "blocked_reason", "TEXT NOT NULL DEFAULT ''")
            self._conn.execute(
                "UPDATE peers SET display_name=name WHERE display_name IS NULL OR display_name=''"
            )
            if old_version < SCHEMA_VERSION:
                self._restore_account_links()
            self._cleanup_orphans()
            if old_version < SCHEMA_VERSION:
                self._conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            self._conn.commit()

    def _ensure_column(self, table: str, column: str, definition: str) -> None:
        cols = {
            row["name"] for row in self._conn.execute(f"PRAGMA table_info({table})")
        }
        if column not in cols:
            self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    def _ensure_users_owner_schema(self) -> None:
        fks = self._conn.execute("PRAGMA foreign_key_list(users)").fetchall()
        if not fks:
            return
        self._conn.commit()
        self._conn.execute("PRAGMA foreign_keys=OFF")
        try:
            self._conn.execute("BEGIN")
            self._conn.execute(
                """CREATE TABLE users_new (
                    telegram_id     INTEGER PRIMARY KEY,
                    peer_name       TEXT NOT NULL,
                    selected_peer   TEXT NOT NULL DEFAULT '',
                    display_name    TEXT,
                    bound_at        INTEGER NOT NULL,
                    is_admin        INTEGER NOT NULL DEFAULT 0
                )"""
            )
            self._conn.execute(
                """INSERT INTO users_new(telegram_id, peer_name, display_name, bound_at, is_admin)
                   SELECT telegram_id, peer_name, display_name, bound_at, is_admin FROM users"""
            )
            self._conn.execute("DROP TABLE users")
            self._conn.execute("ALTER TABLE users_new RENAME TO users")
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
        finally:
            self._conn.execute("PRAGMA foreign_keys=ON")

    def _restore_account_links(self) -> None:
        """Rebuild account ownership and per-user configuration selection.

        Handles both legacy layouts: peers whose owner_id was flattened to the
        peer name, and user bindings that pointed at a configuration instead
        of the owning account.
        """
        owners = {
            row["name"]: row["owner_id"]
            for row in self._conn.execute("SELECT name, owner_id FROM peers").fetchall()
        }
        for name, owner_id in owners.items():
            if not owner_id or owner_id == name:
                expected = owner_id_for_peer(name)
                if expected != owner_id:
                    self._conn.execute(
                        "UPDATE peers SET owner_id=? WHERE name=?", (expected, name)
                    )
                owners[name] = expected
        for row in self._conn.execute(
            "SELECT telegram_id, peer_name FROM users"
        ).fetchall():
            bound = row["peer_name"]
            if bound in owners:
                account_id, selected = owners[bound], bound
            else:
                account_id = owner_id_for_peer(bound)
                selected = ""
            if account_id not in owners.values():
                rep = self.representative_peer_for_owner(account_id)
                if rep is not None:
                    selected = rep
                elif bound != account_id:
                    account_id = bound
            if (
                not selected
                or owners.get(selected) != account_id
            ):
                selected = self.representative_peer_for_owner(account_id) or ""
            self._conn.execute(
                "UPDATE users SET peer_name=?, selected_peer=? WHERE telegram_id=?",
                (account_id, selected, row["telegram_id"]),
            )

    def _cleanup_orphans(self) -> None:
        """Remove broken rows that reference non-existent accounts or configs."""
        self._conn.execute(
            "DELETE FROM users WHERE peer_name='' OR peer_name NOT IN "
            "(SELECT DISTINCT owner_id FROM peers)"
        )
        self._conn.execute(
            "UPDATE users SET selected_peer='' WHERE selected_peer!='' "
            "AND selected_peer NOT IN (SELECT name FROM peers)"
        )
        self._conn.execute(
            "DELETE FROM ephemeral_links WHERE peer_name NOT IN (SELECT name FROM peers)"
        )
        self._conn.execute(
            "DELETE FROM usage_points WHERE peer_name NOT IN (SELECT name FROM peers)"
        )
        self._conn.execute(
            "DELETE FROM months WHERE peer_name NOT IN (SELECT name FROM peers)"
        )
        self._conn.execute(
            "DELETE FROM payments WHERE peer_name NOT IN (SELECT name FROM peers)"
        )

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                yield self._conn
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def set_meta(self, key: str, value: str) -> None:
        with self._tx() as c:
            c.execute(
                """INSERT INTO meta(key, value) VALUES(?,?)
                   ON CONFLICT(key) DO UPDATE SET value=excluded.value""",
                (key, value),
            )

    def get_meta(self, key: str) -> str | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM meta WHERE key=?", (key,)
            ).fetchone()
        return row["value"] if row else None

    # ── PEERS / CONFIGURATIONS / ACCOUNTS ─────────────────────
    def upsert_peer(
        self,
        name: str,
        public_key: str,
        allowed_ip: str,
        created_at: int,
        *,
        account_id: str | None = None,
    ) -> None:
        """Insert/refresh one configuration; keep its owner unless one is given."""
        owner = normalize_owner_id(account_id) if account_id else owner_id_for_peer(name)
        explicit = owner if account_id else ""
        with self._tx() as c:
            c.execute(
                """INSERT INTO peers(name, owner_id, public_key, allowed_ip, created_at, disabled, display_name, blocked_reason)
                   VALUES(?,?,?,?,?,0,?, '')
                   ON CONFLICT(name) DO UPDATE SET
                     owner_id=CASE WHEN ?='' THEN peers.owner_id ELSE excluded.owner_id END,
                     public_key=excluded.public_key,
                     allowed_ip=excluded.allowed_ip,
                     created_at=excluded.created_at""",
                (name, owner, public_key, allowed_ip, created_at, name, explicit),
            )

    def set_peer_owner(self, name: str, account_id: str) -> None:
        """Assign an existing configuration to an account explicitly."""
        with self._tx() as c:
            c.execute(
                "UPDATE peers SET owner_id=? WHERE name=?",
                (normalize_owner_id(account_id), name),
            )

    def get_owner_id_for_peer(self, peer_name: str) -> str | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT owner_id FROM peers WHERE name=?", (peer_name,)
            ).fetchone()
        return row["owner_id"] if row else None

    def list_owner_ids(self) -> list[str]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT DISTINCT owner_id FROM peers WHERE owner_id!='' ORDER BY owner_id"
            ).fetchall()
        return [r["owner_id"] for r in rows]

    def list_peers_for_owner(self, owner_id: str) -> list[Peer]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM peers WHERE owner_id=? ORDER BY name", (owner_id,)
            ).fetchall()
        return [_row_to_peer(r) for r in rows]

    def representative_peer_for_owner(self, owner_id: str) -> str | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT name FROM peers WHERE owner_id=? ORDER BY name LIMIT 1",
                (owner_id,),
            ).fetchone()
        return row["name"] if row else None

    def set_peer_disabled(self, name: str, disabled: bool) -> None:
        with self._tx() as c:
            c.execute(
                "UPDATE peers SET disabled=? WHERE name=?",
                (1 if disabled else 0, name),
            )

    def set_peer_blocked(self, name: str, disabled: bool, reason: str) -> None:
        with self._tx() as c:
            c.execute(
                "UPDATE peers SET disabled=?, blocked_reason=? WHERE name=?",
                (1 if disabled else 0, reason, name),
            )

    def set_peer_display_name(self, name: str, label: str) -> None:
        with self._tx() as c:
            c.execute(
                "UPDATE peers SET display_name=? WHERE name=?",
                (label, name),
            )

    def get_peer(self, name: str) -> Peer | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM peers WHERE name=?", (name,)
            ).fetchone()
        return _row_to_peer(row) if row else None

    def list_peers(self) -> list[Peer]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM peers ORDER BY name").fetchall()
        return [_row_to_peer(r) for r in rows]

    def list_peer_names(self) -> list[str]:
        return [p.name for p in self.list_peers()]

    def delete_peer(self, name: str) -> None:
        with self._tx() as c:
            c.execute("DELETE FROM peers WHERE name=?", (name,))

    # ── USERS ─────────────────────────────────────────────────
    def _binding_for(self, name: str) -> tuple[str, str]:
        """Resolve a config name or account id to (account_id, selected config)."""
        peer = self.get_peer(name)
        if peer is not None:
            return peer.owner_id, peer.name
        account_id = owner_id_for_peer(name)
        return account_id, self.representative_peer_for_owner(account_id) or ""

    def bind_user(
        self,
        telegram_id: int,
        peer_name: str,
        display_name: str | None,
        is_admin: bool,
        *,
        selected_peer: str | None = None,
    ) -> None:
        """Bind a user to an account, selecting one of its configurations."""
        account_id, default_selected = self._binding_for(peer_name)
        current = self.get_user(telegram_id)
        selected = selected_peer or default_selected
        if not selected or self.get_owner_id_for_peer(selected) != account_id:
            selected = (
                current.selected_peer
                if current and self.get_owner_id_for_peer(current.selected_peer) == account_id
                else self.representative_peer_for_owner(account_id) or ""
            )
        with self._tx() as c:
            c.execute(
                """INSERT INTO users(telegram_id, peer_name, selected_peer, display_name, bound_at, is_admin)
                   VALUES(?,?,?,?,?,?)
                   ON CONFLICT(telegram_id) DO UPDATE SET
                     peer_name=excluded.peer_name,
                     selected_peer=excluded.selected_peer,
                     display_name=excluded.display_name,
                     is_admin=excluded.is_admin""",
                (
                    telegram_id,
                    account_id,
                    selected,
                    display_name,
                    int(time.time()),
                    1 if is_admin else 0,
                ),
            )

    def get_user(self, telegram_id: int) -> User | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM users WHERE telegram_id=?", (telegram_id,)
            ).fetchone()
        return _row_to_user(row) if row else None

    def list_users_for_owner(self, owner_id: str) -> list[User]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM users WHERE peer_name=?", (owner_id,)
            ).fetchall()
        return [_row_to_user(r) for r in rows]

    def set_selected_peer(self, telegram_id: int, peer_name: str) -> bool:
        """Select a configuration of the user's account. Returns True on success."""
        user = self.get_user(telegram_id)
        if user is None or self.get_owner_id_for_peer(peer_name) != user.account_id:
            return False
        with self._tx() as c:
            c.execute(
                "UPDATE users SET selected_peer=? WHERE telegram_id=?",
                (peer_name, telegram_id),
            )
        return True

    # ── EPHEMERAL / LINKS ─────────────────────────────────────
    def create_ephemeral(self, token: str, peer_name: str, ttl_hours: int) -> None:
        now = int(time.time())
        with self._tx() as c:
            c.execute(
                """INSERT INTO ephemeral_links(token, peer_name, created_at, expires_at, used)
                   VALUES(?,?,?,?,0)""",
                (token, peer_name, now, now + ttl_hours * 3600),
            )

    def consume_ephemeral(self, token: str) -> str | None:
        """Return peer_name if token is valid & unused (and mark used)."""
        now = int(time.time())
        with self._tx() as c:
            row = c.execute(
                "SELECT peer_name, expires_at, used FROM ephemeral_links WHERE token=?",
                (token,),
            ).fetchone()
            if row is None:
                return None
            if row["used"] or row["expires_at"] < now:
                return None
            c.execute("UPDATE ephemeral_links SET used=1 WHERE token=?", (token,))
            return row["peer_name"]

    def claim_ephemeral(
        self, token: str, telegram_id: int, display_name: str | None, is_admin: bool
    ) -> tuple[str | None, str]:
        """Atomically consume a start token and bind the Telegram user.

        Returns (account_id, reason); reason is "ok", "used", "expired", or
        "missing". account_id is None unless reason is "ok". The token's
        configuration becomes the user's selected configuration.
        """
        now = int(time.time())
        with self._tx() as c:
            row = c.execute(
                "SELECT peer_name, expires_at, used FROM ephemeral_links WHERE token=?",
                (token,),
            ).fetchone()
            if row is None:
                return None, "missing"
            if row["used"]:
                return None, "used"
            if row["expires_at"] < now:
                return None, "expired"
            account_row = c.execute(
                "SELECT owner_id FROM peers WHERE name=?", (row["peer_name"],)
            ).fetchone()
            account_id = account_row["owner_id"] if account_row else row["peer_name"]
            c.execute(
                """INSERT INTO users(telegram_id, peer_name, selected_peer, display_name, bound_at, is_admin)
                   VALUES(?,?,?,?,?,?)
                   ON CONFLICT(telegram_id) DO UPDATE SET
                     peer_name=excluded.peer_name,
                     selected_peer=excluded.selected_peer,
                     display_name=excluded.display_name,
                     bound_at=excluded.bound_at,
                     is_admin=excluded.is_admin""",
                (
                    telegram_id,
                    account_id,
                    row["peer_name"],
                    display_name,
                    now,
                    1 if is_admin else 0,
                ),
            )
            c.execute("UPDATE ephemeral_links SET used=1 WHERE token=?", (token,))
            return account_id, "ok"

    def bind_ephemeral_user(
        self, token: str, telegram_id: int, display_name: str | None, is_admin: bool
    ) -> str | None:
        """Consume a start token and bind the Telegram user to its account."""
        account_id, _reason = self.claim_ephemeral(
            token, telegram_id, display_name, is_admin
        )
        return account_id

    def revoke_ephemeral_for_owner(self, owner_id: str) -> int:
        """Invalidate every unused invite link of an account's configurations."""
        with self._tx() as c:
            cur = c.execute(
                """DELETE FROM ephemeral_links
                   WHERE used=0 AND peer_name IN
                     (SELECT name FROM peers WHERE owner_id=?)""",
                (owner_id,),
            )
            return cur.rowcount or 0

    def cleanup_expired_ephemeral(self) -> int:
        now = int(time.time())
        with self._tx() as c:
            cur = c.execute("DELETE FROM ephemeral_links WHERE expires_at < ?", (now,))
            return cur.rowcount or 0

    # ── JOIN REQUESTS (self-service, admin-approved) ─────────
    def upsert_join_request(
        self, telegram_id: int, display_name: str | None, want_name: str
    ) -> None:
        now = int(time.time())
        with self._tx() as c:
            c.execute(
                """INSERT INTO join_requests(telegram_id, display_name, want_name, status, requested_at)
                   VALUES(?,?,?,'pending',?)
                   ON CONFLICT(telegram_id) DO UPDATE SET
                     display_name=excluded.display_name,
                     want_name=excluded.want_name,
                     status='pending',
                     requested_at=excluded.requested_at""",
                (telegram_id, display_name, want_name, now),
            )

    def get_join_request(self, telegram_id: int) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM join_requests WHERE telegram_id=?", (telegram_id,)
            ).fetchone()
        return dict(row) if row else None

    def list_pending_joins(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM join_requests WHERE status='pending' ORDER BY requested_at"
            ).fetchall()
        return [dict(r) for r in rows]

    def set_join_status(self, telegram_id: int, status: str) -> None:
        with self._tx() as c:
            c.execute(
                "UPDATE join_requests SET status=? WHERE telegram_id=?",
                (status, telegram_id),
            )

    def has_pending_config_request(self, telegram_id: int, account_id: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                """SELECT 1 FROM config_requests
                   WHERE telegram_id=? AND account_id=? AND status='pending'""",
                (telegram_id, account_id),
            ).fetchone()
        return row is not None

    def add_config_request(
        self, telegram_id: int, account_id: str, display_name: str | None
    ) -> int:
        with self._tx() as c:
            cur = c.execute(
                """INSERT INTO config_requests(telegram_id, account_id, display_name, status, requested_at)
                   VALUES(?,?,?,'pending',?)""",
                (telegram_id, account_id, display_name, int(time.time())),
            )
            return int(cur.lastrowid)

    def get_config_request(self, request_id: int) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM config_requests WHERE id=?", (request_id,)
            ).fetchone()
        return dict(row) if row else None

    def list_pending_config_requests(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT * FROM config_requests WHERE status='pending'
                   ORDER BY requested_at, id"""
            ).fetchall()
        return [dict(r) for r in rows]

    def set_config_request_status(self, request_id: int, status: str) -> None:
        with self._tx() as c:
            c.execute(
                "UPDATE config_requests SET status=? WHERE id=?", (status, request_id)
            )

    # ── USAGE ─────────────────────────────────────────────────
    def record_usage_point(
        self, peer_name: str, rx_bytes: int, tx_bytes: int, ts: int | None = None
    ) -> None:
        ts = int(ts) if ts is not None else int(time.time())
        with self._tx() as c:
            c.execute(
                """INSERT INTO usage_points(peer_name, ts, rx_bytes, tx_bytes)
                   VALUES(?,?,?,?)""",
                (peer_name, ts, rx_bytes, tx_bytes),
            )

    def prune_usage_points(self, cutoff_ts: int) -> int:
        """Drop audit points older than cutoff, keeping the latest per peer.

        Rebuilds the table in place (much faster than DELETE on a multi-million
        row table). Returns the number of rows removed.
        """
        with self._lock:
            self._conn.execute("PRAGMA foreign_keys=OFF")
            try:
                self._conn.execute("BEGIN")
                total = self._conn.execute(
                    "SELECT COUNT(*) FROM usage_points"
                ).fetchone()[0]
                self._conn.execute("DROP TABLE IF EXISTS usage_points_new")
                self._conn.execute(
                    """CREATE TABLE usage_points_new (
                        id              INTEGER PRIMARY KEY AUTOINCREMENT,
                        peer_name       TEXT NOT NULL,
                        ts              INTEGER NOT NULL,
                        rx_bytes        INTEGER NOT NULL,
                        tx_bytes        INTEGER NOT NULL
                    )"""
                )
                self._conn.execute(
                    """INSERT INTO usage_points_new(peer_name, ts, rx_bytes, tx_bytes)
                       SELECT peer_name, ts, rx_bytes, tx_bytes FROM usage_points
                       WHERE ts >= ? OR (peer_name, ts) IN (
                           SELECT peer_name, MAX(ts) FROM usage_points GROUP BY peer_name
                       )""",
                    (cutoff_ts,),
                )
                self._conn.execute("DROP TABLE usage_points")
                self._conn.execute(
                    "ALTER TABLE usage_points_new RENAME TO usage_points"
                )
                self._conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_usage_peer_ts ON usage_points(peer_name, ts)"
                )
                kept = self._conn.execute(
                    "SELECT COUNT(*) FROM usage_points"
                ).fetchone()[0]
                self._conn.commit()
                return int(total) - int(kept)
            except Exception:
                self._conn.rollback()
                raise
            finally:
                self._conn.execute("PRAGMA foreign_keys=ON")

    def vacuum(self) -> None:
        with self._lock:
            self._conn.execute("VACUUM")

    def last_usage_point(self, peer_name: str) -> tuple[int, int, int] | None:
        with self._lock:
            row = self._conn.execute(
                """SELECT ts, rx_bytes, tx_bytes FROM usage_points
                   WHERE peer_name=? ORDER BY ts DESC LIMIT 1""",
                (peer_name,),
            ).fetchone()
        return (row["ts"], row["rx_bytes"], row["tx_bytes"]) if row else None

    def list_usage_points(
        self, peer_name: str, limit: int = 100
    ) -> list[tuple[int, int, int]]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT ts, rx_bytes, tx_bytes FROM usage_points
                   WHERE peer_name=? ORDER BY ts DESC LIMIT ?""",
                (peer_name, limit),
            ).fetchall()
        return [(r["ts"], r["rx_bytes"], r["tx_bytes"]) for r in rows]

    def add_month_delta(self, peer_name: str, period: str, drx: int, dtx: int) -> None:
        with self._tx() as c:
            c.execute(
                """INSERT INTO months(peer_name, period, rx_bytes, tx_bytes, cap_gb, finalized)
                   VALUES(?,?,?,?,0,0)
                   ON CONFLICT(peer_name, period) DO UPDATE SET
                     rx_bytes=months.rx_bytes + excluded.rx_bytes,
                     tx_bytes=months.tx_bytes + excluded.tx_bytes""",
                (peer_name, period, drx, dtx),
            )

    def set_cap(self, peer_name: str, period: str, cap_gb: int) -> None:
        with self._tx() as c:
            c.execute(
                """INSERT INTO months(peer_name, period, rx_bytes, tx_bytes, cap_gb, finalized)
                   VALUES(?,?,0,0,?,0)
                   ON CONFLICT(peer_name, period) DO UPDATE SET cap_gb=excluded.cap_gb""",
                (peer_name, period, cap_gb),
            )

    def get_month(self, peer_name: str, period: str) -> MonthRow | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM months WHERE peer_name=? AND period=?",
                (peer_name, period),
            ).fetchone()
        return _row_to_month(row) if row else None

    def get_peer_month_total(self, peer_name: str, period: str) -> tuple[int, int, int]:
        with self._lock:
            row = self._conn.execute(
                """SELECT COALESCE(SUM(rx_bytes),0) AS rx,
                          COALESCE(SUM(tx_bytes),0) AS tx,
                          COALESCE(MAX(cap_gb),0) AS cap
                   FROM months WHERE peer_name=? AND period=?""",
                (peer_name, period),
            ).fetchone()
        return int(row["rx"]), int(row["tx"]), int(row["cap"])

    def lifetime_usage(
        self, peer_name: str, before_period: str | None = None
    ) -> tuple[int, int]:
        """Total rx/tx across months of this peer (optionally before a period)."""
        with self._lock:
            if before_period is None:
                row = self._conn.execute(
                    """SELECT COALESCE(SUM(rx_bytes),0) AS rx,
                              COALESCE(SUM(tx_bytes),0) AS tx
                       FROM months WHERE peer_name=?""",
                    (peer_name,),
                ).fetchone()
            else:
                row = self._conn.execute(
                    """SELECT COALESCE(SUM(rx_bytes),0) AS rx,
                              COALESCE(SUM(tx_bytes),0) AS tx
                       FROM months WHERE peer_name=? AND period < ?""",
                    (peer_name, before_period),
                ).fetchone()
        return int(row["rx"]), int(row["tx"])

    def get_owner_month_total(self, owner_id: str, period: str) -> tuple[int, int, int]:
        """Aggregated usage and highest cap of every config in an account."""
        with self._lock:
            row = self._conn.execute(
                """SELECT COALESCE(SUM(m.rx_bytes),0) AS rx,
                          COALESCE(SUM(m.tx_bytes),0) AS tx,
                          COALESCE(MAX(m.cap_gb),0) AS cap
                   FROM peers p
                   LEFT JOIN months m ON m.peer_name=p.name AND m.period=?
                   WHERE p.owner_id=?""",
                (period, owner_id),
            ).fetchone()
        return int(row["rx"]), int(row["tx"]), int(row["cap"])

    def owner_lifetime_usage(
        self, owner_id: str, before_period: str | None = None
    ) -> tuple[int, int]:
        """Total rx/tx across every configuration of an account."""
        with self._lock:
            if before_period is None:
                row = self._conn.execute(
                    """SELECT COALESCE(SUM(m.rx_bytes),0) AS rx,
                              COALESCE(SUM(m.tx_bytes),0) AS tx
                       FROM peers p JOIN months m ON m.peer_name=p.name
                       WHERE p.owner_id=?""",
                    (owner_id,),
                ).fetchone()
            else:
                row = self._conn.execute(
                    """SELECT COALESCE(SUM(m.rx_bytes),0) AS rx,
                              COALESCE(SUM(m.tx_bytes),0) AS tx
                       FROM peers p JOIN months m ON m.peer_name=p.name
                       WHERE p.owner_id=? AND m.period < ?""",
                    (owner_id, before_period),
                ).fetchone()
        return int(row["rx"]), int(row["tx"])

    def list_owner_months(self, owner_id: str) -> list[tuple[str, int, int, int]]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT m.period AS period,
                          COALESCE(SUM(m.rx_bytes),0) AS rx,
                          COALESCE(SUM(m.tx_bytes),0) AS tx,
                          COALESCE(MAX(m.cap_gb),0) AS cap
                   FROM peers p JOIN months m ON m.peer_name=p.name
                   WHERE p.owner_id=?
                   GROUP BY m.period ORDER BY m.period DESC""",
                (owner_id,),
            ).fetchall()
        return [(r["period"], int(r["rx"]), int(r["tx"]), int(r["cap"])) for r in rows]

    def set_owner_cap(self, owner_id: str, period: str, cap_gb: int) -> None:
        for peer in self.list_peers_for_owner(owner_id):
            self.set_cap(peer.name, period, cap_gb)

    def list_months(self, peer_name: str, limit: int | None = None) -> list[MonthRow]:
        with self._lock:
            if limit is None:
                rows = self._conn.execute(
                    "SELECT * FROM months WHERE peer_name=? ORDER BY period DESC",
                    (peer_name,),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM months WHERE peer_name=? ORDER BY period DESC LIMIT ?",
                    (peer_name, max(0, int(limit))),
                ).fetchall()
        return [_row_to_month(r) for r in rows]

    def finalize_period(self, peer_name: str, period: str) -> None:
        with self._tx() as c:
            c.execute(
                "UPDATE months SET finalized=1 WHERE peer_name=? AND period=?",
                (peer_name, period),
            )

    # ── PAYMENTS ──────────────────────────────────────────────
    def add_payment(
        self,
        peer_name: str,
        period: str,
        amount_toman: int,
        gb_paid: int,
        recorded_by: int,
        note: str = "",
    ) -> None:
        with self._tx() as c:
            c.execute(
                """INSERT INTO payments(peer_name, period, amount_toman, gb_paid, note, recorded_by, recorded_at)
                   VALUES(?,?,?,?,?,?,?)""",
                (
                    peer_name,
                    period,
                    amount_toman,
                    gb_paid,
                    note,
                    recorded_by,
                    int(time.time()),
                ),
            )

    def total_paid(self, peer_name: str, period: str) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(SUM(amount_toman),0) AS s FROM payments WHERE peer_name=? AND period=?",
                (peer_name, period),
            ).fetchone()
        return int(row["s"])

    def total_paid_all(self, peer_name: str) -> int:
        """Lifetime payments for a peer across every period."""
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(SUM(amount_toman),0) AS s FROM payments WHERE peer_name=?",
                (peer_name,),
            ).fetchone()
        return int(row["s"])

    def total_paid_owner(self, owner_id: str, period: str) -> int:
        with self._lock:
            row = self._conn.execute(
                """SELECT COALESCE(SUM(pay.amount_toman),0) AS s
                   FROM peers p JOIN payments pay ON pay.peer_name=p.name
                   WHERE p.owner_id=? AND pay.period=?""",
                (owner_id, period),
            ).fetchone()
        return int(row["s"])

    def total_paid_owner_all(self, owner_id: str) -> int:
        """Lifetime payments across every configuration of an account."""
        with self._lock:
            row = self._conn.execute(
                """SELECT COALESCE(SUM(pay.amount_toman),0) AS s
                   FROM peers p JOIN payments pay ON pay.peer_name=p.name
                   WHERE p.owner_id=?""",
                (owner_id,),
            ).fetchone()
        return int(row["s"])

    def list_owner_payments(
        self, owner_id: str, period: str | None = None
    ) -> list[sqlite3.Row]:
        with self._lock:
            if period is None:
                return self._conn.execute(
                    """SELECT pay.* FROM peers p JOIN payments pay ON pay.peer_name=p.name
                       WHERE p.owner_id=? ORDER BY pay.recorded_at DESC""",
                    (owner_id,),
                ).fetchall()
            return self._conn.execute(
                """SELECT pay.* FROM peers p JOIN payments pay ON pay.peer_name=p.name
                   WHERE p.owner_id=? AND pay.period=? ORDER BY pay.recorded_at DESC""",
                (owner_id, period),
            ).fetchall()

    def add_owner_payment(
        self,
        owner_id: str,
        period: str,
        amount_toman: int,
        gb_paid: int,
        recorded_by: int,
        note: str = "",
    ) -> None:
        peer_name = self.representative_peer_for_owner(owner_id)
        if peer_name is None:
            raise ValueError(f"unknown account: {owner_id}")
        self.add_payment(peer_name, period, amount_toman, gb_paid, recorded_by, note)

    def total_gb_paid(self, peer_name: str, period: str) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(SUM(gb_paid),0) AS s FROM payments WHERE peer_name=? AND period=?",
                (peer_name, period),
            ).fetchone()
        return int(row["s"])

    def list_payments(
        self, peer_name: str, period: str | None = None
    ) -> list[sqlite3.Row]:
        with self._lock:
            if period is None:
                return self._conn.execute(
                    "SELECT * FROM payments WHERE peer_name=? ORDER BY recorded_at DESC",
                    (peer_name,),
                ).fetchall()
            return self._conn.execute(
                "SELECT * FROM payments WHERE peer_name=? AND period=? ORDER BY recorded_at DESC",
                (peer_name, period),
            ).fetchall()

    def list_months_all(self) -> list[MonthRow]:
        """All month rows across all peers (used by rollover scan)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM months ORDER BY period DESC, peer_name"
            ).fetchall()
        return [_row_to_month(r) for r in rows]

    def all_period_totals(self, period: str) -> list[tuple[str, int, int]]:
        """For a period, [(peer_name, rx, tx)] for all peers that have a row."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT peer_name, rx_bytes, tx_bytes FROM months WHERE period=? ORDER BY peer_name",
                (period,),
            ).fetchall()
        return [(r["peer_name"], r["rx_bytes"], r["tx_bytes"]) for r in rows]

    def all_unfinalized_periods_before(self, period: str) -> list[MonthRow]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM months WHERE period < ? AND finalized=0 ORDER BY period, peer_name",
                (period,),
            ).fetchall()
        return [_row_to_month(r) for r in rows]


def _row_to_peer(r: sqlite3.Row) -> Peer:
    keys = r.keys()
    return Peer(
        name=r["name"],
        owner_id=r["owner_id"] if "owner_id" in keys else r["name"],
        public_key=r["public_key"],
        allowed_ip=r["allowed_ip"],
        created_at=r["created_at"],
        disabled=bool(r["disabled"]),
        display_name=r["display_name"] or r["name"]
        if "display_name" in keys
        else r["name"],
        blocked_reason=r["blocked_reason"] if "blocked_reason" in keys else "",
    )


def _row_to_user(r: sqlite3.Row) -> User:
    keys = r.keys()
    return User(
        telegram_id=r["telegram_id"],
        account_id=r["peer_name"],
        selected_peer=r["selected_peer"] if "selected_peer" in keys else "",
        display_name=r["display_name"],
        bound_at=r["bound_at"],
        is_admin=bool(r["is_admin"]),
    )


def _row_to_month(r: sqlite3.Row) -> MonthRow:
    return MonthRow(
        peer_name=r["peer_name"],
        period=r["period"],
        rx_bytes=r["rx_bytes"],
        tx_bytes=r["tx_bytes"],
        cap_gb=r["cap_gb"],
        finalized=bool(r["finalized"]),
    )
