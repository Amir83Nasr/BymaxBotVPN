"""Ephemeral link + user binding flow (offline)."""

from __future__ import annotations

import os
import tempfile

from vpnmeter.db import DB


def _db():
    d = tempfile.mkdtemp()
    return DB(os.path.join(d, "t.db"))


def test_ephemeral_single_use():
    db = _db()
    db.upsert_peer("alice", "K", "10.1.1.2", 1)
    db.create_ephemeral("tok", "alice", 1)
    assert db.consume_ephemeral("tok") == "alice"
    assert db.consume_ephemeral("tok") is None  # already used
    db.close()


def test_ephemeral_binding_binds_to_account_and_selects_config():
    db = _db()
    db.upsert_peer("alice-m1", "K", "10.1.1.2", 1)
    db.upsert_peer("alice-m2", "K2", "10.1.1.3", 1)
    db.create_ephemeral("tok", "alice-m1", 1)
    assert db.bind_ephemeral_user("tok", 100, "Alice", False) == "alice"
    user = db.get_user(100)
    assert user is not None
    assert user.account_id == "alice"
    assert user.selected_peer == "alice-m1"
    assert db.bind_ephemeral_user("tok", 101, "Other", False) is None
    assert db.get_user(101) is None
    db.close()


def test_ephemeral_expired():
    db = _db()
    db.upsert_peer("alice", "K", "10.1.1.2", 1)
    # ttl = 0 hours => expires immediately
    db.create_ephemeral("tok2", "alice", 0)
    # sleep would be needed; instead, simulate by direct update
    with db._tx() as c:
        c.execute("UPDATE ephemeral_links SET expires_at=1 WHERE token=?", ("tok2",))
    assert db.bind_ephemeral_user("tok2", 100, "Alice", False) is None
    db.close()


def test_user_binding():
    db = _db()
    db.upsert_peer("alice", "K", "10.1.1.2", 1)
    db.bind_user(100, "alice", "Alice", False)
    u = db.get_user(100)
    assert u is not None
    assert u.account_id == "alice"
    assert u.selected_peer == "alice"
    assert u.is_admin is False
    # rebinding to another account updates the parent account
    db.upsert_peer("bob", "K2", "10.1.1.3", 1)
    db.bind_user(100, "bob", "Alice", False)
    assert db.get_user(100).account_id == "bob"
    assert db.get_user(100).selected_peer == "bob"
    db.close()


def test_payments_sum():
    db = _db()
    db.upsert_peer("alice", "K", "10.1.1.2", 1)
    db.add_payment("alice", "2026-07", 5000, 1, 1)
    db.add_payment("alice", "2026-07", 15000, 2, 1)
    assert db.total_paid("alice", "2026-07") == 20000
    assert db.total_gb_paid("alice", "2026-07") == 3
    db.close()


def test_claim_ephemeral_reports_reason():
    db = _db()
    db.upsert_peer("alice", "K", "10.1.1.2", 1)
    assert db.claim_ephemeral("missing", 100, "A", False) == (None, "missing")
    db.create_ephemeral("tok", "alice", 1)
    assert db.claim_ephemeral("tok", 100, "A", False) == ("alice", "ok")
    assert db.claim_ephemeral("tok", 101, "B", False) == (None, "used")
    db.create_ephemeral("tok2", "alice", 1)
    with db._tx() as c:
        c.execute("UPDATE ephemeral_links SET expires_at=1 WHERE token=?", ("tok2",))
    assert db.claim_ephemeral("tok2", 102, "C", False) == (None, "expired")
    db.close()
