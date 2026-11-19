"""Soroush namespace: negative ids, shared handlers, invite text."""

from __future__ import annotations

import os
import tempfile

from tests.fakes import FakePivpn
from vpnmeter.bot import Bot
from vpnmeter.bot.core import _namespaced
from vpnmeter.config import Config
from vpnmeter.links import build_soroush_invite


def _cfg(db_path: str) -> Config:
    return Config(
        telegram_bot_token="123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11",
        telegram_admin_ids=(1,),
        telegram_proxy_url="",
        poll_timeout=1,
        telegram_support_handle="support",
        data_dir="/tmp",
        db_path=db_path,
        telegram_state_path="/tmp/s",
        soroush_state_path="/tmp/ss",
        pivpn_bin="/bin/true",
        wg_bin="/bin/true",
        configs_dir="/tmp",
        price_per_gb_toman=10_000,
        billing_day=1,
        enforce_pay_before_use=False,
        block_exempt_owner_prefixes=(),
        cap_default_gb=0,
        meter_interval_sec=1,
        ephemeral_ttl_hours=168,
        log_level="DEBUG",
        soroush_bot_token="123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11",
        soroush_admin_ids=(300,),
        soroush_proxy_url="",
    )


class _TG:
    def __init__(self) -> None:
        self.messages: list[tuple[int, str]] = []
        self.sent_ids: dict[int, int] = {}
        self.deleted: list[tuple[int, int]] = []
        self._next_id = 1000

    def send_message(self, chat_id, text, **kw):
        self.messages.append((chat_id, text))
        self._next_id += 1
        result = {"message_id": self._next_id}
        self.sent_ids[abs(chat_id)] = self._next_id
        return result

    def delete_message(self, chat_id, message_id):
        self.deleted.append((chat_id, message_id))
        return True

    def answer_callback(self, *a, **k):
        return {}

    @staticmethod
    def keyboard(rows, **k):
        return {"inline_keyboard": rows}

    @staticmethod
    def btn(text, callback_data):
        return {"text": text, "callback_data": callback_data}


def _upd(raw_id: int, text: str, n: int = 1) -> dict:
    return {
        "update_id": n,
        "message": {
            "message_id": n,
            "chat": {"id": raw_id},
            "from": {"id": raw_id, "first_name": "Demo"},
            "text": text,
        },
    }


def _bot() -> Bot:
    d = tempfile.mkdtemp()
    bot = Bot(_cfg(os.path.join(d, "t.db")), dry_run_pivpn=True)
    bot._bot_username = "example_bot"
    bot._soroush_username = "example_soroush"
    bot.pivpn = FakePivpn()
    bot.pivpn.add_test_peer("dev-bob", "K3", "10.164.29.12")
    bot.db.upsert_peer("dev-bob", "K3", "10.164.29.12", 1)
    bot.db.bind_user(-200, "dev-bob", "باب", False)
    bot.tg = _TG()
    bot.soroush = _TG()
    return bot


def test_namespaced_negates_soroush_ids():
    u = _namespaced("soroush", _upd(200, "/start"))
    assert u["message"]["chat"]["id"] == -200
    assert u["message"]["from"]["id"] == -200
    v = _namespaced("telegram", _upd(100, "/start"))
    assert v["message"]["chat"]["id"] == 100


def test_soroush_bound_user_gets_user_menu():
    bot = _bot()
    bot._dispatch_on("soroush", _upd(200, "/start"))
    assert bot.db.get_user(-200) is not None
    assert any("منوی اصلی" in text for _, text in bot.soroush.messages)


def test_soroush_unbound_user_gets_unbound():
    bot = _bot()
    bot._dispatch_on("soroush", _upd(999, "/start"))
    assert any("عضویت" in text for _, text in bot.soroush.messages)


def test_soroush_admin_gets_admin_menu():
    bot = _bot()
    bot._dispatch_on("soroush", _upd(300, "/start"))
    assert any("مدیریت" in text for _, text in bot.soroush.messages)


def test_soroush_start_token_binds_user():
    bot = _bot()
    bot.db.create_ephemeral("srtok", "dev-bob", 24)
    bot._dispatch_on("soroush", _upd(777, "/start srtok"))
    user = bot.db.get_user(-777)
    assert user is not None
    assert user.account_id == "dev.bob"
    assert user.selected_peer == "dev-bob"


def test_dev_seed_binds_platform_peers():
    import os

    os.environ["SEED_USERS"] = "111:dev.ali,222:dev.amir"
    try:
        from vpnmeter.dev import make_dev_bot

        d = tempfile.mkdtemp()
        bot, fake = make_dev_bot(_cfg(os.path.join(d, "t.db")))
        assert bot.db.get_user(111).account_id == "dev.ali"
        assert bot.db.get_user(-222).account_id == "dev.amir"
        assert [p.name for p in fake.list_peers()] == [
            "dev.ali",
            "dev.ali-laptop",
            "dev.amir",
            "dev.sara",
            "dev.mina",
            "dev.omid",
            "dev.reza",
            "dev.nima",
            "dev.hadi",
            "dev.tara",
            "dev.aria",
        ]
    finally:
        del os.environ["SEED_USERS"]


def test_soroush_invite_is_start_command_not_deeplink():
    invite = build_soroush_invite("example_bot", "TOK")
    assert "https://splus.ir/example_bot" in invite
    assert "/start TOK" in invite
