"""Metering engine.

Responsibilities:
  - Periodically sample cumulative wg counters per peer.
  - Convert cumulative -> per-tick delta, tolerating counter resets (wg resets
    its byte counter to 0 on peer disconnect/reconnect or wg-quick restart).
  - Fold deltas into the current billing month in SQLite.
  - At month rollover, finalize the previous month.

Why sample wg instead of parsing `pivpn -c`:
  `wg show all dump` gives authoritative cumulative rx/tx per peer since the
  wg interface started or the peer was (re)added. `pivpn -c` is human-formatted
  and rounds to MiB/GiB.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass

from . import timeutil
from .db import DB
from .pivpn import Pivpn

log = logging.getLogger(__name__)


def _safe_delta(prev: int, cur: int) -> int:
    """Return max(0, cur - prev) but treat counter-reset (cur < prev) as cur.

    A reset means the cumulative counter went back to 0 (peer re-handshook
    after a wg restart); the honest interpretation is 'cur' bytes since last
    sample, not negative.
    """
    if cur < prev:
        # reset detected
        return cur
    return cur - prev


@dataclass
class MeterResult:
    live: int
    peers: int
    sampled: int
    deltas_applied: int
    rolled_over: bool
    error: str = ""


class Meter:
    def __init__(
        self, db: DB, pivpn: Pivpn, *, clock: Callable[[], int] = timeutil.now_ts
    ) -> None:
        self._db = db
        self._pivpn = pivpn
        self._clock = clock
        self._lock = threading.RLock()

    def tick(self) -> MeterResult:
        """Sample counters once, fold deltas into the current month."""
        sampled = 0
        applied = 0
        with self._lock:
            now = self._clock()
            period = timeutil.period_for(now)
            try:
                live = self._pivpn.wg_show()
            except Exception as exc:
                log.warning("event=wg-show-error err=%s", exc)
                return MeterResult(
                    live=0,
                    peers=0,
                    sampled=0,
                    deltas_applied=0,
                    rolled_over=False,
                    error=str(exc)[:500],
                )

            # Build a {pubkey: LiveTransfer} for cross-reference with our peers.
            by_key = {p.public_key: p for p in live}
            peers = self._db.list_peers()
            for peer in peers:
                lt = by_key.get(peer.public_key)
                if lt is None:
                    # peer not currently handshook (offline) -> no delta
                    continue
                sampled += 1
                last = self._db.last_usage_point(peer.name)
                if last is None:
                    self._db.record_usage_point(
                        peer.name, lt.rx_bytes, lt.tx_bytes, now
                    )
                    continue
                else:
                    _ts, prev_rx, prev_tx = last
                drx = _safe_delta(prev_rx, lt.rx_bytes)
                dtx = _safe_delta(prev_tx, lt.tx_bytes)
                if drx > 0 or dtx > 0:
                    self._db.record_usage_point(
                        peer.name, lt.rx_bytes, lt.tx_bytes, now
                    )
                    self._db.add_month_delta(peer.name, period, drx, dtx)
                    applied += 1
            rolled = self._maybe_rollover(period)
        return MeterResult(
            live=len(live),
            peers=len(peers),
            sampled=sampled,
            deltas_applied=applied,
            rolled_over=rolled,
        )

    def _maybe_rollover(self, current_period: str) -> bool:
        """Finalize any month older than current that isn't finalized yet."""
        rolled = False
        for m in list(self._db.list_months_all()):  # type: ignore[attr-defined]
            if m.period < current_period and not m.finalized:
                self._db.finalize_period(m.peer_name, m.period)
                rolled = True
        return rolled

    def maybe_block_over_cap(self, cfg) -> int:
        """Disable peers that have exceeded their cap (if enforce_pay_before_use).

        Returns count of peers newly blocked. Cap of 0 means unlimited.
        """
        if not cfg.enforce_pay_before_use:
            return 0
        blocked = 0
        period = timeutil.current_period()
        for owner_id in self._db.list_owner_ids():
            if _is_block_exempt(owner_id, cfg):
                continue
            # 1) hard cap on current period
            rx, tx, cap_gb = self._db.get_owner_month_total(owner_id, period)
            if cap_gb > 0:
                used = (rx + tx) / (1024**3)
                if used >= cap_gb:
                    blocked += self._enforce_block_owner(owner_id, "cap")
                    continue
            # 2) any lifetime unpaid amount (all months, not just the previous one)
            all_rx, all_tx = self._db.owner_lifetime_usage(owner_id)
            if all_rx + all_tx > 0:
                gb = (all_rx + all_tx + 1024**3 - 1) // (1024**3)
                gross = gb * cfg.price_per_gb_toman
                if gross > self._db.total_paid_owner_all(owner_id):
                    blocked += self._enforce_block_owner(owner_id, "unpaid")
        return blocked

    def _enforce_block_owner(self, owner_id: str, reason: str) -> int:
        blocked = 0
        for peer in self._db.list_peers_for_owner(owner_id):
            if self._enforce_block(peer.name, reason):
                blocked += 1
        return blocked

    def _enforce_block(self, peer_name: str, reason: str) -> bool:
        """Block via pivpn -off if not already disabled in our state. Returns True if newly blocked."""
        peer = self._db.get_peer(peer_name)
        if peer is None or peer.disabled:
            return False
        try:
            self._pivpn.disable(peer_name)
            self._db.set_peer_blocked(peer_name, True, reason)
            log.info("event=peer-blocked peer=%s reason=%s", peer_name, reason)
            return True
        except Exception as exc:
            log.error("event=peer-block-error peer=%s err=%s", peer_name, exc)
            return False


def billing_due_toman(cfg, month_row) -> int:
    """Compute the toman amount still owed for a finalized month row.

    Rule: ceil(total_bytes / GiB) * price_per_gb - sum(payments).
    Floor at 0.
    """
    total = month_row.rx_bytes + month_row.tx_bytes
    gb = (total + 1024**3 - 1) // (1024**3)  # ceil
    if gb <= 0:
        return 0
    # NOTE: payments are subtracted at the call site (we don't have db here).
    return gb * cfg.price_per_gb_toman


def _is_block_exempt(owner_id: str, cfg) -> bool:
    prefixes = getattr(cfg, "block_exempt_owner_prefixes", ())
    return any(
        owner_id == prefix or owner_id.startswith(f"{prefix}.") for prefix in prefixes
    )
