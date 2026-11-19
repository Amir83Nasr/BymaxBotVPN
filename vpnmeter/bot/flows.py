"""Text-input state machine: add-user, cap, payment."""

from __future__ import annotations

import logging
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
            self._flow_cancel(chat_id)
            return False

        if state == State.ADMIN_ADD_NAME:
            self._state_add_name(chat_id, text)
            return True
        if state == State.ADMIN_ADD_CAP:
            self._state_add_cap(chat_id, text)
            return True
        if state == State.ADMIN_ADD_CONFIG_NAME:
            self._state_add_config_name(chat_id, st, text)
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
        self._flow_step(
            chat_id,
            i18n.t("admin_prompt_cap"),
            reply_markup=self.tg.keyboard([[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]),
        )

    def _state_add_cap(self, chat_id: int, text: str) -> None:
        name = (self._state.get(chat_id) or {}).get("name")
        cap = timeutil.parse_int_fa(text)
        if cap is None or cap < 0:
            self._flow_step(
                chat_id,
                i18n.t("admin_invalid_number"),
                reply_markup=self.tg.keyboard(
                    [[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]
                ),
            )
            return
        if not name:
            self._state.pop(chat_id, None)
            self._flow_cancel(chat_id)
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
            result = self.tg.send_message(chat_id, i18n.t("admin_add_fail", err=str(e)))
            self._flow_finish(chat_id, result=result)
            return
        finally:
            self._state.pop(chat_id, None)
        account_id = self.db.get_owner_id_for_peer(name) or name
        nav_rows = [
            [
                self.tg.btn(
                    i18n.t("admin_nav_detail"), self._admin_cb(_CB_ADMIN_OWNER, account_id)
                )
            ],
        ]
        result = self._send_link_bundle(chat_id, name, nav_rows)
        self._flow_finish(chat_id, result=result)

    def _state_add_config_name(self, chat_id: int, st: dict, text: str) -> None:
        """Create another configuration under an existing account."""
        from ..pivpn import assert_name

        account_id = st.get("account")
        if not account_id or not self.db.list_peers_for_owner(account_id):
            self._state.pop(chat_id, None)
            result = self.tg.send_message(chat_id, i18n.t("admin_account_not_found"))
            self._flow_finish(chat_id, result=result)
            return
        request_id = st.get("config_request_id")
        req = self.db.get_config_request(request_id) if request_id is not None else None
        if request_id is not None and (req is None or req["status"] != "pending"):
            self._state.pop(chat_id, None)
            result = self.tg.send_message(chat_id, i18n.t("join_admin_gone"))
            self._flow_finish(chat_id, result=result)
            return
        try:
            name = assert_name((text or "").strip())
        except PivpnError:
            self._flow_step(
                chat_id,
                i18n.t("admin_invalid_name"),
                reply_markup=self.tg.keyboard([[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]),
            )
            return
        if self.db.get_peer(name) is not None:
            self._flow_step(
                chat_id,
                i18n.t("admin_name_taken", name=name),
                reply_markup=self.tg.keyboard([[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]),
            )
            return
        period = timeutil.current_period()
        try:
            if not self._dry_run:
                self.pivpn.add(name)
                pubkey = self._new_peer_pubkey(name)
                ip = self._new_peer_ip(name)
            else:
                pubkey, ip = "DRYRUN", "10.164.29.99"
            self.db.upsert_peer(
                name, pubkey, ip, timeutil.now_ts(), account_id=account_id
            )
            label = name
            for separator in (".", "-"):
                prefix = f"{account_id}{separator}"
                if name.startswith(prefix) and len(name) > len(prefix):
                    label = name[len(prefix) :]
                    break
            self.db.set_peer_display_name(name, label)
            self.db.set_cap(name, period, self.cfg.cap_default_gb)
        except PivpnError as e:
            result = self.tg.send_message(chat_id, i18n.t("admin_add_fail", err=str(e)))
            self._flow_finish(chat_id, result=result)
            return
        finally:
            self._state.pop(chat_id, None)
        result = self.tg.send_message(
            chat_id,
            i18n.t("admin_config_added", name=name, account=account_id),
            reply_markup=self.tg.keyboard(
                [
                    [
                        self.tg.btn(
                            i18n.t("admin_nav_detail"),
                            self._admin_cb(_CB_ADMIN_OWNER, account_id),
                        )
                    ]
                ]
            ),
        )
        self._flow_finish(chat_id, result=result)
        if req is not None:
            self.db.set_config_request_status(request_id, "approved")
        for user in self.db.list_users_for_owner(account_id):
            text = (
                i18n.t("config_request_approved", peer=name)
                if req is not None and user.telegram_id == req["telegram_id"]
                else i18n.t("config_added_user", peer=name)
            )
            try:
                self._notify(user.telegram_id, text)
                self._send_profile_config(user.telegram_id, user, name)
            except Exception:
                log.warning(
                    "event=config-added-delivery-error uid=%s peer=%s",
                    user.telegram_id,
                    name,
                    exc_info=True,
                )

    def _state_join_name(self, chat_id: int, st: dict, text: str) -> None:
        from ..pivpn import assert_name

        uid = st.get("join_uid")
        req = self.db.get_join_request(uid) if uid is not None else None
        if req is None or req["status"] != "pending":
            self._state.pop(chat_id, None)
            result = self.tg.send_message(chat_id, i18n.t("join_admin_gone"))
            self._flow_finish(chat_id, result=result)
            return
        try:
            name = assert_name((text or "").strip())
        except PivpnError:
            self._flow_step(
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
            self._flow_step(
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
        self._flow_step(
            chat_id,
            i18n.t("admin_prompt_cap"),
            reply_markup=self.tg.keyboard([[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]),
        )

    def _state_join_cap(self, chat_id: int, st: dict, text: str) -> None:
        cap = timeutil.parse_int_fa(text)
        if cap is None or cap < 0:
            self._flow_step(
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
            result = self.tg.send_message(chat_id, i18n.t("join_admin_gone"))
            self._flow_finish(chat_id, result=result)
            return
        if self.db.get_peer(name) is not None:
            self._state.pop(chat_id, None)
            result = self.tg.send_message(chat_id, i18n.t("admin_name_taken", name=name))
            self._flow_finish(chat_id, result=result)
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
            result = self.tg.send_message(chat_id, i18n.t("admin_add_fail", err=str(e)))
            self._flow_finish(chat_id, result=result)
            return
        finally:
            self._state.pop(chat_id, None)

        cap_label = (
            i18n.t("admin_cap_unlimited")
            if cap == 0
            else f"{timeutil.to_fa_digits(str(cap))} گیگابایت"
        )
        self._notify(uid, i18n.t("join_approved", peer=name))
        result = self.tg.send_message(
            chat_id,
            i18n.t("join_admin_approved", peer=name)
            + f"\n📈 سقف: {cap_label}",
        )
        self._flow_finish(chat_id, result=result)
        try:
            user = self.db.get_user(uid)
            if user:
                self._send_profile_config(uid, user, name)
        except Exception:
            pass

    def _state_cap_value(self, chat_id: int, st: dict, text: str) -> None:
        cap = timeutil.parse_int_fa(text)
        if cap is None or cap < 0:
            self._flow_step(chat_id, i18n.t("admin_invalid_number"))
            return
        self.db.set_cap(st["peer"], timeutil.current_period(), cap)
        cap_label = (
            i18n.t("admin_cap_unlimited")
            if cap == 0
            else timeutil.to_fa_digits(str(cap))
        )
        result = self.tg.send_message(
            chat_id,
            i18n.t(
                "admin_cap_ok",
                peer=st["peer"],
                period=timeutil.period_label_fa(timeutil.current_period()),
                cap=cap_label,
            ),
        )
        self._state.pop(chat_id, None)
        self._flow_finish(chat_id, result=result)
