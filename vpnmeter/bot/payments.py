"""Self-confirm payment: one tap settles the whole account's debt."""

from __future__ import annotations

import logging

from .. import i18n, timeutil
from .callbacks import _CB_BILLING, _CB_CONFIGS
from .context import ScreenCtx

log = logging.getLogger(__name__)


class PaymentsMixin:
    # ── SELF-CONFIRM PAYMENT (single step) ─────────────────────
    def _pay_confirm(
        self, chat_id: int, user, *, ctx: ScreenCtx | None = None
    ) -> None:
        if not user:
            self.tg.send_message(
                chat_id, i18n.t("not_authorized", admin=self._admin_contact_label(chat_id))
            )
            return
        account = user.account_id
        due = self._owner_debt_breakdown(account)["due"]
        plan = self._owner_payment_plan(account, due) if due > 0 else []
        if not plan:
            self.tg.send_message(chat_id, i18n.t("pay_already_settled"))
            return
        try:
            note = i18n.t("pay_self_note")
            for peer_name, period, amount, gb_paid in plan:
                self.db.add_payment(
                    peer_name, period, amount, gb_paid, user.telegram_id, note
                )
            self._unblock_if_settled(account)
            after = self._owner_debt_breakdown(account)["due"]
            payments = self.db.list_owner_payments(account)
            last = payments[0] if payments else None
            self._screen(
                ctx,
                chat_id,
                i18n.t(
                    "pay_confirmed",
                    due=timeutil.format_toman_fa(after),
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
            log.exception("event=pay-confirm-error account=%s", account)
            self.tg.send_message(chat_id, i18n.t("error"))
