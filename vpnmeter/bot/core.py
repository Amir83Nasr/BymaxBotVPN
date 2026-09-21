"""Core: construction, polling loop, metering thread, dispatch."""

from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any

from .. import i18n, timeutil
from ..config import Config
from ..db import DB
from ..meter import Meter
from ..pivpn import Pivpn
from ..tg import Telegram, TelegramError
from .callbacks import (
    _CB_ADMIN,
    _CB_ADMIN_ADD,
    _CB_ADMIN_ADD_PROFILE,
    _CB_ADMIN_ADD_PROFILE_OWNER,
    _CB_ADMIN_BLOCK,
    _CB_ADMIN_BLOCK_OWNER,
    _CB_ADMIN_CAP,
    _CB_ADMIN_CAP_OWNER,
    _CB_ADMIN_LINK,
    _CB_ADMIN_LINK_MSG,
    _CB_ADMIN_LINK_OWNER,
    _CB_ADMIN_LIST,
    _CB_ADMIN_OWNER,
    _CB_ADMIN_PAY,
    _CB_ADMIN_PAY_OWNER,
    _CB_ADMIN_RELOAD,
    _CB_ADMIN_REPORT,
    _CB_ADMIN_SEND_CONFIG,
    _CB_BACK,
    _CB_CONFIG,
    _CB_INVOICE,
    _CB_PAY_PREV,
    _CB_PAY_PREV_2,
    _CB_PROFILE_CONFIG,
    _CB_PROFILE_INVOICE,
    _CB_PROFILE_OPEN,
    _CB_PROFILE_RENAME,
    _CB_PROFILE_STATUS,
    _CB_PROFILE_USAGE,
    _CB_PROFILES,
    _CB_QR,
    _CB_STATUS,
    _CB_SUPPORT,
    _CB_USAGE,
)

log = logging.getLogger(__name__)


class CoreMixin:
    def __init__(self, cfg: Config, *, dry_run_pivpn: bool = False) -> None:
        self.cfg = cfg
        self.db = DB(cfg.db_path)
        self.pivpn = Pivpn(
            pivpn_bin=cfg.pivpn_bin,
            wg_bin=cfg.wg_bin,
            configs_dir=cfg.configs_dir,
            use_sudo=not dry_run_pivpn,
        )
        self.tg = Telegram(cfg.bot_token, cfg.proxy_url, poll_timeout=cfg.poll_timeout)
        self.meter = Meter(self.db, self.pivpn)
        self._state: dict[int, dict[str, Any]] = {}
        self._offset_path = cfg.state_path
        self._offset = self._load_offset()
        self._bot_username = ""
        self._stop = threading.Event()
        self._dry_run = dry_run_pivpn
        self._last_prune_check = 0

    # ── LIFECYCLE ─────────────────────────────────────────────

    def start(self) -> None:
        me = self.tg.me()
        self._bot_username = me.get("username", "")
        log.info("bot @%s online", self._bot_username)
        try:
            self.tg.set_my_commands(
                [
                    {"command": "start", "description": "🏠 منوی اصلی"},
                    {"command": "status", "description": "📊 وضعیت مصرف"},
                    {"command": "usage", "description": "📈 گزارش مصرف"},
                    {"command": "invoice", "description": "🧾 صورتحساب"},
                    {"command": "config", "description": "📥 دریافت کانفیگ"},
                    {"command": "support", "description": "🆘 پشتیبانی"},
                ]
            )
        except TelegramError as e:
            log.warning("setMyCommands failed: %s", e)
        # initial sync of peers from pivpn
        self._reload_peers()
        # background metering thread
        threading.Thread(target=self._meter_loop, daemon=True, name="meter").start()
        # main poll loop
        while not self._stop.is_set():
            updates = self.tg.get_updates(self._offset)
            for u in updates:
                self._dispatch(u)
                # advance offset past this update
                self._offset = u["update_id"] + 1
                self._save_offset(self._offset)
        log.info("bot stopped")

    def stop(self) -> None:
        self._stop.set()

    def _meter_loop(self) -> None:
        while not self._stop.is_set():
            try:
                res = self.meter.tick()
                self.db.set_meta("last_meter_tick", str(timeutil.now_ts()))
                self.db.set_meta("last_meter_live", str(res.live))
                self.db.set_meta("last_meter_peers", str(res.peers))
                self.db.set_meta("last_meter_sampled", str(res.sampled))
                self.db.set_meta("last_meter_deltas_applied", str(res.deltas_applied))
                self.db.set_meta(
                    "last_meter_rolled_over", "1" if res.rolled_over else "0"
                )
                self.db.set_meta("last_meter_error", res.error)
                if res.sampled:
                    log.info(
                        "meter: live=%d peers=%d sampled=%d applied=%d rolled=%s",
                        res.live,
                        res.peers,
                        res.sampled,
                        res.deltas_applied,
                        res.rolled_over,
                    )
                else:
                    log.warning(
                        "meter: live=%d peers=%d sampled=0 applied=0 rolled=%s",
                        res.live,
                        res.peers,
                        res.rolled_over,
                    )
                # enforce caps/unpaid monthly
                blocked = self.meter.maybe_block_over_cap(self.cfg)
                if blocked:
                    log.info("meter blocked %d peer(s)", blocked)
                # prune audit points (bounded history, keeps DB small)
                self._maybe_prune_usage()
                # once-per-period monthly billing notice
                self._maybe_send_monthly_notices()
                # nightly cleanup of expired ephemeral links
                self.db.cleanup_expired_ephemeral()
            except Exception:
                log.exception("meter loop error")
            # sleep in small increments so stop is responsive
            for _ in range(self.cfg.meter_interval_sec):
                if self._stop.is_set():
                    return
                time.sleep(1)

    def _maybe_prune_usage(self) -> None:
        now = timeutil.now_ts()
        if now - self._last_prune_check < 3600:
            return
        self._last_prune_check = now
        try:
            last_prune = int(self.db.get_meta("last_usage_prune") or "0")
            if now - last_prune >= 7 * 86400:
                removed = self.db.prune_usage_points(now - 7 * 86400)
                self.db.set_meta("last_usage_prune", str(now))
                if removed:
                    log.info("pruned %d usage_point(s)", removed)
        except Exception:
            log.exception("usage prune failed")

    def _maybe_send_monthly_notices(self) -> None:
        """On the first check after a month rollover, bill each user."""
        period = timeutil.current_period()
        prev = timeutil.previous_period(period)
        key = f"billing_notice_{period}"
        if self.db.get_meta(key):
            return
        sent = 0
        try:
            for owner_id in self.db.list_owner_ids():
                all_rx, all_tx = self.db.owner_lifetime_usage(owner_id)
                due = self._lifetime_due(owner_id)
                if all_rx + all_tx <= 0 or due <= 0:
                    continue
                users = self.db.list_users_for_owner(owner_id)
                if not users:
                    continue
                text = "\n".join(
                    [
                        i18n.t("monthly_notice_title", period="کل حساب (تا امروز)"),
                        i18n.t(
                            "monthly_notice_body",
                            period="کل حساب (تا امروز)",
                            used=timeutil.format_bytes_fa(all_rx + all_tx),
                            due=timeutil.to_fa_digits(str(due)),
                        ),
                    ]
                )
                kb = self.tg.keyboard(
                    [
                        [
                            self.tg.btn(i18n.t("pay_confirm_btn1"), _CB_PAY_PREV),
                        ]
                    ]
                )
                for u in users:
                    try:
                        self.tg.send_message(u.telegram_id, text, reply_markup=kb)
                        sent += 1
                    except TelegramError as e:
                        log.warning("billing notice to %s failed: %s", u.telegram_id, e)
        finally:
            self.db.set_meta(key, str(sent))
            if sent:
                log.info("sent %d monthly billing notice(s) for %s", sent, prev)

    def _dispatch(self, update: dict[str, Any]) -> None:
        try:
            if "message" in update:
                self._handle_message(update["message"])
            elif "callback_query" in update:
                self._handle_callback(update["callback_query"])
        except TelegramError as e:
            log.warning("tg error: %s", e)
        except Exception:
            log.exception("dispatch error")

    def _handle_message(self, msg: dict[str, Any]) -> None:
        chat_id = msg["chat"]["id"]
        text = (msg.get("text") or "").strip()
        # /start with no payload
        if text.startswith("/start"):
            payload = text[len("/start") :].strip()
            self._handle_start(chat_id, msg.get("from", {}), payload)
            return
        if text.startswith("/help"):
            self._show_menu(chat_id, msg.get("from", {}))
            return
        if text.startswith("/status"):
            self._show_status(
                chat_id, self.db.get_user(msg.get("from", {}).get("id", 0))
            )
            return
        if text.startswith("/usage"):
            self._show_usage_history(
                chat_id, self.db.get_user(msg.get("from", {}).get("id", 0))
            )
            return
        if text.startswith("/invoice"):
            self._show_invoice(
                chat_id, self.db.get_user(msg.get("from", {}).get("id", 0))
            )
            return
        if text.startswith("/config"):
            self._send_config(
                chat_id, self.db.get_user(msg.get("from", {}).get("id", 0))
            )
            return
        if text.startswith("/support"):
            self.tg.send_message(
                chat_id,
                i18n.t("support_text", admin_handle="@" + self.cfg.support_handle),
            )
            return
        # text-input conversation flows
        st = self._state.get(chat_id, {}).get("state")
        if st and self._handle_state(chat_id, msg, text):
            return
        # default: show menu
        self._show_menu(chat_id, msg.get("from", {}))

    def _handle_start(
        self, chat_id: int, from_user: dict[str, Any], payload: str
    ) -> None:
        tg_id = from_user.get("id", 0)
        is_admin = tg_id in self.cfg.admin_ids
        if payload:
            display = (
                (from_user.get("first_name") or "")
                + " "
                + (from_user.get("last_name") or "")
            )
            owner_id = self.db.bind_ephemeral_user(
                payload, tg_id, display.strip(), is_admin
            )
            if owner_id is None:
                self.tg.send_message(chat_id, i18n.t("link_expired"))
                return
            self.tg.send_message(chat_id, i18n.t("link_bound", peer=owner_id))
            self._show_menu(chat_id, from_user)
            return
        # no payload
        if is_admin:
            self._send_welcome(chat_id, i18n.t("welcome_admin"))
            self._send_admin_menu(chat_id)
            return
        user = self.db.get_user(tg_id)
        if user:
            self.tg.send_message(
                chat_id,
                i18n.t(
                    "welcome_user",
                    name=user.display_name or "کاربر",
                    peer=user.peer_name,
                ),
            )
            self._send_user_menu(chat_id)
        else:
            self._send_welcome(chat_id, i18n.t("welcome_unbound"))

    def _send_welcome(self, chat_id: int, text: str) -> None:
        path = getattr(self.cfg, "brand_logo_path", "")
        if path and os.path.isfile(path):
            try:
                with open(path, "rb") as f:
                    self.tg.send_photo(chat_id, f.read(), caption=text)
                return
            except Exception:
                log.warning("brand logo send failed, falling back to text")
        self.tg.send_message(chat_id, text)

    def _show_menu(self, chat_id: int, from_user: dict[str, Any]) -> None:
        tg_id = from_user.get("id", 0)
        if tg_id in self.cfg.admin_ids:
            self._send_admin_menu(chat_id)
        elif self.db.get_user(tg_id):
            self._send_user_menu(chat_id)
        else:
            self.tg.send_message(chat_id, i18n.t("welcome_unbound"))

    def _send_user_menu(self, chat_id: int) -> None:
        rows = [
            [
                self.tg.btn(i18n.t("menu_status"), _CB_STATUS),
                self.tg.btn(i18n.t("menu_my_config"), _CB_CONFIG),
            ],
            [
                self.tg.btn(i18n.t("menu_usage"), _CB_USAGE),
                self.tg.btn(i18n.t("menu_invoice"), _CB_INVOICE),
            ],
        ]
        user = self.db.get_user(chat_id)
        if user and len(self.db.list_peers_for_owner(user.peer_name)) > 1:
            rows.append([self.tg.btn(i18n.t("menu_profiles"), _CB_PROFILES)])
        rows.append([self.tg.btn(i18n.t("menu_support"), _CB_SUPPORT)])
        kb = self.tg.keyboard(rows)
        self.tg.send_message(chat_id, "🏠 منوی اصلی:", reply_markup=kb)

    def _send_admin_menu(self, chat_id: int) -> None:
        kb = self.tg.keyboard(
            [
                [
                    self.tg.btn(i18n.t("admin_add_user"), _CB_ADMIN_ADD),
                    self.tg.btn(i18n.t("admin_add_profile"), _CB_ADMIN_ADD_PROFILE),
                ],
                [
                    self.tg.btn(i18n.t("admin_list_users"), _CB_ADMIN_LIST),
                    self.tg.btn(i18n.t("admin_usage_report"), _CB_ADMIN_REPORT),
                ],
                [
                    self.tg.btn(i18n.t("admin_send_links"), _CB_ADMIN_LINK),
                    self.tg.btn(i18n.t("admin_set_cap"), _CB_ADMIN_CAP),
                ],
                [
                    self.tg.btn(i18n.t("admin_record_payment"), _CB_ADMIN_PAY),
                    self.tg.btn(i18n.t("admin_toggle_block"), _CB_ADMIN_BLOCK),
                ],
                [self.tg.btn(i18n.t("admin_reload"), _CB_ADMIN_RELOAD)],
            ]
        )
        self.tg.send_message(chat_id, "🛠 منوی مدیریت:", reply_markup=kb)

    def _handle_callback(self, cq: dict[str, Any]) -> None:
        data = cq.get("data") or ""
        msg = cq.get("message") or {}
        chat_id = (msg.get("chat") or {}).get("id", 0)
        from_id = (cq.get("from") or {}).get("id", 0)
        # always ack
        self.tg.answer_callback(cq.get("id", ""), "")
        if not chat_id:
            return
        is_admin = from_id in self.cfg.admin_ids
        user = self.db.get_user(from_id)

        # route
        if data == _CB_BACK:
            self._show_menu(chat_id, cq.get("from", {}))
            return
        if data == _CB_STATUS:
            self._show_status(chat_id, user)
            return
        if data == _CB_CONFIG:
            self._send_config(chat_id, user)
            return
        if data == _CB_QR:
            self._send_qr(chat_id, user)
            return
        if data == _CB_USAGE:
            self._show_usage_history(chat_id, user)
            return
        if data == _CB_INVOICE:
            self._show_invoice(chat_id, user)
            return
        if data == _CB_SUPPORT:
            self.tg.send_message(
                chat_id,
                i18n.t("support_text", admin_handle="@" + self.cfg.support_handle),
            )
            return
        if data == _CB_PROFILES:
            self._show_profiles(chat_id, user)
            return
        if data == _CB_PAY_PREV:
            self._pay_confirm(chat_id, user, step=1)
            return
        if data == _CB_PAY_PREV_2:
            self._pay_confirm(chat_id, user, step=2)
            return

        # per-profile user routes
        if data.startswith(_CB_PROFILE_OPEN):
            self._show_profile_menu(chat_id, user, data[len(_CB_PROFILE_OPEN) :])
            return
        if data.startswith(_CB_PROFILE_STATUS):
            self._show_profile_status(chat_id, user, data[len(_CB_PROFILE_STATUS) :])
            return
        if data.startswith(_CB_PROFILE_USAGE):
            self._show_profile_usage(chat_id, user, data[len(_CB_PROFILE_USAGE) :])
            return
        if data.startswith(_CB_PROFILE_INVOICE):
            self._show_profile_invoice(chat_id, user, data[len(_CB_PROFILE_INVOICE) :])
            return
        if data.startswith(_CB_PROFILE_CONFIG):
            self._send_profile_config(chat_id, user, data[len(_CB_PROFILE_CONFIG) :])
            return
        if data.startswith(_CB_PROFILE_RENAME):
            self._begin_profile_rename(chat_id, user, data[len(_CB_PROFILE_RENAME) :])
            return

        # admin routes
        if data == _CB_ADMIN and is_admin:
            self._send_admin_menu(chat_id)
            return
        if data == _CB_ADMIN_ADD and is_admin:
            self._begin_add_user(chat_id)
            return
        if data == _CB_ADMIN_ADD_PROFILE and is_admin:
            self._admin_add_profile_pick(chat_id)
            return
        if data == _CB_ADMIN_LIST and is_admin:
            self._admin_list(chat_id)
            return
        if data == _CB_ADMIN_REPORT and is_admin:
            self._admin_report(chat_id)
            return
        if data == _CB_ADMIN_RELOAD and is_admin:
            self._admin_reload(chat_id)
            return
        if data == _CB_ADMIN_LINK and is_admin:
            self._admin_link_pick(chat_id)
            return
        if data == _CB_ADMIN_CAP and is_admin:
            self._admin_cap_pick(chat_id)
            return
        if data == _CB_ADMIN_PAY and is_admin:
            self._admin_pay_pick(chat_id)
            return
        if data == _CB_ADMIN_BLOCK and is_admin:
            self._admin_block_pick(chat_id)
            return

        # admin per-owner callbacks
        if data.startswith(_CB_ADMIN_OWNER) and is_admin:
            owner = data[len(_CB_ADMIN_OWNER) :]
            self._admin_owner_detail(chat_id, owner)
            return
        if data.startswith(_CB_ADMIN_LINK_OWNER) and is_admin:
            owner = data[len(_CB_ADMIN_LINK_OWNER) :]
            self._admin_link_issue(chat_id, owner)
            return
        if data.startswith(_CB_ADMIN_CAP_OWNER) and is_admin:
            owner = data[len(_CB_ADMIN_CAP_OWNER) :]
            self._admin_cap_set(chat_id, owner)
            return
        if data.startswith(_CB_ADMIN_PAY_OWNER) and is_admin:
            owner = data[len(_CB_ADMIN_PAY_OWNER) :]
            self._admin_pay_amount(chat_id, owner, from_id)
            return
        if data.startswith(_CB_ADMIN_BLOCK_OWNER) and is_admin:
            owner = data[len(_CB_ADMIN_BLOCK_OWNER) :]
            self._admin_block_toggle(chat_id, owner)
            return
        if data.startswith(_CB_ADMIN_ADD_PROFILE_OWNER) and is_admin:
            owner = data[len(_CB_ADMIN_ADD_PROFILE_OWNER) :]
            self._admin_add_profile(chat_id, owner)
            return
        if data.startswith(_CB_ADMIN_SEND_CONFIG) and is_admin:
            owner = data[len(_CB_ADMIN_SEND_CONFIG) :]
            self._admin_send_config(chat_id, owner)
            return
        if data.startswith(_CB_ADMIN_LINK_MSG) and is_admin:
            owner = data[len(_CB_ADMIN_LINK_MSG) :]
            self._admin_link_msg(chat_id, owner)
            return

        self.tg.send_message(chat_id, i18n.t("unknown_command"))
