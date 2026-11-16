"""Meter + billing + rollover tests (fully offline)."""

from __future__ import annotations

import os
import tempfile

import pytest

from tests.fakes import FakePivpn
from vpnmeter import timeutil
from vpnmeter.config import Config
from vpnmeter.db import DB
from vpnmeter.meter import Meter


@pytest.fixture
def tmpdb():
    d = tempfile.mkdtemp()
    db = DB(os.path.join(d, "t.db"))
    yield db
    db.close()


@pytest.fixture
def cfg():
    return Config(
        telegram_bot_token="x:abc",
        telegram_admin_ids=(1,),
        telegram_proxy_url="",
        poll_timeout=1,
        telegram_support_handle="support",
        data_dir="/tmp",
        db_path="/tmp/x.db",
        telegram_state_path="/tmp/s",
        pivpn_bin="/bin/true",
        wg_bin="/bin/true",
        configs_dir="/tmp",
        price_per_gb_toman=10_000,
        billing_day=1,
        enforce_pay_before_use=True,
        block_exempt_owner_prefixes=(),
        cap_default_gb=0,
        meter_interval_sec=1,
        ephemeral_ttl_hours=1,
        log_level="DEBUG",
    )


def _make_meter(tmpdb, fake):
    # Inject the fake pivpn into the Meter by monkeypatching its attribute.
    m = Meter(tmpdb, fake)
    return m


def test_meter_folds_deltas(tmpdb):
    fake = FakePivpn()
    fake.add_test_peer("alice", "KA", "10.1.1.2")
    fake.add_test_peer("bob", "KB", "10.1.1.3")
    tmpdb.upsert_peer("alice", "KA", "10.1.1.2", 1)
    tmpdb.upsert_peer("bob", "KB", "10.1.1.3", 1)
    m = _make_meter(tmpdb, fake)

    # first tick is a baseline only
    r1 = m.tick()
    assert r1.sampled == 2
    assert r1.deltas_applied == 0

    # simulate traffic: alice +1GiB rx
    fake.set_counters("alice", 1024**3, 0)
    r2 = m.tick()
    assert r2.deltas_applied == 1
    period = timeutil.current_period()
    mrow = tmpdb.get_month("alice", period)
    assert mrow.rx_bytes == 1024**3
    assert mrow.tx_bytes == 0


def test_meter_does_not_record_idle_points(tmpdb):
    fake = FakePivpn()
    fake.add_test_peer("alice", "KA", "10.1.1.2")
    tmpdb.upsert_peer("alice", "KA", "10.1.1.2", 1)
    m = _make_meter(tmpdb, fake)
    m.tick()  # baseline only
    m.tick()  # no traffic -> no new usage point
    points = tmpdb.list_usage_points("alice")
    assert len(points) == 1


def test_cap_block_records_reason(tmpdb, cfg):
    fake = FakePivpn()
    fake.add_test_peer("alice", "KA", "10.1.1.2")
    tmpdb.upsert_peer("alice", "KA", "10.1.1.2", 1)
    m = _make_meter(tmpdb, fake)
    period = timeutil.current_period()
    tmpdb.set_cap("alice", period, 1)
    m.tick()
    fake.set_counters("alice", 2 * 1024**3, 0)
    m.tick()
    assert m.maybe_block_over_cap(cfg) == 1
    assert tmpdb.get_peer("alice").blocked_reason == "cap"


def test_meter_handles_counter_reset(tmpdb):
    fake = FakePivpn()
    fake.add_test_peer("alice", "KA", "10.1.1.2")
    tmpdb.upsert_peer("alice", "KA", "10.1.1.2", 1)
    m = _make_meter(tmpdb, fake)

    m.tick()
    fake.set_counters("alice", 5 * 1024**3, 0)
    m.tick()
    # reset: counters go back below previous
    fake.set_counters("alice", 100 * 1024**2, 0)
    m.tick()
    period = timeutil.current_period()
    mrow = tmpdb.get_month("alice", period)
    assert mrow.rx_bytes == 5 * 1024**3 + 100 * 1024**2


def test_cap_blocks_peer(tmpdb, cfg):
    fake = FakePivpn()
    fake.add_test_peer("alice", "KA", "10.1.1.2")
    tmpdb.upsert_peer("alice", "KA", "10.1.1.2", 1)
    m = _make_meter(tmpdb, fake)

    period = timeutil.current_period()
    tmpdb.set_cap("alice", period, 1)  # 1 GiB cap
    m.tick()
    fake.set_counters("alice", 2 * 1024**3, 0)  # 2 GiB -> over cap
    m.tick()

    blocked = m.maybe_block_over_cap(cfg)
    assert blocked == 1
    assert "alice" in fake.disable_calls
    # idempotent: second call doesn't re-disable
    blocked2 = m.maybe_block_over_cap(cfg)
    assert blocked2 == 0


def test_no_block_when_unlimited_and_paid(tmpdb, cfg):
    fake = FakePivpn()
    fake.add_test_peer("alice", "KA", "10.1.1.2")
    tmpdb.upsert_peer("alice", "KA", "10.1.1.2", 1)
    m = _make_meter(tmpdb, fake)
    tmpdb.set_cap("alice", timeutil.current_period(), 0)
    m.tick()
    fake.set_counters("alice", 1000 * 1024**3, 0)
    m.tick()
    # pay lifetime dues so only the cap rule can block
    gb = 1000
    tmpdb.add_payment(
        "alice", timeutil.current_period(), gb * cfg.price_per_gb_toman, gb, 1
    )
    assert m.maybe_block_over_cap(cfg) == 0


def test_blocks_on_lifetime_unpaid(tmpdb, cfg):
    fake = FakePivpn()
    fake.add_test_peer("alice", "KA", "10.1.1.2")
    tmpdb.upsert_peer("alice", "KA", "10.1.1.2", 1)
    m = _make_meter(tmpdb, fake)
    old = timeutil.previous_period(timeutil.current_period())
    # old-month usage, never paid
    tmpdb.add_month_delta("alice", old, 1024**3, 0)
    assert m.maybe_block_over_cap(cfg) == 1
    assert tmpdb.get_peer("alice").blocked_reason == "unpaid"


def test_billing_due_ceil(tmpdb, cfg):
    fake = FakePivpn()
    fake.add_test_peer("alice", "KA", "10.1.1.2")
    tmpdb.upsert_peer("alice", "KA", "10.1.1.2", 1)
    m = _make_meter(tmpdb, fake)
    # 0.5 GiB -> rounds up to 1 GiB -> 10000 T
    m.tick()
    fake.set_counters("alice", 512 * 1024**2, 0)
    m.tick()
    period = timeutil.current_period()
    # use bot helper logic indirectly: compute from the meter's billing_due_toman
    from vpnmeter.meter import billing_due_toman

    mrow = tmpdb.get_month("alice", period)
    gross = billing_due_toman(cfg, mrow)
    assert gross == 10_000  # 1 GiB ceil
