"""User views: home, connection, billing, payment history, support."""

from __future__ import annotations

import logging
import os

from .. import i18n, timeutil
from .callbacks import (
    _CB_BACK,
    _CB_BILLING,
    _CB_CONNECT,
    _CB_CONNECT_PEER,
    _CB_PAY_HISTORY,
    _CB_PAY_PREV,
    _CB_PROFILE_CONFIG,
    _CB_PROFILE_QR,
    _CB_PROFILES,
    _CB_SUPPORT,
)

log = logging.getLogger(__name__)


class UserMixin:
    # ── HOME (main menu) ─────────────────────────────────────
    def _send_home(self, chat_id: int, user) -> None:
        """Active-user home: logo + greeting + status + 4 menu buttons."""
        if not user:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        text = self._home_summary(user)
        kb = self._user_menu_kb()
        path = getattr(self.cfg, "brand_logo_path", "")
        if path and os.path.isfile(path):
            try:
                with open(path, "rb") as f:
                    self.tg.send_photo(
                        chat_id, f.read(), caption=text, reply_markup=kb
                    )
                return
            except Exception:
                log.warning("event=brand-logo-error fallback=text")
        self.tg.send_message(chat_id, text, reply_markup=kb)

    def _user_menu_rows(self):
        return [
            [self.tg.btn(i18n.t("menu_connect"), _CB_CONNECT)],
            [self.tg.btn(i18n.t("menu_billing"), _CB_BILLING)],
            [self.tg.btn(i18n.t("menu_profiles"), _CB_PROFILES)],
            [self.tg.btn(i18n.t("menu_support"), _CB_SUPPORT)],
        ]

    def _user_menu_kb(self):
        return self.tg.keyboard(self._user_menu_rows())

    def _home_summary(self, user) -> str:
        period = timeutil.current_period()
        rx, tx, cap_gb = self.db.get_owner_month_total(user.peer_name, period)
        total = rx + tx
        peers = self.db.list_peers_for_owner(user.peer_name)
        blocked = any(p.disabled for p in peers)
        due = self._lifetime_due(user.peer_name)
        payments = self.db.list_owner_payments(user.peer_name)

        lines = [i18n.t("home_greeting", name=user.display_name or "کاربر")]
        lines.append(
            i18n.t("home_status_blocked") if blocked else i18n.t("home_status_active")
        )

        # usage (with cap-aware title + optional progress bar)
        used_gb = total / (1024**3)
        used_fa = timeutil.to_fa_digits(f"{used_gb:.1f}")
        if cap_gb > 0:
            if used_gb >= cap_gb:
                title = i18n.t("home_usage_over")
            elif used_gb >= cap_gb * 0.9:
                title = i18n.t("home_usage_warn")
            else:
                title = i18n.t("home_usage_title")
            lines.append(title)
            lines.append(
                i18n.t(
                    "home_usage_with_cap",
                    used=used_fa,
                    cap=timeutil.to_fa_digits(str(cap_gb)),
                )
            )
            lines.append(timeutil.usage_bar(used_gb / cap_gb))
        else:
            lines.append(i18n.t("home_usage_title"))
            lines.append(i18n.t("home_usage_no_cap", used=used_fa))

        # debt
        if due > 0:
            lines.append(i18n.t("home_debt_title"))
            lines.append(
                i18n.t("home_debt_amount", amount=timeutil.format_toman_fa(due))
            )
        else:
            lines.append(i18n.t("home_account_title"))
            lines.append(i18n.t("home_account_settled"))

        # last payment (skip when none)
        if payments:
            pay = payments[0]
            lines.append(i18n.t("home_last_payment"))
            lines.append(
                i18n.t(
                    "home_last_payment_row",
                    date=timeutil.day_label_fa(pay["recorded_at"]),
                    amount=timeutil.format_toman_fa(pay["amount_toman"]),
                )
            )

        return "\n".join(lines)

    # ── CONNECT (اتصال من) ───────────────────────────────────
    def _show_connect(self, chat_id: int, user) -> None:
        if not user:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        peers = self.db.list_peers_for_owner(user.peer_name)
        if not peers:
            self.tg.send_message(chat_id, i18n.t("profile_no_data"))
            return
        if len(peers) == 1:
            self._show_connect_peer(chat_id, user, peers[0].name)
            return
        rows = [
            [self.tg.btn(p.display_name or p.name, _CB_CONNECT_PEER + p.name)]
            for p in peers
        ]
        rows.append([self.tg.btn(i18n.t("back"), _CB_BACK)])
        self.tg.send_message(
            chat_id, i18n.t("connect_pick"), reply_markup=self.tg.keyboard(rows)
        )

    def _show_connect_peer(self, chat_id: int, user, peer_name: str) -> None:
        peer = self._owner_peer(user, peer_name)
        if peer is None:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        name = peer.display_name or peer.name
        peers = self.db.list_peers_for_owner(user.peer_name)
        rows = [
            [
                self.tg.btn(
                    i18n.t("connect_get_config"), _CB_PROFILE_CONFIG + peer.name
                ),
                self.tg.btn(i18n.t("connect_show_qr"), _CB_PROFILE_QR + peer.name),
            ],
        ]
        if len(peers) > 1:
            rows.append([self.tg.btn(i18n.t("connect_other"), _CB_CONNECT)])
        rows.append([self.tg.btn(i18n.t("back"), _CB_BACK)])
        self.tg.send_message(
            chat_id,
            i18n.t("connect_profile_title", name=name),
            reply_markup=self.tg.keyboard(rows),
        )

    # ── BILLING (مصرف و حساب) ────────────────────────────────
    def _show_billing(self, chat_id: int, user) -> None:
        if not user:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        period = timeutil.current_period()
        rx, tx, _cap = self.db.get_owner_month_total(user.peer_name, period)
        total = rx + tx
        gb = (total + 1024**3 - 1) // (1024**3) if total > 0 else 0
        gross = gb * self.cfg.price_per_gb_toman
        due = self._lifetime_due(user.peer_name)

        lines = [
            i18n.t("billing_title"),
            i18n.t("billing_period", period=timeutil.period_label_fa(period)),
            "",
            i18n.t("billing_usage"),
            i18n.t("billing_usage_gb", gb=timeutil.to_fa_digits(str(gb))),
            "",
            i18n.t("billing_cost"),
            i18n.t("billing_cost_amount", amount=timeutil.format_toman_fa(gross)),
            "",
            i18n.t("billing_debt"),
        ]
        if due > 0:
            lines.append(
                i18n.t("billing_debt_amount", amount=timeutil.format_toman_fa(due))
            )
        else:
            lines.append(i18n.t("billing_settled"))

        lines.append("")
        lines.append(i18n.t("billing_history"))
        months = self.db.list_owner_months(user.peer_name)
        for mperiod, mrx, mtx, _mcap in months[:12]:
            mtot = mrx + mtx
            mgb = (mtot + 1024**3 - 1) // (1024**3) if mtot > 0 else 0
            mgross = mgb * self.cfg.price_per_gb_toman
            mpaid = self.db.total_paid_owner(user.peer_name, mperiod)
            mdue = max(0, mgross - mpaid)
            lines.append(
                i18n.t(
                    "billing_history_row",
                    label=self._history_label(mperiod),
                    used=timeutil.to_fa_digits(str(mgb)),
                    cost=timeutil.format_toman_fa(mgross),
                )
            )
            lines.append(
                i18n.t("billing_history_debt")
                if mdue > 0
                else i18n.t("billing_history_settled")
            )

        rows = []
        if due > 0:
            rows.append([self.tg.btn(i18n.t("billing_pay_btn"), _CB_PAY_PREV)])
        rows.append([self.tg.btn(i18n.t("billing_history_btn"), _CB_PAY_HISTORY)])
        rows.append([self.tg.btn(i18n.t("back"), _CB_BACK)])
        self.tg.send_message(
            chat_id, "\n".join(lines), reply_markup=self.tg.keyboard(rows)
        )

    def _history_label(self, period: str) -> str:
        """Month name; append year only when it differs from the current year."""
        cur = timeutil.current_period()
        py = timeutil.parse_period(period)[0]
        cy = timeutil.parse_period(cur)[0]
        label = timeutil.month_name_fa(period)
        if py != cy:
            label += f" {timeutil.to_fa_digits(str(py))}"
        return label

    # ── PAY HISTORY (سابقه پرداخت) ──────────────────────────
    def _show_pay_history(self, chat_id: int, user) -> None:
        if not user:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        payments = self.db.list_owner_payments(user.peer_name)
        if not payments:
            self.tg.send_message(
                chat_id,
                i18n.t("pay_history_empty"),
                reply_markup=self.tg.keyboard(
                    [[self.tg.btn(i18n.t("back"), _CB_BILLING)]]
                ),
            )
            return
        lines = [i18n.t("pay_history_title"), ""]
        for pay in payments:
            lines.append(
                i18n.t(
                    "pay_history_row",
                    date=timeutil.day_label_fa(pay["recorded_at"]),
                    amount=timeutil.format_toman_fa(pay["amount_toman"]),
                )
            )
        kb = self.tg.keyboard([[self.tg.btn(i18n.t("back"), _CB_BILLING)]])
        self.tg.send_message(chat_id, "\n".join(lines), reply_markup=kb)

    # ── SUPPORT ──────────────────────────────────────────────
    def _show_support(self, chat_id: int) -> None:
        kb = self.tg.keyboard([[self.tg.btn(i18n.t("back"), _CB_BACK)]])
        self.tg.send_message(
            chat_id,
            i18n.t("support_text", admin_handle="@" + self.cfg.support_handle),
            reply_markup=kb,
        )
