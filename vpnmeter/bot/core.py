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
from ..tg import Soroush, Telegram, TelegramError
from .callbacks import (
    _CB_ADMIN,
    _CB_ADMIN_ADD,
    _CB_ADMIN_ADD_PROFILE_OWNER,
    _CB_ADMIN_BCAST_NO,
    _CB_ADMIN_BCAST_OK,
    _CB_ADMIN_BLOCK_OWNER,
    _CB_ADMIN_BROADCAST,
    _CB_ADMIN_CAP_OWNER,
    _CB_ADMIN_CFG_ONE,
    _CB_ADMIN_LINK_OWNER,
    _CB_ADMIN_LIST,
    _CB_ADMIN_LIST_PAGE,
    _CB_ADMIN_OWNER,
    _CB_ADMIN_PAY_OWNER,
    _CB_ADMIN_RELOAD,
    _CB_ADMIN_REPORT,
    _CB_ADMIN_SEARCH,
    _CB_ADMIN_SEND_CONFIG,
    _CB_BACK,
    _CB_CONFIG,
    _CB_INVOICE,
    _CB_PAY_PREV,
    _CB_PAY_PREV_2,
    _CB_PAY_PREV_3,
    _CB_PROFILE_CONFIG,
    _CB_PROFILE_INVOICE,
    _CB_PROFILE_OPEN,
    _CB_PROFILE_QR,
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

_BOT_COMMANDS = [
    {"command": "start", "description": "منوی اصلی"},
    {"command": "status", "description": "وضعیت مصرف"},
    {"command": "usage", "description": "گزارش مصرف"},
    {"command": "invoice", "description": "صورتحساب"},
    {"command": "config", "description": "دریافت کانفیگ"},
    {"command": "support", "description": "پشتیبانی"},
]


def _namespaced(platform: str, update: dict[str, Any]) -> dict[str, Any]:
    """Rewrite Soroush raw-positive ids to negative namespace ids.

    Telegram updates pass through untouched. Handlers then use one id
    space: positive = Telegram, negative = Soroush. `Soroush.send_*`
    converts back with abs() at the network boundary.
    """
    if platform != "soroush":
        return update

    def neg(v: Any) -> Any:
        return -abs(v) if isinstance(v, int) and v else v

    def _user(u: dict[str, Any]) -> dict[str, Any]:
        u = dict(u)
        if "id" in u:
            u["id"] = neg(u["id"])
        return u

    def _msg(m: dict[str, Any]) -> dict[str, Any]:
        m = dict(m)
        if isinstance(m.get("chat"), dict):
            chat = dict(m["chat"])
            if "id" in chat:
                chat["id"] = neg(chat["id"])
            m["chat"] = chat
        if isinstance(m.get("from"), dict):
            m["from"] = _user(m["from"])
        return m

    u = dict(update)
    if isinstance(u.get("message"), dict):
        u["message"] = _msg(u["message"])
    if isinstance(u.get("callback_query"), dict):
        cq = dict(u["callback_query"])
        if isinstance(cq.get("from"), dict):
            cq["from"] = _user(cq["from"])
        if isinstance(cq.get("message"), dict):
            cq["message"] = _msg(cq["message"])
        u["callback_query"] = cq
    return u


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
        # Optional second platform. Same handlers, swapped sender per update.
        self.soroush: Soroush | None = (
            Soroush(
                cfg.soroush_bot_token,
                cfg.soroush_proxy_url,
                poll_timeout=cfg.poll_timeout,
            )
            if cfg.soroush_bot_token
            else None
        )
        self._soroush_offset = (
            self._load_offset_from(cfg.soroush_state_path) if self.soroush else 0
        )
        self._soroush_username = ""
        self._send_lock = threading.Lock()
        self.meter = Meter(self.db, self.pivpn)
        self._state: dict[int, dict[str, Any]] = {}
        self._offset_path = cfg.state_path
        self._offset = self._load_offset()
        self._bot_username = ""
        self._stop = threading.Event()
        self._dry_run = dry_run_pivpn
        self._last_prune_check = 0

    # ── PLATFORM NAMESPACE ──────────────────────────────────
    # Telegram ids stay positive; Soroush ids are stored negative
    # (both raw ids are server-issued positives, so negation collides
    # with nothing). DB column stays INTEGER, no migration.
    @staticmethod
    def _uid(platform: str, raw_id: int) -> int:
        return -abs(raw_id) if platform == "soroush" else abs(raw_id)

    def _is_admin(self, platform: str, raw_id: int) -> bool:
        if platform == "soroush":
            return raw_id in self.cfg.soroush_admin_ids
        return raw_id in self.cfg.admin_ids

    def _sender_for(self, uid: int) -> Telegram:
        if uid < 0 and self.soroush is not None:
            return self.soroush
        return self.tg

    def _dispatch_on(self, platform: str, update: dict[str, Any]) -> None:
        sender = self.soroush if platform == "soroush" else self.tg
        prev, self.tg = self.tg, sender
        try:
            self._dispatch(_namespaced(platform, update))
        finally:
            self.tg = prev

    # ── LIFECYCLE ─────────────────────────────────────────────

    def start(self) -> None:
        telegram_ok = True
        try:
            me = self.tg.me()
            self._bot_username = me.get("username", "")
            log.info("event=bot-online platform=telegram user=@%s", self._bot_username)
            try:
                self.tg.set_my_commands(_BOT_COMMANDS)
            except TelegramError as e:
                log.warning("event=commands-error platform=telegram err=%s", e)
        except TelegramError as e:
            log.warning("event=getme-error platform=telegram err=%s", e)
            if self.soroush is None:
                raise
            telegram_ok = False
        # initial sync of peers from pivpn
        self._reload_peers()
        # background metering thread
        threading.Thread(target=self._meter_loop, daemon=True, name="meter").start()
        if self.soroush is not None:
            try:
                sme = self.soroush.me()
                self._soroush_username = sme.get("username", "")
                log.info(
                    "event=bot-online platform=soroush user=@%s",
                    self._soroush_username,
                )
                try:
                    self.soroush.set_my_commands(_BOT_COMMANDS)
                except TelegramError as e:
                    log.warning("event=commands-error platform=soroush err=%s", e)
            except TelegramError as e:
                log.warning("event=getme-error platform=soroush err=%s", e)
            if telegram_ok:
                threading.Thread(
                    target=self._poll_loop,
                    args=("soroush",),
                    daemon=True,
                    name="poll-soroush",
                ).start()
        # main poll loop (telegram, on this thread)
        if telegram_ok:
            self._poll_loop("telegram")
        elif self.soroush is not None:
            log.info("event=telegram-disabled polling=soroush")
            self._poll_loop("soroush")
        log.info("event=bot-stopped")

    def _poll_loop(self, platform: str) -> None:
        sender = self.soroush if platform == "soroush" else self.tg
        assert sender is not None
        offset = self._soroush_offset if platform == "soroush" else self._offset
        path = (
            self.cfg.soroush_state_path
            if platform == "soroush"
            else self._offset_path
        )
        while not self._stop.is_set():
            updates = sender.get_updates(offset)
            for u in updates:
                with self._send_lock:
                    self._dispatch_on(platform, u)
                # advance offset past this update
                try:
                    offset = u["update_id"] + 1
                except KeyError:
                    continue
                if platform == "soroush":
                    self._soroush_offset = offset
                else:
                    self._offset = offset
                self._save_offset_to(path, offset)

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
                if res.error:
                    log.warning(
                        "event=meter-error live=%d peers=%d err=%s",
                        res.live,
                        res.peers,
                        res.error,
                    )
                elif res.sampled:
                    log.debug(
                        "event=meter-tick live=%d peers=%d sampled=%d applied=%d rolled=%s",
                        res.live,
                        res.peers,
                        res.sampled,
                        res.deltas_applied,
                        res.rolled_over,
                    )
                else:
                    log.debug(
                        "event=meter-tick live=%d peers=%d sampled=0 applied=0 rolled=%s",
                        res.live,
                        res.peers,
                        res.rolled_over,
                    )
                # enforce caps/unpaid monthly
                blocked = self.meter.maybe_block_over_cap(self.cfg)
                if blocked:
                    log.info("event=meter-blocked count=%d", blocked)
                # prune audit points (bounded history, keeps DB small)
                self._maybe_prune_usage()
                # once-per-period monthly billing notice
                self._maybe_send_monthly_notices()
                # nightly cleanup of expired ephemeral links
                self.db.cleanup_expired_ephemeral()
            except Exception:
                log.exception("event=meter-loop-error")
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
                    log.info("event=usage-pruned count=%d", removed)
        except Exception:
            log.exception("event=usage-prune-error")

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
                        self._sender_for(u.telegram_id).send_message(
                            u.telegram_id, text, reply_markup=kb
                        )
                        sent += 1
                    except TelegramError as e:
                        log.warning(
                            "event=billing-notice-error user=%s err=%s",
                            u.telegram_id,
                            e,
                        )
        finally:
            self.db.set_meta(key, str(sent))
            if sent:
                log.info("event=billing-notices-sent count=%d period=%s", sent, prev)

    def _dispatch(self, update: dict[str, Any]) -> None:
        try:
            if "message" in update:
                self._handle_message(update["message"])
            elif "callback_query" in update:
                self._handle_callback(update["callback_query"])
        except TelegramError as e:
            log.warning("event=dispatch-tg-error err=%s", e)
        except Exception:
            log.exception("event=dispatch-error")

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
            kb = self.tg.keyboard([[self.tg.btn(i18n.t("back"), _CB_BACK)]])
            self.tg.send_message(
                chat_id,
                i18n.t("support_text", admin_handle="@" + self.cfg.support_handle),
                reply_markup=kb,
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
        is_admin = self._is_admin("soroush" if tg_id < 0 else "telegram", abs(tg_id))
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
                log.warning("event=brand-logo-error fallback=text")
        self.tg.send_message(chat_id, text)

    def _show_menu(self, chat_id: int, from_user: dict[str, Any]) -> None:
        tg_id = from_user.get("id", 0)
        if self._is_admin("soroush" if tg_id < 0 else "telegram", abs(tg_id)):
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
        rows.append([self.tg.btn(i18n.t("menu_profiles"), _CB_PROFILES)])
        rows.append([self.tg.btn(i18n.t("menu_support"), _CB_SUPPORT)])
        if user and self._is_admin(
            "soroush" if chat_id < 0 else "telegram", abs(chat_id)
        ):
            rows.append([self.tg.btn(i18n.t("menu_admin"), _CB_ADMIN)])
        kb = self.tg.keyboard(rows)
        self.tg.send_message(chat_id, "منوی اصلی:", reply_markup=kb)

    def _send_admin_menu(self, chat_id: int) -> None:
        rows: list = []
        user = self.db.get_user(chat_id)
        if user:
            rows += [
                [
                    self.tg.btn(i18n.t("menu_status"), _CB_STATUS),
                    self.tg.btn(i18n.t("menu_my_config"), _CB_CONFIG),
                ],
                [
                    self.tg.btn(i18n.t("menu_usage"), _CB_USAGE),
                    self.tg.btn(i18n.t("menu_invoice"), _CB_INVOICE),
                ],
            ]
            rows.append([self.tg.btn(i18n.t("menu_profiles"), _CB_PROFILES)])
            rows.append([self.tg.btn(i18n.t("menu_support"), _CB_SUPPORT)])
        rows += [
            [
                self.tg.btn(i18n.t("admin_list_users"), _CB_ADMIN_LIST),
                self.tg.btn(i18n.t("admin_usage_report"), _CB_ADMIN_REPORT),
            ],
            [
                self.tg.btn(i18n.t("admin_add_user"), _CB_ADMIN_ADD),
            ],
            [
                self.tg.btn(i18n.t("admin_broadcast"), _CB_ADMIN_BROADCAST),
            ],
            [self.tg.btn(i18n.t("admin_reload"), _CB_ADMIN_RELOAD)],
        ]
        kb = self.tg.keyboard(rows)
        self.tg.send_message(chat_id, "منوی مدیریت:", reply_markup=kb)

    def _handle_callback(self, cq: dict[str, Any]) -> None:
        data = cq.get("data") or ""
        msg = cq.get("message") or {}
        chat_id = (msg.get("chat") or {}).get("id", 0)
        from_id = (cq.get("from") or {}).get("id", 0)
        # always ack
        self.tg.answer_callback(cq.get("id", ""), "")
        if not chat_id:
            return
        is_admin = self._is_admin(
            "soroush" if from_id < 0 else "telegram", abs(from_id)
        )
        user = self.db.get_user(from_id)

        # route
        if data == _CB_BACK:
            self._state.pop(chat_id, None)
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
            kb = self.tg.keyboard([[self.tg.btn(i18n.t("back"), _CB_BACK)]])
            self.tg.send_message(
                chat_id,
                i18n.t("support_text", admin_handle="@" + self.cfg.support_handle),
                reply_markup=kb,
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
        if data == _CB_PAY_PREV_3:
            self._pay_confirm(chat_id, user, step=3)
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
        if data.startswith(_CB_PROFILE_QR):
            self._send_profile_qr(chat_id, user, data[len(_CB_PROFILE_QR) :])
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
        if data == _CB_ADMIN_LIST and is_admin:
            self._admin_list(chat_id)
            return
        if data == _CB_ADMIN_SEARCH and is_admin:
            self._admin_list_search_begin(chat_id)
            return
        if data.startswith(_CB_ADMIN_LIST_PAGE) and is_admin:
            try:
                page = int(data[len(_CB_ADMIN_LIST_PAGE):])
            except ValueError:
                page = 0
            self._admin_list(chat_id, page)
            return
        if data == _CB_ADMIN_BCAST_OK and is_admin:
            self._admin_broadcast_send(chat_id)
            return
        if data == _CB_ADMIN_BCAST_NO and is_admin:
            self._admin_broadcast_begin(chat_id)
            return
        if data == _CB_ADMIN_REPORT and is_admin:
            self._admin_report(chat_id)
            return
        if data == _CB_ADMIN_RELOAD and is_admin:
            self._admin_reload(chat_id)
            return
        if data == _CB_ADMIN_BROADCAST and is_admin:
            self._admin_broadcast_begin(chat_id)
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
        if data.startswith(_CB_ADMIN_CFG_ONE) and is_admin:
            peer_name = data[len(_CB_ADMIN_CFG_ONE) :]
            peer = self.db.get_peer(peer_name)
            if peer is None:
                self.tg.send_message(chat_id, i18n.t("not_authorized"))
                return
            self._admin_send_config_one(chat_id, peer.owner_id, peer.name)
            return
        self.tg.send_message(chat_id, i18n.t("unknown_command"))
