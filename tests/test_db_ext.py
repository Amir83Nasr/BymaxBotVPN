"""DB extensions: pruning, display_name, blocked_reason, owner payments."""

from __future__ import annotations

import os
import tempfile

from vpnmeter.db import DB


def _db():
    d = tempfile.mkdtemp()
    return DB(os.path.join(d, "t.db"))


def test_prune_usage_points_keeps_recent_and_latest_per_peer():
    db = _db()
    db.upsert_peer("alice", "KA", "10.1.1.2", 1)
    for i in range(1, 6):  # ts=1..5 (old)
        db.record_usage_point("alice", 1000 * i, 0, ts=i)
    db.record_usage_point("alice", 999999, 0, ts=999)  # latest baseline
    removed = db.prune_usage_points(cutoff_ts=3)
    assert removed == 2  # ts=1,2 dropped; 999 kept
    rows = db.list_usage_points("alice")
    ts = [r[0] for r in rows]
    assert 3 in ts and 4 in ts and 5 in ts and 999 in ts
    assert 1 not in ts and 2 not in ts
    assert max(ts) == 999
    db.close()


def test_display_name_and_blocked_reason_roundtrip():
    db = _db()
    db.upsert_peer("alice", "KA", "10.1.1.2", 1)
    p = db.get_peer("alice")
    assert p.display_name == "alice"
    assert p.blocked_reason == ""
    db.set_peer_display_name("alice", "لپ‌تاپ من")
    db.set_peer_blocked("alice", True, "unpaid")
    p = db.get_peer("alice")
    assert p.display_name == "لپ‌تاپ من"
    assert p.disabled is True
    assert p.blocked_reason == "unpaid"
    db.close()


def test_multiple_configs_share_one_account_with_independent_usage():
    db = _db()
    db.upsert_peer("ali.mobile", "KA", "10.1.1.2", 1)
    db.upsert_peer("ali.laptop", "KB", "10.1.1.3", 1)
    db.upsert_peer("bob", "KC", "10.1.1.4", 1)
    assert db.list_owner_ids() == ["ali", "bob"]
    assert [p.name for p in db.list_peers_for_owner("ali")] == [
        "ali.laptop",
        "ali.mobile",
    ]
    db.bind_user(100, "ali.mobile", "Ali", False)
    user = db.get_user(100)
    assert user.account_id == "ali"
    assert user.selected_peer == "ali.mobile"
    assert db.set_selected_peer(100, "ali.laptop")
    assert not db.set_selected_peer(100, "bob")
    assert db.get_user(100).selected_peer == "ali.laptop"

    period = "2026-08"
    db.add_month_delta("ali.mobile", period, 1024**3, 0)
    db.add_month_delta("ali.laptop", period, 0, 2 * 1024**3)
    assert db.get_peer_month_total("ali.mobile", period)[:2] == (1024**3, 0)
    assert db.get_peer_month_total("ali.laptop", period)[:2] == (0, 2 * 1024**3)
    assert db.get_owner_month_total("ali", period)[:2] == (1024**3, 2 * 1024**3)
    assert db.owner_lifetime_usage("ali") == (1024**3, 2 * 1024**3)

    db.add_payment("ali.mobile", period, 5000, 1, 1)
    assert db.total_paid_all("ali.mobile") == 5000
    assert db.total_paid_owner_all("ali") == 5000
    assert db.total_paid_owner_all("bob") == 0
    assert len(db.list_owner_payments("ali")) == 1
    db.close()


def test_legacy_one_to_one_database_migrates_to_account_grouping():
    import sqlite3

    path = os.path.join(tempfile.mkdtemp(), "legacy.db")
    db = DB(path)
    db.upsert_peer("ali-mob1", "KA", "10.1.1.2", 1)
    db.upsert_peer("ali-mob2", "KB", "10.1.1.3", 1)
    db.bind_user(100, "ali-mob1", "Ali", False)
    with db._tx() as c:
        c.execute("PRAGMA user_version=2")
        c.execute("UPDATE peers SET owner_id=name")
        c.execute("UPDATE users SET peer_name='ali.mob1'")
    db.close()
    raw = sqlite3.connect(path)
    raw.execute("UPDATE users SET peer_name='ali.mob1'")
    raw.commit()
    raw.close()

    migrated = DB(path)
    assert migrated.list_owner_ids() == ["ali"]
    assert len(migrated.list_peers_for_owner("ali")) == 2
    user = migrated.get_user(100)
    assert user.account_id == "ali"
    assert user.selected_peer == "ali-mob1"
    migrated.close()


def test_payments_and_usage_are_per_peer():
    db = _db()
    db.upsert_peer("alice-m1", "KA", "10.1.1.2", 1)
    db.upsert_peer("alice-m2", "KB", "10.1.1.3", 1)
    db.add_month_delta("alice-m1", "2026-07", 1024**3, 0)
    db.add_month_delta("alice-m2", "2026-08", 0, 1024**3)
    assert db.lifetime_usage("alice-m1") == (1024**3, 0)
    assert db.lifetime_usage("alice-m2") == (0, 1024**3)
    assert db.lifetime_usage("alice-m1", "2026-08") == (1024**3, 0)
    db.add_payment("alice-m1", "2026-07", 5000, 1, 1)
    db.add_payment("alice-m1", "2026-08", 15000, 2, 1)
    assert db.total_paid_all("alice-m1") == 20000
    assert db.total_paid_all("alice-m2") == 0
    db.close()
