"""Persian (Farsi) strings for the bot UI.

All user-facing copy lives here. Keep keys stable
only edit values.
"""

from __future__ import annotations

# Visual header applied to outgoing user-facing messages.
MSG_HEADER = "🤖 بایمکس | Bymax"


def with_header(text: str) -> str:
    """Prepend the Bymax header to a message body."""
    if not text:
        return MSG_HEADER
    return f"{MSG_HEADER}\n\n{text}"

STR = {
    # ── GENERIC ───────────────────────────────────────────────
    "back": "🔙 بازگشت",
    "cancel": "❌ لغو",
    "yes": "بله",
    "no": "خیر",
    "done": "✅ انجام شد",
    "error": "⚠️ خطایی رخ داد.\n\nلطفاً کمی بعد دوباره تلاش کنید.",
    "not_authorized": (
        "⛔️ دسترسی ندارید\n\n"
        "حسابی برای شما ثبت نشده است.\n"
        "دستور /start را ارسال کنید تا گزینه درخواست عضویت نمایش داده شود، "
        "یا با ادمین هماهنگ شوید.\n\n"
        "🛟 ادمین: {admin}"
    ),
    "unknown_command": "🤔 دستور ناشناخته.\n\nلطفاً از دکمه‌های منو استفاده کنید.",
    "join_btn": "📝 درخواست عضویت",
    "join_received": (
        "📥 درخواست شما ثبت شد\n\n"
        "درخواست برای مدیر ارسال شد.\n"
        "پس از تایید، فایل اتصال شما همین‌جا ارسال می‌شود."
    ),
    "join_pending": "⏳ درخواست شما در انتظار بررسی مدیر است.\n\nلطفاً شکیبا باشید.",
    "join_approved": "🎉 درخواست شما تایید شد!\n\n👤 حساب: {peer}",
    "join_rejected": "❌ درخواست شما رد شد.\n\nدر صورت نیاز با پشتیبانی در تماس باشید.",
    "join_admin_title": "📥 درخواست‌ها ({n})",
    "join_admin_empty": "📭 درخواست جدیدی وجود ندارد.",
    "join_admin_row": "👤 {name}\n🆔 {user}",
    "join_admin_gone": "ℹ️ این درخواست قبلاً بررسی شده است.",
    "join_busy": "⏳ تراکم درخواست‌ها زیاد است.\n\nلطفاً کمی بعد دوباره تلاش کنید.",
    "join_admin_approved": "✅ تایید و ساخته شد\n\n👤 {peer}",
    "join_admin_rejected": "❌ درخواست رد شد.",
    "join_approve_btn": "✅ تایید",
    "join_reject_btn": "❌ رد",
    "admin_joins_btn": "📥 درخواست‌ها",
    # ── SHORT CALLBACK TOASTS ─────────────────────────────────
    "toast_config_request_sent": "📥 درخواست ارسال شد",
    "toast_join_received": "📥 درخواست ثبت شد",
    "toast_pending": "⏳ درخواست در انتظار بررسی است",
    "toast_busy": "⏳ لطفاً کمی بعد تلاش کنید",
    "toast_admin_request_gone": "ℹ️ درخواست قبلاً بررسی شده است",
    "toast_admin_rejected": "❌ درخواست رد شد",
    "toast_admin_blocked": "🔒 مسدود شد",
    "toast_admin_unblocked": "🔓 آزاد شد",
    # ── START / EPHEMERAL ─────────────────────────────────────
    "welcome_unbound": (
        "👋 سلام!\n\n"
        "به بایمکس | Bymax خوش آمدید.\n\n"
        "برای دریافت دسترسی، درخواست عضویت بدهید یا با ادمین هماهنگ کنید.\n\n"
        "🛟 ادمین: {admin}"
    ),
    "welcome_admin": (
        "👋 سلام مدیر گرامی\n\n"
        "🛡 حالت: مدیر\n"
        "از منوی مدیریت استفاده کنید."
    ),
    "link_expired": (
        "⏰ این لینک منقضی شده است.\n\n"
        "از «📝 درخواست عضویت» استفاده کنید."
    ),
    "link_used": (
        "ℹ️ این لینک قبلاً استفاده شده است.\n\n"
        "اگر حساب شماست، از منوی اصلی وارد شوید."
    ),
    "link_bound": "✅ اتصال برقرار شد\n\nحساب شما با موفقیت به «{peer}» متصل شد.",
    # ── USER MENU ─────────────────────────────────────────────
    "menu_configs": "⚙️ کانفیگ‌ها",
    "menu_config": "⚙️ دریافت کانفیگ",
    "menu_config_qr": "🔳 دریافت QR کد",
    "menu_account": "📊 حساب من",
    "menu_hint": "🏠 منوی اصلی:",
    # ── ADMIN MENU (v2: users / add / broadcast / tools) ───────
    "menu_admin": "🛠 پنل مدیریت",
    "admin_add_user": "➕ کاربر جدید",
    "admin_list_users": "👥 کاربران",
    # ── HOME / ACTIVE-USER SUMMARY ─────────────────────────────
    "home_greeting": "👋 سلام {name}",
    "home_status_active": "🟢 وضعیت سرویس: فعال",
    "home_status_blocked": "🔴 وضعیت سرویس: مسدود",
    "home_usage_title": "📊 مصرف این ماه",
    "home_usage_warn": "⚠️ مصرف این ماه",
    "home_usage_over": "🔴 مصرف این ماه",
    "home_usage_with_cap": "{used} / {cap} گیگابایت",
    "home_usage_no_cap": "{used} گیگابایت",
    "home_debt_title": "💳 بدهی کل",
    "home_debt_amount": "{amount} تومان",
    "home_account_settled": "۰ تومان — تسویه شده ✅",
    "home_last_payment": "📅 آخرین پرداخت",
    "home_last_payment_row": "• {date} — {amount} تومان",
    "home_support": "🛟 پشتیبانی: {handle}",
    "debt_formula": "🧮 محاسبه: {gb} گیگ × {price} تومان − پرداخت {paid} تومان",
    "debt_note": "ℹ️ بدهی با مصرف یا پرداخت جدید بلافاصله به‌روز می‌شود.",
    "billing_rate_note": "ℹ️ نرخ فعلی: هر گیگابایت {price} تومان",
    # ── CONFIGURATIONS (هر حساب چند کانفیگ دارد) ───────────────
    "configs_title": "👤 حساب: {account}",
    "configs_prompt": "⚙️ کانفیگ مورد نظر را انتخاب کنید:",
    "configs_empty": "⚠️ هنوز کانفیگی برای این حساب ثبت نشده است.",
    "config_status_active": "📌 وضعیت سرویس: فعال",
    "config_status_blocked": "📌 وضعیت سرویس: مسدود",
    "configs_count": "🔢 تعداد کانفیگ‌ها: {n}",
    "config_title": "⚙️ کانفیگ: {name}\n👤 حساب: {account}",
    "config_view_title": "👤 حساب: {account}\n⚙️ کانفیگ: {name}",
    "config_btn_file": "📥 فایل کانفیگ",
    "config_btn_qr": "🔳 کد QR",
    "config_btn_history": "📈 تاریخچه مصرف",
    "config_btn_report": "🧾 گزارش مصرف",
    "config_history_title": "📈 تاریخچه مصرف کانفیگ «{name}»",
    "config_report_title": "🧾 گزارش مصرف کانفیگ «{name}»",
    "config_request_btn": "➕ درخواست کانفیگ",
    "config_request_sent": (
        "📥 درخواست شما ارسال شد\n\n"
        "پس از تایید، کانفیگ جدید در همین بخش نمایش داده می‌شود."
    ),
    "config_request_admin": (
        "👤 درخواست کانفیگ جدید\n\n"
        "👤 حساب: {account}\n"
        "🆔 کاربر: {user}"
    ),
    "config_request_admin_same": (
        "👤 درخواست کانفیگ جدید\n\n"
        "👤 حساب: {account}"
    ),
    "config_request_admin_hint": "برای تایید یا رد، از دکمه‌های زیر استفاده کنید.",
    "config_request_admin_row": "⚙️ درخواست کانفیگ\n\n👤 حساب: {account}",
    "config_request_pending": (
        "⏳ درخواست کانفیگ دیگری در انتظار بررسی است.\n\nلطفاً شکیبا باشید."
    ),
    "config_request_approved": (
        "🎉 درخواست کانفیگ شما تایید شد!\n\n⚙️ کانفیگ جدید: {peer}"
    ),
    "config_added_user": "🎉 کانفیگ جدیدی به حساب شما اضافه شد\n\n⚙️ کانفیگ: {peer}",
    "config_request_rejected": (
        "❌ درخواست کانفیگ شما رد شد.\n\nدر صورت نیاز با پشتیبانی تماس بگیرید."
    ),
    # ── CONFIG (دریافت فایل اتصال) ─────────────────────────────
    "connect_pick": "⚙️ دریافت فایل کانفیگ",
    "config_caption": (
        "🤖 بایمکس | Bymax\n"
        "\n"
        "👤 حساب: {account}\n"
        "⚙️ کانفیگ: {config}\n"
        "\n"
        "🔐 فایل اتصال WireGuard\n"
        "محرمانه نگه دارید و در برنامه WireGuard وارد کنید."
    ),
    "qr_caption": (
        "🤖 بایمکس | Bymax\n"
        "\n"
        "👤 حساب: {account}\n"
        "⚙️ کانفیگ: {config}\n"
        "\n"
        "🔳 کد QR اتصال WireGuard"
    ),
    "config_missing": "⚠️ فایل اتصال یافت نشد.\n\nلطفاً با مدیر تماس بگیرید.",
    # ── BILLING (مصرف و حساب) ──────────────────────────────────
    "billing_title": "📊 مصرف و حساب",
    "billing_account_name": "👤 نام حساب: {name}",
    "billing_month": "📅 ماه: {period}",
    "billing_month_usage": "📈 مصرف ماه: {gb} گیگابایت",
    "billing_month_cost": "💰 هزینه ماه: {amount} تومان",
    "billing_separator": "",
    "billing_total": "🧾 هزینه کل: {amount} تومان",
    "billing_total_parts": "↳ این ماه: {month} تومان + مانده از قبل: {prev} تومان",
    "billing_paid": "💵 پرداخت‌ها: {amount} تومان",
    "billing_current_due": "💳 بدهی فعلی: {amount} تومان",
    "billing_settled": "✅ بدهی فعلی: ۰ تومان — تسویه شده",
    "config_current_due": "💳 بدهی فعلی کانفیگ: {amount} تومان",
    "billing_pay_btn": "💰 پرداخت کردم",
    "usage_history_btn": "📈 تاریخچه مصرف",
    "usage_history_title": "📈 تاریخچه مصرف (تا ۶ ماه اخیر ثبت‌شده)",
    "usage_history_account": "👤 حساب: {name}",
    "usage_history_empty": "ℹ️ هنوز سابقه مصرف ماهانه‌ای ثبت نشده است.",
    "usage_history_row": "• {period}: {gb} گیگابایت{cap}{mark}",
    "usage_history_cap": " / سقف {cap} گیگابایت",
    "usage_history_cap_unlimited": " / سقف نامحدود",
    "usage_history_current": " (ماه جاری)",
    "usage_history_total": "جمع این بازه: {gb} گیگابایت",
    # ── SELF-CONFIRM PAYMENT ──────────────────────────────────
    "pay_confirmed": (
        "✅ پرداخت ثبت شد\n\n"
        "💳 بدهی فعلی: {due} تومان\n"
        "📅 آخرین پرداخت: {date}"
    ),
    "pay_already_settled": "✅ بدهی شما تسویه است.",
    "pay_self_note": "تأیید پرداخت توسط کاربر",
    # ── MONTHLY BILLING NOTICE ────────────────────────────────
    "monthly_notice_title": "🧾 صورت‌حساب بایمکس | Bymax",
    "monthly_notice_cta": "اگر پرداخت کرده‌اید، دکمه «💰 پرداخت کردم» را بزنید تا بدهی صفر شود.",
    # ── ADMIN / FLOWS ─────────────────────────────────────────
    "admin_prompt_name": (
        "➕ کاربر جدید\n\n"
        "نام کاربر را بفرستید.\n\n"
        "• فقط حروف لاتین کوچک، عدد، نقطه و خط تیره\n"
        "• حداکثر ۳۲ کاراکتر"
    ),
    "admin_join_prompt_name": (
        "✅ تایید درخواست عضویت\n\n"
        "نام کاربری برای این کاربر را بفرستید.\n"
        "نام پیشنهادی: {name}\n\n"
        "• فقط حروف لاتین کوچک، عدد، نقطه و خط تیره\n"
        "• حداکثر ۳۲ کاراکتر"
    ),
    "admin_invalid_name": "⚠️ این نام مجاز نیست.\n\nنام دیگری بفرستید (نمونه: ali.01):",
    "admin_name_taken": "⚠️ کاربری با نام «{name}» از قبل وجود دارد.\n\nنام دیگری بفرستید:",
    "admin_prompt_cap": "📈 سقف حجم\n\nسقف حجم این کاربر را به گیگابایت بفرستید.\n\nبرای نامحدود عدد «۰» را ارسال کنید.",
    "admin_invalid_number": "⚠️ فقط عدد وارد کنید.\n\nنمونه: ۵۰",
    "admin_add_ok": "✅ کاربر «{name}» ساخته شد.\n\n📈 سقف: {cap}",
    "admin_add_fail": (
        "❌ ساخت کاربر ناموفق بود.\n\n"
        "اگر نام تکراری است، نام دیگری بفرستید.\n"
        "جزئیات فنی: {err}"
    ),
    "admin_link_ok": (
        "🔗 لینک یکبارمصرف\n\n"
        "⏳ اعتبار: {ttl}\n\n"
        "{url}\n\n"
        "این لینک را برای مشتری بفرستید؛ با اولین باز کردن به حسابش وصل می‌شود و بعد از آن باطل است."
    ),
    "admin_link_ready": "📋 متن آمادهٔ ارسال به مشتری:",
    "admin_link_revoke_btn": "🗑 لغو لینک",
    "admin_link_new_btn": "♻️ لینک جدید",
    "admin_link_revoked": "✅ لینک‌های استفاده‌نشدهٔ این کاربر لغو شد.",
    "admin_link_revoke_none": "ℹ️ لینک فعالی برای لغو نبود.",
    "admin_link_unavailable": (
        "⚠️ نام کاربری ربات مشخص نیست؛ لینک ساخته نشد.\n\nکمی بعد دوباره تلاش کنید."
    ),
    "admin_user_not_found": "⚠️ کاربر یافت نشد.",
    "admin_nav_detail": "🧾 جزئیات کاربر",
    "admin_cap_unlimited": "نامحدود",
    "admin_ttl_days": "{n} روز",
    "admin_ttl_hours": "{n} ساعت",
    "admin_cap_ok": "✅ سقف ثبت شد\n\n👤 {peer}\n📅 {period}\n📈 {cap} گیگابایت",
    "admin_no_users": "📭 هیچ کاربری ثبت نشده است.",
    "admin_add_config_btn": "➕ کانفیگ جدید",
    "admin_prompt_config_name": (
        "➕ کانفیگ جدید\n\n"
        "نام کانفیگ را بفرستید.\n\n"
        "• فقط حروف لاتین کوچک، عدد، نقطه و خط تیره\n"
        "• حداکثر ۳۲ کاراکتر"
    ),
    "admin_config_added": "✅ کانفیگ «{name}» به حساب «{account}» اضافه شد.",
    "admin_account_configs": "⚙️ کانفیگ‌های حساب «{account}»",
    "admin_account_summary": "📊 تعداد کانفیگ‌ها: {n}",
    "admin_account_not_found": "⚠️ حساب یافت نشد.",
    "admin_status_active": "فعال",
    "admin_status_blocked": "مسدود ({why})",
    "admin_config_status": "📌 وضعیت سرویس: {status}",
    "admin_block_reason_admin": "دستی",
    "admin_block_reason_unpaid": "بدهی",
    "admin_block_reason_cap": "سقف",
    "admin_block_reason_unknown": "نامشخص",
    "admin_cap_label": "📏 سقف: {cap} گیگابایت",
    "admin_cap_unlimited_label": "📏 سقف: نامحدود",
    "admin_unblocked": "آزاد شد.",
    "admin_blocked_manual": "مسدود شد (دستی).",
    # ── ADMIN / ADD PROFILE ───────────────────────────────────
    "admin_op_link": "🔗 دریافت لینک اتصال",
    "admin_op_history": "📈 تاریخچه مصرف",
    "admin_op_cap": "📈 سقف",
    "admin_op_block": "🚫 مسدود",
    "admin_link_msg_text": (
        "این لینک اختصاصی مدیریت VPN شماست:\n"
        "{url}\n\n"
        "با باز کردن لینک، ربات وضعیت مصرف، صورت‌حساب و فایل اتصال شما را نشان می‌دهد.\n\n"
        "👤 حساب: {owner}\n"
        "💰 تعرفه فعلی: هر گیگابایت {price} تومان\n"
        "⏳ اعتبار لینک: {ttl}\n\n"
        "این لینک یکبارمصرف است؛ لطفاً آن را برای شخص دیگری نفرستید."
    ),
    # ── COMMANDS / HELP / SUPPORT ─────────────────────────────
    "cmd_support": "🛟 پشتیبانی\n\nبرای ارتباط با پشتیبانی: {handle}",
    "cmd_support_missing": "🛟 پشتیبانی\n\nدر حال حاضر راه ارتباطی ثبت نشده است.",
    "cmd_help": (
        "📘 راهنمای استفاده\n\n"
        "• /menu — نمایش منوی اصلی\n"
        "• /config — دریافت فایل اتصال\n"
        "• /account — مشاهده مصرف و صورت‌حساب\n"
        "• /support — ارتباط با پشتیبانی\n\n"
        "برای اتصال، فایل اتصال را در برنامه WireGuard وارد کنید."
    ),
}


def t(key: str, **kw) -> str:
    s = STR.get(key, key)
    try:
        return s.format(**kw) if kw else s
    except (KeyError, IndexError):
        return s
