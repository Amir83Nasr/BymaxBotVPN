"""Admin flows: users, caps, payments, blocks, configs, links."""

from __future__ import annotations

from .. import i18n, timeutil
from ..links import build_link, make_token
from ..pivpn import PivpnError
from .callbacks import (
    _CB_ADMIN,
    _CB_ADMIN_ADD_PROFILE_OWNER,
    _CB_ADMIN_BCAST_NO,
    _CB_ADMIN_BCAST_OK,
    _CB_ADMIN_BLOCK_OWNER,
    _CB_ADMIN_CAP_OWNER,
    _CB_ADMIN_CFG_ONE,
    _CB_ADMIN_JOIN_NO,
    _CB_ADMIN_JOIN_OK,
    _CB_ADMIN_LINK_OWNER,
    _CB_ADMIN_LIST,
    _CB_ADMIN_LIST_PAGE,
    _CB_ADMIN_OWNER,
    _CB_ADMIN_PAY_OWNER,
    _CB_ADMIN_SEARCH,
    _CB_ADMIN_SEND_CONFIG,
    _CB_BACK,
    State,
)

_PAGE = 10


class AdminMixin:
    # ── ADMIN / FLOWS ─────────────────────────────────────────
    def _begin_add_user(self, chat_id: int) -> None:
        self._state[chat_id] = {"state": State.ADMIN_ADD_NAME}
        self.tg.send_message(
            chat_id,
            i18n.t("admin_prompt_name"),
            reply_markup=self.tg.keyboard([[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]),
        )

    def _admin_ids_for(self, uid: int) -> list[int]:
        if uid < 0:
            return [-abs(a) for a in self.cfg.soroush_admin_ids] or [
                -abs(a) for a in self.cfg.admin_ids
            ]
        return list(self.cfg.admin_ids)

    def _notify_admins_join(
        self, uid: int, name: str, display: str | None
    ) -> None:
        from ..tg import TelegramError

        for aid in self._admin_ids_for(uid):
            try:
                kb = self.tg.keyboard(
                    [
                        [
                            self.tg.btn("تایید", _CB_ADMIN_JOIN_OK + str(uid)),
                            self.tg.btn("رد", _CB_ADMIN_JOIN_NO + str(uid)),
                        ]
                    ]
                )
                self._sender_for(aid).send_message(
                    aid,
                    i18n.t("join_admin_row", name=name, user=display or str(uid)),
                    reply_markup=kb,
                )
            except TelegramError:
                continue

    # -- A1: paginated + searchable + debt-sorted list --
    def _admin_list(self, chat_id: int, page: int = 0, query: str = "") -> None:
        owners = self.db.list_owner_ids()
        if not owners:
            self.tg.send_message(chat_id, i18n.t("admin_no_users"))
            return
        if query:
            q = query.lower()
            owners = [o for o in owners if q in o.lower()]
            if not owners:
                self.tg.send_message(chat_id, "چیزی با این جستجو یافت نشد.")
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
        pages = max(1, (len(scored) + _PAGE - 1) // _PAGE)
        page = max(0, min(page, pages - 1))
        chunk = scored[page * _PAGE : (page + 1) * _PAGE]
        rows = []
        for due, use, _blocked, owner, npeers in chunk:
            debt = f" — {timeutil.to_fa_digits(str(due))}" if due > 0 else ""
            text = f"{owner} ({npeers}) - {timeutil.format_bytes_fa(use)}{debt}"
            # ponytail: callback cap 64B — owner suffix trimmed to fit
            rows.append([self.tg.btn(text[:60], _CB_ADMIN_OWNER + owner[:50])])
        nav = []
        if page > 0:
            nav.append(self.tg.btn("قبلی", f"{_CB_ADMIN_LIST_PAGE}{page - 1}"))
        if page < pages - 1:
            nav.append(self.tg.btn(f"بعدی ({page + 1}/{pages})", f"{_CB_ADMIN_LIST_PAGE}{page + 1}"))
        elif pages > 1:
            nav.append(self.tg.btn(f"({page + 1}/{pages})", f"{_CB_ADMIN_LIST_PAGE}{page}"))
        if nav:
            rows.append(nav)
        rows.append([self.tg.btn("جستجو", _CB_ADMIN_SEARCH)])
        rows.append([self.tg.btn(i18n.t("back"), _CB_ADMIN)])
        title = "کاربر را انتخاب کنید:"
        if query:
            title += f" ({query})"
        self.tg.send_message(chat_id, title, reply_markup=self.tg.keyboard(rows))

    def _admin_list_search_begin(self, chat_id: int) -> None:
        self._state[chat_id] = {"state": State.ADMIN_LIST_SEARCH}
        self.tg.send_message(
            chat_id,
            "بخشی از نام کاربر را بفرستید (خالی = همه):",
            reply_markup=self.tg.keyboard([[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]),
        )

    def _admin_owner_detail(self, chat_id: int, owner_id: str) -> None:
        peers = self.db.list_peers_for_owner(owner_id)
        if not peers:
            self.tg.send_message(chat_id, "کاربر یافت نشد.")
            return
        period = timeutil.current_period()
        rx, tx, cap_gb = self.db.get_owner_month_total(owner_id, period)
        total = rx + tx
        lifetime_paid = self.db.total_paid_owner_all(owner_id)
        lifetime_due = self._lifetime_due(owner_id)
        reasons = sorted({p.blocked_reason for p in peers if p.disabled and p.blocked_reason})
        reason_fa = {"admin": "دستی", "unpaid": "بدهی", "cap": "سقف"}
        if any(peer.disabled for peer in peers):
            why = "، ".join(reason_fa.get(r, r) for r in reasons) or "نامشخص"
            status = f"مسدود ({why})"
        else:
            status = "فعال"
        # A4-fix: single lifetime-consistent debt (no per-month ceil mix)
        lines = [
            f"{owner_id}",
            f"وضعیت: {status}",
            "پروفایل‌ها: " + "، ".join(p.display_name or p.name for p in peers),
            f"مصرف ماه جاری: {timeutil.format_bytes_fa(total)}",
            f"سقف: {cap_gb} گیگ" if cap_gb else "سقف: نامحدود",
            f"بدهی کل: {timeutil.to_fa_digits(str(lifetime_due))} تومان",
            f"پرداخت‌شده کل: {timeutil.to_fa_digits(str(lifetime_paid))} تومان",
        ]
        kb = self.tg.keyboard(
            [
                [
                    self.tg.btn(i18n.t("admin_op_link"), _CB_ADMIN_LINK_OWNER + owner_id[:50]),
                    self.tg.btn(i18n.t("admin_op_cap"), _CB_ADMIN_CAP_OWNER + owner_id[:50]),
                ],
                [
                    self.tg.btn(i18n.t("admin_op_pay"), _CB_ADMIN_PAY_OWNER + owner_id[:50]),
                    self.tg.btn(i18n.t("admin_op_block"), _CB_ADMIN_BLOCK_OWNER + owner_id[:50]),
                ],
                [
                    self.tg.btn(
                        i18n.t("admin_send_config"), _CB_ADMIN_SEND_CONFIG + owner_id[:50]
                    ),
                    self.tg.btn(
                        i18n.t("admin_add_profile"), _CB_ADMIN_ADD_PROFILE_OWNER + owner_id[:50]
                    ),
                ],
                [
                    self.tg.btn(i18n.t("admin_list_users"), _CB_ADMIN_LIST),
                    self.tg.btn(i18n.t("back"), _CB_ADMIN),
                ],
            ]
        )
        self.tg.send_message(chat_id, "\n".join(lines), reply_markup=kb)

    # -- A2: revenue uses same ceil-per-owner rule as real invoices --
    def _admin_report(self, chat_id: int) -> None:
        period = timeutil.current_period()
        rows = sorted(
            self.db.all_owner_period_totals(period),
            key=lambda row: row[1] + row[2],
            reverse=True,
        )
        total_bytes = sum(rx + tx for _, rx, tx, _peers in rows)
        total_gb = total_bytes / (1024**3)
        revenue = 0
        lines = [
            i18n.t("report_monthly_title", period=timeutil.period_label_fa(period))
        ]
        for name, rx, tx, peers in rows[:20]:
            total = rx + tx
            gb = (total + 1024**3 - 1) // (1024**3) if total > 0 else 0
            gross = gb * self.cfg.price_per_gb_toman
            paid = self.db.total_paid_owner(name, period)
            due = max(0, gross - paid)
            revenue += gross
            lines.append(
                i18n.t(
                    "report_row",
                    name=f"{name} ({peers})",
                    used=timeutil.format_bytes_fa(total),
                    due=timeutil.to_fa_digits(str(due)),
                )
            )
        if len(rows) > 20:
            lines.append(f"… و {timeutil.to_fa_digits(str(len(rows) - 20))} کاربر دیگر")
        lines.append(
            i18n.t(
                "report_summary",
                total_gb=timeutil.to_fa_digits(f"{total_gb:.1f}"),
                revenue=timeutil.to_fa_digits(str(revenue)),
            )
        )
        kb_rows = [
            [self.tg.btn(f"{name}", _CB_ADMIN_OWNER + name[:50])]
            for name, _rx, _tx, _peers in rows[:_PAGE]
        ]
        kb_rows.append([self.tg.btn(i18n.t("back"), _CB_ADMIN)])
        self.tg.send_message(chat_id, "\n".join(lines), reply_markup=self.tg.keyboard(kb_rows))

    # -- A8: reload shows added/removed diff --
    def _admin_reload(self, chat_id: int) -> None:
        before = {p.name for p in self.db.list_peers()}
        n = self._reload_peers()
        after = {p.name for p in self.db.list_peers()}
        added = sorted(after - before)
        removed = sorted(before - after)
        kb = self.tg.keyboard([[self.tg.btn(i18n.t("back"), _CB_ADMIN)]])
        text = i18n.t("admin_reload_ok", n=str(n))
        diff = []
        if added:
            diff.append("، ".join(a for a in added[:10]))
        if removed:
            diff.append("، ".join(r for r in removed[:10]))
        if diff:
            text += "\n"+ "\n".join(diff)
        self.tg.send_message(chat_id, text, reply_markup=kb)

    def _admin_link_issue(self, chat_id: int, owner_id: str) -> None:
        peer_name = self.db.representative_peer_for_owner(owner_id)
        if peer_name is None:
            self.tg.send_message(chat_id, "کاربر یافت نشد.")
            return
        token = make_token()
        self.db.create_ephemeral(token, peer_name, self.cfg.ephemeral_ttl_hours)
        link = build_link(self._bot_username, token)
        kb = self.tg.keyboard([[self.tg.btn(i18n.t("back"), _CB_ADMIN)]])
        self.tg.send_message(
            chat_id,
            i18n.t("admin_link_ok", ttl=str(self.cfg.ephemeral_ttl_hours), url=link),
            reply_markup=kb,
        )
        profiles = "".join(p.name for p in self.db.list_peers_for_owner(owner_id))
        self.tg.send_message(
            chat_id,
            i18n.t(
                "admin_link_msg_text",
                url=link,
                owner=owner_id,
                profiles=profiles,
                price=self.cfg.price_per_gb_toman,
                ttl=str(self.cfg.ephemeral_ttl_hours),
            ),
        )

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

    # -- A5: ask label, then create profile --
    def _admin_add_profile(self, chat_id: int, owner_id: str) -> None:
        self._state[chat_id] = {"state": State.ADMIN_ADD_PROFILE_LABEL, "peer": owner_id}
        self.tg.send_message(
            chat_id,
            "نام نمایشی پروفایل جدید؟ (حداکثر ۳۰ کاراکتر، خالی = خودکار)",
            reply_markup=self.tg.keyboard([[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]),
        )

    def _admin_add_profile_create(self, chat_id: int, owner_id: str, label: str) -> None:
        existing = {p.name for p in self.db.list_peers()}
        name = self._gen_profile_name(owner_id)
        while name in existing:
            name = self._gen_profile_name(owner_id)
        try:
            if not self._dry_run:
                self.pivpn.add(name)
                pubkey = self._new_peer_pubkey(name)
                ip = self._new_peer_ip(name)
            else:
                pubkey, ip = "DRYRUN", "10.164.29.99"
            self.db.upsert_peer(name, pubkey, ip, timeutil.now_ts())
            if label:
                self.db.set_peer_display_name(name, label)
            self.tg.send_message(
                chat_id, i18n.t("admin_profile_added", name=name, owner=owner_id)
            )
            try:
                cfg_text = self.pivpn.read_client_config(name)
                self.tg.send_document(
                    chat_id,
                    cfg_text.encode("utf-8"),
                    filename=f"{name}.conf",
                    caption=f"{i18n.t('config_caption')}\n{label or name}",
                )
            except PivpnError as e:
                self.tg.send_message(chat_id, f"کانفیگ: {e}")
        except PivpnError as e:
            self.tg.send_message(chat_id, i18n.t("admin_add_fail", err=str(e)))
        finally:
            self._state.pop(chat_id, None)
            self._admin_owner_detail(chat_id, owner_id)

    # -- A6: pick one profile, then document + QR --
    def _admin_send_config(self, chat_id: int, owner_id: str) -> None:
        peers = self.db.list_peers_for_owner(owner_id)
        if not peers:
            self.tg.send_message(chat_id, "کاربر یافت نشد.")
            return
        if len(peers) == 1:
            self._admin_send_config_one(chat_id, owner_id, peers[0].name)
            return
        rows = [
            [self.tg.btn(f"{p.display_name or p.name}", _CB_ADMIN_CFG_ONE + p.name[:50])]
            for p in peers
        ]
        rows.append([self.tg.btn(i18n.t("back"), _CB_ADMIN_OWNER + owner_id[:50])])
        self.tg.send_message(
            chat_id, "کدام کانفیگ ارسال شود؟", reply_markup=self.tg.keyboard(rows)
        )

    def _admin_send_config_one(self, chat_id: int, owner_id: str, peer_name: str) -> None:
        peer = self.db.get_peer(peer_name)
        if peer is None or peer.owner_id != owner_id:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        try:
            cfg_text = self.pivpn.read_client_config(peer.name)
        except PivpnError as e:
            self.tg.send_message(chat_id, f"{peer.name}: {e}")
            return
        self.tg.send_document(
            chat_id,
            cfg_text.encode("utf-8"),
            filename=f"{peer.name}.conf",
            caption=f"{i18n.t('config_caption')}\n{peer.display_name or peer.name}",
        )
        try:
            import io

            import segno

            qr = segno.make(cfg_text, error="m")
            buf = io.BytesIO()
            qr.save(buf, kind="png", scale=8, border=2)
            sender = self._sender_for(chat_id)
            sender.send_photo(
                chat_id, buf.getvalue(),
                caption=f"QR — {peer.display_name or peer.name}",
            )
        except ImportError:
            pass

    # -- A7: broadcast with preview + confirm --
    def _admin_broadcast_begin(self, chat_id: int) -> None:
        self._state[chat_id] = {"state": State.ADMIN_BROADCAST}
        self.tg.send_message(
            chat_id,
            i18n.t("admin_prompt_broadcast"),
            reply_markup=self.tg.keyboard([[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]),
        )

    def _admin_broadcast_preview(self, chat_id: int, text: str) -> None:
        count = sum(
            len(self.db.list_users_for_owner(o)) for o in self.db.list_owner_ids()
        )
        self._state[chat_id] = {"state": State.ADMIN_BROADCAST_CONFIRM, "text": text}
        kb = self.tg.keyboard(
            [
                [
                    self.tg.btn(f"ارسال به {count} نفر", _CB_ADMIN_BCAST_OK),
                    self.tg.btn("ویرایش", _CB_ADMIN_BCAST_NO),
                ],
                [self.tg.btn(i18n.t("cancel"), _CB_BACK)],
            ]
        )
        self.tg.send_message(
            chat_id,
            "پیش‌نمایش پیام همگانی:\n\n"+ text,
            reply_markup=kb,
        )

    def _admin_broadcast_send(self, chat_id: int) -> None:
        st = self._state.pop(chat_id, None) or {}
        text = st.get("text", "")
        if not text:
            self.tg.send_message(chat_id, i18n.t("error"))
            return
        from ..tg import TelegramError

        sent = 0
        for owner in self.db.list_owner_ids():
            for u in self.db.list_users_for_owner(owner):
                try:
                    self._sender_for(u.telegram_id).send_message(u.telegram_id, text)
                    sent += 1
                except TelegramError:
                    pass
        kb = self.tg.keyboard([[self.tg.btn(i18n.t("back"), _CB_ADMIN)]])
        self.tg.send_message(
            chat_id,
            f"پیام به {sent} کاربر ارسال شد.",
            reply_markup=kb,
        )

    # -- JOIN REQUESTS: list / approve / reject --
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
                    self.tg.btn("تایید", _CB_ADMIN_JOIN_OK + str(uid)),
                    self.tg.btn("رد", _CB_ADMIN_JOIN_NO + str(uid)),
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

    def _admin_join_approve(self, chat_id: int, uid: int) -> None:
        from .. import timeutil
        from ..owners import normalize_owner_id
        from ..pivpn import assert_name

        req = self.db.get_join_request(uid)
        if req is None or req["status"] != "pending":
            self.tg.send_message(chat_id, i18n.t("join_admin_gone"))
            return
        try:
            name = assert_name(req["want_name"])
        except PivpnError:
            self.db.set_join_status(uid, "rejected")
            self._sender_for(uid).send_message(uid, i18n.t("join_rejected"))
            self.tg.send_message(chat_id, i18n.t("join_admin_rejected"))
            return
        if self.db.get_peer(name) is not None:
            self.db.set_join_status(uid, "rejected")
            self._sender_for(uid).send_message(uid, i18n.t("join_rejected"))
            self.tg.send_message(chat_id, i18n.t("join_admin_rejected"))
            return
        try:
            if not self._dry_run:
                self.pivpn.add(name)
                pubkey = self._new_peer_pubkey(name)
                ip = self._new_peer_ip(name)
            else:
                pubkey, ip = "DRYRUN", "10.164.29.99"
            self.db.upsert_peer(name, pubkey, ip, timeutil.now_ts())
            owner_id = normalize_owner_id(name)
            self.db.bind_user(uid, owner_id, req["display_name"], False)
            self.db.set_join_status(uid, "approved")
        except PivpnError as e:
            self.tg.send_message(chat_id, i18n.t("admin_add_fail", err=str(e)))
            return
        self._sender_for(uid).send_message(
            uid, i18n.t("join_approved", peer=owner_id)
        )
        self.tg.send_message(chat_id, i18n.t("join_admin_approved", peer=name))
        try:
            user = self.db.get_user(uid)
            if user:
                peer = self.db.representative_peer_for_owner(user.peer_name)
                if peer:
                    self._send_profile_config(uid, user, peer)
        except Exception:
            pass

    def _admin_join_reject(self, chat_id: int, uid: int) -> None:
        req = self.db.get_join_request(uid)
        if req is None or req["status"] != "pending":
            self.tg.send_message(chat_id, i18n.t("join_admin_gone"))
            return
        self.db.set_join_status(uid, "rejected")
        self._sender_for(uid).send_message(uid, i18n.t("join_rejected"))
        self.tg.send_message(chat_id, i18n.t("join_admin_rejected"))
