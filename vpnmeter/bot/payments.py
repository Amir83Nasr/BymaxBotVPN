"""Self-confirm payment: one tap settles the whole outstanding debt."""

from __future__ import annotations

import logging

from .. import i18n, timeutil

log = logging.getLogger(__name__)


class PaymentsMixin:
    # ── SELF-CONFIRM PAYMENT (single step) ─────────────────────
    def _pay_confirm(self, chat_id: int, user) -> None:
        if not user:
            self.tg.send_message(
                chat_id, i18n.t("not_authorized", admin=self._admin_contact_label(chat_id))
            )
            return
        period = self._oldest_unpaid_period(user.peer_name)
        due = self._lifetime_due(user.peer_name)
        if period is None or due <= 0:
            self.tg.send_message(chat_id, i18n.t("pay_already_settled"))
            return
        try:
            debt = self._debt_breakdown(user.peer_name)
            self.db.add_owner_payment(
                user.peer_name,
                period,
                due,
                debt["gb"],
                user.telegram_id,
                i18n.t("pay_self_note"),
            )
            self._unblock_if_settled(user.peer_name)
            after = self._debt_breakdown(user.peer_name)
            last = after["last"]
            self.tg.send_message(
                chat_id,
                i18n.t(
                    "pay_confirmed",
                    due=timeutil.format_toman_fa(after["due"]),
                    date=timeutil.day_label_fa(last["recorded_at"]) if last else "—",
                ),
                reply_markup=self._user_menu_kb(),
            )
        except Exception:
            log.exception("event=pay-confirm-error owner=%s", user.peer_name)
            self.tg.send_message(chat_id, i18n.t("error"))
