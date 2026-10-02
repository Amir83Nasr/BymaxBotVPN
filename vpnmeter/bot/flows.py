"""Text-input state machine: rename, add-user, pay, cap, broadcast."""

from __future__ import annotations

import logging
from typing import Any

from .. import i18n, timeutil
from ..pivpn import PivpnError
from ..tg import TelegramError
from .callbacks import State

log = logging.getLogger(__name__)


class FlowsMixin:
    # ── TEXT-INPUT STATE MACHINE ──────────────────────────────
    def _handle_state(self, chat_id: int, msg: dict[str, Any], text: str) -> bool:
        st = self._state.get(chat_id)
        if not st:
            return False
        state = st.get("state")
        from_id = msg.get("from", {}).get("id", 0)
        if state == State.USER_RENAME:
            self._state_rename(chat_id, st, from_id, text)
            return True
        if not self._is_admin(
            "soroush" if from_id < 0 else "telegram", abs(from_id)
        ):
            self._state.pop(chat_id, None)
            return False

        if state == State.ADMIN_ADD_NAME:
            self._state_add_name(chat_id, text)
            return True
        if state == State.ADMIN_ADD_CAP:
            self._state_add_cap(chat_id, text)
            return True
        if state == State.ADMIN_CAP_VALUE:
            self._state_cap_value(chat_id, st, text)
            return True
        if state == State.ADMIN_PAY_AMOUNT:
            self._state_pay_amount(chat_id, st, text)
            return True
        if state == State.ADMIN_PAY_GB:
            self._state_pay_gb(chat_id, st, text)
            return True
        if state == State.ADMIN_BROADCAST:
            self._state_broadcast(chat_id, text)
            return True
        return False

    def _state_rename(self, chat_id: int, st: dict, from_id: int, text: str) -> None:
        user = self.db.get_user(from_id)
        peer = self._owner_peer(user, st.get("peer", ""))
        if peer is None:
            self._state.pop(chat_id, None)
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        label = (text or "").strip()
        if not label or len(label) > 30:
            self.tg.send_message(chat_id, "🔴 نام باید بین ۱ تا ۳۰ کاراکتر باشد.")
            return
        self.db.set_peer_display_name(peer.name, label)
        self._state.pop(chat_id, None)
        self.tg.send_message(chat_id, i18n.t("profile_rename_ok", label=label))

    def _state_add_name(self, chat_id: int, text: str) -> None:
        try:
            from ..pivpn import assert_name

            name = assert_name(text)
        except PivpnError as e:
            self.tg.send_message(chat_id, f"🔴 `{e}`")
            return
        # remember name, ask for cap
        self._state[chat_id] = {"state": State.ADMIN_ADD_CAP, "name": name}
        self.tg.send_message(chat_id, i18n.t("admin_prompt_cap"))

    def _state_add_cap(self, chat_id: int, text: str) -> None:
        st = self._state[chat_id]
        name = st["name"]
        try:
            cap = int(text)
            if cap < 0:
                raise ValueError
        except ValueError:
            self.tg.send_message(chat_id, "🔴 عدد معتبر وارد کنید.")
            return
        try:
            if not self._dry_run:
                self.pivpn.add(name)
            pubkey = self._new_peer_pubkey(name) if not self._dry_run else "DRYRUN"
            ip = self._new_peer_ip(name) if not self._dry_run else "10.164.29.99"
            self.db.upsert_peer(name, pubkey, ip, timeutil.now_ts())
            owner_id = self.db.get_owner_id_for_peer(name) or name
            self.db.set_owner_cap(owner_id, timeutil.current_period(), cap)
            self.tg.send_message(chat_id, i18n.t("admin_add_ok", name=name))
        except PivpnError as e:
            self.tg.send_message(chat_id, i18n.t("admin_add_fail", err=str(e)))
        finally:
            self._state.pop(chat_id, None)

    def _state_cap_value(self, chat_id: int, st: dict, text: str) -> None:
        try:
            cap = int(text)
            if cap < 0:
                raise ValueError
        except ValueError:
            self.tg.send_message(chat_id, "🔴 عدد معتبر وارد کنید.")
            return
        self.db.set_owner_cap(st["peer"], timeutil.current_period(), cap)
        self.tg.send_message(
            chat_id,
            i18n.t(
                "admin_cap_ok",
                peer=st["peer"],
                period=timeutil.current_period(),
                cap=str(cap),
            ),
        )
        self._state.pop(chat_id, None)

    def _state_pay_amount(self, chat_id: int, st: dict, text: str) -> None:
        try:
            amt = int(text)
            if amt <= 0:
                raise ValueError
        except ValueError:
            self.tg.send_message(chat_id, "🔴 مبلغ به عدد صحیح تومان وارد شود.")
            return
        st["state"] = State.ADMIN_PAY_GB
        st["amount"] = amt
        self.tg.send_message(chat_id, i18n.t("admin_prompt_payment_gb"))

    def _state_pay_gb(self, chat_id: int, st: dict, text: str) -> None:
        try:
            gb = int(text)
            if gb < 0:
                raise ValueError
        except ValueError:
            self.tg.send_message(chat_id, "🔴 عدد صحیح وارد کنید.")
            return
        self.db.add_owner_payment(
            st["peer"],
            timeutil.current_period(),
            st["amount"],
            gb,
            st.get("admin_id", 0),
        )
        self.tg.send_message(
            chat_id,
            i18n.t(
                "admin_payment_ok", peer=st["peer"], period=timeutil.current_period()
            ),
        )
        self._state.pop(chat_id, None)

    def _state_broadcast(self, chat_id: int, text: str) -> None:
        # send to all bound users (no media)
        users = []
        for owner in self.db.list_owner_ids():
            users += self.db.list_users_for_owner(owner)
        sent = 0
        for u in users:
            try:
                self._sender_for(u.telegram_id).send_message(u.telegram_id, text)
                sent += 1
            except TelegramError as e:
                log.warning(
                    "event=broadcast-error user=%s err=%s", u.telegram_id, e
                )
        from .callbacks import _CB_ADMIN
        kb = self.tg.keyboard([[self.tg.btn(i18n.t("back"), _CB_ADMIN)]])
        self.tg.send_message(chat_id, f"✅ پیام به {sent} کاربر ارسال شد.", reply_markup=kb)
        self._state.pop(chat_id, None)
