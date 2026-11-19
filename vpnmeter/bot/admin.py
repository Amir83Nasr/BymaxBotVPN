"""Admin flows: join approval, accounts, configurations, caps, blocks, links."""

from __future__ import annotations

import html
from typing import Any

from .. import i18n, timeutil
from ..links import build_link, build_soroush_invite, make_token
from ..pivpn import PivpnError
from .callbacks import (
    _CB_ADMIN,
    _CB_ADMIN_ADD_CONFIG,
    _CB_ADMIN_BLOCK_OWNER,
    _CB_ADMIN_CAP_OWNER,
    _CB_ADMIN_CONFIG,
    _CB_ADMIN_CONFIG_REQ_NO,
    _CB_ADMIN_CONFIG_REQ_OK,
    _CB_ADMIN_JOIN_NO,
    _CB_ADMIN_JOIN_OK,
    _CB_ADMIN_JOINS,
    _CB_ADMIN_LINK_OWNER,
    _CB_ADMIN_LINK_REVOKE,
    _CB_ADMIN_LIST,
    _CB_ADMIN_OWNER,
    _CB_ADMIN_USAGE_HISTORY,
    _CB_BACK,
    State,
)
from .context import ScreenCtx


class AdminMixin:
    # ── ADMIN / FLOWS ─────────────────────────────────────────
    def _ask_name(self, chat_id: int, *, prefix: str = "") -> None:
        self._state[chat_id] = {"state": State.ADMIN_ADD_NAME}
        text = i18n.t("admin_prompt_name")
        if prefix:
            text = f"{prefix}\n\n{text}"
        self._flow_step(
            chat_id,
            text,
            reply_markup=self.tg.keyboard([[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]),
        )

    def _begin_add_user(self, chat_id: int) -> None:
        self._flow_begin(chat_id)
        self._ask_name(chat_id)

    def _begin_add_config(
        self, chat_id: int, account_id: str, request_id: int | None = None
    ) -> None:
        self._flow_begin(chat_id)
        self._state[chat_id] = {
            "state": State.ADMIN_ADD_CONFIG_NAME,
            "account": account_id,
            "config_request_id": request_id,
        }
        self._flow_step(
            chat_id,
            i18n.t("admin_prompt_config_name"),
            reply_markup=self.tg.keyboard([[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]),
        )

    # ── INVITE LINKS ──────────────────────────────────────────
    def _ttl_label(self) -> str:
        hours = self.cfg.ephemeral_ttl_hours
        if hours >= 24 and hours % 24 == 0:
            return i18n.t("admin_ttl_days", n=timeutil.to_fa_digits(str(hours // 24)))
        return i18n.t("admin_ttl_hours", n=timeutil.to_fa_digits(str(hours)))

    def _issue_link(self, chat_id: int, peer_name: str) -> str | None:
        """Create a one-time token and return the platform-correct invite."""
        username = self._soroush_username if chat_id < 0 else self._bot_username
        if not username:
            return None
        token = make_token()
        self.db.create_ephemeral(token, peer_name, self.cfg.ephemeral_ttl_hours)
        if chat_id < 0:
            return build_soroush_invite(username, token)
        return build_link(username, token)

    def _send_link_bundle(
        self, chat_id: int, peer_name: str, nav_rows: list
    ) -> dict[str, Any]:
        """Send the customer-ready invite as a standalone message.

        The invite must never replace the admin's tracked screen: leaving that
        screen untouched lets `_resurface_menus()` re-post it below the invite
        after the dispatch, so navigation stays at the bottom of the chat.
        """
        link = self._issue_link(chat_id, peer_name)
        account_id = self.db.get_owner_id_for_peer(peer_name) or peer_name
        if link is None:
            rows = nav_rows or [
                [self.tg.btn(i18n.t("back"), _CB_ADMIN)]
            ]
            return self._screen(
                None,
                chat_id,
                i18n.t("admin_link_unavailable"),
                reply_markup=self.tg.keyboard(rows),
                track=False,
            )
        ttl = self._ttl_label()
        rows = list(nav_rows) + [
            [
                self.tg.btn(
                    i18n.t("admin_link_revoke_btn"),
                    self._admin_cb(_CB_ADMIN_LINK_REVOKE, account_id),
                )
            ]
        ]
        if "\n/start " in link:
            web_url, start_cmd = link.split("\n", 1)
            url_block = (
                f'<a href="{html.escape(web_url, quote=True)}">'
                f"{html.escape(web_url)}</a>\n<code>{html.escape(start_cmd)}</code>"
            )
            text = i18n.with_header(
                i18n.t(
                    "admin_link_msg_text",
                    url=url_block,
                    owner=html.escape(account_id),
                    price=timeutil.format_toman_fa(self.cfg.price_per_gb_toman),
                    ttl=ttl,
                )
            )
            result = self._screen(
                None,
                chat_id,
                text,
                parse_mode="HTML",
                reply_markup=self.tg.keyboard(rows),
                track=False,
            )
        else:
            text = i18n.with_header(
                i18n.t(
                    "admin_link_msg_text",
                    url=link,
                    owner=account_id,
                    price=timeutil.format_toman_fa(self.cfg.price_per_gb_toman),
                    ttl=ttl,
                )
            )
            result = self._screen(
                None,
                chat_id,
                text,
                reply_markup=self.tg.keyboard(rows),
                track=False,
            )
        return result

    def _admin_link_revoke(
        self, chat_id: int, account_id: str, *, ctx: ScreenCtx | None = None
    ) -> None:
        removed = self.db.revoke_ephemeral_for_owner(account_id)
        text = (
            i18n.t("admin_link_revoked")
            if removed
            else i18n.t("admin_link_revoke_none")
        )
        # Replace the invite message itself with a button-free notice; the
        # account menu stays tracked and is re-posted below it after dispatch.
        self._screen(
            ctx,
            chat_id,
            text,
            reply_markup=self.tg.keyboard([]),
            track=False,
        )
        self._mark_standalone(ctx)

    def _admin_ids_for(self, uid: int) -> list[int]:
        if uid < 0:
            return [-abs(a) for a in self.cfg.soroush_admin_ids] or [
                -abs(a) for a in self.cfg.telegram_admin_ids
            ]
        return list(self.cfg.telegram_admin_ids)

    def _notify_admins_join(
        self, uid: int, name: str, display: str | None
    ) -> None:
        from ..tg import TelegramError

        for aid in self._admin_ids_for(uid):
            try:
                kb = self.tg.keyboard(
                    [
                        [
                            self.tg.btn(
                                i18n.t("join_approve_btn"),
                                _CB_ADMIN_JOIN_OK + str(uid),
                            ),
                            self.tg.btn(
                                i18n.t("join_reject_btn"),
                                _CB_ADMIN_JOIN_NO + str(uid),
                            ),
                        ]
                    ]
                )
                self._notify(
                    aid,
                    i18n.t("join_admin_row", name=name, user=display or str(uid)),
                    kb,
                )
            except TelegramError:
                continue

    def _notify_admins_config_request(
        self, uid: int, account_id: str, display: str | None, request_id: int
    ) -> None:
        from ..tg import TelegramError

        for aid in self._admin_ids_for(uid):
            try:
                kb = self.tg.keyboard(
                    [
                        [
                            self.tg.btn(
                                i18n.t("join_approve_btn"),
                                _CB_ADMIN_CONFIG_REQ_OK + str(request_id),
                            ),
                            self.tg.btn(
                                i18n.t("join_reject_btn"),
                                _CB_ADMIN_CONFIG_REQ_NO + str(request_id),
                            ),
                        ]
                    ]
                )
                user_label = display or str(uid)
                template = (
                    "config_request_admin_same"
                    if user_label == account_id
                    else "config_request_admin"
                )
                notice = i18n.t(template, account=account_id, user=user_label)
                self._notify(
                    aid,
                    f"{notice}\n\n{i18n.t('config_request_admin_hint')}",
                    kb,
                )
            except TelegramError:
                continue

    # ── ACCOUNTS (parent entity) ─────────────────────────────
    def _admin_list(self, chat_id: int, *, ctx: ScreenCtx | None = None) -> None:
        accounts = self.db.list_owner_ids()
        if not accounts:
            kb = self.tg.keyboard([[self.tg.btn(i18n.t("back"), _CB_ADMIN)]])
            self._screen(ctx, chat_id, i18n.t("admin_no_users"), reply_markup=kb)
            return
        period = timeutil.current_period()
        scored = []
        for account in accounts:
            rx, tx, _cap = self.db.get_owner_month_total(account, period)
            due = self._owner_debt_breakdown(account)["due"]
            blocked = any(p.disabled for p in self.db.list_peers_for_owner(account))
            count = len(self.db.list_peers_for_owner(account))
            scored.append((due, rx + tx, blocked, account, count))
        # blocked first, then highest debt, then highest usage
        scored.sort(key=lambda r: (not r[2], -r[0], -r[1]))
        rows = []
        for _due, _total_bytes, blocked, account, count in scored:
            icon = "🔴" if blocked else "👤"
            label = f"{icon} {account} ({count})"
            rows.append([self.tg.btn(label, self._admin_cb(_CB_ADMIN_OWNER, account))])
        rows.append([self.tg.btn(i18n.t("back"), _CB_ADMIN)])
        self._screen(
            ctx,
            chat_id,
            i18n.t("admin_list_users"),
            reply_markup=self.tg.keyboard(rows),
        )

    def _admin_owner_detail(
        self, chat_id: int, account_id: str, *, ctx: ScreenCtx | None = None
    ) -> None:
        configs = self.db.list_peers_for_owner(account_id)
        if not configs:
            kb = self.tg.keyboard([[self.tg.btn(i18n.t("back"), _CB_ADMIN_LIST)]])
            self._screen(ctx, chat_id, i18n.t("admin_account_not_found"), reply_markup=kb)
            return
        debt = self._owner_debt_breakdown(account_id)
        due_line = i18n.t(
            "billing_current_due", amount=timeutil.format_toman_fa(debt["due"])
        )
        lines = [
            i18n.t("billing_account_name", name=account_id),
            i18n.t("admin_account_summary", n=timeutil.to_fa_digits(str(len(configs)))),
            due_line,
            "",
            *self._owner_report(account_id, include_due=False),
        ]
        rows = [
            [
                self.tg.btn(
                    f"⚙️ {p.display_name}", self._admin_cb(_CB_ADMIN_CONFIG, p.name)
                )
            ]
            for p in configs
        ]
        rows += [
            [
                self.tg.btn(
                    i18n.t("admin_add_config_btn"),
                    self._admin_cb(_CB_ADMIN_ADD_CONFIG, account_id),
                ),
                self.tg.btn(
                    i18n.t("admin_op_link"),
                    self._admin_cb(_CB_ADMIN_LINK_OWNER, account_id),
                ),
            ],
            [self.tg.btn(i18n.t("back"), _CB_ADMIN_LIST)],
        ]
        self._screen(
            ctx,
            chat_id,
            i18n.with_header("\n".join(lines)),
            reply_markup=self.tg.keyboard(rows),
        )

    # ── CONFIGURATIONS (child entity) ────────────────────────
    def _admin_config_detail(
        self, chat_id: int, peer_name: str, *, ctx: ScreenCtx | None = None
    ) -> None:
        peer = self.db.get_peer(peer_name)
        if peer is None:
            kb = self.tg.keyboard([[self.tg.btn(i18n.t("back"), _CB_ADMIN_LIST)]])
            self._screen(ctx, chat_id, i18n.t("admin_user_not_found"), reply_markup=kb)
            return
        period = timeutil.current_period()
        _rx, _tx, cap_gb = self.db.get_peer_month_total(peer_name, period)
        debt = self._debt_breakdown(peer_name)
        reason_keys = {
            "admin": "admin_block_reason_admin",
            "unpaid": "admin_block_reason_unpaid",
            "cap": "admin_block_reason_cap",
        }
        if peer.disabled:
            key = reason_keys.get(peer.blocked_reason)
            why = i18n.t(key) if key else peer.blocked_reason or i18n.t(
                "admin_block_reason_unknown"
            )
            status = i18n.t("admin_status_blocked", why=why)
        else:
            status = i18n.t("admin_status_active")
        cap_label = (
            i18n.t(
                "admin_cap_label", cap=timeutil.to_fa_digits(str(cap_gb))
            )
            if cap_gb
            else i18n.t("admin_cap_unlimited_label")
        )
        due_line = i18n.t(
            "config_current_due", amount=timeutil.format_toman_fa(debt["due"])
        )
        lines = [
            i18n.t("config_view_title", name=peer.display_name, account=peer.owner_id),
            i18n.t("admin_config_status", status=status),
            due_line,
            "",
            i18n.t("billing_month", period=timeutil.period_label_fa(period)),
            i18n.t(
                "billing_month_usage",
                gb=timeutil.format_gb_fa(debt["month_used_bytes"]),
            ),
            i18n.t(
                "billing_month_cost",
                amount=timeutil.format_toman_fa(debt["month_gross"]),
            ),
            cap_label,
            "",
            i18n.t(
                "billing_rate_note", price=timeutil.format_toman_fa(debt["price"])
            ),
        ]
        kb = self.tg.keyboard(
            [
                [
                    self.tg.btn(
                        i18n.t("admin_op_cap"),
                        self._admin_cb(_CB_ADMIN_CAP_OWNER, peer_name),
                    ),
                    self.tg.btn(
                        i18n.t("admin_op_block"),
                        self._admin_cb(_CB_ADMIN_BLOCK_OWNER, peer_name),
                    ),
                ],
                [
                    self.tg.btn(
                        i18n.t("admin_op_history"),
                        self._admin_cb(_CB_ADMIN_USAGE_HISTORY, peer_name),
                    ),
                    self.tg.btn(
                        i18n.t("admin_op_link"),
                        self._admin_cb(_CB_ADMIN_LINK_OWNER, peer.owner_id),
                    ),
                ],
                [
                    self.tg.btn(
                        i18n.t("back"), self._admin_cb(_CB_ADMIN_OWNER, peer.owner_id)
                    )
                ],
            ]
        )
        self._screen(ctx, chat_id, i18n.with_header("\n".join(lines)), reply_markup=kb)

    def _admin_link_issue(
        self, chat_id: int, account_id: str, *, ctx: ScreenCtx | None = None
    ) -> None:
        peer_name = self.db.representative_peer_for_owner(account_id)
        if peer_name is None:
            kb = self.tg.keyboard([[self.tg.btn(i18n.t("back"), _CB_ADMIN_LIST)]])
            self._screen(ctx, chat_id, i18n.t("admin_account_not_found"), reply_markup=kb)
            return
        nav_rows = [
            [
                self.tg.btn(
                    i18n.t("admin_nav_detail"),
                    self._admin_cb(_CB_ADMIN_OWNER, account_id),
                )
            ],
        ]
        self._send_link_bundle(chat_id, peer_name, nav_rows)

    def _admin_cap_set(self, chat_id: int, peer_name: str) -> None:
        self._flow_begin(chat_id)
        self._state[chat_id] = {"state": State.ADMIN_CAP_VALUE, "peer": peer_name}
        self._flow_step(
            chat_id,
            i18n.t("admin_prompt_cap"),
            reply_markup=self.tg.keyboard([[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]),
        )

    def _admin_block_toggle(
        self, chat_id: int, peer_name: str, *, ctx: ScreenCtx | None = None
    ) -> None:
        peer = self.db.get_peer(peer_name)
        if peer is None:
            self.tg.send_message(chat_id, i18n.t("admin_user_not_found"))
            return
        try:
            if peer.disabled:
                self.pivpn.enable(peer.name)
                self.db.set_peer_blocked(peer.name, False, "")
                self._notice_or_toast(ctx, chat_id, i18n.t("toast_admin_unblocked"))
            else:
                self.pivpn.disable(peer.name)
                self.db.set_peer_blocked(peer.name, True, "admin")
                self._notice_or_toast(ctx, chat_id, i18n.t("toast_admin_blocked"))
            self._admin_config_detail(chat_id, peer_name, ctx=ctx)
        except PivpnError as e:
            self.tg.send_message(chat_id, f"{e}")

    def _admin_usage_history(
        self, chat_id: int, peer_name: str, *, ctx: ScreenCtx | None = None
    ) -> None:
        peer = self.db.get_peer(peer_name)
        if peer is None:
            kb = self.tg.keyboard([[self.tg.btn(i18n.t("back"), _CB_ADMIN_LIST)]])
            self._screen(ctx, chat_id, i18n.t("admin_user_not_found"), reply_markup=kb)
            return
        lines = [
            i18n.t("config_history_title", name=peer.display_name),
            "",
            *self._usage_history_lines(peer_name),
        ]
        rows = [
            [self.tg.btn(i18n.t("back"), self._admin_cb(_CB_ADMIN_CONFIG, peer_name))]
        ]
        self._screen(
            ctx,
            chat_id,
            i18n.with_header("\n".join(lines)),
            reply_markup=self.tg.keyboard(rows),
        )

    def _admin_joins_list(self, chat_id: int, *, ctx: ScreenCtx | None = None) -> None:
        """Show pending join and configuration requests in one chronological queue."""
        by_type = {
            "join": self.db.list_pending_joins(),
            "config": self.db.list_pending_config_requests(),
        }
        total = sum(len(requests) for requests in by_type.values())
        if not total:
            kb = self.tg.keyboard([[self.tg.btn(i18n.t("back"), _CB_ADMIN)]])
            self._screen(ctx, chat_id, i18n.t("join_admin_empty"), reply_markup=kb)
            return
        # Reserve room for both kinds so a long join queue cannot hide config requests.
        chosen: list[tuple[int, str, dict]] = [
            (req["requested_at"], kind, req)
            for kind, requests in by_type.items()
            for req in requests[:5]
        ]
        if len(chosen) < min(total, 10):
            leftovers = [
                (req["requested_at"], kind, req)
                for kind, requests in by_type.items()
                for req in requests[5:]
            ]
            leftovers.sort(key=lambda item: item[0])
            chosen.extend(leftovers[: 10 - len(chosen)])
        chosen.sort(key=lambda item: item[0])
        # Cards stay separate messages: editing this header from a card's own
        # back button would destroy that card (the router passes no ctx there).
        self._screen(ctx, chat_id, i18n.t("join_admin_title", n=str(total)))
        for _, kind, req in chosen:
            rows = (
                [[self.tg.btn(i18n.t("back"), _CB_ADMIN_JOINS)]]
                if kind == "join"
                else []
            )
            if kind == "join":
                uid = req["telegram_id"]
                rows.append(
                    [
                        self.tg.btn(
                            i18n.t("join_approve_btn"), _CB_ADMIN_JOIN_OK + str(uid)
                        ),
                        self.tg.btn(
                            i18n.t("join_reject_btn"), _CB_ADMIN_JOIN_NO + str(uid)
                        ),
                    ]
                )
                text = i18n.t(
                    "join_admin_row",
                    name=req["want_name"],
                    user=req["display_name"] or str(uid),
                )
            else:
                rid = req["id"]
                rows.append(
                    [
                        self.tg.btn(
                            i18n.t("join_approve_btn"),
                            _CB_ADMIN_CONFIG_REQ_OK + str(rid),
                        ),
                        self.tg.btn(
                            i18n.t("join_reject_btn"),
                            _CB_ADMIN_CONFIG_REQ_NO + str(rid),
                        ),
                    ]
                )
                text = i18n.t(
                    "config_request_admin_row", account=req["account_id"]
                )
            self.tg.send_message(chat_id, text, reply_markup=self.tg.keyboard(rows))
        self._mark_screen_group(chat_id)

    def _admin_config_req_begin(
        self, chat_id: int, request_id: int, *, ctx: ScreenCtx | None = None
    ) -> None:
        req = self.db.get_config_request(request_id)
        self._drop_card(ctx)
        if req is None or req["status"] != "pending":
            self._notice_or_toast(ctx, chat_id, i18n.t("toast_admin_request_gone"))
            return
        self._begin_add_config(chat_id, req["account_id"], request_id=request_id)

    def _admin_config_req_reject(
        self, chat_id: int, request_id: int, *, ctx: ScreenCtx | None = None
    ) -> None:
        req = self.db.get_config_request(request_id)
        self._drop_card(ctx)
        if req is None or req["status"] != "pending":
            self._notice_or_toast(ctx, chat_id, i18n.t("toast_admin_request_gone"))
            return
        self.db.set_config_request_status(request_id, "rejected")
        self._notify(req["telegram_id"], i18n.t("config_request_rejected"))
        self._notice_or_toast(ctx, chat_id, i18n.t("toast_admin_rejected"))

    def _admin_join_begin(
        self, chat_id: int, uid: int, *, ctx: ScreenCtx | None = None
    ) -> None:
        req = self.db.get_join_request(uid)
        self._drop_card(ctx)
        if req is None or req["status"] != "pending":
            self._notice_or_toast(ctx, chat_id, i18n.t("toast_admin_request_gone"))
            return
        suggested = req["want_name"]
        self._flow_begin(chat_id)
        self._state[chat_id] = {
            "state": State.ADMIN_JOIN_NAME,
            "join_uid": uid,
            "join_display": req.get("display_name"),
            "suggested_name": suggested,
        }
        self._flow_step(
            chat_id,
            i18n.t("admin_join_prompt_name", name=suggested),
            reply_markup=self.tg.keyboard([[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]),
        )

    def _admin_join_reject(
        self, chat_id: int, uid: int, *, ctx: ScreenCtx | None = None
    ) -> None:
        req = self.db.get_join_request(uid)
        self._drop_card(ctx)
        if req is None or req["status"] != "pending":
            self._notice_or_toast(ctx, chat_id, i18n.t("toast_admin_request_gone"))
            return
        self.db.set_join_status(uid, "rejected")
        self._notify(uid, i18n.t("join_rejected"))
        self._notice_or_toast(ctx, chat_id, i18n.t("toast_admin_rejected"))
