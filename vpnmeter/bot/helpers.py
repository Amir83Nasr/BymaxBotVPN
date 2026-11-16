"""Billing helpers, peer sync, update-offset persistence."""

from __future__ import annotations

import logging
import re
import secrets
import string
import time

from .. import i18n, timeutil
from ..pivpn import PivpnError

log = logging.getLogger(__name__)


class HelpersMixin:
    # ── JOIN (self-service entry) ─────────────────────────────
    def _join_begin(self, chat_id: int, from_user: dict) -> None:
        from ..pivpn import assert_name

        from_id = from_user.get("id", 0)
        if self.db.get_user(from_id):
            self._show_menu(chat_id, {"id": from_id})
            return
        pending = self.db.get_join_request(from_id)
        if pending and pending["status"] == "pending":
            self.tg.send_message(chat_id, i18n.t("join_pending"))
            return
        # auto request: no manual name entry, peer name derived from sender id
        display = (
            (from_user.get("first_name") or "")
            + " "
            + (from_user.get("last_name") or "")
        ).strip() or from_user.get("username") or None
        base = f"{'s' if from_id < 0 else 't'}{abs(from_id)}"
        want = base
        i = 2
        while self.db.get_peer(want) is not None and i < 100:
            suffix = f"-{i}"
            want = base[: 15 - len(suffix)] + suffix
            i += 1
        try:
            want = assert_name(want)
        except Exception:
            self.tg.send_message(chat_id, i18n.t("join_busy"))
            return
        try:
            self.db.upsert_join_request(from_id, display, want)
        except Exception:
            self.tg.send_message(chat_id, i18n.t("join_busy"))
            return
        self.tg.send_message(chat_id, i18n.t("join_received"))
        self._notify_admins_join(from_id, want, display)

    # ── HELPERS ───────────────────────────────────────────────
    def _period_due(self, owner_id: str, period: str) -> int:
        rx, tx, _cap = self.db.get_owner_month_total(owner_id, period)
        gb = (rx + tx + 1024**3 - 1) // (1024**3)
        gross = gb * self.cfg.price_per_gb_toman
        paid = self.db.total_paid_owner(owner_id, period)
        return max(0, gross - paid)

    def _debt_breakdown(self, owner_id: str) -> dict:
        """One source of truth: monthly / carried-over cost, payments, due."""
        rx, tx = self.db.owner_lifetime_usage(owner_id)
        gb = (rx + tx + 1024**3 - 1) // (1024**3)
        price = max(1, self.cfg.price_per_gb_toman)
        gross = gb * price
        cur_rx, cur_tx, _cap = self.db.get_owner_month_total(
            owner_id, timeutil.current_period()
        )
        month_gb = (cur_rx + cur_tx + 1024**3 - 1) // (1024**3)
        month_gross = month_gb * price
        paid = self.db.total_paid_owner_all(owner_id)
        payments = self.db.list_owner_payments(owner_id)
        return {
            "due": max(0, gross - paid),
            "gb": gb,
            "price": price,
            "gross": gross,
            "month_gb": month_gb,
            "month_gross": month_gross,
            "previous_gross": max(0, gross - month_gross),
            "paid": paid,
            "last": payments[0] if payments else None,
        }

    def _account_report(self, owner_id: str) -> list[str]:
        """Shared account/invoice report: month → monthly cost → total → due."""
        debt = self._debt_breakdown(owner_id)
        lines = [
            i18n.t(
                "billing_month", period=timeutil.period_label_fa(timeutil.current_period())
            ),
            i18n.t(
                "billing_month_usage", gb=timeutil.to_fa_digits(str(debt["month_gb"]))
            ),
            i18n.t(
                "billing_month_cost",
                amount=timeutil.format_toman_fa(debt["month_gross"]),
            ),
            i18n.t("billing_separator"),
            i18n.t("billing_total", amount=timeutil.format_toman_fa(debt["gross"])),
            i18n.t(
                "billing_total_parts",
                month=timeutil.format_toman_fa(debt["month_gross"]),
                prev=timeutil.format_toman_fa(debt["previous_gross"]),
            ),
            i18n.t("billing_paid", amount=timeutil.format_toman_fa(debt["paid"])),
        ]
        if debt["due"] > 0:
            lines.append(
                i18n.t(
                    "billing_current_due",
                    amount=timeutil.format_toman_fa(debt["due"]),
                )
            )
        else:
            lines.append(i18n.t("billing_settled"))
        if debt["last"]:
            lines.append(i18n.t("home_last_payment"))
            lines.append(
                i18n.t(
                    "home_last_payment_row",
                    date=timeutil.day_label_fa(debt["last"]["recorded_at"]),
                    amount=timeutil.format_toman_fa(debt["last"]["amount_toman"]),
                )
            )
        lines.append(i18n.t("debt_note"))
        return lines

    def _lifetime_due(self, owner_id: str, *, include_current: bool = True) -> int:
        """All-time unpaid amount. One ceil() over lifetime bytes (no per-month rounding)."""
        return self._debt_breakdown(owner_id)["due"]

    def _oldest_unpaid_period(self, owner_id: str) -> str | None:
        if self._lifetime_due(owner_id) <= 0:
            return None
        months = self.db.list_owner_months(owner_id)
        return min((m[0] for m in months), default=None)

    def _peer_due(self, peer_name: str, period: str) -> int:
        """Compatibility alias: lifetime unpaid amount (includes the given period)."""
        return self._lifetime_due(peer_name)

    def _unblock_if_settled(self, owner_id: str) -> int:
        """Re-enable peers that were auto-blocked once the owner's debt is paid.

        Only touches peers whose blocked_reason is 'unpaid' or 'cap' (auto),
        never 'admin'-blocked peers.
        """
        lifetime_due = self._lifetime_due(owner_id)
        period = timeutil.current_period()
        rx, tx, cap_gb = self.db.get_owner_month_total(owner_id, period)
        over_cap = cap_gb > 0 and (rx + tx) / (1024**3) >= cap_gb
        reenabled = 0
        for peer in self.db.list_peers_for_owner(owner_id):
            if not peer.disabled or peer.blocked_reason not in ("unpaid", "cap"):
                continue
            if peer.blocked_reason == "unpaid" and lifetime_due > 0:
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
            log.info(
                "event=peers-reenabled count=%d owner=%s", reenabled, owner_id
            )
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
        """owner base (<=9 chars) + '-' + 4 random chars => < 15 chars, valid pivpn name."""
        base = re.sub(r"[^A-Za-z0-9]", "", owner_id)[:9] or "cfg"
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
