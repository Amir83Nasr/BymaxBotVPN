"""Minimal Telegram Bot API client over HTTPS through the gluetun HTTP proxy.

We deliberately do NOT use long-lived websockets or `python-telegram-bot`:
the requirement is a simple `getUpdates` long-poll loop, so a thin `requests`
wrapper is smaller, easier to audit, and has one runtime dependency.

Soroush Plus (api.splus.ir) speaks the same Bot API shape (getMe,
getUpdates, sendMessage, sendPhoto, sendDocument, answerCallbackQuery,
setMyCommands, inline keyboards), so `Soroush` reuses everything and only
swaps the base URL. Soroush is reachable directly (no proxy needed).
"""

from __future__ import annotations

import logging
import time
from typing import Any

import requests

log = logging.getLogger(__name__)

API_BASE = "https://api.telegram.org"
SOROUSH_API_BASE = "https://api.splus.ir"


class TelegramError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        transient: bool = False,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        # 5xx and network failures are outages, not bad configuration: the
        # poll loop should survive them and retry instead of exiting.
        self.transient = transient or (status_code is not None and status_code >= 500)


class Telegram:
    def __init__(
        self,
        token: str,
        proxy_url: str = "",
        *,
        poll_timeout: int = 50,
        connect_timeout: int = 15,
    ) -> None:
        if not token or not all(
            c in "0123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz-_"
            for c in token
        ):
            raise TelegramError("invalid bot token format")
        self._token = token
        self._base = f"{API_BASE}/bot{token}"
        self._proxies = {"http": proxy_url, "https": proxy_url} if proxy_url else None
        self._poll_timeout = poll_timeout
        self._connect_timeout = connect_timeout
        self._session = requests.Session()
        self._last_error = 0.0
        self._error_streak = 0
        # Last outgoing message id per chat; lets the bot detect that a fresh
        # message displaced its tracked menu screen.
        self.sent_ids: dict[int, int] = {}

    # ── LOW-LEVEL ─────────────────────────────────────────────
    def _call(
        self,
        method: str,
        payload: dict[str, Any] | None = None,
        *,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        url = f"{self._base}/{method}"
        payload = payload or {}  # ponytail: plain-text sends; add parse_mode only when needed
        t = timeout if timeout is not None else self._connect_timeout
        try:
            r = self._session.post(url, json=payload, timeout=t, proxies=self._proxies)
        except requests.RequestException as exc:
            raise TelegramError(f"network error: {exc}", transient=True) from exc
        if r.status_code == 429:
            # rate-limited
            retry = 1.0
            try:
                retry = float(r.json().get("parameters", {}).get("retry_after", 1))
            except ValueError:
                pass
            raise TelegramError(f"rate limited (retry_after={retry})", status_code=429)
        # Gateways may return 5xx with HTML instead of the API's JSON envelope.
        if r.status_code >= 500:
            raise TelegramError(
                f"api error: HTTP {r.status_code}", status_code=r.status_code
            )
        try:
            data = r.json()
        except ValueError as exc:
            raise TelegramError(f"bad json: {exc}", transient=True) from exc
        if not data.get("ok"):
            code = data.get("error_code")
            raise TelegramError(
                f"api error: {data.get('description')} ({code})",
                status_code=code if isinstance(code, int) else None,
            )
        return data["result"]

    # ── BOT LIFECYCLE ─────────────────────────────────────────
    def me(self) -> dict[str, Any]:
        return self._call("getMe")

    def set_my_commands(self, commands: list[dict[str, str]]) -> dict[str, Any]:
        """Register the bot's /command menu shown by Telegram clients."""
        return self._call("setMyCommands", {"commands": commands})

    def get_updates(self, offset: int = 0) -> list[dict[str, Any]]:
        """Long-poll. `timeout` is the *server-side* long-poll seconds;
        the requests timeout is server timeout + connect grace."""
        try:
            updates = self._call(
                "getUpdates",
                {
                    "offset": offset,
                    "timeout": self._poll_timeout,
                    "allowed_updates": ["message", "callback_query"],
                },
                timeout=self._poll_timeout + self._connect_timeout + 5,
            )
        except TelegramError as e:
            # Without a delay a failing API would be hammered in a tight loop.
            self._last_error = time.time()
            self._error_streak += 1
            delay = min(2 ** (self._error_streak - 1), 10)
            log.warning("event=poll-error err=%s retry_in=%ss", e, delay)
            time.sleep(delay)
            return []
        self._error_streak = 0
        return updates

    def answer_callback(self, callback_query_id: str, text: str = "") -> None:
        try:
            self._call(
                "answerCallbackQuery",
                {"callback_query_id": callback_query_id, "text": text},
                timeout=self._connect_timeout,
            )
        except TelegramError as e:
            log.debug("event=answer-callback-error err=%s", e)

    # ── SENDING ───────────────────────────────────────────────
    def _record_sent(self, chat_id: int, result: dict[str, Any]) -> dict[str, Any]:
        message_id = result.get("message_id")
        if isinstance(message_id, int):
            self.sent_ids[abs(chat_id)] = message_id
        return result

    def send_message(
        self,
        chat_id: int,
        text: str,
        *,
        reply_markup: dict | None = None,
        parse_mode: str = "",
        disable_web_page_preview: bool = True,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "disable_web_page_preview": disable_web_page_preview,
        }
        if parse_mode:
            payload["parse_mode"] = parse_mode
        if reply_markup:
            payload["reply_markup"] = reply_markup
        return self._record_sent(
            chat_id, self._call("sendMessage", payload, timeout=self._connect_timeout)
        )

    def send_document(
        self,
        chat_id: int,
        file_bytes: bytes,
        filename: str,
        caption: str = "",
        reply_markup: dict | None = None,
    ) -> dict[str, Any]:
        import json

        files = {"document": (filename, file_bytes, "text/plain")}
        url = f"{self._base}/sendDocument"
        payload: dict[str, Any] = {"chat_id": chat_id, "caption": caption}
        if reply_markup:
            payload["reply_markup"] = json.dumps(reply_markup)
        try:
            r = self._session.post(
                url,
                data=payload,
                files=files,
                timeout=self._connect_timeout,
                proxies=self._proxies,
            )
        except requests.RequestException as exc:
            raise TelegramError(f"network error: {exc}") from exc
        try:
            data = r.json()
        except ValueError as exc:
            raise TelegramError(f"bad json: {exc}") from exc
        if not data.get("ok"):
            raise TelegramError(f"api error: {data.get('description')}")
        return self._record_sent(chat_id, data["result"])

    def send_photo(
        self,
        chat_id: int,
        photo_bytes: bytes,
        caption: str = "",
        reply_markup: dict | None = None,
    ) -> dict[str, Any]:
        import json

        files = {"photo": ("qr.png", photo_bytes, "image/png")}
        url = f"{self._base}/sendPhoto"
        payload: dict[str, Any] = {"chat_id": chat_id, "caption": caption}
        if reply_markup:
            payload["reply_markup"] = json.dumps(reply_markup)
        try:
            r = self._session.post(
                url,
                data=payload,
                files=files,
                timeout=self._connect_timeout,
                proxies=self._proxies,
            )
        except requests.RequestException as exc:
            raise TelegramError(f"network error: {exc}") from exc
        try:
            data = r.json()
        except ValueError as exc:
            raise TelegramError(f"bad json: {exc}") from exc
        if not data.get("ok"):
            raise TelegramError(f"api error: {data.get('description')}")
        return self._record_sent(chat_id, data["result"])

    # ── EDITING / REPLACING MESSAGES ──────────────────────────
    def edit_message_text(
        self,
        chat_id: int,
        message_id: int,
        text: str,
        *,
        reply_markup: dict | None = None,
        parse_mode: str = "",
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": text,
        }
        if parse_mode:
            payload["parse_mode"] = parse_mode
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        return self._call("editMessageText", payload, timeout=self._connect_timeout)

    def edit_message_reply_markup(
        self, chat_id: int, message_id: int, reply_markup: dict
    ) -> dict[str, Any]:
        return self._call(
            "editMessageReplyMarkup",
            {
                "chat_id": chat_id,
                "message_id": message_id,
                "reply_markup": reply_markup,
            },
            timeout=self._connect_timeout,
        )

    def delete_message(self, chat_id: int, message_id: int) -> bool:
        """Remove one bot-owned message. Failures are non-fatal."""
        try:
            self._call(
                "deleteMessage",
                {"chat_id": chat_id, "message_id": message_id},
                timeout=self._connect_timeout,
            )
            return True
        except TelegramError as exc:
            log.info(
                "event=delete-fallback chat=%s msg=%s err=%s", chat_id, message_id, exc
            )
            return False

    def show_screen(
        self,
        chat_id: int,
        message_id: int | None,
        text: str,
        *,
        reply_markup: dict | None = None,
        parse_mode: str = "",
        current_text: str | None = None,
    ) -> dict[str, Any]:
        """Edit a menu message in place, falling back to a fresh send.

        Media messages (file/QR/welcome photo) cannot be turned into text by
        editMessageText; Soroush may not implement the edit methods at all.
        In either case a new message is preferable to losing navigation.
        """
        if message_id is not None:
            # An edit with no reply_markup keeps the old keyboard attached.
            edit_markup = reply_markup if reply_markup is not None else self.keyboard([])
            try:
                if current_text == text:
                    return self.edit_message_reply_markup(
                        chat_id, message_id, edit_markup
                    )
                return self.edit_message_text(
                    chat_id,
                    message_id,
                    text,
                    reply_markup=edit_markup,
                    parse_mode=parse_mode,
                )
            except TelegramError as exc:
                if exc.status_code == 400 and "not modified" in str(exc).lower():
                    return {}
                log.info(
                    "event=edit-fallback chat=%s msg=%s err=%s", chat_id, message_id, exc
                )
        return self.send_message(
            chat_id, text, reply_markup=reply_markup, parse_mode=parse_mode
        )

    # ── INLINE KEYBOARD HELPER ────────────────────────────────
    @staticmethod
    def keyboard(rows: list[list[dict[str, str]]]) -> dict[str, Any]:
        return {"inline_keyboard": rows}

    @staticmethod
    def btn(text: str, callback_data: str) -> dict[str, str]:
        # Enforce Telegram's 64-byte limit on callback_data.
        if len(callback_data.encode("utf-8")) > 64:
            raise TelegramError(f"callback_data too long: {callback_data!r}")
        return {"text": text, "callback_data": callback_data}


class Soroush(Telegram):
    """Soroush Plus transport. Same Bot API shape, different base URL.

    Token format (`<id>:<secret>`) already passes the Telegram character
    check, so only the base changes. No proxy: Soroush is not filtered.
    """

    def __init__(
        self,
        token: str,
        proxy_url: str = "",
        *,
        poll_timeout: int = 50,
        connect_timeout: int = 15,
    ) -> None:
        super().__init__(
            token,
            proxy_url,
            poll_timeout=poll_timeout,
            connect_timeout=connect_timeout,
        )
        self._base = f"{SOROUSH_API_BASE}/bot{token}"

    # ── NAMESPACE ─────────────────────────────────────────────
    # Soroush ids arrive raw-positive like Telegram's. The bot stores
    # Soroush users under negative ids (see bot/core.py `_uid`), so the
    # transport converts back to raw-positive on every send boundary.
    def send_message(self, chat_id: int, text: str, **kw) -> dict[str, Any]:
        return super().send_message(abs(chat_id), text, **kw)

    def send_document(
        self,
        chat_id: int,
        file_bytes: bytes,
        filename: str,
        caption: str = "",
        reply_markup: dict | None = None,
    ) -> dict[str, Any]:
        return super().send_document(
            abs(chat_id), file_bytes, filename, caption, reply_markup
        )

    def send_photo(
        self,
        chat_id: int,
        photo_bytes: bytes,
        caption: str = "",
        reply_markup: dict | None = None,
    ) -> dict[str, Any]:
        return super().send_photo(abs(chat_id), photo_bytes, caption, reply_markup)

    def edit_message_text(
        self,
        chat_id: int,
        message_id: int,
        text: str,
        **kw,
    ) -> dict[str, Any]:
        return super().edit_message_text(abs(chat_id), message_id, text, **kw)

    def edit_message_reply_markup(
        self, chat_id: int, message_id: int, reply_markup: dict
    ) -> dict[str, Any]:
        return super().edit_message_reply_markup(abs(chat_id), message_id, reply_markup)

    def delete_message(self, chat_id: int, message_id: int) -> bool:
        return super().delete_message(abs(chat_id), message_id)
