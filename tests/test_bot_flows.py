"""Bot flow tests: connection file isolation, self-confirm payment, monthly notices."""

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
        self.document_captions: list[str] = []
        self.document_markups: list[dict | None] = []
        self.photos: list[tuple[int, str]] = []
        self.last_markup: dict | None = None
        self.markups: list[dict | None] = []
        self.edits: list[tuple[int, int, str, dict | None]] = []
        self.acks: list[tuple[str, str]] = []
        self.deleted: list[tuple[int, int]] = []
        self.edit_error: str | None = None
        self.sent_ids: dict[int, int] = {}
        self._next_id = 1000

    def _record(self, chat_id, result):
        self.sent_ids[abs(chat_id)] = result["message_id"]
        return result

    def _next_message(self):
        self._next_id += 1
        return {"message_id": self._next_id}

    def send_message(self, chat_id, text, **kw):
        self.messages.append((chat_id, text))
        self.last_markup = kw.get("reply_markup")
        self.markups.append(self.last_markup)
        return self._record(chat_id, self._next_message())

    def delete_message(self, chat_id, message_id):
        self.deleted.append((chat_id, message_id))
        return True

    def send_document(self, chat_id, data, filename, **kw):
        self.documents.append((chat_id, filename))
        self.document_captions.append(kw.get("caption", ""))
        self.document_markups.append(kw.get("reply_markup"))
        return self._record(chat_id, self._next_message())

    def send_photo(self, chat_id, data, **k):
        self.photos.append((chat_id, k.get("caption", "")))
        self.last_markup = k.get("reply_markup")
        return self._record(chat_id, self._next_message())

    def answer_callback(self, callback_id="", text="", **k):
        self.acks.append((callback_id, text))
        return {}

    def show_screen(self, chat_id, message_id, text, **kw):
        markup = kw.get("reply_markup")
        if message_id is not None and not self.edit_error:
            # Mirrors Telegram.show_screen: editing always sends an explicit
            # keyboard, so screens without buttons clear the old one.
            edit_markup = markup if markup is not None else {"inline_keyboard": []}
            self.edits.append((chat_id, message_id, text, edit_markup))
            self.last_markup = edit_markup
            return {"message_id": message_id}
        return self.send_message(chat_id, text, reply_markup=markup)

    @staticmethod
    def keyboard(rows, **k):
        return {"inline_keyboard": rows}

    @staticmethod
    def btn(text, callback_data):
        return {"text": text, "callback_data": callback_data}


def _bot():
    d = tempfile.mkdtemp()
    db_path = os.path.join(d, "t.db")
    bot = Bot(_cfg(db_path), dry_run_pivpn=False)
    bot._bot_username = "example_bot"
    bot.pivpn = FakePivpn()
    bot.pivpn.add_test_peer(
        "amir.nasr", "K1", "10.164.29.10", cfg="Address = 10.164.29.10/32\n"
    )
    bot.pivpn.add_test_peer(
        "other", "K2", "10.164.29.11", cfg="Address = 10.164.29.11/32\n"
    )
    bot.db.upsert_peer("amir.nasr", "K1", "10.164.29.10", 1)
    bot.db.upsert_peer("amir.nasr-laptop", "K1b", "10.164.29.12", 1)
    bot.db.upsert_peer("other", "K2", "10.164.29.11", 1)
    bot.db.bind_user(100, "amir.nasr", "امیرحسین", False)
    bot.tg = _TG()
    return bot


def test_user_menu_has_two_buttons():
    bot = _bot()
    bot._show_menu(100, {"id": 100})
    rows = bot.tg.last_markup["inline_keyboard"]
    assert [b["callback_data"] for row in rows for b in row] == ["cfgs", "bill"]


def test_configurations_list_and_config_actions_are_scoped_to_account():
    bot = _bot()
    bot._show_configs(100, bot.db.get_user(100))
    rows = bot.tg.last_markup["inline_keyboard"]
    codes = [b["callback_data"] for row in rows for b in row]
    assert codes == [
        "cf<amir.nasr",
        "cf<amir.nasr-laptop",
        "cqr",
        "back",
    ]
    assert [b["text"] for row in rows for b in row][:2] == [
        "⚙️ amir.nasr",
        "⚙️ amir.nasr-laptop",
    ]  # no "selected configuration" marker
    text = bot.tg.messages[-1][1]
    assert (
        text.index("👤 حساب: amir.nasr")
        < text.index("🔢 تعداد کانفیگ‌ها: ۲")
        < text.index("⚙️ کانفیگ مورد نظر را انتخاب کنید:")
    )
    bot._handle_callback(
        {
            "id": "cb1",
            "data": "cf<amir.nasr-laptop",
            "from": {"id": 100},
            "message": {"chat": {"id": 100}},
        }
    )
    assert bot.db.get_user(100).account_id == "amir.nasr"
    assert bot.db.get_user(100).selected_peer == "amir.nasr"  # clicking does not select
    codes = [
        b["callback_data"]
        for row in bot.tg.last_markup["inline_keyboard"]
        for b in row
    ]
    assert codes == [
        "cnx<amir.nasr-laptop",
        "cnq<amir.nasr-laptop",
        "cfh<amir.nasr-laptop",
        "cfgs",
    ]
    # another account's configuration is never selectable
    assert not bot.db.set_selected_peer(100, "other")


def test_user_can_request_another_configuration():
    bot = _bot()
    notices: list[tuple[int, str, object]] = []
    bot._notify = lambda uid, text, markup=None: notices.append((uid, text, markup)) or True
    bot._handle_callback(
        {
            "id": "cb1",
            "data": "cqr",
            "from": {"id": 100},
            "message": {"chat": {"id": 100}},
        }
    )
    assert len(notices) == 1
    assert notices[0][0] == 1
    assert notices[0][1] == (
        "👤 درخواست کانفیگ جدید\n\n"
        "👤 حساب: amir.nasr\n"
        "🆔 کاربر: امیرحسین\n\n"
        "برای تایید یا رد، از دکمه‌های زیر استفاده کنید."
    )
    assert [
        b["callback_data"]
        for row in notices[0][2]["inline_keyboard"]
        for b in row
    ] == ["a_cok<1", "a_cno<1"]
    assert "ارسال شد" in bot.tg.messages[-1][1]
    pending = bot.db.list_pending_config_requests()
    assert len(pending) == 1
    assert pending[0]["telegram_id"] == 100
    assert pending[0]["account_id"] == "amir.nasr"


def test_config_request_notice_does_not_repeat_equal_account_and_user():
    bot = _bot()
    bot.db.bind_user(100, "amir.nasr", "amir.nasr", False)
    notices: list[tuple[int, str, object]] = []
    bot._notify = lambda uid, text, markup=None: notices.append((uid, text, markup)) or True
    bot._handle_callback(
        {
            "id": "cb1",
            "data": "cqr",
            "from": {"id": 100},
            "message": {"chat": {"id": 100}},
        }
    )
    assert len(notices) == 1
    assert notices[0][1] == (
        "👤 درخواست کانفیگ جدید\n\n"
        "👤 حساب: amir.nasr\n\n"
        "برای تایید یا رد، از دکمه‌های زیر استفاده کنید."
    )
    assert "🆔" not in notices[0][1]


def test_repeated_config_request_does_not_pile_up():
    bot = _bot()
    for _ in range(2):
        bot._handle_callback(
            {
                "id": "cb1",
                "data": "cqr",
                "from": {"id": 100},
                "message": {"chat": {"id": 100}},
            }
        )
    assert len(bot.db.list_pending_config_requests()) == 1
    assert "در انتظار بررسی" in bot.tg.messages[-1][1]


def test_admin_requests_list_includes_config_requests():
    bot = _bot()
    bot.db.add_config_request(100, "amir.nasr", "امیرحسین")
    bot._handle_callback(
        {
            "id": "cb1",
            "data": "a_joins",
            "from": {"id": 1},
            "message": {"chat": {"id": 1}},
        }
    )
    from vpnmeter import i18n

    assert (1, i18n.t("join_admin_title", n="1")) in bot.tg.messages
    row = bot.tg.messages[-1][1]
    assert row == "⚙️ درخواست کانفیگ\n\n👤 حساب: amir.nasr"
    codes = [
        b["callback_data"]
        for r in bot.tg.last_markup["inline_keyboard"]
        for b in r
    ]
    assert codes == ["a_cok<1", "a_cno<1"]


def test_request_queue_mixes_both_types_with_unique_buttons():
    bot = _bot()
    for uid in (800, 801):
        bot.db.upsert_join_request(uid, f"user{uid}", f"t{uid}")
    for uid in (100, 101, 102):
        bot.db.add_config_request(uid, "amir.nasr", f"user{uid}")
    bot._handle_callback(
        {
            "id": "cb1",
            "data": "a_joins",
            "from": {"id": 1},
            "message": {"chat": {"id": 1}},
        }
    )
    assert len(bot.tg.messages) == 6  # header + five requests
    codes = [
        b["callback_data"]
        for kb in bot.tg.markups[1:]
        for row in kb["inline_keyboard"]
        for b in row
    ]
    actions = [code for code in codes if code != "a_joins"]
    assert len(actions) == len(set(actions))  # back button is shared by design
    assert "a_jok<800" in codes
    assert "a_cok<1" in codes and "a_cok<3" in codes
    config_keyboards = [
        kb
        for kb in bot.tg.markups[1:]
        if any(b["callback_data"].startswith("a_cok<") for row in kb["inline_keyboard"] for b in row)
    ]
    assert len(config_keyboards) == 3
    assert all(len(kb["inline_keyboard"]) == 1 for kb in config_keyboards)
    assert all(
        kb["inline_keyboard"][0][0]["callback_data"] == "a_joins"
        for kb in bot.tg.markups[1:]
        if kb not in config_keyboards
    )

    # approving one of several requests only affects that request
    bot._handle_callback(
        {
            "id": "cb2",
            "data": "a_cok<2",
            "from": {"id": 1},
            "message": {"chat": {"id": 1}},
        }
    )
    assert bot._state[1]["config_request_id"] == 2
    assert bot.db.get_config_request(2)["status"] == "pending"


def test_large_request_queue_is_bounded_without_starving_new_types():
    bot = _bot()
    for uid in range(800, 812):
        bot.db.upsert_join_request(uid, f"user{uid}", f"t{uid}")
    bot.db.add_config_request(100, "amir.nasr", "cfg-user")
    bot._handle_callback(
        {
            "id": "cb1",
            "data": "a_joins",
            "from": {"id": 1},
            "message": {"chat": {"id": 1}},
        }
    )
    from vpnmeter import i18n

    assert (1, i18n.t("join_admin_title", n="13")) in bot.tg.messages
    assert len(bot.tg.messages) == 11  # header + 10 rows
    codes = [
        b["callback_data"]
        for kb in bot.tg.markups[1:]
        for row in kb["inline_keyboard"]
        for b in row
    ]
    actions = [code for code in codes if code != "a_joins"]
    assert len(actions) == len(set(actions))
    assert "a_cok<1" in codes  # newest config request still reachable


def test_admin_can_approve_config_request_from_requests():
    from vpnmeter.bot.callbacks import State

    bot = _bot()
    rid = bot.db.add_config_request(100, "amir.nasr", "امیرحسین")
    bot._handle_callback(
        {
            "id": "cb1",
            "data": f"a_cok<{rid}",
            "from": {"id": 1},
            "message": {"chat": {"id": 1}},
        }
    )
    assert bot._state[1]["state"] == State.ADMIN_ADD_CONFIG_NAME
    assert bot._state[1]["config_request_id"] == rid

    notices: list[tuple[int, str, object]] = []
    bot._notify = lambda uid, text, markup=None: notices.append((uid, text, markup)) or True
    bot._handle_state(1, {"from": {"id": 1}}, "amir.nasr-tablet")
    assert bot.db.get_peer("amir.nasr-tablet") is not None
    assert bot.db.get_config_request(rid)["status"] == "approved"
    assert len(notices) == 1
    assert notices[0][0] == 100
    assert "amir.nasr-tablet" in notices[0][1]
    assert (100, "amir.nasr-tablet.conf") in bot.tg.documents


def test_admin_can_reject_config_request_from_requests():
    bot = _bot()
    rid = bot.db.add_config_request(100, "amir.nasr", "امیرحسین")
    notices: list[tuple[int, str, object]] = []
    bot._notify = lambda uid, text, markup=None: notices.append((uid, text, markup)) or True
    bot._handle_callback(
        {
            "id": "cb1",
            "data": f"a_cno<{rid}",
            "from": {"id": 1},
            "message": {"chat": {"id": 1}},
        }
    )
    assert bot.db.get_config_request(rid)["status"] == "rejected"
    assert len(notices) == 1
    assert notices[0][0] == 100
    assert "رد شد" in notices[0][1]


def test_config_view_shows_its_own_report_without_a_report_button():
    bot = _bot()
    prev = timeutil.previous_period(timeutil.current_period())
    bot.db.add_month_delta("amir.nasr", prev, 3 * 1024**3, 0)
    bot.db.add_month_delta("amir.nasr-laptop", prev, 1024**3, 0)
    bot.db.add_month_delta(
        "amir.nasr-laptop", timeutil.current_period(), 1024**3, 0
    )
    bot._show_config(100, bot.db.get_user(100), "amir.nasr-laptop")
    text = bot.tg.messages[-1][1]
    assert text == (
        "🤖 بایمکس | Bymax\n"
        "\n"
        "👤 حساب: amir.nasr\n"
        "⚙️ کانفیگ: amir.nasr-laptop\n"
        "📌 وضعیت سرویس: فعال\n"
        "💳 بدهی فعلی کانفیگ: ۲۰٬۰۰۰ تومان\n"
        "\n"
        "📊 مصرف و حساب\n"
        f"📅 ماه: {timeutil.period_label_fa(timeutil.current_period())}\n"
        "📈 مصرف ماه: ۱.۰ گیگابایت\n"
        "💰 هزینه ماه: ۱۰٬۰۰۰ تومان\n"
        "\n"
        "ℹ️ نرخ فعلی: هر گیگابایت ۱۰٬۰۰۰ تومان"
    )
    codes = [
        b["callback_data"]
        for row in bot.tg.last_markup["inline_keyboard"]
        for b in row
    ]
    assert codes == [
        "cnx<amir.nasr-laptop",
        "cnq<amir.nasr-laptop",
        "cfh<amir.nasr-laptop",
        "cfgs",
    ]


def test_config_view_shows_zero_config_debt_without_settled_note():
    bot = _bot()
    bot._show_config(100, bot.db.get_user(100), "amir.nasr")
    text = bot.tg.messages[-1][1]
    assert "💳 بدهی فعلی کانفیگ: ۰ تومان" in text
    assert "تسویه شده" not in text


def test_config_history_and_report_are_scoped_to_one_configuration():
    bot = _bot()
    prev = timeutil.previous_period(timeutil.current_period())
    bot.db.add_month_delta("amir.nasr", prev, 3 * 1024**3, 0)
    bot.db.add_month_delta("amir.nasr-laptop", prev, 1024**3, 0)
    bot._show_usage_history(100, bot.db.get_user(100), "amir.nasr")
    text = bot.tg.messages[-1][1]
    assert "تاریخچه مصرف کانفیگ" in text
    assert "amir.nasr" in text
    assert "amir.nasr-laptop" not in text
    codes = [
        b["callback_data"]
        for row in bot.tg.last_markup["inline_keyboard"]
        for b in row
    ]
    assert codes == ["cf<amir.nasr"]
    bot._show_config_report(100, bot.db.get_user(100), "amir.nasr-laptop")
    text = bot.tg.messages[-1][1]
    assert "گزارش مصرف کانفیگ" in text
    assert "amir.nasr-laptop" in text


def test_each_configuration_delivers_its_own_file_and_qr():
    bot = _bot()
    user = bot.db.get_user(100)
    bot._send_profile_config(100, user, "amir.nasr-laptop")
    assert bot.tg.documents[-1] == (100, "amir.nasr-laptop.conf")
    caption = bot.tg.document_captions[-1]
    assert caption == (
        "🤖 بایمکس | Bymax\n"
        "\n"
        "👤 حساب: amir.nasr\n"
        "⚙️ کانفیگ: amir.nasr-laptop\n"
        "\n"
        "🔐 فایل اتصال WireGuard\n"
        "محرمانه نگه دارید و در برنامه WireGuard وارد کنید."
    )
    codes = [
        b["callback_data"]
        for row in bot.tg.document_markups[-1]["inline_keyboard"]
        for b in row
    ]
    assert codes == ["cnq<amir.nasr-laptop"]  # no back button under the file
    bot._send_profile_qr(100, user, "amir.nasr-laptop")
    qr_caption = bot.tg.photos[-1][1]
    assert qr_caption == (
        "🤖 بایمکس | Bymax\n"
        "\n"
        "👤 حساب: amir.nasr\n"
        "⚙️ کانفیگ: amir.nasr-laptop\n"
        "\n"
        "🔳 کد QR اتصال WireGuard"
    )


def test_cross_account_config_is_blocked():
    bot = _bot()
    bot._send_profile_config(100, bot.db.get_user(100), "other")
    assert "حسابی برای شما ثبت نشده است" in bot.tg.messages[-1][1]
    assert bot.tg.documents == []


def test_self_confirm_payment_zeroes_debt_in_one_step():
    bot = _bot()
    user = bot.db.get_user(100)
    prev = timeutil.previous_period(timeutil.current_period())
    bot.db.add_month_delta("amir.nasr", prev, 1024**3, 0)
    bot._pay_confirm(100, user)
    assert bot.db.total_paid("amir.nasr", prev) == 10_000
    assert bot._peer_due("amir.nasr", prev) == 0


def test_self_confirm_payment_settles_every_configuration_of_an_account():
    bot = _bot()
    user = bot.db.get_user(100)
    current = timeutil.current_period()
    bot.db.add_month_delta("amir.nasr", current, 2 * 1024**3, 0)
    bot.db.add_month_delta("amir.nasr-laptop", current, 1024**3, 0)
    bot.db.set_selected_peer(100, "amir.nasr-laptop")
    assert bot._owner_debt_breakdown("amir.nasr")["due"] == 30_000
    bot._pay_confirm(100, user)
    assert bot._owner_debt_breakdown("amir.nasr")["due"] == 0
    assert bot._lifetime_due("amir.nasr") == 0
    assert bot._lifetime_due("amir.nasr-laptop") == 0
    assert bot.db.total_paid_owner_all("amir.nasr") == 30_000


def test_user_home_menu_is_compact_like_admin():
    bot = _bot()
    bot._show_menu(100, {"id": 100})
    assert bot.tg.messages[-1][1] == "🏠 منوی اصلی:"
    rows = bot.tg.last_markup["inline_keyboard"]
    assert [b["callback_data"] for row in rows for b in row] == ["cfgs", "bill"]


def test_billing_report_shows_month_due_and_rate():
    bot = _bot()
    prev = timeutil.previous_period(timeutil.current_period())
    bot.db.add_month_delta("amir.nasr", prev, 1024**3, 0)
    bot.db.add_month_delta("amir.nasr", timeutil.current_period(), 1024**3, 0)
    bot.db.add_month_delta("amir.nasr-laptop", timeutil.current_period(), 1024**3, 0)
    bot._show_billing(100, bot.db.get_user(100))
    text = bot.tg.messages[-1][1]
    assert "📊 مصرف و حساب" in text
    assert "👤 نام حساب:" in text
    assert "🔢 تعداد کانفیگ‌ها: ۲" in text
    assert "📅 ماه:" in text
    assert "📈 مصرف ماه: ۲.۰ گیگابایت" in text  # both configurations combined
    assert "💰 هزینه ماه: ۲۰٬۰۰۰ تومان" in text
    assert "بدهی فعلی: ۳۰٬۰۰۰ تومان" in text  # lifetime, across both configurations
    assert "نرخ فعلی" in text and "هر گیگابایت" in text
    assert "amir.nasr-laptop" not in text
    assert "هزینه کل" not in text
    assert "پرداخت‌ها" not in text
    assert (
        text.index("نام حساب")
        < text.index("بدهی فعلی")
        < text.index("📊 مصرف و حساب")
        < text.index("هزینه ماه")
        < text.index("نرخ فعلی")
    )


def test_zero_due_shows_plain_zero_without_settled_note():
    bot = _bot()
    user = bot.db.get_user(100)

    bot._send_home(100, user)
    home = bot.tg.messages[-1][1]
    assert "💳 بدهی کل\n۰ تومان" in home
    assert "تسویه" not in home

    bot._show_billing(100, user)
    billing = bot.tg.messages[-1][1]
    assert "💳 بدهی فعلی: ۰ تومان" in billing
    assert "تسویه" not in billing

    bot._admin_owner_detail(1, "amir.nasr")
    detail = bot.tg.messages[-1][1]
    assert "💳 بدهی فعلی: ۰ تومان" in detail
    assert "تسویه" not in detail


def test_all_usage_reports_show_tenths_without_rounding_up():
    bot = _bot()
    period = timeutil.current_period()
    bot.db.add_month_delta("amir.nasr", period, int(3.5 * 1024**3), 0)
    user = bot.db.get_user(100)

    bot._send_home(100, user)
    home = bot.tg.messages[-1][1]
    assert "۳.۵ گیگابایت" in home

    bot._show_config(100, user, "amir.nasr")
    config = bot.tg.messages[-1][1]
    assert "📈 مصرف ماه: ۳.۵ گیگابایت" in config

    bot._show_billing(100, user)
    assert "📈 مصرف ماه: ۳.۵ گیگابایت" in bot.tg.messages[-1][1]

    bot._show_usage_history(100, user, "amir.nasr")
    history = bot.tg.messages[-1][1]
    assert ": ۳.۵ گیگابایت" in history
    assert "جمع این بازه: ۳.۵ گیگابایت" in history

    bot._admin_config_detail(1, "amir.nasr")
    assert "📈 مصرف ماه: ۳.۵ گیگابایت" in bot.tg.messages[-1][1]

    # Only the billed GB is rounded up; prices and dues stay integral.
    assert "💰 هزینه ماه: ۴۰٬۰۰۰ تومان" in bot.tg.messages[-1][1]
    assert "🧮 محاسبه: ۴ گیگ ×" in home


def test_payment_confirmation_shows_new_balance():
    bot = _bot()
    user = bot.db.get_user(100)
    prev = timeutil.previous_period(timeutil.current_period())
    bot.db.add_month_delta("amir.nasr", prev, 1024**3, 0)
    bot._pay_confirm(100, user)
    text = bot.tg.messages[-1][1]
    assert "بدهی فعلی: ۰ تومان" in text
    keys = [b["callback_data"] for r in bot.tg.last_markup["inline_keyboard"] for b in r]
    assert keys == ["cfgs", "bill"]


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


def test_join_approval_shows_account_name_label():
    bot = _bot()
    bot.db.upsert_join_request(999, "dev", "dev.test")
    bot._state_join_cap(1, {"join_uid": 999, "name": "dev.test"}, "50")
    assert any(
        "✅ تایید و ساخته شد\n\n👤 نام حساب: dev.test" in text
        for _chat_id, text in bot.tg.messages
    )


def test_buttons_use_emoji_and_compact_labels():
    bot = _bot()
    bot._show_menu(100, {"id": 100})
    labels = [b["text"] for row in bot.tg.last_markup["inline_keyboard"] for b in row]
    assert labels[0].startswith("⚙️") and labels[1].startswith("📊")
    assert all(len(label) <= 20 for label in labels)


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


def test_admin_config_detail_has_usage_history_operation():
    bot = _bot()
    bot._admin_config_detail(1, "amir.nasr")
    rows = bot.tg.last_markup["inline_keyboard"]
    codes = [b["callback_data"] for row in rows for b in row]
    assert codes == [
        "a_cp<amir.nasr",
        "a_bp<amir.nasr",
        "a_uh<amir.nasr",
        "a_lp<amir.nasr",
        "a_ow<amir.nasr",
    ]
    lines = bot.tg.messages[-1][1].splitlines()
    account_idx = next(i for i, line in enumerate(lines) if line.startswith("👤 حساب:"))
    config_idx = next(i for i, line in enumerate(lines) if line.startswith("⚙️ کانفیگ:"))
    status_idx = next(i for i, line in enumerate(lines) if "وضعیت" in line)
    due_idx = next(i for i, line in enumerate(lines) if "بدهی فعلی کانفیگ" in line)
    assert account_idx < config_idx < status_idx < due_idx == status_idx + 1
    assert lines[status_idx] == "📌 وضعیت سرویس: فعال"
    rate_idx = next(i for i, line in enumerate(lines) if "نرخ فعلی" in line)
    assert lines[rate_idx - 1] == ""


def test_admin_account_detail_lists_configs_and_add_action():
    bot = _bot()
    bot._admin_owner_detail(1, "amir.nasr")
    codes = [
        b["callback_data"]
        for row in bot.tg.last_markup["inline_keyboard"]
        for b in row
    ]
    assert codes == [
        "ac<amir.nasr",
        "ac<amir.nasr-laptop",
        "acf<amir.nasr",
        "a_lp<amir.nasr",
        "a_list",
    ]
    lines = bot.tg.messages[-1][1].splitlines()
    count_idx = next(i for i, line in enumerate(lines) if "تعداد کانفیگ‌ها" in line)
    assert "بدهی فعلی" in lines[count_idx + 1]


def test_admin_can_add_a_configuration_to_an_existing_account():
    bot = _bot()
    bot._begin_add_config(1, "amir.nasr")
    bot._handle_message(_msg(1, "amir.nasr-tablet"))
    assert bot.db.get_owner_id_for_peer("amir.nasr-tablet") == "amir.nasr"
    assert len(bot.db.list_peers_for_owner("amir.nasr")) == 3
    assert any(uid == 1 and "amir.nasr-tablet" in text for uid, text in bot.tg.messages)
    assert any(uid == 100 and "amir.nasr-tablet" in text for uid, text in bot.tg.messages)
    assert (100, "amir.nasr-tablet.conf") in bot.tg.documents
    assert "amir.nasr" in bot.tg.document_captions[-1]


def test_admin_list_shows_accounts_and_config_counts():
    bot = _bot()
    for i in range(12):
        bot.db.upsert_peer(f"u{i:02d}", f"K{i}", f"10.0.0.{i}", 1)
    bot._admin_list(1)
    rows = bot.tg.last_markup["inline_keyboard"]
    labels = [b["text"] for row in rows for b in row]
    assert any("amir.nasr (2)" in label for label in labels)
    assert all(
        b["callback_data"].startswith("a_ow<") or b["callback_data"] == "adm"
        for row in rows
        for b in row
    )  # no search / pagination controls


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


def test_admin_link_text_shows_account_name():
    bot = _bot()
    bot._admin_link_issue(1, "amir.nasr")
    text = next(t for _, t in bot.tg.messages if "لینک اختصاصی" in t)
    assert "amir.nasr" in text
    assert "👤 حساب:" in text
    assert "کانفیگ" not in text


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


def test_admin_revoke_invalidates_unused_links_with_a_button_free_notice():
    bot = _bot()
    bot.db.create_ephemeral("old-token", "amir.nasr", 1)
    bot._handle_callback(
        {
            "id": "cb1",
            "data": "a_lr<amir.nasr",
            "from": {"id": 1},
            "message": {"chat": {"id": 1}, "message_id": 77},
        }
    )
    assert bot.db.claim_ephemeral("old-token", 900, "X", False) == (None, "missing")
    notice = bot.tg.edits[-1][2]
    assert "لغو شد" in notice
    assert "استفاده نشده" in notice  # two words, no ZWNJ or hamza in between
    assert "‌نشده" not in notice
    assert "ٔ" not in notice
    assert bot.tg.last_markup == {"inline_keyboard": []}


def test_admin_revoke_without_active_link_says_so():
    bot = _bot()
    bot._admin_link_revoke(1, "amir.nasr")
    assert "لینک فعالی" in bot.tg.messages[-1][1]
    assert bot.tg.last_markup == {"inline_keyboard": []}


def test_billing_shows_account_name():
    bot = _bot()
    bot._show_billing(100, bot.db.get_user(100))
    text = bot.tg.messages[-1][1]
    assert "نام حساب: amir.nasr" in text
    assert text.index("نام حساب") < text.index("📊 مصرف و حساب")


# ── IN-PLACE NAVIGATION ─────────────────────────────────────────────────────


def _cb(data: str, chat_id: int = 100, message_id: int | None = 77, **extra):
    msg = {"chat": {"id": chat_id}, "message_id": message_id}
    msg.update(extra)
    return {"id": "cb1", "data": data, "from": {"id": chat_id}, "message": msg}


def test_menu_navigation_edits_the_same_message():
    bot = _bot()
    bot._handle_callback(_cb("cfgs"))
    assert len(bot.tg.edits) == 1
    assert bot.tg.messages == []
    assert "👤 حساب: amir.nasr" in bot.tg.edits[-1][2]
    codes = [b["callback_data"] for row in bot.tg.edits[-1][3]["inline_keyboard"] for b in row]
    assert codes == ["cf<amir.nasr", "cf<amir.nasr-laptop", "cqr", "back"]

    bot._handle_callback(_cb("cf<amir.nasr"))
    assert len(bot.tg.edits) == 2
    assert bot.tg.edits[-1][:2] == (100, 77)
    codes = [b["callback_data"] for row in bot.tg.edits[-1][3]["inline_keyboard"] for b in row]
    assert codes == [
        "cnx<amir.nasr",
        "cnq<amir.nasr",
        "cfh<amir.nasr",
        "cfgs",
    ]

    bot._handle_callback(_cb("back"))
    assert bot.tg.edits[-1][2] == "🏠 منوی اصلی:"
    assert len(bot.tg.edits) == 3
    assert bot.tg.messages == []


def test_command_reuses_the_current_screen():
    bot = _bot()
    bot._handle_callback(_cb("cfgs"))
    bot._handle_message(
        {"chat": {"id": 100}, "from": {"id": 100}, "text": "/config"}
    )
    assert len(bot.tg.edits) == 2
    assert bot.tg.edits[-1][:2] == (100, 77)
    assert "👤 حساب: amir.nasr" in bot.tg.edits[-1][2]
    assert bot.tg.messages == []


def test_callback_without_message_id_keeps_the_legacy_send():
    bot = _bot()
    bot._handle_callback(_cb("cqr", message_id=None))
    assert bot.tg.edits == []
    assert "ارسال شد" in bot.tg.messages[-1][1]
    assert bot.tg.acks == [("cb1", "")]


def test_edit_failure_falls_back_to_a_new_message():
    bot = _bot()
    bot.tg.edit_error = "message can't be edited"
    bot._handle_callback(_cb("cfgs"))
    assert bot.tg.edits == []
    assert "👤 حساب: amir.nasr" in bot.tg.messages[-1][1]


def test_history_keeps_a_back_button_on_edit_and_on_fresh_send():
    def codes(markup):
        return [
            b["callback_data"] for row in markup["inline_keyboard"] for b in row
        ]

    bot = _bot()
    bot._handle_callback(_cb("cfh<amir.nasr"))
    assert codes(bot.tg.edits[-1][3]) == ["cf<amir.nasr"]
    bot.tg.messages.clear()
    bot._show_usage_history(100, bot.db.get_user(100), "amir.nasr")
    assert codes(bot.tg.last_markup) == ["cf<amir.nasr"]


def test_config_request_uses_a_single_toast_without_a_new_message():
    bot = _bot()
    bot._notify = lambda *a, **k: True
    bot._handle_callback(_cb("cqr"))
    assert bot.tg.edits == []
    assert bot.tg.messages == []
    assert bot.tg.acks == [("cb1", "📥 درخواست ارسال شد")]

    bot._handle_callback(_cb("cqr"))
    assert bot.tg.acks[-1] == ("cb1", "⏳ درخواست در انتظار بررسی است")


def test_ack_is_sent_even_when_routing_raises():
    bot = _bot()
    bot._show_configs = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
    try:
        bot._handle_callback(_cb("cfgs"))
    except RuntimeError:
        pass
    assert bot.tg.acks == [("cb1", "")]


def test_admin_queue_card_back_refreshes_fresh_instead_of_editing_the_card():
    bot = _bot()
    bot.db.add_config_request(100, "amir.nasr", "امیرحسین")
    bot._handle_callback(_cb("a_joins", chat_id=1))
    assert len(bot.tg.edits) == 1  # header only
    fresh = len(bot.tg.messages)
    assert fresh == 1  # one config-request card (no pending join)

    card = _cb("a_joins", chat_id=1, message_id=90)
    card["message"]["reply_markup"] = {
        "inline_keyboard": [[{"callback_data": "a_cno<1"}]]
    }
    bot._handle_callback(card)
    assert len(bot.tg.edits) == 1  # no card was replaced by the header
    assert len(bot.tg.messages) == fresh + 2  # fresh header + the card
    # The clicked card and the header it replaced are both gone.
    assert bot.tg.deleted == [(1, 90), (1, 77)]


def test_commands_and_help_reuse_one_message():
    bot = _bot()

    def msg(text):
        return {"chat": {"id": 100}, "from": {"id": 100}, "text": text}

    bot._handle_message(msg("/menu"))
    assert len(bot.tg.messages) == 1
    message_id = 1001  # first id returned by the fake send

    bot._handle_message(msg("/help"))
    assert bot.tg.edits[-1][:2] == (100, message_id)
    assert "راهنمای استفاده" in bot.tg.edits[-1][2]

    bot._handle_message(msg("/support"))
    assert bot.tg.edits[-1][:2] == (100, message_id)
    assert "پشتیبانی" in bot.tg.edits[-1][2]

    bot._handle_callback(_cb("back", message_id=message_id))
    assert bot.tg.edits[-1][2] == "🏠 منوی اصلی:"
    assert len(bot.tg.messages) == 1


def test_edit_fallback_deletes_the_superseded_screen():
    bot = _bot()
    bot._handle_message(
        {"chat": {"id": 100}, "from": {"id": 100}, "text": "/menu"}
    )
    bot.tg.edit_error = "message can't be edited"
    bot._handle_message(
        {"chat": {"id": 100}, "from": {"id": 100}, "text": "/config"}
    )
    assert bot.tg.edits == []
    assert len(bot.tg.messages) == 2
    assert bot.tg.deleted == [(100, 1001)]


def test_empty_configs_still_offer_the_request_button():
    bot = _bot()
    bot.db.bind_user(200, "empty", "empty", False)
    bot._show_configs(200, bot.db.get_user(200))
    codes = [b["callback_data"] for row in bot.tg.last_markup["inline_keyboard"] for b in row]
    assert codes == ["cqr", "back"]


def test_billing_has_a_back_button():
    bot = _bot()
    bot._handle_message(
        {"chat": {"id": 100}, "from": {"id": 100}, "text": "/account"}
    )
    codes = [b["callback_data"] for row in bot.tg.last_markup["inline_keyboard"] for b in row]
    assert "back" in codes


def test_expired_invite_link_offers_join_button():
    bot = _bot()
    bot._handle_message(
        {"chat": {"id": 100}, "from": {"id": 100}, "text": "/start nope"}
    )
    codes = [b["callback_data"] for row in bot.tg.last_markup["inline_keyboard"] for b in row]
    assert codes == ["join"]


def test_admin_card_reject_deletes_the_card_and_toasts():
    bot = _bot()
    bot.db.add_config_request(100, "amir.nasr", "امیرحسین")
    bot._handle_callback(_cb("a_cno<1", chat_id=1, message_id=90))
    assert bot.tg.deleted == [(1, 90)]
    assert bot.tg.acks == [("cb1", "❌ درخواست رد شد")]
    assert len(bot.tg.messages) == 1  # only the requester notification
    assert "رد شد" in bot.tg.messages[0][1]


def test_admin_empty_queue_has_a_back_button():
    bot = _bot()
    bot._handle_callback(_cb("a_joins", chat_id=1))
    codes = [b["callback_data"] for row in bot.tg.last_markup["inline_keyboard"] for b in row]
    assert codes == ["adm"]


def test_admin_block_toggle_toasts_then_edits_the_detail_screen():
    bot = _bot()
    bot._handle_callback(_cb("a_bp<amir.nasr", chat_id=1))
    assert bot.tg.messages == []
    assert bot.tg.acks == [("cb1", "🔒 مسدود شد")]
    assert len(bot.tg.edits) == 1
    assert "⚙️ کانفیگ" in bot.tg.edits[-1][2]
