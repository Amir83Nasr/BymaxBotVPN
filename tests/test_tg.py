"""Transport error handling: outages are retried, bad config is fatal."""

from __future__ import annotations

import pytest

import vpnmeter.tg as tg
from vpnmeter.tg import Soroush, TelegramError


class _Response:
    def __init__(self, status_code: int, payload: dict | None = None) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> dict:
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


def test_5xx_without_json_is_transient(monkeypatch):
    client = Soroush("456:def")
    monkeypatch.setattr(client._session, "post", lambda *a, **kw: _Response(502))
    with pytest.raises(TelegramError) as excinfo:
        client.me()
    assert excinfo.value.status_code == 502
    assert excinfo.value.transient is True


def test_4xx_and_bad_token_are_not_transient(monkeypatch):
    client = Soroush("456:def")
    monkeypatch.setattr(
        client._session,
        "post",
        lambda *a, **kw: _Response(404, {"ok": False, "error_code": 404, "description": "Not Found"}),
    )
    with pytest.raises(TelegramError) as excinfo:
        client.me()
    assert excinfo.value.status_code == 404
    assert excinfo.value.transient is False
    assert TelegramError("invalid bot token format").transient is False


def test_get_updates_backs_off_and_resets(monkeypatch):
    client = Soroush("456:def")
    delays: list[int] = []
    monkeypatch.setattr(tg.time, "sleep", delays.append)

    def down(*a, **kw):
        raise TelegramError("api error: HTTP 502", status_code=502)

    monkeypatch.setattr(client, "_call", down)
    assert client.get_updates() == []
    assert client.get_updates() == []
    assert delays == [1, 2]

    monkeypatch.setattr(client, "_call", lambda *a, **kw: [])
    assert client.get_updates() == []
    assert client._error_streak == 0
    assert len(delays) == 2


def test_edit_message_text_payload(monkeypatch):
    client = tg.Telegram("123:abc")
    calls: list[tuple[str, dict]] = []
    monkeypatch.setattr(
        client,
        "_call",
        lambda method, payload=None, **kw: calls.append((method, payload)) or {},
    )
    kb = {"inline_keyboard": []}
    client.edit_message_text(
        100, 77, "menu", reply_markup=kb, parse_mode="HTML"
    )
    assert calls == [
        (
            "editMessageText",
            {
                "chat_id": 100,
                "message_id": 77,
                "text": "menu",
                "parse_mode": "HTML",
                "reply_markup": kb,
            },
        )
    ]


def test_show_screen_edits_keyboard_only_when_text_is_unchanged(monkeypatch):
    client = tg.Telegram("123:abc")
    methods: list[str] = []
    monkeypatch.setattr(
        client, "_call", lambda method, payload=None, **kw: methods.append(method) or {}
    )
    client.show_screen(100, 77, "menu", current_text="menu")
    assert methods == ["editMessageReplyMarkup"]


def test_show_screen_clears_keyboard_and_falls_back_on_edit_error(monkeypatch):
    client = tg.Telegram("123:abc")
    calls: list[tuple[str, dict]] = []

    def call(method, payload=None, **kw):
        calls.append((method, payload))
        if method == "editMessageText":
            raise TelegramError("message can't be edited", status_code=400)
        return {}

    monkeypatch.setattr(client, "_call", call)
    client.show_screen(100, 77, "menu")
    assert [name for name, _ in calls] == ["editMessageText", "sendMessage"]
    assert calls[0][1]["reply_markup"] == {"inline_keyboard": []}
    assert "reply_markup" not in calls[1][1]


def test_show_screen_treats_not_modified_as_success(monkeypatch):
    client = tg.Telegram("123:abc")
    calls: list[str] = []

    def call(method, payload=None, **kw):
        calls.append(method)
        if method == "editMessageText":
            raise TelegramError("Bad Request: message is not modified", status_code=400)
        return {}

    monkeypatch.setattr(client, "_call", call)
    client.show_screen(100, 77, "menu")
    assert calls == ["editMessageText"]


def test_soroush_edit_uses_positive_chat_id(monkeypatch):
    client = Soroush("456:def")
    payloads: list[dict] = []
    monkeypatch.setattr(
        client, "_call", lambda method, payload=None, **kw: payloads.append(payload) or {}
    )
    client.edit_message_text(-100, 77, "menu")
    client.edit_message_reply_markup(-100, 77, {"inline_keyboard": []})
    assert payloads[0]["chat_id"] == 100
    assert payloads[1]["chat_id"] == 100


def test_delete_message_payload_and_failure(monkeypatch):
    client = tg.Telegram("123:abc")
    calls: list[tuple[str, dict]] = []
    monkeypatch.setattr(
        client,
        "_call",
        lambda method, payload=None, **kw: calls.append((method, payload)) or {},
    )
    assert client.delete_message(100, 77) is True
    assert calls == [("deleteMessage", {"chat_id": 100, "message_id": 77})]

    def fail(method, payload=None, **kw):
        raise TelegramError("message not found", status_code=400)

    monkeypatch.setattr(client, "_call", fail)
    assert client.delete_message(100, 77) is False


def test_soroush_delete_uses_positive_chat_id(monkeypatch):
    client = Soroush("456:def")
    payloads: list[dict] = []
    monkeypatch.setattr(
        client, "_call", lambda method, payload=None, **kw: payloads.append(payload) or {}
    )
    client.delete_message(-100, 77)
    assert payloads[0]["chat_id"] == 100
