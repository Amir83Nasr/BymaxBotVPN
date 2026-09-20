"""Telegram bot dispatcher and main loop.

Design:
  - One process, one thread for the polling loop, one background thread for
    metering. SQLite is thread-safe (guarded by DB's internal lock).
  - Admin actions mutate pivpn through the audited Pivpn wrapper.
  - User actions are read-only except for binding an ephemeral token.
  - Callback routing uses a small prefix scheme (see _CB_*).
"""
from __future__ import annotations

import io
import logging
import re
import secrets
import string
import threading
import time
from typing import Any, Optional

from . import i18n, timeutil
from .config import Config
from .db import DB
from .links import build_link, make_token
from .meter import Meter
from .pivpn import Pivpn, PivpnError
from .tg import Telegram, TelegramError

log = logging.getLogger(__name__)

# Callback prefixes (keep short — 64-byte limit)
_CB_BACK = "back"
_CB_STATUS = "st"
_CB_CONFIG = "cf"
_CB_QR = "qr"
_CB_USAGE = "us"
_CB_INVOICE = "inv"
_CB_SUPPORT = "sup"
_CB_PROFILES = "prfs"
_CB_PROFILE_OPEN = "pro<"
_CB_PROFILE_STATUS = "prs<"
_CB_PROFILE_USAGE = "pru<"
_CB_PROFILE_INVOICE = "pri<"
_CB_PROFILE_CONFIG = "prc<"
_CB_PROFILE_RENAME = "prr<"
_CB_PAY_PREV = "ppv"
_CB_PAY_PREV_2 = "ppv2"
_CB_ADMIN = "adm"
_CB_ADMIN_ADD = "a_add"
_CB_ADMIN_ADD_PROFILE = "a_apf"
_CB_ADMIN_ADD_PROFILE_OWNER = "a_apo<"
_CB_ADMIN_LIST = "a_list"
_CB_ADMIN_REPORT = "a_rep"
_CB_ADMIN_LINK = "a_lnk"
_CB_ADMIN_CAP = "a_cap"
_CB_ADMIN_PAY = "a_pay"
_CB_ADMIN_BLOCK = "a_blk"
_CB_ADMIN_RELOAD = "a_rld"
_CB_ADMIN_PAY_OWNER = "a_pp<"
_CB_ADMIN_CAP_OWNER = "a_cp<"
_CB_ADMIN_LINK_OWNER = "a_lp<"
_CB_ADMIN_BLOCK_OWNER = "a_bp<"
_CB_ADMIN_OWNER = "a_ow<"
_CB_ADMIN_SEND_CONFIG = "a_cfg<"
_CB_ADMIN_LINK_MSG = "a_lms<"

# Conversation states (per chat) for text-input flows.
class State:
    NONE = "none"
    ADMIN_ADD_NAME = "add_name"
    ADMIN_ADD_CAP = "add_cap"
    USER_RENAME = "user_rename"
    ADMIN_PAY_AMOUNT = "pay_amt"
    ADMIN_PAY_GB = "pay_gb"
    ADMIN_BROADCAST = "bcast"
    ADMIN_CAP_VALUE = "cap_val"
    # multi-step memory:
    # state_value[chat_id] = {"state": ..., "peer": ..., "amount": ...}


class Bot:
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

    # ---------------- lifecycle ----------------
    def start(self) -> None:
        me = self.tg.me()
        self._bot_username = me.get("username", "")
        log.info("bot @%s online", self._bot_username)
        try:
            self.tg.set_my_commands([
                {"command": "start", "description": "🏠 منوی اصلی"},
                {"command": "status", "description": "📊 وضعیت مصرف"},
                {"command": "usage", "description": "📈 گزارش مصرف"},
                {"command": "invoice", "description": "🧾 صورتحساب"},
                {"command": "config", "description": "📥 دریافت کانفیگ"},
                {"command": "support", "description": "🆘 پشتیبانی"},
            ])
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

    # ---------------- metering thread ----------------
    def _meter_loop(self) -> None:
        while not self._stop.is_set():
            try:
                res = self.meter.tick()
                self.db.set_meta("last_meter_tick", str(timeutil.now_ts()))
                self.db.set_meta("last_meter_live", str(res.live))
                self.db.set_meta("last_meter_peers", str(res.peers))
                self.db.set_meta("last_meter_sampled", str(res.sampled))
                self.db.set_meta("last_meter_deltas_applied", str(res.deltas_applied))
                self.db.set_meta("last_meter_rolled_over", "1" if res.rolled_over else "0")
                self.db.set_meta("last_meter_error", res.error)
                if res.sampled:
                    log.info("meter: live=%d peers=%d sampled=%d applied=%d rolled=%s",
                             res.live, res.peers, res.sampled, res.deltas_applied, res.rolled_over)
                else:
                    log.warning("meter: live=%d peers=%d sampled=0 applied=0 rolled=%s",
                                res.live, res.peers, res.rolled_over)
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
                text = "\n".join([
                    i18n.t("monthly_notice_title", period="کل حساب (تا امروز)"),
                    i18n.t("monthly_notice_body",
                           period="کل حساب (تا امروز)",
                           used=timeutil.format_bytes_fa(all_rx + all_tx),
                           due=timeutil.to_fa_digits(str(due))),
                ])
                kb = self.tg.keyboard([[
                    self.tg.btn(i18n.t("pay_confirm_btn1"), _CB_PAY_PREV),
                ]])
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

    # ---------------- dispatch ----------------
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
            payload = text[len("/start"):].strip()
            self._handle_start(chat_id, msg.get("from", {}), payload)
            return
        if text.startswith("/help"):
            self._show_menu(chat_id, msg.get("from", {}))
            return
        if text.startswith("/status"):
            self._show_status(chat_id, self.db.get_user(msg.get("from", {}).get("id", 0)))
            return
        if text.startswith("/usage"):
            self._show_usage_history(chat_id, self.db.get_user(msg.get("from", {}).get("id", 0)))
            return
        if text.startswith("/invoice"):
            self._show_invoice(chat_id, self.db.get_user(msg.get("from", {}).get("id", 0)))
            return
        if text.startswith("/config"):
            self._send_config(chat_id, self.db.get_user(msg.get("from", {}).get("id", 0)))
            return
        if text.startswith("/support"):
            self.tg.send_message(chat_id, i18n.t("support_text",
                admin_handle="@" + self.cfg.support_handle))
            return
        # text-input conversation flows
        st = self._state.get(chat_id, {}).get("state")
        if st and self._handle_state(chat_id, msg, text):
            return
        # default: show menu
        self._show_menu(chat_id, msg.get("from", {}))

    def _handle_start(self, chat_id: int, from_user: dict[str, Any], payload: str) -> None:
        tg_id = from_user.get("id", 0)
        is_admin = tg_id in self.cfg.admin_ids
        if payload:
            display = (from_user.get("first_name") or "") + " " + (from_user.get("last_name") or "")
            owner_id = self.db.bind_ephemeral_user(payload, tg_id, display.strip(), is_admin)
            if owner_id is None:
                self.tg.send_message(chat_id, i18n.t("link_expired"))
                return
            self.tg.send_message(chat_id, i18n.t("link_bound", peer=owner_id))
            self._show_menu(chat_id, from_user)
            return
        # no payload
        if is_admin:
            self.tg.send_message(chat_id, i18n.t("welcome_admin"))
            self._send_admin_menu(chat_id)
            return
        user = self.db.get_user(tg_id)
        if user:
            self.tg.send_message(
                chat_id,
                i18n.t("welcome_user", name=user.display_name or "کاربر", peer=user.peer_name),
            )
            self._send_user_menu(chat_id)
        else:
            self.tg.send_message(chat_id, i18n.t("welcome_unbound"))

    # ---------------- menus ----------------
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
        kb = self.tg.keyboard([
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
        ])
        self.tg.send_message(chat_id, "🛠 منوی مدیریت:", reply_markup=kb)

    # ---------------- callbacks ----------------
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
            self.tg.send_message(chat_id, i18n.t("support_text",
                admin_handle="@" + self.cfg.support_handle))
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
            self._show_profile_menu(chat_id, user, data[len(_CB_PROFILE_OPEN):])
            return
        if data.startswith(_CB_PROFILE_STATUS):
            self._show_profile_status(chat_id, user, data[len(_CB_PROFILE_STATUS):])
            return
        if data.startswith(_CB_PROFILE_USAGE):
            self._show_profile_usage(chat_id, user, data[len(_CB_PROFILE_USAGE):])
            return
        if data.startswith(_CB_PROFILE_INVOICE):
            self._show_profile_invoice(chat_id, user, data[len(_CB_PROFILE_INVOICE):])
            return
        if data.startswith(_CB_PROFILE_CONFIG):
            self._send_profile_config(chat_id, user, data[len(_CB_PROFILE_CONFIG):])
            return
        if data.startswith(_CB_PROFILE_RENAME):
            self._begin_profile_rename(chat_id, user, data[len(_CB_PROFILE_RENAME):])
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
            owner = data[len(_CB_ADMIN_OWNER):]
            self._admin_owner_detail(chat_id, owner)
            return
        if data.startswith(_CB_ADMIN_LINK_OWNER) and is_admin:
            owner = data[len(_CB_ADMIN_LINK_OWNER):]
            self._admin_link_issue(chat_id, owner)
            return
        if data.startswith(_CB_ADMIN_CAP_OWNER) and is_admin:
            owner = data[len(_CB_ADMIN_CAP_OWNER):]
            self._admin_cap_set(chat_id, owner)
            return
        if data.startswith(_CB_ADMIN_PAY_OWNER) and is_admin:
            owner = data[len(_CB_ADMIN_PAY_OWNER):]
            self._admin_pay_amount(chat_id, owner, from_id)
            return
        if data.startswith(_CB_ADMIN_BLOCK_OWNER) and is_admin:
            owner = data[len(_CB_ADMIN_BLOCK_OWNER):]
            self._admin_block_toggle(chat_id, owner)
            return
        if data.startswith(_CB_ADMIN_ADD_PROFILE_OWNER) and is_admin:
            owner = data[len(_CB_ADMIN_ADD_PROFILE_OWNER):]
            self._admin_add_profile(chat_id, owner)
            return
        if data.startswith(_CB_ADMIN_SEND_CONFIG) and is_admin:
            owner = data[len(_CB_ADMIN_SEND_CONFIG):]
            self._admin_send_config(chat_id, owner)
            return
        if data.startswith(_CB_ADMIN_LINK_MSG) and is_admin:
            owner = data[len(_CB_ADMIN_LINK_MSG):]
            self._admin_link_msg(chat_id, owner)
            return

        self.tg.send_message(chat_id, i18n.t("unknown_command"))

    # ---------------- user views ----------------
    def _show_status(self, chat_id: int, user) -> None:
        if not user:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        period = timeutil.current_period()
        used_rx, used_tx, cap_gb = self.db.get_owner_month_total(user.peer_name, period)
        total = used_rx + used_tx
        due = self._lifetime_due(user.peer_name)
        paid = self.db.total_paid_owner_all(user.peer_name)
        peers = self.db.list_peers_for_owner(user.peer_name)
        blocked = any(peer.disabled for peer in peers)
        lines = [i18n.t("status_title"), f"👤 حساب: `{user.peer_name}`"]
        if len(peers) > 1:
            lines.append("📱 پروفایل‌ها:")
            for p in peers:
                mrow = self.db.get_month(p.name, period)
                ptotal = (mrow.rx_bytes + mrow.tx_bytes) if mrow else 0
                lines.append(i18n.t("status_per_profile",
                    label=p.display_name or p.name,
                    total=timeutil.format_bytes_fa(ptotal)))
        else:
            lines.append("📱 پروفایل‌ها: " + "، ".join(f"`{p.display_name or p.name}`" for p in peers))
        lines.append(i18n.t("status_period", period=timeutil.period_label_fa(period)))
        lines.append(i18n.t("status_used",
            rx=timeutil.format_bytes_fa(used_rx),
            tx=timeutil.format_bytes_fa(used_tx)))
        lines.append(i18n.t("status_total", total=timeutil.format_bytes_fa(total)))
        if cap_gb > 0:
            rem = max(0, cap_gb - total / (1024 ** 3))
            lines.append(i18n.t("status_cap", cap=f"{cap_gb} گیگ"))
            lines.append(i18n.t("status_remaining", rem=timeutil.to_fa_digits(f"{rem:.2f}") + " گیگ"))
        else:
            lines.append(i18n.t("status_cap", cap=i18n.t("status_unlimited")))
        lines.append(i18n.t("status_due", due=timeutil.to_fa_digits(str(due))))
        lines.append(i18n.t("status_paid", paid=timeutil.to_fa_digits(str(paid))))
        lines.append(i18n.t("status_blocked") if blocked else i18n.t("status_active"))
        kb = self.tg.keyboard([[
            self.tg.btn(i18n.t("menu_profiles"), _CB_PROFILES),
            self.tg.btn(i18n.t("back"), _CB_BACK),
        ]] if len(peers) > 1 else [[self.tg.btn(i18n.t("back"), _CB_BACK)]])
        self.tg.send_message(chat_id, "\n".join(lines), reply_markup=kb)

    def _send_config(self, chat_id: int, user) -> None:
        if not user:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        sent = 0
        for peer in self.db.list_peers_for_owner(user.peer_name):
            try:
                cfg_text = self.pivpn.read_client_config(peer.name)
            except PivpnError as e:
                self.tg.send_message(chat_id, i18n.t("config_missing") + f"\n`{peer.name}`: `{e}`")
                continue
            self.tg.send_document(
                chat_id,
                cfg_text.encode("utf-8"),
                filename=f"{peer.name}.conf",
                caption=f"{i18n.t('config_caption')}\n`{peer.name}`",
            )
            sent += 1
        if sent == 0:
            return
        kb = self.tg.keyboard([[
            self.tg.btn("📱 QR Code", _CB_QR),
            self.tg.btn(i18n.t("back"), _CB_BACK),
        ]])
        self.tg.send_message(chat_id, i18n.t("config_qr"), reply_markup=kb)

    def _send_qr(self, chat_id: int, user) -> None:
        if not user:
            return
        try:
            import segno
            for peer in self.db.list_peers_for_owner(user.peer_name):
                cfg_text = self.pivpn.read_client_config(peer.name)
                qr = segno.make(cfg_text, error="m")
                buf = io.BytesIO()
                qr.save(buf, kind="png", scale=8, border=2)
                self.tg.send_photo(chat_id, buf.getvalue(), caption=f"📱 QR — `{peer.name}`")
        except ImportError:
            self.tg.send_message(chat_id, "🔴 ماژول QR نصب نیست (segno).")
        except PivpnError as e:
            self.tg.send_message(chat_id, i18n.t("config_missing") + f"\n`{e}`")

    def _show_usage_history(self, chat_id: int, user) -> None:
        if not user:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        months = self.db.list_owner_months(user.peer_name)
        if not months:
            self.tg.send_message(chat_id, "🔴 هنوز داده‌ای ثبت نشده است.")
            return
        lines = [f"📈 تاریخچه مصرف `{user.peer_name}`"]
        for period, rx, tx, _cap in months[:12]:
            total = rx + tx
            lines.append(
                f"• {timeutil.period_label_fa(period)}: "
                f"{timeutil.format_bytes_fa(total)}"
            )
        peers = self.db.list_peers_for_owner(user.peer_name)
        rows = [[self.tg.btn(i18n.t("back"), _CB_BACK)]]
        if len(peers) > 1:
            rows.insert(0, [self.tg.btn(i18n.t("menu_profiles"), _CB_PROFILES)])
        kb = self.tg.keyboard(rows)
        self.tg.send_message(chat_id, "\n".join(lines), reply_markup=kb)

    def _show_invoice(self, chat_id: int, user) -> None:
        if not user:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        period = timeutil.current_period()
        rx, tx, _cap = self.db.get_owner_month_total(user.peer_name, period)
        total = rx + tx
        gb = (total + 1024 ** 3 - 1) // (1024 ** 3)
        gross = gb * self.cfg.price_per_gb_toman
        lifetime_due = self._lifetime_due(user.peer_name)
        lifetime_paid = self.db.total_paid_owner_all(user.peer_name)
        all_rx, all_tx = self.db.owner_lifetime_usage(user.peer_name)
        all_gb = (all_rx + all_tx + 1024 ** 3 - 1) // (1024 ** 3)
        all_gross = all_gb * self.cfg.price_per_gb_toman
        lines = [i18n.t("invoice_title", period=timeutil.period_label_fa(period))]
        lines.append(i18n.t("invoice_used_gb", gb=timeutil.to_fa_digits(str(gb))))
        lines.append(i18n.t("invoice_unit_price",
            price=timeutil.to_fa_digits(str(self.cfg.price_per_gb_toman))))
        lines.append(i18n.t("invoice_total", total=timeutil.to_fa_digits(str(gross))))
        lines.append(i18n.t("invoice_paid", paid=timeutil.to_fa_digits(str(lifetime_paid))))
        lines.append("📚 مجموع کل: " + timeutil.format_bytes_fa(all_rx + all_tx) +
                     f" — بدهی کل: {timeutil.to_fa_digits(str(lifetime_due))} تومان")
        if lifetime_due == 0:
            lines.append(i18n.t("invoice_settled"))
        else:
            lines.append(i18n.t("invoice_due", due=timeutil.to_fa_digits(str(lifetime_due))))
        payments = self.db.list_owner_payments(user.peer_name)
        lines.append(i18n.t("invoice_payments_title"))
        if payments:
            for pay in payments:
                lines.append(i18n.t("invoice_payment_row",
                    amount=timeutil.to_fa_digits(str(pay["amount_toman"])),
                    gb=timeutil.to_fa_digits(str(pay["gb_paid"])),
                    date=timeutil.period_label_fa(pay["period"])))
        else:
            lines.append(i18n.t("invoice_no_payments"))
        rows = [[self.tg.btn(i18n.t("back"), _CB_BACK)]]
        if lifetime_due > 0:
            rows.insert(0, [self.tg.btn(i18n.t("pay_confirm_btn1"), _CB_PAY_PREV)])
        kb = self.tg.keyboard(rows)
        self.tg.send_message(chat_id, "\n".join(lines), reply_markup=kb)

    # ---------------- profiles (per-peer views) ----------------
    def _owner_peer(self, user, peer_name: str):
        """Return the Peer if it belongs to this user's owner account, else None."""
        if not user:
            return None
        peer = self.db.get_peer(peer_name)
        if peer is None or peer.owner_id != user.peer_name:
            return None
        return peer

    def _show_profiles(self, chat_id: int, user) -> None:
        if not user:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        peers = self.db.list_peers_for_owner(user.peer_name)
        if not peers:
            self.tg.send_message(chat_id, i18n.t("admin_no_users"))
            return
        rows = [[self.tg.btn(i18n.t("profile_open",
            name=p.display_name or p.name), _CB_PROFILE_OPEN + p.name)]
            for p in peers]
        rows.append([self.tg.btn(i18n.t("back"), _CB_BACK)])
        self.tg.send_message(chat_id, i18n.t("profiles_title"),
            reply_markup=self.tg.keyboard(rows))

    def _show_profile_menu(self, chat_id: int, user, peer_name: str) -> None:
        peer = self._owner_peer(user, peer_name)
        if peer is None:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        period = timeutil.current_period()
        mrow = self.db.get_month(peer.name, period)
        total = (mrow.rx_bytes + mrow.tx_bytes) if mrow else 0
        lines = [
            i18n.t("profile_actions_title", name=peer.display_name or peer.name),
            i18n.t("status_total", total=timeutil.format_bytes_fa(total)),
            "🟢 فعال" if not peer.disabled else "🔴 مسدود",
        ]
        kb = self.tg.keyboard([
            [
                self.tg.btn(i18n.t("profile_status_btn"), _CB_PROFILE_STATUS + peer.name),
                self.tg.btn(i18n.t("profile_usage_btn"), _CB_PROFILE_USAGE + peer.name),
            ],
            [
                self.tg.btn(i18n.t("profile_invoice_btn"), _CB_PROFILE_INVOICE + peer.name),
                self.tg.btn(i18n.t("profile_config_btn"), _CB_PROFILE_CONFIG + peer.name),
            ],
            [self.tg.btn(i18n.t("profile_rename_btn"), _CB_PROFILE_RENAME + peer.name)],
            [self.tg.btn(i18n.t("back"), _CB_PROFILES)],
        ])
        self.tg.send_message(chat_id, "\n".join(lines), reply_markup=kb)

    def _show_profile_status(self, chat_id: int, user, peer_name: str) -> None:
        peer = self._owner_peer(user, peer_name)
        if peer is None:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        period = timeutil.current_period()
        mrow = self.db.get_month(peer.name, period)
        rx = mrow.rx_bytes if mrow else 0
        tx = mrow.tx_bytes if mrow else 0
        cap = mrow.cap_gb if mrow else 0
        lines = [i18n.t("status_title"), f"📱 پروفایل: `{peer.display_name or peer.name}`"]
        lines.append(i18n.t("status_period", period=timeutil.period_label_fa(period)))
        lines.append(i18n.t("status_used",
            rx=timeutil.format_bytes_fa(rx), tx=timeutil.format_bytes_fa(tx)))
        lines.append(i18n.t("status_total", total=timeutil.format_bytes_fa(rx + tx)))
        if cap > 0:
            rem = max(0, cap - (rx + tx) / (1024 ** 3))
            lines.append(i18n.t("status_cap", cap=f"{cap} گیگ"))
            lines.append(i18n.t("status_remaining",
                rem=timeutil.to_fa_digits(f"{rem:.2f}") + " گیگ"))
        else:
            lines.append(i18n.t("status_cap", cap=i18n.t("status_unlimited")))
        lines.append(i18n.t("status_blocked") if peer.disabled else i18n.t("status_active"))
        kb = self.tg.keyboard([[
            self.tg.btn(i18n.t("back"), _CB_PROFILE_OPEN + peer.name),
        ]])
        self.tg.send_message(chat_id, "\n".join(lines), reply_markup=kb)

    def _show_profile_usage(self, chat_id: int, user, peer_name: str) -> None:
        peer = self._owner_peer(user, peer_name)
        if peer is None:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        months = self.db.list_months(peer.name)
        if not months:
            self.tg.send_message(chat_id, i18n.t("profile_no_data"))
            return
        lines = [f"📈 تاریخچه `{peer.display_name or peer.name}`"]
        for m in months[:12]:
            lines.append(
                f"• {timeutil.period_label_fa(m.period)}: "
                f"{timeutil.format_bytes_fa(m.rx_bytes + m.tx_bytes)}"
            )
        kb = self.tg.keyboard([[
            self.tg.btn(i18n.t("back"), _CB_PROFILE_OPEN + peer.name),
        ]])
        self.tg.send_message(chat_id, "\n".join(lines), reply_markup=kb)

    def _show_profile_invoice(self, chat_id: int, user, peer_name: str) -> None:
        peer = self._owner_peer(user, peer_name)
        if peer is None:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        period = timeutil.current_period()
        mrow = self.db.get_month(peer.name, period)
        total = (mrow.rx_bytes + mrow.tx_bytes) if mrow else 0
        gb = (total + 1024 ** 3 - 1) // (1024 ** 3)
        gross = gb * self.cfg.price_per_gb_toman
        lines = [
            i18n.t("invoice_title", period=timeutil.period_label_fa(period)),
            f"📱 پروفایل: `{peer.display_name or peer.name}`",
            i18n.t("invoice_used_gb", gb=timeutil.to_fa_digits(str(gb))),
            i18n.t("invoice_unit_price",
                price=timeutil.to_fa_digits(str(self.cfg.price_per_gb_toman))),
            i18n.t("invoice_total", total=timeutil.to_fa_digits(str(gross))),
        ]
        lines.append("💡 پرداخت‌ها روی کل حساب شما حساب می‌شود.")
        kb = self.tg.keyboard([[
            self.tg.btn(i18n.t("back"), _CB_PROFILE_OPEN + peer.name),
        ]])
        self.tg.send_message(chat_id, "\n".join(lines), reply_markup=kb)

    def _send_profile_config(self, chat_id: int, user, peer_name: str) -> None:
        peer = self._owner_peer(user, peer_name)
        if peer is None:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        try:
            cfg_text = self.pivpn.read_client_config(peer.name)
        except PivpnError as e:
            self.tg.send_message(chat_id, i18n.t("config_missing") + f"\n`{peer.name}`: `{e}`")
            return
        self.tg.send_document(
            chat_id,
            cfg_text.encode("utf-8"),
            filename=f"{peer.name}.conf",
            caption=f"{i18n.t('config_caption')}\n`{peer.name}`",
        )
        kb = self.tg.keyboard([[
            self.tg.btn("📱 QR Code", _CB_QR),
            self.tg.btn(i18n.t("back"), _CB_PROFILE_OPEN + peer.name),
        ]])
        self.tg.send_message(chat_id, i18n.t("config_qr"), reply_markup=kb)

    def _begin_profile_rename(self, chat_id: int, user, peer_name: str) -> None:
        peer = self._owner_peer(user, peer_name)
        if peer is None:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        self._state[chat_id] = {"state": State.USER_RENAME, "peer": peer.name}
        self.tg.send_message(chat_id, i18n.t("profile_rename_prompt"),
            reply_markup=self.tg.keyboard([[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]))

    # ---------------- self-confirm payment ----------------
    def _pay_confirm(self, chat_id: int, user, step: int) -> None:
        if not user:
            self.tg.send_message(chat_id, i18n.t("not_authorized"))
            return
        period = self._oldest_unpaid_period(user.peer_name)
        if period is None:
            self.tg.send_message(chat_id, i18n.t("pay_already_settled",
                period="کل حساب"))
            return
        due = self._lifetime_due(user.peer_name)
        if due <= 0:
            self.tg.send_message(chat_id, i18n.t("pay_already_settled",
                period="کل حساب"))
            return
        if step == 1:
            text = i18n.t("pay_confirm_step1",
                period="کل حساب (تا امروز)",
                due=timeutil.to_fa_digits(str(due)))
            kb = self.tg.keyboard([
                [self.tg.btn(i18n.t("pay_confirm_btn2"), _CB_PAY_PREV_2)],
                [self.tg.btn(i18n.t("pay_confirm_cancel"), _CB_BACK)],
            ])
            self.tg.send_message(chat_id, text, reply_markup=kb)
            return
        # step 2: record one lifetime-balancing payment against the oldest unpaid period
        try:
            rx, tx = self.db.owner_lifetime_usage(user.peer_name)
            gb = (rx + tx + 1024 ** 3 - 1) // (1024 ** 3)
            self.db.add_owner_payment(user.peer_name, period, due, gb,
                                      user.telegram_id, i18n.t("pay_self_note"))
            self._unblock_if_settled(user.peer_name)
            self.tg.send_message(chat_id, i18n.t("pay_confirmed",
                period="کل حساب"))
        except Exception:
            log.exception("self-confirm payment failed for %s", user.peer_name)
            self.tg.send_message(chat_id, i18n.t("error"))

    # ---------------- admin flows ----------------
    def _begin_add_user(self, chat_id: int) -> None:
        self._state[chat_id] = {"state": State.ADMIN_ADD_NAME}
        self.tg.send_message(chat_id, i18n.t("admin_prompt_name"),
            reply_markup=self.tg.keyboard([[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]))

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
            text = f"{flag} {owner} ({len(peers)}) - {timeutil.format_bytes_fa(rx + tx)}"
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
        gb = (total + 1024 ** 3 - 1) // (1024 ** 3)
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
        kb = self.tg.keyboard([
            [
                self.tg.btn("🔗 لینک", _CB_ADMIN_LINK_OWNER + owner_id),
                self.tg.btn("🎯 سقف", _CB_ADMIN_CAP_OWNER + owner_id),
            ],
            [
                self.tg.btn("💰 پرداخت", _CB_ADMIN_PAY_OWNER + owner_id),
                self.tg.btn("🚫 مسدود/آزاد", _CB_ADMIN_BLOCK_OWNER + owner_id),
            ],
            [
                self.tg.btn(i18n.t("admin_send_config"), _CB_ADMIN_SEND_CONFIG + owner_id),
                self.tg.btn(i18n.t("admin_link_msg"), _CB_ADMIN_LINK_MSG + owner_id),
            ],
            [
                self.tg.btn("👥 لیست کاربران", _CB_ADMIN_LIST),
                self.tg.btn(i18n.t("back"), _CB_ADMIN),
            ],
        ])
        self.tg.send_message(chat_id, "\n".join(lines), reply_markup=kb)

    def _admin_report(self, chat_id: int) -> None:
        period = timeutil.current_period()
        rows = sorted(
            self.db.all_owner_period_totals(period),
            key=lambda row: row[1] + row[2],
            reverse=True,
        )
        total_bytes = sum(rx + tx for _, rx, tx, _peers in rows)
        total_gb = total_bytes / (1024 ** 3)
        revenue = int(total_gb * self.cfg.price_per_gb_toman)
        lines = [i18n.t("report_monthly_title", period=timeutil.period_label_fa(period))]
        for name, rx, tx, peers in rows:
            total = rx + tx
            gb = (total + 1024 ** 3 - 1) // (1024 ** 3)
            due = gb * self.cfg.price_per_gb_toman
            lines.append(i18n.t("report_row",
                name=f"{name} ({peers})", used=timeutil.format_bytes_fa(total),
                due=timeutil.to_fa_digits(str(due))))
        lines.append(i18n.t("report_summary",
            total_gb=timeutil.to_fa_digits(f"{total_gb:.1f}"),
            revenue=timeutil.to_fa_digits(str(revenue))))
        self.tg.send_message(chat_id, "\n".join(lines))

    def _admin_reload(self, chat_id: int) -> None:
        n = self._reload_peers()
        self.tg.send_message(chat_id, i18n.t("admin_reload_ok", n=i18n.t("yes").replace("بله", str(n)) if False else str(n)))

    def _admin_link_pick(self, chat_id: int) -> None:
        rows = [[self.tg.btn(owner, _CB_ADMIN_LINK_OWNER + owner)]
                for owner in self.db.list_owner_ids()[:50]]
        if not rows:
            self.tg.send_message(chat_id, i18n.t("admin_no_users"))
            return
        self.tg.send_message(chat_id, i18n.t("admin_prompt_link_peer"),
            reply_markup=self.tg.keyboard(rows))

    def _admin_link_issue(self, chat_id: int, owner_id: str) -> None:
        peer_name = self.db.representative_peer_for_owner(owner_id)
        if peer_name is None:
            self.tg.send_message(chat_id, "🔴 کاربر یافت نشد.")
            return
        token = make_token()
        self.db.create_ephemeral(token, peer_name, self.cfg.ephemeral_ttl_hours)
        link = build_link(self._bot_username, token)
        self.tg.send_message(chat_id, i18n.t("admin_link_ok",
            ttl=str(self.cfg.ephemeral_ttl_hours), url=link))

    def _admin_cap_pick(self, chat_id: int) -> None:
        rows = [[self.tg.btn(owner, _CB_ADMIN_CAP_OWNER + owner)]
                for owner in self.db.list_owner_ids()[:50]]
        if not rows:
            self.tg.send_message(chat_id, i18n.t("admin_no_users"))
            return
        self.tg.send_message(chat_id, i18n.t("admin_prompt_set_cap_peer"),
            reply_markup=self.tg.keyboard(rows))

    def _admin_cap_set(self, chat_id: int, owner_id: str) -> None:
        self._state[chat_id] = {"state": State.ADMIN_CAP_VALUE, "peer": owner_id}
        self.tg.send_message(chat_id, i18n.t("admin_prompt_cap"),
            reply_markup=self.tg.keyboard([[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]))

    def _admin_pay_pick(self, chat_id: int) -> None:
        rows = [[self.tg.btn(owner, _CB_ADMIN_PAY_OWNER + owner)]
                for owner in self.db.list_owner_ids()[:50]]
        if not rows:
            self.tg.send_message(chat_id, i18n.t("admin_no_users"))
            return
        self.tg.send_message(chat_id, "💰 " + i18n.t("admin_pick_user"),
            reply_markup=self.tg.keyboard(rows))

    def _admin_pay_amount(self, chat_id: int, owner_id: str, admin_id: int = 0) -> None:
        self._state[chat_id] = {"state": State.ADMIN_PAY_AMOUNT, "peer": owner_id, "admin_id": admin_id}
        self.tg.send_message(chat_id, i18n.t("admin_prompt_payment_amount"),
            reply_markup=self.tg.keyboard([[self.tg.btn(i18n.t("cancel"), _CB_BACK)]]))

    def _admin_block_pick(self, chat_id: int) -> None:
        rows = [[self.tg.btn(owner, _CB_ADMIN_BLOCK_OWNER + owner)]
                for owner in self.db.list_owner_ids()[:50]]
        if not rows:
            self.tg.send_message(chat_id, i18n.t("admin_no_users"))
            return
        self.tg.send_message(chat_id, i18n.t("admin_prompt_block_peer"),
            reply_markup=self.tg.keyboard(rows))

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
        rows = [[self.tg.btn(owner, _CB_ADMIN_ADD_PROFILE_OWNER + owner)]
                for owner in self.db.list_owner_ids()[:50]]
        if not rows:
            self.tg.send_message(chat_id, i18n.t("admin_no_users"))
            return
        self.tg.send_message(chat_id, i18n.t("admin_prompt_add_profile_owner"),
            reply_markup=self.tg.keyboard(rows))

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
            self.tg.send_message(chat_id, i18n.t("admin_profile_added",
                name=name, owner=owner_id))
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
        text = i18n.t("admin_link_msg_text",
            url=link, owner=owner_id, profiles=profiles,
            price=self.cfg.price_per_gb_toman, ttl=str(self.cfg.ephemeral_ttl_hours))
        self.tg.send_message(chat_id, text)

    # ---------------- text-input state machine ----------------
    def _handle_state(self, chat_id: int, msg: dict[str, Any], text: str) -> bool:
        st = self._state.get(chat_id)
        if not st:
            return False
        state = st.get("state")
        from_id = msg.get("from", {}).get("id", 0)
        if state == State.USER_RENAME:
            self._state_rename(chat_id, st, from_id, text)
            return True
        if from_id not in self.cfg.admin_ids:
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
            from .pivpn import assert_name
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
            self.db.upsert_peer(name, pubkey, ip,
                                timeutil.now_ts())
            owner_id = self.db.get_owner_id_for_peer(name) or name
            self.db.set_owner_cap(owner_id, timeutil.current_period(), cap)
            self.tg.send_message(chat_id, i18n.t("admin_add_ok", name=name))
        except PivpnError as e:
            self.tg.send_message(chat_id, i18n.t("admin_add_fail", err=str(e)))
        finally:
            self._state.pop(chat_id, None)

    def _new_peer_ip(self, name: str, attempts: int = 6) -> str:
        """Resolve a freshly-added peer's IP, with retry + config-file fallback."""
        for _ in range(attempts):
            try:
                return self.pivpn.allowed_ip_for(name)
            except PivpnError:
                time.sleep(2)
        try:
            cfg = self.pivpn.read_client_config(name)
            for line in cfg.splitlines():
                line = line.strip()
                if line.lower().startswith("address"):
                    ip = line.split("=", 1)[1].strip().split("/")[0].strip()
                    if re.match(r"^\d{1,3}(?:\.\d{1,3}){3}$", ip):
                        return ip
        except PivpnError:
            pass
        raise PivpnError(f"could not resolve IP for new peer {name!r}")

    def _new_peer_pubkey(self, name: str, attempts: int = 6) -> str:
        for _ in range(attempts):
            try:
                return self.pivpn.peer_public_key(name)
            except PivpnError:
                time.sleep(2)
        raise PivpnError(f"could not resolve public key for new peer {name!r}")

    @staticmethod
    def _gen_profile_name(owner_id: str) -> str:
        """owner base (<=9 chars) + '-' + 4 random chars => < 15 chars, valid pivpn name."""
        base = re.sub(r"[^A-Za-z0-9]", "", owner_id)[:9] or "cfg"
        suffix = "".join(secrets.choice(string.ascii_lowercase + string.digits)
                         for _ in range(4))
        return f"{base}-{suffix}"

    def _state_cap_value(self, chat_id: int, st: dict, text: str) -> None:
        try:
            cap = int(text)
            if cap < 0:

                raise ValueError
        except ValueError:
            self.tg.send_message(chat_id, "🔴 عدد معتبر وارد کنید.")
            return
        self.db.set_owner_cap(st["peer"], timeutil.current_period(), cap)
        self.tg.send_message(chat_id, i18n.t("admin_cap_ok",
            peer=st["peer"], period=timeutil.current_period(), cap=str(cap)))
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
        self.db.add_owner_payment(st["peer"], timeutil.current_period(), st["amount"], gb,
                                  st.get("admin_id", 0))
        self.tg.send_message(chat_id, i18n.t("admin_payment_ok",
            peer=st["peer"], period=timeutil.current_period()))
        self._state.pop(chat_id, None)

    def _state_broadcast(self, chat_id: int, text: str) -> None:
        # send to all bound users (no media)
        users = []
        for owner in self.db.list_owner_ids():
            users += self.db.list_users_for_owner(owner)
        sent = 0
        for u in users:
            try:
                self.tg.send_message(u.telegram_id, text)
                sent += 1
            except TelegramError as e:
                log.warning("broadcast to %s failed: %s", u.telegram_id, e)
        self.tg.send_message(chat_id, f"✅ پیام به {sent} کاربر ارسال شد.")
        self._state.pop(chat_id, None)

    # ---------------- helpers ----------------
    def _period_due(self, owner_id: str, period: str) -> int:
        rx, tx, _cap = self.db.get_owner_month_total(owner_id, period)
        gb = (rx + tx + 1024 ** 3 - 1) // (1024 ** 3)
        gross = gb * self.cfg.price_per_gb_toman
        paid = self.db.total_paid_owner(owner_id, period)
        return max(0, gross - paid)

    def _lifetime_due(self, owner_id: str, *, include_current: bool = True) -> int:
        """All-time unpaid amount. One ceil() over lifetime bytes (no per-month rounding)."""
        before = None if include_current else timeutil.current_period()
        rx, tx = self.db.owner_lifetime_usage(owner_id, before)
        gb = (rx + tx + 1024 ** 3 - 1) // (1024 ** 3)
        gross = gb * self.cfg.price_per_gb_toman
        paid = self.db.total_paid_owner_all(owner_id)
        return max(0, gross - paid)

    def _oldest_unpaid_period(self, owner_id: str) -> Optional[str]:
        if self._lifetime_due(owner_id) <= 0:
            return None
        months = self.db.list_owner_months(owner_id)
        return min((m[0] for m in months), default=None)

    def _peer_due(self, peer_name: str, period: str) -> int:
        """Compatibility alias: lifetime unpaid amount (includes the given period)."""
        return self._lifetime_due(peer_name)

    def _unblock_if_settled(self, owner_id: str) -> int:
        """Re-enable peers that were auto-blocked once the owner's debt is paid.

        Only touches peers whose blocked_reason is 'unpaid' or 'cap' (auto),
        never 'admin'-blocked peers.
        """
        lifetime_due = self._lifetime_due(owner_id)
        period = timeutil.current_period()
        rx, tx, cap_gb = self.db.get_owner_month_total(owner_id, period)
        over_cap = cap_gb > 0 and (rx + tx) / (1024 ** 3) >= cap_gb
        reenabled = 0
        for peer in self.db.list_peers_for_owner(owner_id):
            if not peer.disabled or peer.blocked_reason not in ("unpaid", "cap"):
                continue
            if peer.blocked_reason == "unpaid" and lifetime_due > 0:
                continue
            if peer.blocked_reason == "cap" and over_cap:
                continue
            try:
                self.pivpn.enable(peer.name)
                self.db.set_peer_blocked(peer.name, False, "")
                reenabled += 1
            except PivpnError as e:
                log.warning("re-enable %s failed: %s", peer.name, e)
        if reenabled:
            log.info("re-enabled %d peer(s) for %s after settlement", reenabled, owner_id)
        return reenabled

    def _reload_peers(self) -> int:
        """Sync peers table from pivpn -l (idempotent)."""
        try:
            peers = self.pivpn.list_peers()
        except PivpnError as e:
            log.warning("reload: pivpn -l failed: %s", e)
            return 0
        # cross-reference with wg show for allowed_ip
        try:
            live = self.pivpn.wg_show()
            ip_by_key = {lt.public_key: lt.allowed_ip for lt in live}
        except PivpnError:
            ip_by_key = {}
        n = 0
        for p in peers:
            ip = p.allowed_ip or ip_by_key.get(p.public_key, "")
            self.db.upsert_peer(p.name, p.public_key, ip, p.created_at)
            n += 1
        return n

    def _load_offset(self) -> int:
        try:
            with open(self._offset_path, "r", encoding="utf-8") as f:
                return int(f.read().strip() or "0")
        except (FileNotFoundError, ValueError):
            return 0

    def _save_offset(self, offset: int) -> None:
        try:
            with open(self._offset_path, "w", encoding="utf-8") as f:
                f.write(str(offset))
        except OSError as e:
            log.warning("could not save offset: %s", e)
