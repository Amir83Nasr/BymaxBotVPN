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
