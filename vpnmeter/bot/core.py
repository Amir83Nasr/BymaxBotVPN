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
    _CB_BILLING,
    _CB_CONFIG_HISTORY,
    _CB_CONFIG_REPORT,
    _CB_CONFIG_REQUEST,
    _CB_CONFIG_SELECT,
    _CB_CONFIGS,
    _CB_CONNECT,
    _CB_CONNECT_PEER,
    _CB_CONNECT_QR_PEER,
    _CB_JOIN_REQ,
    _CB_PAY_PREV,
    _CB_USAGE_HISTORY,
)
from .context import ScreenCtx

log = logging.getLogger(__name__)

_BOT_COMMANDS = [
    {"command": "start", "description": "شروع / منوی اصلی"},
    {"command": "menu", "description": "منوی اصلی"},
    {"command": "config", "description": "دریافت فایل اتصال"},
    {"command": "account", "description": "حساب و صورتحساب"},
    {"command": "support", "description": "پشتیبانی"},
    {"command": "help", "description": "راهنما"},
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
        # Platform selection: a split deployment runs PLATFORM=telegram and
        # PLATFORM=soroush as two processes sharing one SQLite DB. The
        # unselected transport is never built, so its token is not needed.
        # `self.tg` is the "current sender" every handler renders with; with
        # only Soroush selected it aliases the Soroush transport (same Bot
        # API shape), and `_dispatch_on` still swaps it per update.
        wanted = cfg.platforms
        telegram: Telegram | None = (
            Telegram(
                cfg.telegram_bot_token,
                cfg.telegram_proxy_url,
                poll_timeout=cfg.poll_timeout,
            )
            if "telegram" in wanted and cfg.telegram_bot_token
            else None
        )
        soroush: Soroush | None = (
            Soroush(
                cfg.soroush_bot_token,
                cfg.soroush_proxy_url,
                poll_timeout=cfg.poll_timeout,
            )
            if "soroush" in wanted and cfg.soroush_bot_token
            else None
        )
        if telegram is None and soroush is None:
            raise SystemExit(
                "no platform to run: PLATFORM="
                f"{cfg.platform} and SOROUSH_BOT_TOKEN is"
                f"{' set' if cfg.soroush_bot_token else ' empty'}"
            )
        self.tg = telegram or soroush
        self.soroush = soroush
        self._platforms = frozenset(
            name
            for name, transport in (("telegram", telegram), ("soroush", soroush))
            if transport is not None
        )
        self._soroush_offset = (
            self._load_offset_from(cfg.soroush_state_path) if self.soroush else 0
        )
        self._soroush_username = ""
        self._send_lock = threading.RLock()
        self.meter = Meter(self.db, self.pivpn)
        self._state: dict[int, dict[str, Any]] = {}
        # Last rendered screen per chat: (transport, message_id, text, keyboard,
        # parse_mode). Used so slash commands edit the current screen instead of
        # stacking messages, and so a fresh message can move the menu back down.
        self._screens: dict[int, tuple[Any, int, str, Any, str]] = {}
        # Multi-step operations hold the menu in place and remember the
        # messages they send, so those can be removed once the operation wins.
        self._flow_active: set[int] = set()
        self._flow_messages: dict[int, list[int]] = {}
        self._flow_result: dict[int, int] = {}
        # Last config file / QR shown per chat: (message_id, config name).
        self._deliveries: dict[int, dict[str, tuple[int, str]]] = {}
        self._offset_path = cfg.telegram_state_path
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
        return raw_id in self.cfg.telegram_admin_ids

    def _sender_for(self, uid: int) -> Telegram | None:
        """Transport that can reach `uid`, or None if this process can't.

        A split deployment builds only its own transport, so a notice aimed
        at the other platform (say a monthly billing notice for a Soroush
        user, from the Telegram process) is undeliverable here — the process
        that serves that platform sends it.
        """
        if uid < 0:
            return self.soroush
        return self.tg if "telegram" in self._platforms else None

    def _notify(self, uid: int, text: str, reply_markup: Any = None) -> bool:
        """Send to `uid` if this process can reach it; True when delivered."""
        sender = self._sender_for(uid)
        if sender is None:
            log.debug("event=notify-skipped uid=%s reason=no-transport", uid)
            return False
        sender.send_message(uid, text, reply_markup=reply_markup)
        return True

    # ── IN-PLACE NAVIGATION ───────────────────────────────────
    @staticmethod
    def _message_id(result: Any) -> int | None:
        value = result.get("message_id") if isinstance(result, dict) else None
        return value if isinstance(value, int) else None

    def _command_ctx(self, chat_id: int) -> ScreenCtx:
        """Context for a command: reuse the chat's last screen when it exists."""
        stored = self._screens.get(chat_id)
        usable = stored if stored is not None and stored[0] is self.tg else None
        return ScreenCtx(
            chat_id=chat_id,
            message_id=usable[1] if usable else None,
            callback_id="",
            tg=self.tg,
            last_text=usable[2] if usable else None,
            is_callback=False,
        )

    def _resurface_menus(self) -> None:
        """Move tracked menus back to the bottom after fresh chat messages.

        Files, QR images, prompts and notices are sent as standalone messages,
        which leaves the in-place menu stranded higher up in the chat. Re-post
        the cached screen as the last message and remove the old copy. Screens
        whose last send *is* the menu need no work.
        """
        with self._send_lock:
            for chat_id, state in list(self._screens.items()):
                if chat_id in self._flow_active and chat_id in self._state:
                    continue  # a multi-step operation owns the chat until it ends
                transport, menu_id, text, keyboard, parse_mode = state
                last_sent = transport.sent_ids.get(abs(chat_id))
                if last_sent is None or last_sent == menu_id:
                    continue
                try:
                    result = transport.send_message(
                        chat_id, text, reply_markup=keyboard, parse_mode=parse_mode
                    )
                except TelegramError as exc:
                    log.warning(
                        "event=menu-resurface-error chat=%s err=%s", chat_id, exc
                    )
                    continue
                new_id = self._message_id(result)
                if new_id is None:
                    continue
                if not transport.delete_message(chat_id, menu_id):
                    # Telegram refuses to delete old messages; at least make
                    # the stale copy's buttons inert.
                    try:
                        transport.edit_message_reply_markup(
                            chat_id, menu_id, transport.keyboard([])
                        )
                    except TelegramError:
                        log.debug(
                            "event=stale-menu-keyboard-error chat=%s msg=%s",
                            chat_id,
                            menu_id,
                        )
                self._screens[chat_id] = (
                    transport,
                    new_id,
                    text,
                    keyboard,
                    parse_mode,
                )

    def _mark_screen_group(self, chat_id: int) -> None:
        """Treat trailing sends as part of the screen (e.g. admin queue cards).

        Without this, the final card would look like a message that displaced
        the menu and the menu header would be re-posted below its own cards.
        """
        state = self._screens.get(chat_id)
        if state is not None:
            state[0].sent_ids[abs(chat_id)] = state[1]

    def _mark_standalone(self, ctx: ScreenCtx | None) -> None:
        """Mark an edited standalone message as the chat's newest send.

        Editing does not update the transport's `sent_ids`, so after an invite
        is replaced in place (e.g. by a revoke notice) the menu tracker would
        think the menu is still last. This marker makes `_resurface_menus()`
        re-post the menu below that message, leaving it visible at the bottom.
        """
        if ctx is not None and ctx.is_callback and ctx.message_id is not None:
            ctx.tg.sent_ids[abs(ctx.chat_id)] = ctx.message_id

    def _screen(
        self,
        ctx: ScreenCtx | None,
        chat_id: int,
        text: str,
        *,
        reply_markup: dict | None = None,
        parse_mode: str = "",
        track: bool = True,
    ) -> dict[str, Any]:
        """Render a screen: edit the target message, or send a fresh one.

        ``ctx=None`` is an explicit fresh send (flows, forced queue refresh).
        Commands pass a non-callback ctx carrying the chat's last screen id.
        ``track=False`` sends a standalone message that must not become the
        chat's tracked menu (e.g. the invite-link bundle).
        """
        transport = ctx.tg if ctx is not None else self.tg
        target = ctx.message_id if ctx is not None else None
        keyboard = reply_markup if reply_markup is not None else transport.keyboard([])
        if target is not None:
            result = transport.show_screen(
                chat_id,
                target,
                text,
                reply_markup=reply_markup,
                parse_mode=parse_mode,
                current_text=ctx.last_text if ctx is not None else None,
            )
            if ctx is not None:
                ctx.last_text = text
            # A "not modified" edit returns no id, but the keyboard may have
            # changed; keep tracking the same id with the new payload.
            message_id = self._message_id(result) or target
        else:
            result = self.tg.send_message(
                chat_id, text, reply_markup=reply_markup, parse_mode=parse_mode
            )
            message_id = self._message_id(result)
        if message_id is not None and target is not None and message_id != target:
            # show_screen fell back to a fresh send: remove the superseded
            # screen so the chat does not accumulate dead keyboards.
            transport.delete_message(chat_id, target)
        old = self._screens.get(chat_id)
        if (
            track
            and message_id is not None
            and old is not None
            and old[0] is transport
            and old[1] not in (target, message_id)
        ):
            # The screen moved to a different message — a callback from a
            # standalone prompt, or a forced fresh render. Drop the previous
            # menu so the chat never keeps two tracked copies.
            transport.delete_message(chat_id, old[1])
        if track and message_id is not None:
            self._screens[chat_id] = (
                transport,
                message_id,
                text,
                keyboard,
                parse_mode,
            )
        return result

    def _notice_or_toast(
        self, ctx: ScreenCtx | None, chat_id: int, text: str
    ) -> None:
        """Short callback result: popup when editing is possible, else message."""
        if ctx is not None and ctx.is_callback and ctx.can_edit:
            ctx.toast(text)
            return
        self.tg.send_message(chat_id, text)

    def _drop_card(self, ctx: ScreenCtx | None) -> None:
        """Remove a handled request card (never a tracked screen)."""
        if ctx is not None and ctx.is_callback and ctx.message_id is not None:
            ctx.tg.delete_message(ctx.chat_id, ctx.message_id)

    # ── FLOW MESSAGE CLEANUP ───────────────────────────────────
    def _delete_message(
        self, chat_id: int, message_id: int, *, sender: Any | None = None
    ) -> bool:
        """Remove a bot message; a message Telegram won't delete is harmless."""
        transport = sender or self.tg
        try:
            return bool(transport.delete_message(chat_id, message_id))
        except Exception:
            log.debug(
                "event=cleanup-delete-error chat=%s msg=%s",
                chat_id,
                message_id,
                exc_info=True,
            )
            return False

    def _flow_begin(self, chat_id: int) -> None:
        """Hold the menu still while a multi-step operation is in progress."""
        self._flow_active.add(chat_id)
        self._flow_messages[chat_id] = []

    def _flow_step(self, chat_id: int, text: str, **kwargs: Any) -> dict[str, Any]:
        """Send an intermediate prompt that will be removed on success."""
        result = self.tg.send_message(chat_id, text, **kwargs)
        message_id = self._message_id(result)
        if message_id is not None and chat_id in self._flow_active:
            self._flow_messages.setdefault(chat_id, []).append(message_id)
        return result

    def _flow_cancel(self, chat_id: int) -> None:
        """Release a flow that ended without a completed operation."""
        self._flow_active.discard(chat_id)
        self._flow_messages.pop(chat_id, None)

    def _flow_finish(self, chat_id: int, *, result: Any = None) -> None:
        """Drop step messages and the previous result once a flow succeeds."""
        for message_id in self._flow_messages.pop(chat_id, []):
            self._delete_message(chat_id, message_id)
        previous = self._flow_result.pop(chat_id, None)
        if previous is not None:
            self._delete_message(chat_id, previous)
        message_id = self._message_id(result)
        if message_id is not None:
            self._flow_result[chat_id] = message_id
        self._flow_cancel(chat_id)

    def _replace_delivery(
        self, chat_id: int, peer_name: str, kind: str, result: Any, *, sender: Any
    ) -> None:
        """Keep only the newest config file / QR (and its pair) in a chat."""
        message_id = self._message_id(result)
        if message_id is None:
            return
        tracked = self._deliveries.setdefault(chat_id, {})
        for other_kind, (old_id, old_peer) in list(tracked.items()):
            if other_kind == kind or old_peer != peer_name:
                self._delete_message(chat_id, old_id, sender=sender)
        tracked[kind] = (message_id, peer_name)

    def _dispatch_on(self, platform: str, update: dict[str, Any]) -> None:
        sender = self.soroush if platform == "soroush" else self.tg
        prev, self.tg = self.tg, sender
        try:
            self._dispatch(_namespaced(platform, update))
        finally:
            self.tg = prev

    # ── LIFECYCLE ─────────────────────────────────────────────

    def start(self) -> None:
        telegram_ok = "telegram" in self._platforms and self._start_telegram()
        soroush_ok = "soroush" in self._platforms and self._start_soroush()
        if not telegram_ok and not soroush_ok:
            raise SystemExit("no platform came online (check token/proxy)")
        log.info(
            "event=bot-start platforms=%s meter=%s",
            ",".join(sorted(self._platforms)),
            "on" if self.cfg.meter_enabled else "off",
        )
        # initial sync of peers from pivpn (both platforms share the DB)
        self._reload_peers()
        # background metering thread — keep it on exactly one process when
        # the platforms run as two services (METER_ENABLED=0 on the other)
        if self.cfg.meter_enabled:
            threading.Thread(
                target=self._meter_loop, daemon=True, name="meter"
            ).start()
        else:
            log.info("event=meter-disabled reason=METER_ENABLED=0")
        # one blocking poll loop on this thread, the other in a worker
        if telegram_ok and soroush_ok:
            threading.Thread(
                target=self._poll_loop,
                args=("soroush",),
                daemon=True,
                name="poll-soroush",
            ).start()
            self._poll_loop("telegram")
        elif telegram_ok:
            self._poll_loop("telegram")
        else:
            self._poll_loop("soroush")
        log.info("event=bot-stopped")

    def _start_telegram(self) -> bool:
        """Register the Telegram command list; False if permanently unusable."""
        try:
            me = self.tg.me()
            self._bot_username = me.get("username", "")
            log.info("event=bot-online platform=telegram user=@%s", self._bot_username)
            try:
                self.tg.set_my_commands(_BOT_COMMANDS)
            except TelegramError as e:
                log.warning("event=commands-error platform=telegram err=%s", e)
            return True
        except TelegramError as e:
            log.warning("event=getme-error platform=telegram err=%s", e)
            if e.transient:
                log.warning(
                    "event=platform-degraded platform=telegram reason=transient-getme"
                )
                return True
            if "soroush" not in self._platforms:
                raise
            return False

    def _start_soroush(self) -> bool:
        """Register the Soroush command list; False if permanently unusable."""
        assert self.soroush is not None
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
            return True
        except TelegramError as e:
            log.warning("event=getme-error platform=soroush err=%s", e)
            if e.transient:
                log.warning(
                    "event=platform-degraded platform=soroush reason=transient-getme"
                )
                return True
            if "telegram" not in self._platforms:
                raise
            return False

    def _ensure_username(self, platform: str) -> None:
        """Retry getMe after boot if the API was down when startup probed it."""
        if platform == "soroush":
            if self._soroush_username or self.soroush is None:
                return
            transport = self.soroush
        else:
            if self._bot_username or self.tg is None:
                return
            transport = self.tg
        try:
            me = transport.me()
        except TelegramError as e:
            log.debug("event=getme-retry platform=%s err=%s", platform, e)
            return
        username = me.get("username", "")
        if platform == "soroush":
            self._soroush_username = username
        else:
            self._bot_username = username
        log.info("event=bot-online platform=%s user=@%s", platform, username)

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
            self._ensure_username(platform)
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
                # notices are standalone messages: restore the menu position
                self._resurface_menus()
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
        """Once per Jalali month, on day 1 — or catch up if day 1 was missed."""
        period = timeutil.current_period()
        prev = timeutil.previous_period(period)
        key = f"billing_notice_{period}"
        if self.db.get_meta(key):
            return
        if not timeutil.is_month_start(timeutil.now_ts()):
            # day 1 already passed without sending (bot was down): send now
            log.info("event=billing-notice-catchup period=%s", period)
        sent = 0
        try:
            for account in self.db.list_owner_ids():
                all_rx, all_tx = self.db.owner_lifetime_usage(account)
                debt = self._owner_debt_breakdown(account)
                if all_rx + all_tx <= 0 or debt["due"] <= 0:
                    continue
                users = self.db.list_users_for_owner(account)
                if not users:
                    continue
                text = i18n.with_header(
                    "\n".join(
                        [
                            i18n.t("monthly_notice_title"),
                            i18n.t("billing_account_name", name=account),
                            *self._owner_report(account, include_due=True),
                            "",
                            i18n.t("monthly_notice_cta"),
                        ]
                    )
                )
                kb = self.tg.keyboard(
                    [
                        [
                            self.tg.btn(i18n.t("billing_pay_btn"), _CB_PAY_PREV),
                        ]
                    ]
                )
                for u in users:
                    try:
                        if self._notify(u.telegram_id, text, kb):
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
        finally:
            self._resurface_menus()

    def _handle_message(self, msg: dict[str, Any]) -> None:
        chat_id = msg["chat"]["id"]
        text = (msg.get("text") or "").strip()
        from_user = msg.get("from", {})
        cmd = text.split(maxsplit=1)[0].lower() if text.startswith("/") else ""
        if "@" in cmd:
            cmd = cmd.split("@", 1)[0]
        ctx = self._command_ctx(chat_id)

        if cmd == "/start":
            payload = text[len(text.split(maxsplit=1)[0]) :].strip()
            self._handle_start(chat_id, from_user, payload, ctx=ctx)
            return
        if cmd in ("/menu", "/home"):
            self._show_menu(chat_id, from_user, ctx=ctx)
            return
        if cmd == "/config":
            user = self.db.get_user(from_user.get("id", 0))
            self._show_configs(chat_id, user, ctx=ctx)
            return
        if cmd in ("/account", "/billing"):
            user = self.db.get_user(from_user.get("id", 0))
            self._show_billing(chat_id, user, ctx=ctx)
            return
        if cmd == "/support":
            self._send_support(chat_id, ctx=ctx)
            return
        if cmd == "/help":
            self._send_help(chat_id, ctx=ctx)
            return

        # text-input conversation flows
        st = self._state.get(chat_id, {}).get("state")
        if st and self._handle_state(chat_id, msg, text):
            return
        # default: show menu
        self._show_menu(chat_id, from_user, ctx=ctx)

    def _handle_start(
        self,
        chat_id: int,
        from_user: dict[str, Any],
        payload: str,
        *,
        ctx: ScreenCtx | None = None,
    ) -> None:
        tg_id = from_user.get("id", 0)
        is_admin = self._is_admin("soroush" if tg_id < 0 else "telegram", abs(tg_id))
        if payload:
            display = (
                (from_user.get("first_name") or "")
                + " "
                + (from_user.get("last_name") or "")
            )
            peer_name, reason = self.db.claim_ephemeral(
                payload, tg_id, display.strip(), is_admin
            )
            if peer_name is None:
                key = "link_used" if reason == "used" else "link_expired"
                kb = self.tg.keyboard([[self.tg.btn(i18n.t("join_btn"), _CB_JOIN_REQ)]])
                self._screen(ctx, chat_id, i18n.t(key), reply_markup=kb)
                return
            self._notice_or_toast(ctx, chat_id, i18n.t("link_bound", peer=peer_name))
            self._show_menu(chat_id, from_user, ctx=ctx)
            return
        # no payload
        if is_admin:
            self._send_welcome(chat_id, i18n.t("welcome_admin"))
            self._send_admin_menu(chat_id, ctx=ctx)
            return
        user = self.db.get_user(tg_id)
        if user:
            self._send_welcome(
                chat_id,
                i18n.t("home_greeting", name=user.account_id),
            )
            self._send_user_menu(chat_id, user, ctx=ctx)
            return
        else:
            kb = self.tg.keyboard([[self.tg.btn(i18n.t("join_btn"), _CB_JOIN_REQ)]])
            self._send_welcome(
                chat_id,
                i18n.t("welcome_unbound", admin=self._admin_contact_label(chat_id)),
                kb,
            )

    def _send_welcome(self, chat_id: int, text: str, reply_markup=None) -> None:
        path = getattr(self.cfg, "brand_logo_path", "")
        if path and os.path.isfile(path):
            try:
                with open(path, "rb") as f:
                    self.tg.send_photo(
                        chat_id, f.read(), caption=text, reply_markup=reply_markup
                    )
                return
            except Exception:
                log.warning("event=brand-logo-error fallback=text")
        self.tg.send_message(chat_id, text, reply_markup=reply_markup)

    def _show_menu(
        self, chat_id: int, from_user: dict[str, Any], *, ctx: ScreenCtx | None = None
    ) -> None:
        tg_id = from_user.get("id", 0)
        if self._is_admin("soroush" if tg_id < 0 else "telegram", abs(tg_id)):
            self._send_admin_menu(chat_id, ctx=ctx)
            return
        user = self.db.get_user(tg_id)
        if user:
            self._send_user_menu(chat_id, user, ctx=ctx)
        else:
            kb = self.tg.keyboard([[self.tg.btn(i18n.t("join_btn"), _CB_JOIN_REQ)]])
            self._screen(
                ctx,
                chat_id,
                i18n.t("welcome_unbound", admin=self._admin_contact_label(chat_id)),
                reply_markup=kb,
            )

    def _send_user_menu(
        self, chat_id: int, user, *, ctx: ScreenCtx | None = None
    ) -> None:
        self._screen(ctx, chat_id, i18n.t("menu_hint"), reply_markup=self._user_menu_kb())

    def _send_admin_menu(self, chat_id: int, *, ctx: ScreenCtx | None = None) -> None:
        rows: list = []
        user = self.db.get_user(chat_id)
        if user:
            rows += self._user_menu_rows()
        rows += [
            [
                self.tg.btn(i18n.t("admin_list_users"), _CB_ADMIN_LIST),
                self.tg.btn(i18n.t("admin_add_user"), _CB_ADMIN_ADD),
            ],
            [self.tg.btn(i18n.t("admin_joins_btn"), _CB_ADMIN_JOINS)],
        ]
        kb = self.tg.keyboard(rows)
        self._screen(ctx, chat_id, i18n.t("menu_admin"), reply_markup=kb)

    def _support_handle(self) -> str:
        handle = (getattr(self.cfg, "telegram_support_handle", "") or "").strip()
        if not handle:
            return ""
        return handle if handle.startswith("@") else f"@{handle}"

    def _admin_contact_label(self, chat_id: int = 0) -> str:
        handle = self._support_handle()
        if handle:
            return handle
        admin_ids = self._admin_ids_for(chat_id) if chat_id else list(self.cfg.telegram_admin_ids)
        if not admin_ids:
            return "—"
        # show numeric Telegram/Soroush admin IDs
        return "، ".join(timeutil.to_fa_digits(str(a)) for a in admin_ids[:3])

    def _info_kb(self) -> dict[str, Any]:
        return self.tg.keyboard([[self.tg.btn(i18n.t("back"), _CB_BACK)]])

    def _send_support(
        self, chat_id: int, *, ctx: ScreenCtx | None = None
    ) -> None:
        handle = self._support_handle()
        text = (
            i18n.t("cmd_support", handle=handle)
            if handle
            else i18n.t("cmd_support_missing")
        )
        self._screen(ctx, chat_id, text, reply_markup=self._info_kb())

    def _send_help(self, chat_id: int, *, ctx: ScreenCtx | None = None) -> None:
        self._screen(ctx, chat_id, i18n.t("cmd_help"), reply_markup=self._info_kb())

    def _request_config(
        self, chat_id: int, user, *, ctx: ScreenCtx | None = None
    ) -> None:
        """Ask admins for another configuration of the user's account."""
        if not user:
            self.tg.send_message(
                chat_id,
                i18n.t("not_authorized", admin=self._admin_contact_label(chat_id)),
            )
            return
        uid = user.telegram_id
        if self.db.has_pending_config_request(uid, user.account_id):
            self._notice_or_toast(ctx, chat_id, i18n.t("toast_pending"))
            return
        try:
            request_id = self.db.add_config_request(
                uid, user.account_id, user.display_name
            )
        except Exception:
            log.exception("event=config-request-save-error user=%s", uid)
            self._notice_or_toast(ctx, chat_id, i18n.t("toast_busy"))
            return
        self._notify_admins_config_request(
            uid, user.account_id, user.display_name, request_id
        )
        self._notice_or_toast(ctx, chat_id, i18n.t("toast_config_request_sent"))

    def _handle_callback(self, cq: dict[str, Any]) -> None:
        msg = cq.get("message") or {}
        ctx = ScreenCtx(
            chat_id=(msg.get("chat") or {}).get("id", 0),
            message_id=msg.get("message_id"),
            callback_id=cq.get("id", ""),
            tg=self.tg,
        )
        try:
            self._route_callback(cq, ctx)
        finally:
            # Exactly one answerCallbackQuery per callback, with any toast
            # text accumulated by the handler (capped in ScreenCtx).
            ctx.tg.answer_callback(ctx.callback_id, ctx.ack_text())

    def _route_callback(self, cq: dict[str, Any], ctx: ScreenCtx) -> None:
        data = cq.get("data") or ""
        msg = cq.get("message") or {}
        chat_id = ctx.chat_id
        from_id = (cq.get("from") or {}).get("id", 0)
        if not chat_id:
            return
        is_admin = self._is_admin(
            "soroush" if from_id < 0 else "telegram", abs(from_id)
        )
        user = self.db.get_user(from_id)

        # route
        if data == _CB_BACK:
            self._state.pop(chat_id, None)
            self._flow_cancel(chat_id)
            self._show_menu(chat_id, cq.get("from", {}), ctx=ctx)
            return
        if data in (_CB_CONFIGS, _CB_CONNECT):  # legacy "cnx" buttons
            self._show_configs(chat_id, user, ctx=ctx)
            return
        if data.startswith(_CB_CONFIG_SELECT):
            token = data[len(_CB_CONFIG_SELECT) :]
            peer = self._resolve_config_for_user(user, token)
            if peer:
                self._show_config(chat_id, user, peer.name, ctx=ctx)
            else:
                self._show_configs(chat_id, user, ctx=ctx)
            return
        if data.startswith(_CB_CONNECT_PEER):
            self._send_profile_config(chat_id, user, data[len(_CB_CONNECT_PEER) :])
            return
        if data.startswith(_CB_CONNECT_QR_PEER):
            self._send_profile_qr(chat_id, user, data[len(_CB_CONNECT_QR_PEER) :])
            return
        if data.startswith(_CB_CONFIG_HISTORY):
            peer = self._resolve_config_for_user(
                user, data[len(_CB_CONFIG_HISTORY) :]
            )
            if peer:
                self._show_usage_history(chat_id, user, peer.name, ctx=ctx)
            else:
                self._show_configs(chat_id, user, ctx=ctx)
            return
        if data.startswith(_CB_CONFIG_REPORT):
            peer = self._resolve_config_for_user(user, data[len(_CB_CONFIG_REPORT) :])
            if peer:
                self._show_config_report(chat_id, user, peer.name, ctx=ctx)
            else:
                self._show_configs(chat_id, user, ctx=ctx)
            return
        if data == _CB_CONFIG_REQUEST:
            self._request_config(chat_id, user, ctx=ctx)
            return
        if data == _CB_BILLING:
            self._show_billing(chat_id, user, ctx=ctx)
            return
        if data == _CB_USAGE_HISTORY:
            self._show_usage_history(chat_id, user, ctx=ctx)
            return
        if data == _CB_JOIN_REQ:
            self._join_begin(chat_id, cq.get("from", {}), ctx=ctx)
            return
        if data == _CB_ADMIN_JOINS and is_admin:
            # A card's own back button also uses `a_joins`: refreshing from a
            # card must not replace that card with the queue header.
            card_codes = (
                _CB_ADMIN_JOIN_OK,
                _CB_ADMIN_JOIN_NO,
                _CB_ADMIN_CONFIG_REQ_OK,
                _CB_ADMIN_CONFIG_REQ_NO,
            )
            rows = (msg.get("reply_markup") or {}).get("inline_keyboard", [])
            from_card = any(
                str(b.get("callback_data", "")).startswith(card_codes)
                for row in rows
                for b in row
            )
            if from_card:
                self._drop_card(ctx)
            self._admin_joins_list(chat_id, ctx=None if from_card else ctx)
            return
        if data == _CB_PAY_PREV:
            self._pay_confirm(chat_id, user, ctx=ctx)
            return

        # admin routes
        if data == _CB_ADMIN and is_admin:
            self._send_admin_menu(chat_id, ctx=ctx)
            return
        if data == _CB_ADMIN_ADD and is_admin:
            self._begin_add_user(chat_id)
            return
        if data == _CB_ADMIN_LIST and is_admin:
            self._admin_list(chat_id, ctx=ctx)
            return

        # admin: accounts and their configurations
        if data.startswith(_CB_ADMIN_OWNER) and is_admin:
            account = self._resolve_admin_account(data[len(_CB_ADMIN_OWNER) :])
            if account:
                self._admin_owner_detail(chat_id, account, ctx=ctx)
            else:
                self.tg.send_message(chat_id, i18n.t("admin_account_not_found"))
            return
        if data.startswith(_CB_ADMIN_ADD_CONFIG) and is_admin:
            account = self._resolve_admin_account(data[len(_CB_ADMIN_ADD_CONFIG) :])
            if account:
                self._begin_add_config(chat_id, account)
            else:
                self.tg.send_message(chat_id, i18n.t("admin_account_not_found"))
            return
        if data.startswith(_CB_ADMIN_CONFIG) and is_admin:
            peer = self._resolve_admin_peer_name(data[len(_CB_ADMIN_CONFIG) :])
            if peer:
                self._admin_config_detail(chat_id, peer, ctx=ctx)
            else:
                self.tg.send_message(chat_id, i18n.t("admin_user_not_found"))
            return
        if data.startswith(_CB_ADMIN_USAGE_HISTORY) and is_admin:
            peer = self._resolve_admin_peer_name(data[len(_CB_ADMIN_USAGE_HISTORY) :])
            if peer:
                self._admin_usage_history(chat_id, peer, ctx=ctx)
            else:
                self.tg.send_message(chat_id, i18n.t("admin_user_not_found"))
            return
        if data.startswith(_CB_ADMIN_LINK_OWNER) and is_admin:
            account = self._resolve_admin_account(data[len(_CB_ADMIN_LINK_OWNER) :])
            if account:
                self._admin_link_issue(chat_id, account, ctx=ctx)
            else:
                self.tg.send_message(chat_id, i18n.t("admin_account_not_found"))
            return
        if data.startswith(_CB_ADMIN_LINK_REVOKE) and is_admin:
            account = self._resolve_admin_account(data[len(_CB_ADMIN_LINK_REVOKE) :])
            if account:
                self._admin_link_revoke(chat_id, account, ctx=ctx)
            else:
                self.tg.send_message(chat_id, i18n.t("admin_account_not_found"))
            return
        if data.startswith(_CB_ADMIN_CAP_OWNER) and is_admin:
            peer = self._resolve_admin_peer_name(data[len(_CB_ADMIN_CAP_OWNER) :])
            if peer:
                self._admin_cap_set(chat_id, peer)
            else:
                self.tg.send_message(chat_id, i18n.t("admin_user_not_found"))
            return
        if data.startswith(_CB_ADMIN_BLOCK_OWNER) and is_admin:
            peer = self._resolve_admin_peer_name(data[len(_CB_ADMIN_BLOCK_OWNER) :])
            if peer:
                self._admin_block_toggle(chat_id, peer, ctx=ctx)
            else:
                self.tg.send_message(chat_id, i18n.t("admin_user_not_found"))
            return
        if data.startswith(_CB_ADMIN_JOIN_OK) and is_admin:
            try:
                self._admin_join_begin(
                    chat_id, int(data[len(_CB_ADMIN_JOIN_OK) :]), ctx=ctx
                )
            except ValueError:
                pass
            return
        if data.startswith(_CB_ADMIN_JOIN_NO) and is_admin:
            try:
                self._admin_join_reject(
                    chat_id, int(data[len(_CB_ADMIN_JOIN_NO) :]), ctx=ctx
                )
            except ValueError:
                pass
            return
        if data.startswith(_CB_ADMIN_CONFIG_REQ_OK) and is_admin:
            try:
                self._admin_config_req_begin(
                    chat_id, int(data[len(_CB_ADMIN_CONFIG_REQ_OK) :]), ctx=ctx
                )
            except ValueError:
                pass
            return
        if data.startswith(_CB_ADMIN_CONFIG_REQ_NO) and is_admin:
            try:
                self._admin_config_req_reject(
                    chat_id, int(data[len(_CB_ADMIN_CONFIG_REQ_NO) :]), ctx=ctx
                )
            except ValueError:
                pass
            return
        self.tg.send_message(chat_id, i18n.t("unknown_command"))
