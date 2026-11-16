"""Bot flow tests: config isolation, self-confirm payment, monthly notices."""

from __future__ import annotations

import os
import tempfile

from tests.fakes import FakePivpn
from vpnmeter import timeutil
from vpnmeter.bot import Bot
from vpnmeter.config import Config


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
        self.documents: list[tuple[int, str]] = []
        self.last_markup: dict | None = None
        self.markups: list[dict | None] = []

    def send_message(self, chat_id, text, **kw):
        self.messages.append((chat_id, text))
        self.last_markup = kw.get("reply_markup")
        self.markups.append(self.last_markup)
        return {}

    def send_document(self, chat_id, data, filename, **kw):
        self.documents.append((chat_id, filename))
        return {}

    def send_photo(self, *a, **k):
        self.last_markup = k.get("reply_markup")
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
        "amir.nasr", "K1", "10.164.29.10", cfg="Address = 10.164.29.10/32\n"
    )
    bot.pivpn.add_test_peer(
        "other", "K2", "10.164.29.11", cfg="Address = 10.164.29.11/32\n"
    )
    bot.db.upsert_peer("amir.nasr", "K1", "10.164.29.10", 1)
    bot.db.upsert_peer("other", "K2", "10.164.29.11", 1)
    bot.db.bind_user(100, "amir.nasr", "امیرحسین", False)
    bot.tg = _TG()
    return bot


def test_user_menu_has_two_buttons():
    bot = _bot()
    bot._show_menu(100, {"id": 100})
    rows = bot.tg.last_markup["inline_keyboard"]
    assert [b["callback_data"] for row in rows for b in row] == ["cnx", "bill"]


def test_cross_account_config_is_blocked():
    bot = _bot()
    bot._send_profile_config(100, bot.db.get_user(100), "other")
    assert "وصل نیست" in bot.tg.messages[-1][1]
    assert bot.tg.documents == []


def test_self_confirm_payment_zeroes_debt_in_one_step():
    bot = _bot()
    user = bot.db.get_user(100)
    prev = timeutil.previous_period(timeutil.current_period())
    bot.db.add_month_delta("amir.nasr", prev, 1024**3, 0)
    bot._pay_confirm(100, user)
    assert bot.db.total_paid("amir.nasr", prev) == 10_000
    assert bot._peer_due("amir.nasr", prev) == 0


def test_user_home_menu_is_compact_like_admin():
    bot = _bot()
    bot._show_menu(100, {"id": 100})
    assert bot.tg.messages[-1][1] == "🏠 منوی اصلی:"
    rows = bot.tg.last_markup["inline_keyboard"]
    assert [b["callback_data"] for row in rows for b in row] == ["cnx", "bill"]


def test_billing_report_shows_month_due_and_rate():
    bot = _bot()
    prev = timeutil.previous_period(timeutil.current_period())
    bot.db.add_month_delta("amir.nasr", prev, 1024**3, 0)
    bot.db.add_month_delta("amir.nasr", timeutil.current_period(), 1024**3, 0)
    bot._show_billing(100, bot.db.get_user(100))
    text = bot.tg.messages[-1][1]
    assert "📊 مصرف و حساب" in text
    assert "👤 نام حساب:" in text
    assert "📅 ماه:" in text
    assert "📈 مصرف ماه" in text
    assert "💰 هزینه ماه" in text
    assert "بدهی فعلی" in text
    assert "نرخ فعلی" in text and "هر گیگابایت" in text
    assert "هزینه کل" not in text
    assert "پرداخت‌ها" not in text
    assert (
        text.index("نام حساب")
        < text.index("بدهی فعلی")
        < text.index("📊 مصرف و حساب")
        < text.index("هزینه ماه")
        < text.index("نرخ فعلی")
    )


def test_payment_confirmation_shows_new_balance():
    bot = _bot()
    user = bot.db.get_user(100)
    prev = timeutil.previous_period(timeutil.current_period())
    bot.db.add_month_delta("amir.nasr", prev, 1024**3, 0)
    bot._pay_confirm(100, user)
    text = bot.tg.messages[-1][1]
    assert "بدهی فعلی: ۰ تومان" in text
    keys = [b["callback_data"] for r in bot.tg.last_markup["inline_keyboard"] for b in r]
    assert keys == ["cnx", "bill"]


def test_join_request_is_auto_from_user_id():
    bot = _bot()
    bot._handle_callback(
        {
            "id": "cb1",
            "data": "join",
            "from": {"id": 999, "first_name": "جدید"},
            "message": {"chat": {"id": 999}},
        }
    )
    pending = bot.db.get_join_request(999)
    assert pending is not None
    assert pending["want_name"] == "t999"
    assert pending["status"] == "pending"


def test_join_empty_copy_has_no_typo():
    from vpnmeter import i18n

    text = i18n.t("join_admin_empty")
    assert "بازی" not in text
    assert "جدید" in text


def test_buttons_use_emoji_and_compact_labels():
    bot = _bot()
    bot._show_menu(100, {"id": 100})
    labels = [b["text"] for row in bot.tg.last_markup["inline_keyboard"] for b in row]
    assert labels[0].startswith("⚙️") and labels[1].startswith("📊")
    assert all(len(label) <= 20 for label in labels)


def test_admin_payment_notifies_user_with_new_balance():
    bot = _bot()
    bot._state_pay_amount(
        1, {"state": "pay_amt", "peer": "amir.nasr", "admin_id": 1}, "10000"
    )
    assert any("بدهی فعلی" in text for _, text in bot.tg.messages)


def test_monthly_notice_sends_on_day1_once_per_period(monkeypatch):
    bot = _bot()
    start, _ = timeutil.period_bounds("1405-01")
    next_start, _ = timeutil.period_bounds("1405-02")
    bot.db.add_month_delta(
        "amir.nasr", timeutil.previous_period("1405-01"), 1024**3, 0
    )

    # day 1: fires once, no duplicate on later ticks
    monkeypatch.setattr(timeutil, "now_ts", lambda: start + 3600)
    bot._maybe_send_monthly_notices()
    sent = len(bot.tg.messages)
    assert sent > 0
    notice = bot.tg.messages[-1][1]
    assert "هزینه ماه" in notice
    assert "بدهی فعلی" in notice
    assert "نرخ فعلی" in notice
    assert "هزینه کل" not in notice
    assert "کل حساب" not in notice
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
        "amir.nasr", timeutil.previous_period("1405-01"), 1024**3, 0
    )
    # bot was down on day 1, first run on day 3 → sends anyway, then holds
    monkeypatch.setattr(timeutil, "now_ts", lambda: start + 2 * 86400)
    bot._maybe_send_monthly_notices()
    sent = len(bot.tg.messages)
    assert sent > 0
    bot._maybe_send_monthly_notices()
    assert len(bot.tg.messages) == sent  # flag set, no repeat


def test_admin_menu_has_three_buttons():
    bot = _bot()
    bot._send_admin_menu(1)
    rows = bot.tg.last_markup["inline_keyboard"]
    assert [b["callback_data"] for row in rows for b in row] == [
        "a_list",
        "a_add",
        "a_joins",
    ]


def test_admin_detail_has_five_operations():
    bot = _bot()
    bot._admin_owner_detail(1, "amir.nasr")
    rows = bot.tg.last_markup["inline_keyboard"]
    codes = [b["callback_data"] for row in rows for b in row]
    assert codes[:4] == [
        "a_lp<amir.nasr", "a_cp<amir.nasr", "a_pp<amir.nasr", "a_bp<amir.nasr"
    ]
    assert codes[4:] == ["a_rn<amir.nasr", "a_list"]


def test_admin_list_is_flat_and_debt_sorted():
    bot = _bot()
    for i in range(12):
        bot.db.upsert_peer(f"u{i:02d}", f"K{i}", f"10.0.0.{i}", 1)
    bot._admin_list(1)
    rows = bot.tg.last_markup["inline_keyboard"]
    assert any("amir" in b["text"] for row in rows for b in row)
    assert all(b["callback_data"].startswith("a_ow<") or b["callback_data"] == "adm"
               for row in rows for b in row)  # no search / pagination controls


def test_admin_pay_single_shot_autogb():
    bot = _bot()
    st = {"state": "pay_amt", "peer": "amir.nasr", "admin_id": 1}
    from vpnmeter.bot.callbacks import State

    st["state"] = State.ADMIN_PAY_AMOUNT
    bot._state_pay_amount(1, st, "25000")
    assert bot.db.total_paid_all("amir.nasr") == 25000
    pays = bot.db.list_payments("amir.nasr")
    assert pays[0]["gb_paid"] == 3  # ceil(25000/10000)


def test_lifetime_due_counts_all_months():
    bot = _bot()
    prev = timeutil.previous_period(timeutil.current_period())
    prev2 = timeutil.previous_period(prev)
    # two months, 1 GiB each => lifetime 2 GiB => 20,000 T
    bot.db.add_month_delta("amir.nasr", prev2, 1024**3, 0)
    bot.db.add_month_delta("amir.nasr", prev, 1024**3, 0)
    assert bot._lifetime_due("amir.nasr") == 20_000
    # one 10,000 payment should leave lifetime due at 10,000
    bot.db.add_payment("amir.nasr", prev, 10_000, 1, 1)
    assert bot._lifetime_due("amir.nasr") == 10_000
    # oldest unpaid period returned
    assert bot._oldest_unpaid_period("amir.nasr") == prev2


# ── ADMIN: CREATE USER ────────────────────────────────────────
def _msg(chat_id: int, text: str, from_id: int | None = None) -> dict:
    return {
        "chat": {"id": chat_id},
        "from": {"id": chat_id if from_id is None else from_id},
        "text": text,
    }


def test_add_user_steps_have_cancel_and_accept_persian_digits():
    from vpnmeter.bot.callbacks import State

    bot = _bot()
    bot._begin_add_user(1)
    assert bot.tg.last_markup["inline_keyboard"][0][0]["callback_data"] == "back"

    bot._handle_message(_msg(1, "new.user"))
    assert bot._state[1]["state"] == State.ADMIN_ADD_CAP
    assert bot.tg.last_markup["inline_keyboard"][0][0]["callback_data"] == "back"

    bot._handle_message(_msg(1, "۵۰"))
    assert bot.db.get_peer("new.user") is not None
    _rx, _tx, cap = bot.db.get_peer_month_total("new.user", timeutil.current_period())
    assert cap == 50
    assert 1 not in bot._state


def test_add_user_rejects_invalid_name_and_keeps_state():
    from vpnmeter.bot.callbacks import State

    bot = _bot()
    bot._begin_add_user(1)
    bot._handle_message(_msg(1, "bad name!"))
    assert bot._state[1]["state"] == State.ADMIN_ADD_NAME
    assert "مجاز نیست" in bot.tg.messages[-1][1]
    assert bot.tg.last_markup["inline_keyboard"][0][0]["callback_data"] == "back"


def test_add_user_rejects_duplicate_name_and_keeps_state():
    from vpnmeter.bot.callbacks import State

    bot = _bot()
    bot._begin_add_user(1)
    bot._handle_message(_msg(1, "amir.nasr"))
    assert bot._state[1]["state"] == State.ADMIN_ADD_NAME
    assert "از قبل وجود دارد" in bot.tg.messages[-1][1]
    # existing peer is untouched and no cap step was entered
    assert bot._state[1] == {"state": State.ADMIN_ADD_NAME}


def test_add_user_delivers_link_and_customer_ready_text():
    bot = _bot()
    bot._begin_add_user(1)
    bot._handle_message(_msg(1, "new.user"))
    bot._handle_message(_msg(1, "0"))

    texts = [text for _, text in bot.tg.messages]
    assert any("https://t.me/example_bot?start=" in t for t in texts)
    assert any("لینک اختصاصی" in t for t in texts)
    assert any("هر گیگابایت ۱۰٬۰۰۰ تومان" in t for t in texts)
    assert any("نامحدود" in t for t in texts)  # cap 0 label
    codes = [
        b["callback_data"]
        for markup in bot.tg.markups
        if markup
        for row in markup["inline_keyboard"]
        for b in row
    ]
    assert "a_ow<new.user" in codes


def test_admin_link_text_shows_single_config():
    bot = _bot()
    bot._admin_link_issue(1, "amir.nasr")
    text = next(t for _, t in bot.tg.messages if "لینک اختصاصی" in t)
    assert "amir.nasr" in text
    assert "کانفیگ" in text


def test_admin_link_uses_soroush_invite_for_soroush_chats():
    bot = _bot()
    bot._soroush_username = "bymax_soroush"
    bot._send_link_bundle(-1, "amir.nasr", [])
    texts = [text for _, text in bot.tg.messages]
    assert any("https://splus.ir/bymax_soroush" in t for t in texts)
    assert all("t.me" not in t for t in texts)


def test_admin_link_without_bot_username_warns_instead_of_dead_link():
    bot = _bot()
    bot._bot_username = ""
    bot._send_link_bundle(1, "amir.nasr", [])
    assert "نام کاربری ربات" in bot.tg.messages[-1][1]


def test_start_with_used_link_says_used_not_expired():
    bot = _bot()
    bot.db.create_ephemeral("tok", "amir.nasr", 1)
    bot._handle_start(500, {"id": 500, "first_name": "New"}, "tok")
    bot._handle_start(501, {"id": 501, "first_name": "Second"}, "tok")
    assert "قبلاً استفاده شده" in bot.tg.messages[-1][1]


def test_admin_link_message_offers_revoke():
    bot = _bot()
    bot._admin_link_issue(1, "amir.nasr")
    codes = [
        b["callback_data"]
        for row in bot.tg.last_markup["inline_keyboard"]
        for b in row
    ]
    assert "a_lr<amir.nasr" in codes
    assert "a_ow<amir.nasr" in codes


def test_admin_revoke_invalidates_unused_links_and_offers_new_one():
    bot = _bot()
    bot.db.create_ephemeral("old-token", "amir.nasr", 1)
    bot._handle_callback(
        {
            "id": "cb1",
            "data": "a_lr<amir.nasr",
            "from": {"id": 1},
            "message": {"chat": {"id": 1}},
        }
    )
    assert bot.db.claim_ephemeral("old-token", 900, "X", False) == (None, "missing")
    assert "لغو شد" in bot.tg.messages[-1][1]
    codes = [
        b["callback_data"]
        for row in bot.tg.last_markup["inline_keyboard"]
        for b in row
    ]
    assert "a_lp<amir.nasr" in codes


def test_admin_revoke_without_active_link_says_so():
    bot = _bot()
    bot._admin_link_revoke(1, "amir.nasr")
    assert "لینک فعالی" in bot.tg.messages[-1][1]


def test_admin_can_rename_peer_display_name():
    from vpnmeter.bot.callbacks import State, _CB_ADMIN_RENAME_OWNER

    bot = _bot()
    bot._handle_callback(
        {
            "id": "cb-rn",
            "data": _CB_ADMIN_RENAME_OWNER + "amir.nasr",
            "from": {"id": 1},
            "message": {"chat": {"id": 1}},
        }
    )
    assert bot._state[1]["state"] == State.ADMIN_RENAME
    bot._handle_message(_msg(1, "نام جدید"))
    assert bot.db.get_peer("amir.nasr").display_name == "نام جدید"
    assert 1 not in bot._state
    texts = [text for _, text in bot.tg.messages]
    assert any("به‌روزرسانی شد" in t for t in texts)


def test_billing_shows_updated_account_name():
    bot = _bot()
    bot.db.set_peer_display_name("amir.nasr", "کاربر تست")
    bot._show_billing(100, bot.db.get_user(100))
    text = bot.tg.messages[-1][1]
    assert "نام حساب: کاربر تست" in text
    assert text.index("نام حساب") < text.index("📊 مصرف و حساب")
