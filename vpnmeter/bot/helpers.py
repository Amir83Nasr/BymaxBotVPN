"""Billing helpers, peer sync, update-offset persistence."""

from __future__ import annotations

import logging
import re
import secrets
import string
import time

from .. import i18n, timeutil
from ..pivpn import PivpnError
from .context import ScreenCtx

log = logging.getLogger(__name__)


class HelpersMixin:
    # ── JOIN (self-service entry) ─────────────────────────────
    def _join_begin(
        self, chat_id: int, from_user: dict, *, ctx: ScreenCtx | None = None
    ) -> None:
        from ..pivpn import assert_name

        from_id = from_user.get("id", 0)
        if self.db.get_user(from_id):
            self._show_menu(chat_id, {"id": from_id}, ctx=ctx)
            return
        pending = self.db.get_join_request(from_id)
        if pending and pending["status"] == "pending":
            self._notice_or_toast(ctx, chat_id, i18n.t("toast_pending"))
            return
        # auto request: no manual name entry, peer name derived from sender id
        display = (
            (from_user.get("first_name") or "")
            + " "
            + (from_user.get("last_name") or "")
        ).strip() or from_user.get("username") or None
        base = f"{'s' if from_id < 0 else 't'}{abs(from_id)}"
        want = base[:32]
        i = 2
        while self.db.get_peer(want) is not None and i < 100:
            suffix = f"-{i}"
            want = base[: 32 - len(suffix)] + suffix
            i += 1
        try:
            want = assert_name(want)
        except Exception:
            self._notice_or_toast(ctx, chat_id, i18n.t("toast_busy"))
            return
        try:
            self.db.upsert_join_request(from_id, display, want)
        except Exception:
            self._notice_or_toast(ctx, chat_id, i18n.t("toast_busy"))
            return
        self._notice_or_toast(ctx, chat_id, i18n.t("toast_join_received"))
        self._notify_admins_join(from_id, want, display)

    # ── HELPERS ───────────────────────────────────────────────
    def _period_due(self, peer_name: str, period: str) -> int:
        rx, tx, _cap = self.db.get_peer_month_total(peer_name, period)
        gb = (rx + tx + 1024**3 - 1) // (1024**3)
        gross = gb * self.cfg.price_per_gb_toman
        paid = self.db.total_paid(peer_name, period)
        return max(0, gross - paid)

    def _debt_breakdown(self, peer_name: str) -> dict:
        """One source of truth: monthly / carried-over cost, payments, due."""
        rx, tx = self.db.lifetime_usage(peer_name)
        gb = (rx + tx + 1024**3 - 1) // (1024**3)
        price = max(1, self.cfg.price_per_gb_toman)
        gross = gb * price
        cur_rx, cur_tx, _cap = self.db.get_peer_month_total(
            peer_name, timeutil.current_period()
        )
        month_gb = (cur_rx + cur_tx + 1024**3 - 1) // (1024**3)
        month_gross = month_gb * price
        paid = self.db.total_paid_all(peer_name)
        payments = self.db.list_payments(peer_name)
        return {
            "due": max(0, gross - paid),
            "gb": gb,
            "price": price,
            "gross": gross,
            "month_gb": month_gb,  # billed (ceil) GB — keep money math integral
            "month_used_bytes": cur_rx + cur_tx,  # exact bytes for display
            "month_gross": month_gross,
            "previous_gross": max(0, gross - month_gross),
            "paid": paid,
            "last": payments[0] if payments else None,
        }

    def _owner_debt_breakdown(self, account_id: str) -> dict:
        """Account-level debt aggregated over all of its configurations."""
        rx, tx = self.db.owner_lifetime_usage(account_id)
        gb = (rx + tx + 1024**3 - 1) // (1024**3)
        price = max(1, self.cfg.price_per_gb_toman)
        cur_rx, cur_tx, _cap = self.db.get_owner_month_total(
            account_id, timeutil.current_period()
        )
        month_gb = (cur_rx + cur_tx + 1024**3 - 1) // (1024**3)
        paid = self.db.total_paid_owner_all(account_id)
        payments = self.db.list_owner_payments(account_id)
        return {
            "due": max(0, gb * price - paid),
            "gb": gb,
            "price": price,
            "month_gb": month_gb,  # billed (ceil) GB — keep money math integral
            "month_used_bytes": cur_rx + cur_tx,  # exact bytes for display
            "paid": paid,
            "last": payments[0] if payments else None,
        }

    def _owner_report(self, account_id: str, *, include_due: bool = True) -> list[str]:
        """Shared account report across every configuration of that account."""
        debt = self._owner_debt_breakdown(account_id)
        lines = [
            i18n.t(
                "billing_month",
                period=timeutil.period_label_fa(timeutil.current_period()),
            ),
            i18n.t(
                "billing_month_usage",
                gb=timeutil.format_gb_fa(debt["month_used_bytes"]),
            ),
            i18n.t(
                "billing_month_cost",
                amount=timeutil.format_toman_fa(debt["month_gb"] * debt["price"]),
            ),
        ]
        if include_due:
            lines.append("")
            if debt["due"] > 0:
                lines.append(
                    i18n.t(
                        "billing_current_due",
                        amount=timeutil.format_toman_fa(debt["due"]),
                    )
                )
            else:
                lines.append(i18n.t("billing_settled"))
        lines.append("")
        lines.append(
            i18n.t("billing_rate_note", price=timeutil.format_toman_fa(debt["price"]))
        )
        return lines

    def _account_report(
        self, peer_name: str, *, include_due: bool = True
    ) -> list[str]:
        """Shared account report: current month, due, and current rate."""
        debt = self._debt_breakdown(peer_name)
        lines = [
            i18n.t(
                "billing_month", period=timeutil.period_label_fa(timeutil.current_period())
            ),
            i18n.t(
                "billing_month_usage",
                gb=timeutil.format_gb_fa(debt["month_used_bytes"]),
            ),
            i18n.t(
                "billing_month_cost",
                amount=timeutil.format_toman_fa(debt["month_gross"]),
            ),
        ]
        if include_due:
            lines.append("")
            if debt["due"] > 0:
                lines.append(
                    i18n.t(
                        "billing_current_due",
                        amount=timeutil.format_toman_fa(debt["due"]),
                    )
                )
            else:
                lines.append(i18n.t("billing_settled"))
        lines.append("")
        lines.append(
            i18n.t("billing_rate_note", price=timeutil.format_toman_fa(debt["price"]))
        )
        return lines

    def _usage_history_lines(self, peer_name: str, limit: int = 6) -> list[str]:
        """Month-by-month usage lines (most recent first), up to `limit` months."""
        rows = self.db.list_months(peer_name, limit=limit)
        if not rows:
            return [i18n.t("usage_history_empty")]
        current = timeutil.current_period()
        lines: list[str] = []
        total_bytes = 0
        for row in rows:
            used_bytes = row.rx_bytes + row.tx_bytes
            total_bytes += used_bytes
            used_gb = timeutil.format_gb_fa(used_bytes)
            if row.cap_gb > 0:
                cap = i18n.t(
                    "usage_history_cap",
                    cap=timeutil.to_fa_digits(str(row.cap_gb)),
                )
            else:
                cap = i18n.t("usage_history_cap_unlimited")
            mark = i18n.t("usage_history_current") if row.period == current else ""
            lines.append(
                i18n.t(
                    "usage_history_row",
                    period=timeutil.period_label_fa(row.period),
                    gb=used_gb,
                    cap=cap,
                    mark=mark,
                )
            )
        lines.append("")
        lines.append(
            i18n.t("usage_history_total", gb=timeutil.format_gb_fa(total_bytes))
        )
        return lines

    def _resolve_admin_peer_name(self, token: str) -> str | None:
        """Resolve callback peer token to canonical peer name (handles truncation)."""
        if not token:
            return None
        peer = self.db.get_peer(token)
        if peer is not None:
            return peer.name
        matches = [p.name for p in self.db.list_peers() if p.name.startswith(token)]
        if len(matches) == 1:
            return matches[0]
        return None

    def _resolve_config_for_user(self, user, token: str):
        """Resolve a possibly truncated callback token to the user's config."""
        if not user or not token:
            return None
        configs = self.db.list_peers_for_owner(user.account_id)
        for peer in configs:
            if peer.name == token:
                return peer
        matches = [p for p in configs if p.name.startswith(token)]
        return matches[0] if len(matches) == 1 else None

    def _resolve_admin_account(self, token: str) -> str | None:
        """Resolve a callback token to an account id (handles truncation)."""
        if not token:
            return None
        accounts = self.db.list_owner_ids()
        if token in accounts:
            return token
        matches = [a for a in accounts if a.startswith(token)]
        return matches[0] if len(matches) == 1 else None

    @staticmethod
    def _admin_cb(prefix: str, peer_name: str) -> str:
        """Build admin callback data within Telegram's 64-byte limit."""
        return prefix + peer_name[: max(0, 64 - len(prefix))]

    def _lifetime_due(self, peer_name: str, *, include_current: bool = True) -> int:
        """All-time unpaid amount. One ceil() over lifetime bytes (no per-month rounding)."""
        return self._debt_breakdown(peer_name)["due"]

    def _oldest_unpaid_period(self, peer_name: str) -> str | None:
        if self._lifetime_due(peer_name) <= 0:
            return None
        months = self.db.list_months(peer_name)
        return min((m.period for m in months), default=None)

    def _owner_payment_plan(
        self, account_id: str, due: int
    ) -> list[tuple[str, str, int, int]]:
        """Split an account payment into per-configuration payment rows.

        Payments are stored per peer, so each configuration with an outstanding
        balance gets a row against its oldest unpaid period. Integer shares keep
        the recorded total exactly equal to the account's displayed due.
        """
        outstanding: list[tuple[str, str, int, int]] = []
        for peer in self.db.list_peers_for_owner(account_id):
            debt = self._debt_breakdown(peer.name)
            period = self._oldest_unpaid_period(peer.name)
            if debt["due"] > 0 and period:
                outstanding.append((peer.name, period, debt["due"], debt["gb"]))
        share_total = sum(item[2] for item in outstanding)
        if share_total <= 0:
            return []
        amounts = [due * item[2] // share_total for item in outstanding]
        amounts[-1] += due - sum(amounts)
        return [
            (peer, period, amount, gb)
            for (peer, period, _share, gb), amount in zip(
                outstanding, amounts, strict=True
            )
        ]

    def _peer_due(self, peer_name: str, period: str) -> int:
        """Compatibility alias: lifetime unpaid amount (includes the given period)."""
        return self._lifetime_due(peer_name)

    def _unblock_if_settled(self, account_id: str) -> int:
        """Re-enable an account's auto-blocked configurations once settled.

        Only touches configurations whose blocked_reason is 'unpaid' or 'cap';
        admin-blocked ones are never re-enabled here.
        """
        due = self._owner_debt_breakdown(account_id)["due"]
        rx, tx, cap_gb = self.db.get_owner_month_total(
            account_id, timeutil.current_period()
        )
        over_cap = cap_gb > 0 and (rx + tx) / (1024**3) >= cap_gb
        reenabled = 0
        for peer in self.db.list_peers_for_owner(account_id):
            if not peer.disabled or peer.blocked_reason not in ("unpaid", "cap"):
                continue
            if peer.blocked_reason == "unpaid" and due > 0:
                continue
            if peer.blocked_reason == "cap" and over_cap:
                continue
            try:
                self.pivpn.enable(peer.name)
                self.db.set_peer_blocked(peer.name, False, "")
                reenabled += 1
            except PivpnError as e:
                log.warning("event=reenable-error peer=%s err=%s", peer.name, e)
        if reenabled:
            log.info("event=peers-reenabled count=%d account=%s", reenabled, account_id)
        return reenabled

    def _reload_peers(self) -> int:
        """Sync peers table from pivpn -l (idempotent)."""
        try:
            peers = self.pivpn.list_peers()
        except PivpnError as e:
            log.warning("event=peers-reload-error err=%s", e)
            return 0
        # cross-reference with wg show for allowed_ip
        try:
            live = self.pivpn.wg_show()
            ip_by_key = {lt.public_key: lt.allowed_ip for lt in live}
        except PivpnError:
            ip_by_key = {}
        n = 0
        for p in peers:
            ip = p.allowed_ip or ip_by_key.get(p.public_key, "")
            self.db.upsert_peer(p.name, p.public_key, ip, p.created_at)
            n += 1
        return n

    def _new_peer_ip(self, name: str, attempts: int = 6) -> str:
        """Resolve a freshly-added peer's IP, with retry + config-file fallback."""
        for _ in range(attempts):
            try:
                return self.pivpn.allowed_ip_for(name)
            except PivpnError:
                time.sleep(2)
        try:
            cfg = self.pivpn.read_client_config(name)
            for line in cfg.splitlines():
                line = line.strip()
                if line.lower().startswith("address"):
                    ip = line.split("=", 1)[1].strip().split("/")[0].strip()
                    if re.match(r"^\d{1,3}(?:\.\d{1,3}){3}$", ip):
                        return ip
        except PivpnError:
            pass
        raise PivpnError(f"could not resolve IP for new peer {name!r}")

    def _new_peer_pubkey(self, name: str, attempts: int = 6) -> str:
        for _ in range(attempts):
            try:
                return self.pivpn.peer_public_key(name)
            except PivpnError:
                time.sleep(2)
        raise PivpnError(f"could not resolve public key for new peer {name!r}")

    @staticmethod
    def _gen_profile_name(owner_id: str) -> str:
        """owner base + '-' + 4 random chars, kept within 32-char name limit."""
        base = re.sub(r"[^A-Za-z0-9]", "", owner_id)[:20] or "cfg"
        suffix = "".join(
            secrets.choice(string.ascii_lowercase + string.digits) for _ in range(4)
        )
        return f"{base}-{suffix}"

    def _load_offset(self) -> int:
        return self._load_offset_from(self._offset_path)

    def _load_offset_from(self, path: str) -> int:
        try:
            with open(path, encoding="utf-8") as f:
                return int(f.read().strip() or "0")
        except (FileNotFoundError, ValueError):
            return 0

    def _save_offset(self, offset: int) -> None:
        self._save_offset_to(self._offset_path, offset)

    def _save_offset_to(self, path: str, offset: int) -> None:
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(str(offset))
        except OSError as e:
            log.warning("event=offset-save-error err=%s", e)
