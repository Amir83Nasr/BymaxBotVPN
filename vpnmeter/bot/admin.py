"""Admin flows: users, caps, payments, blocks, configs, links."""

from __future__ import annotations

from .. import i18n, timeutil
from ..links import build_link, make_token
from ..pivpn import PivpnError
from .callbacks import (
    _CB_ADMIN,
    _CB_ADMIN_ADD_PROFILE_OWNER,
    _CB_ADMIN_BLOCK_OWNER,
    _CB_ADMIN_CAP_OWNER,
    _CB_ADMIN_LINK_MSG,
    _CB_ADMIN_LINK_OWNER,
    _CB_ADMIN_LIST,
    _CB_ADMIN_OWNER,
    _CB_ADMIN_PAY_OWNER,
    _CB_ADMIN_SEND_CONFIG,
    _CB_BACK,
    State,
)


class AdminMixin:
    # ── ADMIN / FLOWS ─────────────────────────────────────────
    def _begin_add_user(self, chat_id: int) -> None:
        self._state[chat_id] = {"state": State.ADMIN_ADD_NAME}
        self.tg.send_message(
            chat_id,
            i18n.t("admin_prompt_name"),
            reply_markup=self.tg.keyboard([[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]),
        )

    def _admin_list(self, chat_id: int) -> None:
        owners = self.db.list_owner_ids()
        if not owners:
            self.tg.send_message(chat_id, i18n.t("admin_no_users"))
            return
        period = timeutil.current_period()
        rows = []
        for owner in owners:
            rx, tx, _cap = self.db.get_owner_month_total(owner, period)
            peers = self.db.list_peers_for_owner(owner)
            flag = "🔴" if any(p.disabled for p in peers) else "🟢"
            text = (
                f"{flag} {owner} ({len(peers)}) - {timeutil.format_bytes_fa(rx + tx)}"
            )
            rows.append([self.tg.btn(text, _CB_ADMIN_OWNER + owner)])
        rows.append([self.tg.btn(i18n.t("back"), _CB_ADMIN)])
        self.tg.send_message(
            chat_id,
            "👥 کاربر را انتخاب کنید:",
            reply_markup=self.tg.keyboard(rows),
        )

    def _admin_owner_detail(self, chat_id: int, owner_id: str) -> None:
        peers = self.db.list_peers_for_owner(owner_id)
        if not peers:
            self.tg.send_message(chat_id, "🔴 کاربر یافت نشد.")
            return
        period = timeutil.current_period()
        rx, tx, cap_gb = self.db.get_owner_month_total(owner_id, period)
        total = rx + tx
        gb = (total + 1024**3 - 1) // (1024**3)
        gross = gb * self.cfg.price_per_gb_toman
        month_paid = self.db.total_paid_owner(owner_id, period)
        month_due = max(0, gross - month_paid)
        lifetime_paid = self.db.total_paid_owner_all(owner_id)
        lifetime_due = self._lifetime_due(owner_id)
        status = "🔴 مسدود" if any(peer.disabled for peer in peers) else "🟢 فعال"
        lines = [
            f"👤 `{owner_id}`",
            f"وضعیت: {status}",
            "پروفایل‌ها: " + "، ".join(f"`{peer.name}`" for peer in peers),
            f"مصرف ماه جاری: {timeutil.format_bytes_fa(total)}",
            f"سقف: {cap_gb} گیگ" if cap_gb else "سقف: نامحدود",
            f"بدهی این ماه: {timeutil.to_fa_digits(str(month_due))} تومان",
            f"بدهی کل: {timeutil.to_fa_digits(str(lifetime_due))} تومان",
            f"پرداخت‌شده کل: {timeutil.to_fa_digits(str(lifetime_paid))} تومان",
        ]
        kb = self.tg.keyboard(
            [
                [
                    self.tg.btn("🔗 لینک", _CB_ADMIN_LINK_OWNER + owner_id),
                    self.tg.btn("🎯 سقف", _CB_ADMIN_CAP_OWNER + owner_id),
                ],
                [
                    self.tg.btn("💰 پرداخت", _CB_ADMIN_PAY_OWNER + owner_id),
                    self.tg.btn("🚫 مسدود/آزاد", _CB_ADMIN_BLOCK_OWNER + owner_id),
                ],
                [
                    self.tg.btn(
                        i18n.t("admin_send_config"), _CB_ADMIN_SEND_CONFIG + owner_id
                    ),
                    self.tg.btn(
                        i18n.t("admin_link_msg"), _CB_ADMIN_LINK_MSG + owner_id
                    ),
                ],
                [
                    self.tg.btn("👥 لیست کاربران", _CB_ADMIN_LIST),
                    self.tg.btn(i18n.t("back"), _CB_ADMIN),
                ],
            ]
        )
        self.tg.send_message(chat_id, "\n".join(lines), reply_markup=kb)

    def _admin_report(self, chat_id: int) -> None:
        period = timeutil.current_period()
        rows = sorted(
            self.db.all_owner_period_totals(period),
            key=lambda row: row[1] + row[2],
            reverse=True,
        )
        total_bytes = sum(rx + tx for _, rx, tx, _peers in rows)
        total_gb = total_bytes / (1024**3)
        revenue = int(total_gb * self.cfg.price_per_gb_toman)
        lines = [
            i18n.t("report_monthly_title", period=timeutil.period_label_fa(period))
        ]
        for name, rx, tx, peers in rows:
            total = rx + tx
            gb = (total + 1024**3 - 1) // (1024**3)
            due = gb * self.cfg.price_per_gb_toman
            lines.append(
                i18n.t(
                    "report_row",
                    name=f"{name} ({peers})",
                    used=timeutil.format_bytes_fa(total),
                    due=timeutil.to_fa_digits(str(due)),
                )
            )
        lines.append(
            i18n.t(
                "report_summary",
                total_gb=timeutil.to_fa_digits(f"{total_gb:.1f}"),
                revenue=timeutil.to_fa_digits(str(revenue)),
            )
        )
        self.tg.send_message(chat_id, "\n".join(lines))

    def _admin_reload(self, chat_id: int) -> None:
        n = self._reload_peers()
        self.tg.send_message(
            chat_id,
            i18n.t(
                "admin_reload_ok",
                n=i18n.t("yes").replace("بله", str(n)) if False else str(n),
            ),
        )

    def _admin_link_pick(self, chat_id: int) -> None:
        rows = [
            [self.tg.btn(owner, _CB_ADMIN_LINK_OWNER + owner)]
            for owner in self.db.list_owner_ids()[:50]
        ]
        if not rows:
            self.tg.send_message(chat_id, i18n.t("admin_no_users"))
            return
        self.tg.send_message(
            chat_id,
            i18n.t("admin_prompt_link_peer"),
            reply_markup=self.tg.keyboard(rows),
        )

    def _admin_link_issue(self, chat_id: int, owner_id: str) -> None:
        peer_name = self.db.representative_peer_for_owner(owner_id)
        if peer_name is None:
            self.tg.send_message(chat_id, "🔴 کاربر یافت نشد.")
            return
        token = make_token()
        self.db.create_ephemeral(token, peer_name, self.cfg.ephemeral_ttl_hours)
        link = build_link(self._bot_username, token)
        self.tg.send_message(
            chat_id,
            i18n.t("admin_link_ok", ttl=str(self.cfg.ephemeral_ttl_hours), url=link),
        )

    def _admin_cap_pick(self, chat_id: int) -> None:
        rows = [
            [self.tg.btn(owner, _CB_ADMIN_CAP_OWNER + owner)]
            for owner in self.db.list_owner_ids()[:50]
        ]
        if not rows:
            self.tg.send_message(chat_id, i18n.t("admin_no_users"))
            return
        self.tg.send_message(
            chat_id,
            i18n.t("admin_prompt_set_cap_peer"),
            reply_markup=self.tg.keyboard(rows),
        )

    def _admin_cap_set(self, chat_id: int, owner_id: str) -> None:
        self._state[chat_id] = {"state": State.ADMIN_CAP_VALUE, "peer": owner_id}
        self.tg.send_message(
            chat_id,
            i18n.t("admin_prompt_cap"),
            reply_markup=self.tg.keyboard([[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]),
        )

    def _admin_pay_pick(self, chat_id: int) -> None:
        rows = [
            [self.tg.btn(owner, _CB_ADMIN_PAY_OWNER + owner)]
            for owner in self.db.list_owner_ids()[:50]
        ]
        if not rows:
            self.tg.send_message(chat_id, i18n.t("admin_no_users"))
            return
        self.tg.send_message(
            chat_id,
            "💰 " + i18n.t("admin_pick_user"),
            reply_markup=self.tg.keyboard(rows),
        )

    def _admin_pay_amount(self, chat_id: int, owner_id: str, admin_id: int = 0) -> None:
        self._state[chat_id] = {
            "state": State.ADMIN_PAY_AMOUNT,
            "peer": owner_id,
            "admin_id": admin_id,
        }
        self.tg.send_message(
            chat_id,
            i18n.t("admin_prompt_payment_amount"),
            reply_markup=self.tg.keyboard([[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]),
        )

    def _admin_block_pick(self, chat_id: int) -> None:
        rows = [
            [self.tg.btn(owner, _CB_ADMIN_BLOCK_OWNER + owner)]
            for owner in self.db.list_owner_ids()[:50]
        ]
        if not rows:
            self.tg.send_message(chat_id, i18n.t("admin_no_users"))
            return
        self.tg.send_message(
            chat_id,
            i18n.t("admin_prompt_block_peer"),
            reply_markup=self.tg.keyboard(rows),
        )

    def _admin_block_toggle(self, chat_id: int, owner_id: str) -> None:
        peers = self.db.list_peers_for_owner(owner_id)
        if not peers:
            self.tg.send_message(chat_id, "🔴 کاربر یافت نشد.")
            return
        try:
            disable = not any(peer.disabled for peer in peers)
            for peer in peers:
                if disable:
                    self.pivpn.disable(peer.name)
                    self.db.set_peer_blocked(peer.name, True, "admin")
                else:
                    self.pivpn.enable(peer.name)
                    self.db.set_peer_blocked(peer.name, False, "")
            self.tg.send_message(chat_id, i18n.t("admin_block_toggled"))
        except PivpnError as e:
            self.tg.send_message(chat_id, f"🔴 `{e}`")

    def _admin_add_profile_pick(self, chat_id: int) -> None:
        rows = [
            [self.tg.btn(owner, _CB_ADMIN_ADD_PROFILE_OWNER + owner)]
            for owner in self.db.list_owner_ids()[:50]
        ]
        if not rows:
            self.tg.send_message(chat_id, i18n.t("admin_no_users"))
            return
        self.tg.send_message(
            chat_id,
            i18n.t("admin_prompt_add_profile_owner"),
            reply_markup=self.tg.keyboard(rows),
        )

    def _admin_add_profile(self, chat_id: int, owner_id: str) -> None:
        existing = {p.name for p in self.db.list_peers()}
        name = self._gen_profile_name(owner_id)
        while name in existing:
            name = self._gen_profile_name(owner_id)
        try:
            self.pivpn.add(name)
            pubkey = self._new_peer_pubkey(name)
            ip = self._new_peer_ip(name)
            self.db.upsert_peer(name, pubkey, ip, timeutil.now_ts())
            self.tg.send_message(
                chat_id, i18n.t("admin_profile_added", name=name, owner=owner_id)
            )
            try:
                cfg_text = self.pivpn.read_client_config(name)
                self.tg.send_document(
                    chat_id,
                    cfg_text.encode("utf-8"),
                    filename=f"{name}.conf",
                    caption=f"{i18n.t('config_caption')}\n`{name}`",
                )
            except PivpnError as e:
                self.tg.send_message(chat_id, f"🔴 کانفیگ: `{e}`")
        except PivpnError as e:
            self.tg.send_message(chat_id, i18n.t("admin_add_fail", err=str(e)))

    def _admin_send_config(self, chat_id: int, owner_id: str) -> None:
        peers = self.db.list_peers_for_owner(owner_id)
        if not peers:
            self.tg.send_message(chat_id, "🔴 کاربر یافت نشد.")
            return
        sent = 0
        for peer in peers:
            try:
                cfg_text = self.pivpn.read_client_config(peer.name)
            except PivpnError as e:
                self.tg.send_message(chat_id, f"🔴 `{peer.name}`: `{e}`")
                continue
            self.tg.send_document(
                chat_id,
                cfg_text.encode("utf-8"),
                filename=f"{peer.name}.conf",
                caption=f"{i18n.t('config_caption')}\n`{peer.name}`",
            )
            sent += 1
        if sent == 0:
            self.tg.send_message(chat_id, "🔴 هیچ کانفیگی ارسال نشد.")

    def _admin_link_msg(self, chat_id: int, owner_id: str) -> None:
        peer_name = self.db.representative_peer_for_owner(owner_id)
        if peer_name is None:
            self.tg.send_message(chat_id, "🔴 کاربر یافت نشد.")
            return
        token = make_token()
        self.db.create_ephemeral(token, peer_name, self.cfg.ephemeral_ttl_hours)
        link = build_link(self._bot_username, token)
        profiles = " ".join(p.name for p in self.db.list_peers_for_owner(owner_id))
        text = i18n.t(
            "admin_link_msg_text",
            url=link,
            owner=owner_id,
            profiles=profiles,
            price=self.cfg.price_per_gb_toman,
            ttl=str(self.cfg.ephemeral_ttl_hours),
        )
        self.tg.send_message(chat_id, text)
