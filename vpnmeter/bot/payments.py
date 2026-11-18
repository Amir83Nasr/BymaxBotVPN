"""Self-confirm payment: one tap settles the whole outstanding debt."""

from __future__ import annotations

import logging

from .. import i18n, timeutil
from .callbacks import _CB_BILLING, _CB_CONFIGS

log = logging.getLogger(__name__)


class PaymentsMixin:
    # ── SELF-CONFIRM PAYMENT (single step) ─────────────────────
    def _pay_confirm(self, chat_id: int, user) -> None:
        if not user:
            self.tg.send_message(
                chat_id, i18n.t("not_authorized", admin=self._admin_contact_label(chat_id))
            )
            return
        peer = self._selected_config(user)
        if peer is None:
            self.tg.send_message(chat_id, i18n.t("config_missing"))
            return
        peer_name = peer.name
        period = self._oldest_unpaid_period(peer_name)
        due = self._lifetime_due(peer_name)
        if period is None or due <= 0:
            self.tg.send_message(chat_id, i18n.t("pay_already_settled"))
            return
        try:
            debt = self._debt_breakdown(peer_name)
            self.db.add_payment(
                peer_name,
                period,
                due,
                debt["gb"],
                user.telegram_id,
                i18n.t("pay_self_note"),
            )
            self._unblock_if_settled(user.account_id)
            after = self._debt_breakdown(peer_name)
            last = after["last"]
            self.tg.send_message(
                chat_id,
                i18n.t(
                    "pay_confirmed",
                    due=timeutil.format_toman_fa(after["due"]),
                    date=timeutil.day_label_fa(last["recorded_at"]) if last else "—",
                ),
                reply_markup=self.tg.keyboard(
                    [
                        [
                            self.tg.btn(i18n.t("menu_configs"), _CB_CONFIGS),
                            self.tg.btn(i18n.t("menu_account"), _CB_BILLING),
                        ]
                    ]
                ),
            )
        except Exception:
            log.exception("event=pay-confirm-error peer=%s", peer_name)
            self.tg.send_message(chat_id, i18n.t("error"))
