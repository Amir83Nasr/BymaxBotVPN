"""Text-input state machine: add-user, cap, payment."""

from __future__ import annotations

import logging
import math
from typing import Any

from .. import i18n, timeutil
from ..pivpn import PivpnError
from .callbacks import (
    _CB_ADMIN_OWNER,
    _CB_BACK,
    State,
)

log = logging.getLogger(__name__)


class FlowsMixin:
    # ── TEXT-INPUT STATE MACHINE ──────────────────────────────
    def _handle_state(self, chat_id: int, msg: dict[str, Any], text: str) -> bool:
        st = self._state.get(chat_id)
        if not st:
            return False
        state = st.get("state")
        from_id = msg.get("from", {}).get("id", 0)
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
        if state == State.ADMIN_JOIN_NAME:
            self._state_join_name(chat_id, st, text)
            return True
        if state == State.ADMIN_JOIN_CAP:
            self._state_join_cap(chat_id, st, text)
            return True
        if state == State.ADMIN_CAP_VALUE:
            self._state_cap_value(chat_id, st, text)
            return True
        if state == State.ADMIN_PAY_AMOUNT:
            self._state_pay_amount(chat_id, st, text)
            return True
        if state == State.ADMIN_RENAME:
            self._state_rename(chat_id, st, text)
            return True
        return False

    def _state_add_name(self, chat_id: int, text: str) -> None:
        from ..pivpn import assert_name

        try:
            name = assert_name((text or "").strip())
        except PivpnError:
            self._ask_name(chat_id, prefix=i18n.t("admin_invalid_name"))
            return
        if self.db.get_peer(name) is not None:
            self._ask_name(chat_id, prefix=i18n.t("admin_name_taken", name=name))
            return
        self._state[chat_id] = {"state": State.ADMIN_ADD_CAP, "name": name}
        self.tg.send_message(
            chat_id,
            i18n.t("admin_prompt_cap"),
            reply_markup=self.tg.keyboard([[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]),
        )

    def _state_add_cap(self, chat_id: int, text: str) -> None:
        name = (self._state.get(chat_id) or {}).get("name")
        cap = timeutil.parse_int_fa(text)
        if cap is None or cap < 0:
            self.tg.send_message(
                chat_id,
                i18n.t("admin_invalid_number"),
                reply_markup=self.tg.keyboard(
                    [[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]
                ),
            )
            return
        if not name:
            self._state.pop(chat_id, None)
            return
        period = timeutil.current_period()
        try:
            if not self._dry_run:
                self.pivpn.add(name)
            pubkey = self._new_peer_pubkey(name) if not self._dry_run else "DRYRUN"
            ip = self._new_peer_ip(name) if not self._dry_run else "10.164.29.99"
            self.db.upsert_peer(name, pubkey, ip, timeutil.now_ts())
            self.db.set_cap(name, period, cap)
        except PivpnError as e:
            self.tg.send_message(chat_id, i18n.t("admin_add_fail", err=str(e)))
            return
        finally:
            self._state.pop(chat_id, None)
        nav_rows = [
            [self.tg.btn(i18n.t("admin_nav_detail"), _CB_ADMIN_OWNER + name[:50])],
        ]
        self._send_link_bundle(chat_id, name, nav_rows)

    def _state_join_name(self, chat_id: int, st: dict, text: str) -> None:
        from ..pivpn import assert_name

        uid = st.get("join_uid")
        req = self.db.get_join_request(uid) if uid is not None else None
        if req is None or req["status"] != "pending":
            self._state.pop(chat_id, None)
            self.tg.send_message(chat_id, i18n.t("join_admin_gone"))
            return
        try:
            name = assert_name((text or "").strip())
        except PivpnError:
            self.tg.send_message(
                chat_id,
                i18n.t("admin_invalid_name")
                + "\n\n"
                + i18n.t("admin_join_prompt_name", name=req["want_name"]),
                reply_markup=self.tg.keyboard(
                    [[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]
                ),
            )
            return
        if self.db.get_peer(name) is not None:
            self.tg.send_message(
                chat_id,
                i18n.t("admin_name_taken", name=name)
                + "\n\n"
                + i18n.t("admin_join_prompt_name", name=req["want_name"]),
                reply_markup=self.tg.keyboard(
                    [[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]
                ),
            )
            return
        st["state"] = State.ADMIN_JOIN_CAP
        st["name"] = name
        self._state[chat_id] = st
        self.tg.send_message(
            chat_id,
            i18n.t("admin_prompt_cap"),
            reply_markup=self.tg.keyboard([[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]),
        )

    def _state_join_cap(self, chat_id: int, st: dict, text: str) -> None:
        cap = timeutil.parse_int_fa(text)
        if cap is None or cap < 0:
            self.tg.send_message(
                chat_id,
                i18n.t("admin_invalid_number"),
                reply_markup=self.tg.keyboard(
                    [[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]
                ),
            )
            return
        uid = st.get("join_uid")
        name = st.get("name")
        req = self.db.get_join_request(uid) if uid is not None else None
        if req is None or req["status"] != "pending" or not name:
            self._state.pop(chat_id, None)
            self.tg.send_message(chat_id, i18n.t("join_admin_gone"))
            return
        if self.db.get_peer(name) is not None:
            self._state.pop(chat_id, None)
            self.tg.send_message(chat_id, i18n.t("admin_name_taken", name=name))
            return
        period = timeutil.current_period()
        try:
            if not self._dry_run:
                self.pivpn.add(name)
                pubkey = self._new_peer_pubkey(name)
                ip = self._new_peer_ip(name)
            else:
                pubkey, ip = "DRYRUN", "10.164.29.99"
            self.db.upsert_peer(name, pubkey, ip, timeutil.now_ts())
            self.db.set_cap(name, period, cap)
            self.db.bind_user(uid, name, req.get("display_name"), False)
            self.db.set_join_status(uid, "approved")
        except PivpnError as e:
            self.tg.send_message(chat_id, i18n.t("admin_add_fail", err=str(e)))
            return
        finally:
            self._state.pop(chat_id, None)

        cap_label = (
            i18n.t("admin_cap_unlimited")
            if cap == 0
            else f"{timeutil.to_fa_digits(str(cap))} گیگابایت"
        )
        self._notify(uid, i18n.t("join_approved", peer=name))
        self.tg.send_message(
            chat_id,
            i18n.t("join_admin_approved", peer=name)
            + f"\n📈 سقف: {cap_label}",
        )
        try:
            user = self.db.get_user(uid)
            if user:
                self._send_profile_config(uid, user, name)
        except Exception:
            pass

    def _state_cap_value(self, chat_id: int, st: dict, text: str) -> None:
        cap = timeutil.parse_int_fa(text)
        if cap is None or cap < 0:
            self.tg.send_message(chat_id, i18n.t("admin_invalid_number"))
            return
        self.db.set_cap(st["peer"], timeutil.current_period(), cap)
        cap_label = (
            i18n.t("admin_cap_unlimited")
            if cap == 0
            else timeutil.to_fa_digits(str(cap))
        )
        self.tg.send_message(
            chat_id,
            i18n.t(
                "admin_cap_ok",
                peer=st["peer"],
                period=timeutil.period_label_fa(timeutil.current_period()),
                cap=cap_label,
            ),
        )
        self._state.pop(chat_id, None)

    def _state_pay_amount(self, chat_id: int, st: dict, text: str) -> None:
        # A3: single question — gb auto-derived from amount
        amt = timeutil.parse_int_fa(text)
        if amt is None or amt <= 0:
            self.tg.send_message(chat_id, i18n.t("admin_invalid_number"))
            return
        price = max(1, self.cfg.price_per_gb_toman)
        gb = math.ceil(amt / price)
        self.db.add_payment(
            st["peer"],
            timeutil.current_period(),
            amt,
            gb,
            st.get("admin_id", 0),
        )
        try:
            self._unblock_if_settled(st["peer"])
        except Exception:
            log.exception("event=pay-unblock-error peer=%s", st["peer"])
        # keep the user's balance transparent when admin records a payment
        from ..tg import TelegramError

        due = self._debt_breakdown(st["peer"])["due"]
        for u in self.db.list_users_for_peer(st["peer"]):
            try:
                self._notify(
                    u.telegram_id,
                    i18n.t(
                        "admin_payment_notice",
                        amount=timeutil.format_toman_fa(amt),
                        due=timeutil.format_toman_fa(due),
                    ),
                    self._user_menu_kb(),
                )
            except TelegramError:
                continue
        self.tg.send_message(
            chat_id,
            i18n.t(
                "admin_payment_ok",
                peer=st["peer"],
                period=timeutil.period_label_fa(timeutil.current_period()),
            )
            + f" ({timeutil.to_fa_digits(str(gb))} گیگ)",
        )
        self._state.pop(chat_id, None)

    def _state_rename(self, chat_id: int, st: dict, text: str) -> None:
        peer_name = st.get("peer")
        new_name = (text or "").strip()
        if not peer_name:
            self._state.pop(chat_id, None)
            return
        if not new_name:
            self.tg.send_message(
                chat_id,
                i18n.t("admin_rename_empty"),
                reply_markup=self.tg.keyboard(
                    [[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]
                ),
            )
            return
        self.db.set_peer_display_name(peer_name, new_name)
        self._state.pop(chat_id, None)
        self.tg.send_message(
            chat_id,
            i18n.t("admin_rename_ok", peer=peer_name, name=new_name),
        )
        self._admin_owner_detail(chat_id, peer_name)
