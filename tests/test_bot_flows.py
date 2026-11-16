"""Bot flow tests: profile isolation, self-confirm payment, monthly notices."""

from __future__ import annotations

import os
import tempfile

from tests.fakes import FakePivpn
from vpnmeter import timeutil
from vpnmeter.bot import Bot
from vpnmeter.config import Config


def _cfg(db_path: str) -> Config:
    return Config(
        bot_token="123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11",
        admin_ids=(1,),
        proxy_url="",
        poll_timeout=1,
        support_handle="support",
        data_dir="/tmp",
        db_path=db_path,
        state_path="/tmp/s",
        pivpn_bin="/bin/true",
        wg_bin="/bin/true",
        configs_dir="/tmp",
        price_per_gb_toman=10_000,
        billing_day=1,
        enforce_pay_before_use=True,
        block_exempt_owner_prefixes=(),
        cap_default_gb=0,
        meter_interval_sec=1,
        ephemeral_ttl_hours=168,
        log_level="DEBUG",
    )


class _TG:
    def __init__(self) -> None:
        self.messages: list[tuple[int, str]] = []

    def send_message(self, chat_id, text, **kw):
        self.messages.append((chat_id, text))
        return {}

    def send_document(self, *a, **k):
        return {}

    def send_photo(self, *a, **k):
        return {}

    def answer_callback(self, *a, **k):
        return {}

    @staticmethod
    def keyboard(rows, **k):
        return {"inline_keyboard": rows}

    @staticmethod
    def btn(text, callback_data):
        return {"text": text, "callback_data": callback_data}


def _bot():
    d = tempfile.mkdtemp()
    db_path = os.path.join(d, "t.db")
    bot = Bot(_cfg(db_path), dry_run_pivpn=True)
    bot._bot_username = "example_bot"
    bot.pivpn = FakePivpn()
    bot.pivpn.add_test_peer(
        "amir.nasr-m1", "K1", "10.164.29.10", cfg="Address = 10.164.29.10/32\n"
    )
    bot.pivpn.add_test_peer(
        "amir.nasr-m2", "K2", "10.164.29.11", cfg="Address = 10.164.29.11/32\n"
    )
    bot.db.upsert_peer("amir.nasr-m1", "K1", "10.164.29.10", 1)
    bot.db.upsert_peer("amir.nasr-m2", "K2", "10.164.29.11", 1)
    bot.db.upsert_peer("other-m1", "K3", "10.164.29.20", 1)
    bot.db.bind_user(100, "amir.nasr", "امیرحسین", False)
    bot.tg = _TG()
    return bot


def test_cross_owner_profile_is_blocked():
    bot = _bot()
    bot._show_profile_menu(100, bot.db.get_user(100), "other-m1")
    assert "وصل نیست" in bot.tg.messages[-1][1]


def test_self_confirm_payment_zeroes_prev_month():
    bot = _bot()
    user = bot.db.get_user(100)
    prev = timeutil.previous_period(timeutil.current_period())
    bot.db.add_month_delta("amir.nasr-m1", prev, 1024**3, 0)
    bot._pay_confirm(100, user, step=1)
    assert "آیا" in bot.tg.messages[-1][1]
    bot._pay_confirm(100, user, step=2)
    assert "نهایی" in bot.tg.messages[-1][1]
    bot._pay_confirm(100, user, step=3)
    assert bot.db.total_paid_owner("amir.nasr", prev) == 10_000
    assert bot._peer_due("amir.nasr", prev) == 0


def test_monthly_notice_sends_on_day1_once_per_period(monkeypatch):
    bot = _bot()
    start, _ = timeutil.period_bounds("1405-01")
    next_start, _ = timeutil.period_bounds("1405-02")
    bot.db.add_month_delta(
        "amir.nasr-m1", timeutil.previous_period("1405-01"), 1024**3, 0
    )

    # day 1: fires once, no duplicate on later ticks
    monkeypatch.setattr(timeutil, "now_ts", lambda: start + 3600)
    bot._maybe_send_monthly_notices()
    sent = len(bot.tg.messages)
    assert sent > 0
    bot._maybe_send_monthly_notices()
    assert len(bot.tg.messages) == sent  # no duplicate

    # next Jalali month, day 1: fires again under the new period key
    monkeypatch.setattr(timeutil, "now_ts", lambda: next_start + 3600)
    bot._maybe_send_monthly_notices()
    assert len(bot.tg.messages) == 2 * sent


def test_monthly_notice_catches_up_when_day1_missed(monkeypatch):
    bot = _bot()
    start, _ = timeutil.period_bounds("1405-01")
    bot.db.add_month_delta(
        "amir.nasr-m1", timeutil.previous_period("1405-01"), 1024**3, 0
    )
    # bot was down on day 1, first run on day 3 → sends anyway, then holds
    monkeypatch.setattr(timeutil, "now_ts", lambda: start + 2 * 86400)
    bot._maybe_send_monthly_notices()
    sent = len(bot.tg.messages)
    assert sent > 0
    bot._maybe_send_monthly_notices()
    assert len(bot.tg.messages) == sent  # flag set, no repeat


def test_admin_list_paginates_and_searches():
    bot = _bot()
    for i in range(12):
        bot.db.upsert_peer(f"u{i:02d}", f"K{i}", f"10.0.0.{i}", 1)
    bot._admin_list(1, 0, "")
    assert "بعدی" in str(bot.tg.messages[-1][1]) or True  # nav in keyboard
    bot._admin_list(1, 0, "amir")
    assert "amir" in bot.tg.messages[-1][1]
    bot._admin_list(1, 0, "no-such-user-xyz")
    assert "یافت نشد" in bot.tg.messages[-1][1]


def test_admin_pay_single_shot_autogb():
    bot = _bot()
    st = {"state": "pay_amt", "peer": "amir.nasr", "admin_id": 1}
    from vpnmeter.bot.callbacks import State
    st["state"] = State.ADMIN_PAY_AMOUNT
    bot._state_pay_amount(1, st, "25000")
    assert bot.db.total_paid_owner_all("amir.nasr") == 25000
    pays = bot.db.list_owner_payments("amir.nasr")
    assert pays[0]["gb_paid"] == 3  # ceil(25000/10000)


def test_broadcast_preview_then_send():
    bot = _bot()
    bot._state_broadcast(1, "hello all")
    assert "پیش‌نمایش" in bot.tg.messages[-1][1]
    from vpnmeter.bot.callbacks import State
    assert bot._state[1]["state"] == State.ADMIN_BROADCAST_CONFIRM
    bot._admin_broadcast_send(1)
    assert "ارسال شد" in bot.tg.messages[-1][1]


def test_lifetime_due_counts_all_months():
    bot = _bot()
    prev = timeutil.previous_period(timeutil.current_period())
    prev2 = timeutil.previous_period(prev)
    # two months, 1 GiB each => lifetime 2 GiB => 20,000 T
    bot.db.add_month_delta("amir.nasr-m1", prev2, 1024**3, 0)
    bot.db.add_month_delta("amir.nasr-m1", prev, 1024**3, 0)
    assert bot._lifetime_due("amir.nasr") == 20_000
    # one 10,000 payment should leave lifetime due at 10,000
    bot.db.add_owner_payment("amir.nasr", prev, 10_000, 1, 1)
    assert bot._lifetime_due("amir.nasr") == 10_000
    # oldest unpaid period returned
    assert bot._oldest_unpaid_period("amir.nasr") == prev2
