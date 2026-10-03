"""Self-confirm payment flow."""

from __future__ import annotations

import logging

from .. import i18n, timeutil
from .callbacks import (
    _CB_BACK,
    _CB_PAY_PREV_2,
    _CB_PAY_PREV_3,
)

log = logging.getLogger(__name__)


class PaymentsMixin:
    # ── SELF-CONFIRM PAYMENT ──────────────────────────────────
    def _pay_confirm(self, chat_id: int, user, step: int) -> None:
        if not user:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        period = self._oldest_unpaid_period(user.peer_name)
        if period is None:
            self.tg.send_message(
                chat_id, i18n.t("pay_already_settled", period="کل حساب")
            )
            return
        due = self._lifetime_due(user.peer_name)
        if due <= 0:
            self.tg.send_message(
                chat_id, i18n.t("pay_already_settled", period="کل حساب")
            )
            return
        if step == 1:
            text = i18n.t(
                "pay_confirm_step1",
                period="کل حساب (تا امروز)",
                due=timeutil.to_fa_digits(str(due)),
            )
            kb = self.tg.keyboard(
                [
                    [self.tg.btn(i18n.t("pay_confirm_btn1"), _CB_PAY_PREV_2)],
                    [self.tg.btn(i18n.t("pay_confirm_cancel"), _CB_BACK)],
                ]
            )
            self.tg.send_message(chat_id, text, reply_markup=kb)
            return
        if step == 2:
            text = i18n.t(
                "pay_confirm_step2",
                due=timeutil.to_fa_digits(str(due)),
                period="کل حساب (تا امروز)",
            )
            kb = self.tg.keyboard(
                [
                    [self.tg.btn(i18n.t("pay_confirm_btn2"), _CB_PAY_PREV_3)],
                    [self.tg.btn(i18n.t("pay_confirm_cancel"), _CB_BACK)],
                ]
            )
            self.tg.send_message(chat_id, text, reply_markup=kb)
            return
        # step 3: record one lifetime-balancing payment against the oldest unpaid period
        try:
            rx, tx = self.db.owner_lifetime_usage(user.peer_name)
            gb = (rx + tx + 1024**3 - 1) // (1024**3)
            self.db.add_owner_payment(
                user.peer_name,
                period,
                due,
                gb,
                user.telegram_id,
                i18n.t("pay_self_note"),
            )
            self._unblock_if_settled(user.peer_name)
            self.tg.send_message(chat_id, i18n.t("pay_confirmed", period="کل حساب"))
        except Exception:
            log.exception("event=pay-confirm-error owner=%s", user.peer_name)
            self.tg.send_message(chat_id, i18n.t("error"))
