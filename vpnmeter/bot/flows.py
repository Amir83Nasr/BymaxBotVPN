"""Text-input state machine: rename, add-user, pay, cap, broadcast."""

from __future__ import annotations

import logging
import math
from typing import Any

from .. import i18n, timeutil
from ..links import build_link, make_token
from ..pivpn import PivpnError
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
        if state == State.USER_JOIN_NAME:
            self._state_join_name(chat_id, msg, text)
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
        if state == State.ADMIN_LIST_SEARCH:
            self._state.pop(chat_id, None)
            self._admin_list(chat_id, 0, (text or "").strip())
            return True
        if state == State.ADMIN_ADD_PROFILE_LABEL:
            owner = st.get("peer", "")
            label = (text or "").strip()[:30]
            self._admin_add_profile_create(chat_id, owner, label)
            return True
        return False

    def _state_join_name(self, chat_id: int, msg: dict[str, Any], text: str) -> None:
        from ..pivpn import assert_name

        from_id = msg.get("from", {}).get("id", 0)
        if self.db.get_user(from_id):
            self._state.pop(chat_id, None)
            self._show_menu(chat_id, msg.get("from", {}))
            return
        pending = self.db.get_join_request(from_id)
        if pending and pending["status"] == "pending":
            self._state.pop(chat_id, None)
            self.tg.send_message(chat_id, i18n.t("join_pending"))
            return
        try:
            name = assert_name((text or "").strip())
        except PivpnError:
            self.tg.send_message(chat_id, i18n.t("join_invalid_name"))
            return
        if self.db.get_peer(name) is not None:
            self.tg.send_message(chat_id, i18n.t("join_name_taken"))
            return
        display = (
            (msg.get("from", {}).get("first_name") or "")
            + ""
            + (msg.get("from", {}).get("last_name") or "")
        ).strip()
        try:
            self.db.upsert_join_request(from_id, display or None, name)
        except Exception:
            self._state.pop(chat_id, None)
            self.tg.send_message(chat_id, i18n.t("join_busy"))
            return
        self._state.pop(chat_id, None)
        self.tg.send_message(chat_id, i18n.t("join_received"))
        self._notify_admins_join(from_id, name, display or None)

    def _state_rename(self, chat_id: int, st: dict, from_id: int, text: str) -> None:
        user = self.db.get_user(from_id)
        peer = self._owner_peer(user, st.get("peer", ""))
        if peer is None:
            self._state.pop(chat_id, None)
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        label = (text or "").strip()
        if not label or len(label) > 30:
            self.tg.send_message(chat_id, i18n.t("profile_rename_len"))
            return
        self.db.set_peer_display_name(peer.name, label)
        self._state.pop(chat_id, None)
        self.tg.send_message(chat_id, i18n.t("profile_rename_ok", label=label))

    def _state_add_name(self, chat_id: int, text: str) -> None:
        try:
            from ..pivpn import assert_name

            name = assert_name(text)
        except PivpnError as e:
            self.tg.send_message(chat_id, f"{e}")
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
            self.tg.send_message(chat_id, "عدد معتبر وارد کنید.")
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
            # A9: auto-issue invite link right after creation
            try:
                token = make_token()
                self.db.create_ephemeral(token, name, self.cfg.ephemeral_ttl_hours)
                link = build_link(self._bot_username, token)
                self.tg.send_message(
                    chat_id,
                    i18n.t(
                        "admin_link_ok", ttl=str(self.cfg.ephemeral_ttl_hours), url=link
                    ),
                )
            except Exception:
                log.exception("event=auto-link-error owner=%s", owner_id)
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
            self.tg.send_message(chat_id, "عدد معتبر وارد کنید.")
            return
        self.db.set_owner_cap(st["peer"], timeutil.current_period(), cap)
        self.tg.send_message(
            chat_id,
            i18n.t(
                "admin_cap_ok",
                peer=st["peer"],
                period=timeutil.period_label_fa(timeutil.current_period()),
                cap=str(cap),
            ),
        )
        self._state.pop(chat_id, None)

    def _state_pay_amount(self, chat_id: int, st: dict, text: str) -> None:
        # A3: single question — gb auto-derived from amount
        try:
            amt = int(text)
            if amt <= 0:
                raise ValueError
        except ValueError:
            self.tg.send_message(chat_id, "مبلغ به عدد صحیح تومان وارد شود.")
            return
        price = max(1, self.cfg.price_per_gb_toman)
        gb = math.ceil(amt / price)
        self.db.add_owner_payment(
            st["peer"],
            timeutil.current_period(),
            amt,
            gb,
            st.get("admin_id", 0),
        )
        try:
            self._unblock_if_settled(st["peer"])
        except Exception:
            log.exception("event=pay-unblock-error owner=%s", st["peer"])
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

    def _state_pay_gb(self, chat_id: int, st: dict, text: str) -> None:
        # legacy fallback (kept for in-flight states from before upgrade)
        try:
            gb = int(text)
            if gb < 0:
                raise ValueError
        except ValueError:
            self.tg.send_message(chat_id, "عدد صحیح وارد کنید.")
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
                "admin_payment_ok",
                peer=st["peer"],
                period=timeutil.period_label_fa(timeutil.current_period())
            ),
        )
        self._state.pop(chat_id, None)

    def _state_broadcast(self, chat_id: int, text: str) -> None:
        # A7: preview + confirm instead of immediate send
        if not (text or "").strip():
            self.tg.send_message(chat_id, "متن خالی است.")
            return
        self._admin_broadcast_preview(chat_id, text)
