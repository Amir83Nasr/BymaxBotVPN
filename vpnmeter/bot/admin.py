"""Admin flows: join approval, users, caps, payments, blocks, links."""

from __future__ import annotations

from .. import i18n, timeutil
from ..links import build_link, build_soroush_invite, make_token
from ..pivpn import PivpnError
from .callbacks import (
    _CB_ADMIN,
    _CB_ADMIN_BLOCK_OWNER,
    _CB_ADMIN_CAP_OWNER,
    _CB_ADMIN_JOIN_NO,
    _CB_ADMIN_JOIN_OK,
    _CB_ADMIN_LINK_OWNER,
    _CB_ADMIN_LINK_REVOKE,
    _CB_ADMIN_LIST,
    _CB_ADMIN_OWNER,
    _CB_ADMIN_PAY_OWNER,
    _CB_BACK,
    State,
)


class AdminMixin:
    # ── ADMIN / FLOWS ─────────────────────────────────────────
    def _ask_name(self, chat_id: int, *, prefix: str = "") -> None:
        self._state[chat_id] = {"state": State.ADMIN_ADD_NAME}
        text = i18n.t("admin_prompt_name")
        if prefix:
            text = f"{prefix}\n\n{text}"
        self.tg.send_message(
            chat_id,
            text,
            reply_markup=self.tg.keyboard([[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]),
        )

    def _begin_add_user(self, chat_id: int) -> None:
        self._ask_name(chat_id)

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
        self, chat_id: int, owner_id: str, peer_name: str, nav_rows: list
    ) -> bool:
        """Send the customer-ready invite text (single message)."""
        link = self._issue_link(chat_id, peer_name)
        if link is None:
            self.tg.send_message(
                chat_id,
                i18n.t("admin_link_unavailable"),
                reply_markup=self.tg.keyboard(nav_rows) if nav_rows else None,
            )
            return False
        ttl = self._ttl_label()
        rows = list(nav_rows) + [
            [
                self.tg.btn(
                    i18n.t("admin_link_revoke_btn"),
                    _CB_ADMIN_LINK_REVOKE + owner_id[:50],
                )
            ]
        ]
        profiles = "، ".join(
            (p.display_name or p.name) for p in self.db.list_peers_for_owner(owner_id)
        )
        self.tg.send_message(
            chat_id,
            i18n.with_header(
                i18n.t(
                    "admin_link_msg_text",
                    url=link,
                    owner=owner_id,
                    profiles=profiles,
                    price=timeutil.format_toman_fa(self.cfg.price_per_gb_toman),
                    ttl=ttl,
                )
            ),
            reply_markup=self.tg.keyboard(rows),
        )
        return True

    def _admin_link_revoke(self, chat_id: int, owner_id: str) -> None:
        removed = self.db.revoke_ephemeral_for_owner(owner_id)
        text = (
            i18n.t("admin_link_revoked")
            if removed
            else i18n.t("admin_link_revoke_none")
        )
        nav_rows = [
            [
                self.tg.btn(
                    i18n.t("admin_link_new_btn"), _CB_ADMIN_LINK_OWNER + owner_id[:50]
                )
            ],
            [self.tg.btn(i18n.t("admin_nav_detail"), _CB_ADMIN_OWNER + owner_id[:50])],
            [self.tg.btn(i18n.t("back"), _CB_ADMIN)],
        ]
        self.tg.send_message(chat_id, text, reply_markup=self.tg.keyboard(nav_rows))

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

    def _admin_list(self, chat_id: int) -> None:
        owners = self.db.list_owner_ids()
        if not owners:
            self.tg.send_message(chat_id, i18n.t("admin_no_users"))
            return
        period = timeutil.current_period()
        scored = []
        for owner in owners:
            rx, tx, _cap = self.db.get_owner_month_total(owner, period)
            due = self._lifetime_due(owner)
            peers = self.db.list_peers_for_owner(owner)
            blocked = any(p.disabled for p in peers)
            scored.append((due, rx + tx, blocked, owner, len(peers)))
        # blocked first, then highest debt, then highest usage
        scored.sort(key=lambda r: (not r[2], -r[0], -r[1]))
        rows = []
        for _due, _total_bytes, blocked, owner, _npeers in scored[:20]:
            icon = "🔴" if blocked else "👤"
            label = f"      {icon}    {owner}      "
            rows.append([self.tg.btn(label, _CB_ADMIN_OWNER + owner[:50])])
        if len(scored) > 20:
            rows.append([self.tg.btn("…", _CB_ADMIN_LIST)])
        rows.append([self.tg.btn(i18n.t("back"), _CB_ADMIN)])
        self.tg.send_message(
            chat_id,
            "کاربر را انتخاب کنید:",
            reply_markup=self.tg.keyboard(rows),
        )

    def _admin_owner_detail(self, chat_id: int, owner_id: str) -> None:
        peers = self.db.list_peers_for_owner(owner_id)
        if not peers:
            self.tg.send_message(chat_id, "کاربر یافت نشد.")
            return
        period = timeutil.current_period()
        _rx, _tx, cap_gb = self.db.get_owner_month_total(owner_id, period)
        debt = self._debt_breakdown(owner_id)
        reasons = sorted(
            {p.blocked_reason for p in peers if p.disabled and p.blocked_reason}
        )
        reason_fa = {"admin": "دستی", "unpaid": "بدهی", "cap": "سقف"}
        if any(peer.disabled for peer in peers):
            why = "، ".join(reason_fa.get(r, r) for r in reasons) or "نامشخص"
            status = f"مسدود ({why})"
        else:
            status = "فعال"
        cap_label = (
            f"📏 سقف: {timeutil.to_fa_digits(str(cap_gb))} گیگابایت"
            if cap_gb
            else "📏 سقف: نامحدود"
        )
        if debt["due"] > 0:
            due_line = i18n.t(
                "billing_current_due",
                amount=timeutil.format_toman_fa(debt["due"]),
            )
        else:
            due_line = i18n.t("billing_settled")

        profile_names = [p.display_name or p.name for p in peers]
        lines = [
            f"👤 حساب: {owner_id}",
            f"📌 وضعیت: {status}",
        ]
        if len(profile_names) <= 1:
            only = profile_names[0] if profile_names else "—"
            lines.append(f"⚙️ پروفایل‌ها: {only}")
        else:
            lines.append("⚙️ پروفایل‌ها:")
            lines.extend(f"• {name}" for name in profile_names)
        lines.extend(
            [
                "",
                i18n.t("billing_month", period=timeutil.period_label_fa(period)),
                i18n.t(
                    "billing_month_usage",
                    gb=timeutil.to_fa_digits(str(debt["month_gb"])),
                ),
                i18n.t(
                    "billing_month_cost",
                    amount=timeutil.format_toman_fa(debt["month_gross"]),
                ),
                cap_label,
                "",
                due_line,
                i18n.t(
                    "billing_rate_note", price=timeutil.format_toman_fa(debt["price"])
                ),
            ]
        )
        kb = self.tg.keyboard(
            [
                [
                    self.tg.btn(
                        i18n.t("admin_op_link"), _CB_ADMIN_LINK_OWNER + owner_id[:50]
                    ),
                    self.tg.btn(
                        i18n.t("admin_op_cap"), _CB_ADMIN_CAP_OWNER + owner_id[:50]
                    ),
                ],
                [
                    self.tg.btn(
                        i18n.t("admin_op_pay"), _CB_ADMIN_PAY_OWNER + owner_id[:50]
                    ),
                    self.tg.btn(
                        i18n.t("admin_op_block"), _CB_ADMIN_BLOCK_OWNER + owner_id[:50]
                    ),
                ],
                [self.tg.btn(i18n.t("back"), _CB_ADMIN_LIST)],
            ]
        )
        self.tg.send_message(
            chat_id, i18n.with_header("\n".join(lines)), reply_markup=kb
        )

    def _admin_link_issue(self, chat_id: int, owner_id: str) -> None:
        peer_name = self.db.representative_peer_for_owner(owner_id)
        if peer_name is None:
            self.tg.send_message(chat_id, i18n.t("admin_user_not_found"))
            return
        nav_rows = [
            [self.tg.btn(i18n.t("admin_nav_detail"), _CB_ADMIN_OWNER + owner_id[:50])],
            [self.tg.btn(i18n.t("back"), _CB_ADMIN)],
        ]
        self._send_link_bundle(chat_id, owner_id, peer_name, nav_rows)

    def _admin_cap_set(self, chat_id: int, owner_id: str) -> None:
        self._state[chat_id] = {"state": State.ADMIN_CAP_VALUE, "peer": owner_id}
        self.tg.send_message(
            chat_id,
            i18n.t("admin_prompt_cap"),
            reply_markup=self.tg.keyboard([[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]),
        )

    def _admin_pay_amount(self, chat_id: int, owner_id: str, admin_id: int = 0) -> None:
        # A3: one-shot — prefill suggested amount = lifetime due
        due = self._lifetime_due(owner_id)
        hint = (
            f"\nبدهی فعلی: {timeutil.to_fa_digits(str(due))} تومان."
            " همین عدد را بفرستید یا مبلغ دلخواه."
            if due > 0 else "\nبدهی صفر است. مبلغ دلخواه ثبت می‌شود."
        )
        self._state[chat_id] = {
            "state": State.ADMIN_PAY_AMOUNT,
            "peer": owner_id,
            "admin_id": admin_id,
        }
        self.tg.send_message(
            chat_id,
            i18n.t("admin_prompt_payment_amount") + hint,
            reply_markup=self.tg.keyboard([[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]),
        )

    def _admin_block_toggle(self, chat_id: int, owner_id: str) -> None:
        peers = self.db.list_peers_for_owner(owner_id)
        if not peers:
            self.tg.send_message(chat_id, "کاربر یافت نشد.")
            return
        try:
            disable = not any(peer.disabled for peer in peers)
            if disable:
                for peer in peers:
                    self.pivpn.disable(peer.name)
                    self.db.set_peer_blocked(peer.name, True, "admin")
                self.tg.send_message(chat_id, "مسدود شد (دستی).")
            else:
                for peer in peers:
                    self.pivpn.enable(peer.name)
                    self.db.set_peer_blocked(peer.name, False, "")
                self.tg.send_message(chat_id, "آزاد شد.")
            self._admin_owner_detail(chat_id, owner_id)
        except PivpnError as e:
            self.tg.send_message(chat_id, f"{e}")

    def _admin_joins_list(self, chat_id: int) -> None:
        pending = self.db.list_pending_joins()
        if not pending:
            self.tg.send_message(chat_id, i18n.t("join_admin_empty"))
            return
        self.tg.send_message(
            chat_id, i18n.t("join_admin_title", n=str(len(pending)))
        )
        for req in pending[:10]:
            uid = req["telegram_id"]
            rows = [
                [self.tg.btn(i18n.t("back"), _CB_ADMIN)],
                [
                    self.tg.btn(
                        i18n.t("join_approve_btn"), _CB_ADMIN_JOIN_OK + str(uid)
                    ),
                    self.tg.btn(
                        i18n.t("join_reject_btn"), _CB_ADMIN_JOIN_NO + str(uid)
                    ),
                ],
            ]
            self.tg.send_message(
                chat_id,
                i18n.t(
                    "join_admin_row",
                    name=req["want_name"],
                    user=req["display_name"] or str(uid),
                ),
                reply_markup=self.tg.keyboard(rows),
            )

    def _admin_join_begin(self, chat_id: int, uid: int) -> None:
        req = self.db.get_join_request(uid)
        if req is None or req["status"] != "pending":
            self.tg.send_message(chat_id, i18n.t("join_admin_gone"))
            return
        suggested = req["want_name"]
        self._state[chat_id] = {
            "state": State.ADMIN_JOIN_NAME,
            "join_uid": uid,
            "join_display": req.get("display_name"),
            "suggested_name": suggested,
        }
        self.tg.send_message(
            chat_id,
            i18n.t("admin_join_prompt_name", name=suggested),
            reply_markup=self.tg.keyboard([[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]),
        )

    def _admin_join_reject(self, chat_id: int, uid: int) -> None:
        req = self.db.get_join_request(uid)
        if req is None or req["status"] != "pending":
            self.tg.send_message(chat_id, i18n.t("join_admin_gone"))
            return
        self.db.set_join_status(uid, "rejected")
        self._notify(uid, i18n.t("join_rejected"))
        self.tg.send_message(chat_id, i18n.t("join_admin_rejected"))
