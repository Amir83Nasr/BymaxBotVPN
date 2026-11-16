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
