"""User views: home, config delivery, billing."""

from __future__ import annotations

import logging
import os

from .. import i18n, timeutil
from .callbacks import (
    _CB_BACK,
    _CB_BILLING,
    _CB_CONNECT,
    _CB_CONNECT_PEER,
    _CB_PAY_PREV,
)

log = logging.getLogger(__name__)


class UserMixin:
    # ── HOME (main menu) ─────────────────────────────────────
    def _send_home(self, chat_id: int, user) -> None:
        """Active-user home: logo + greeting + status + 2 menu buttons."""
        if not user:
            self.tg.send_message(
                chat_id, i18n.t("not_authorized", admin=self._admin_contact_label(chat_id))
            )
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
            [
                self.tg.btn(i18n.t("menu_config"), _CB_CONNECT),
                self.tg.btn(i18n.t("menu_account"), _CB_BILLING),
            ]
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

        lines = [i18n.t("home_greeting", name=user.display_name or "کاربر")]
        lines.append(
            i18n.t("home_status_blocked") if blocked else i18n.t("home_status_active")
        )

        # usage (with cap-aware title + optional progress bar)
        lines.append("")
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

        # debt — one lifetime figure with its calculation, always transparent
        debt = self._debt_breakdown(user.peer_name)
        due = debt["due"]
        lines.append("")
        lines.append(i18n.t("home_debt_title"))
        if due > 0:
            lines.append(
                i18n.t("home_debt_amount", amount=timeutil.format_toman_fa(due))
            )
        else:
            lines.append(i18n.t("home_account_settled"))
        lines.append("")
        lines.append(
            i18n.t(
                "debt_formula",
                gb=timeutil.to_fa_digits(str(debt["gb"])),
                price=timeutil.format_toman_fa(debt["price"]),
                paid=timeutil.format_toman_fa(debt["paid"]),
            )
        )
        if debt["last"]:
            lines.append("")
            lines.append(i18n.t("home_last_payment"))
            lines.append(
                i18n.t(
                    "home_last_payment_row",
                    date=timeutil.day_label_fa(debt["last"]["recorded_at"]),
                    amount=timeutil.format_toman_fa(debt["last"]["amount_toman"]),
                )
            )
        lines.append("")
        lines.append(i18n.t("debt_note"))
        lines.append("")
        lines.append(
            i18n.t("home_support", handle="@" + self.cfg.telegram_support_handle)
        )
        return "\n".join(lines)

    # ── CONFIG (دریافت کانفیگ) ───────────────────────────────
    def _show_connect(self, chat_id: int, user) -> None:
        if not user:
            self.tg.send_message(
                chat_id, i18n.t("not_authorized", admin=self._admin_contact_label(chat_id))
            )
            return
        peers = self.db.list_peers_for_owner(user.peer_name)
        if not peers:
            self.tg.send_message(chat_id, i18n.t("config_missing"))
            return
        if len(peers) == 1:
            self._send_profile_config(chat_id, user, peers[0].name)
            return
        rows = [
            [self.tg.btn(f"⚙️ {p.display_name or p.name}", _CB_CONNECT_PEER + p.name)]
            for p in peers
        ]
        rows.append([self.tg.btn(i18n.t("back"), _CB_BACK)])
        self.tg.send_message(
            chat_id, i18n.t("connect_pick"), reply_markup=self.tg.keyboard(rows)
        )

    # ── BILLING (مصرف و حساب) ────────────────────────────────
    def _show_billing(self, chat_id: int, user) -> None:
        if not user:
            self.tg.send_message(
                chat_id, i18n.t("not_authorized", admin=self._admin_contact_label(chat_id))
            )
            return
        debt = self._debt_breakdown(user.peer_name)
        lines = [i18n.t("billing_title"), *self._account_report(user.peer_name)]
        rows = []
        if debt["due"] > 0:
            rows.append([self.tg.btn(i18n.t("billing_pay_btn"), _CB_PAY_PREV)])
        markup = self.tg.keyboard(rows) if rows else None
        self.tg.send_message(
            chat_id, i18n.with_header("\n".join(lines)), reply_markup=markup
        )
