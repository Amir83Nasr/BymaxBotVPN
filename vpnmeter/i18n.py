"""Persian (Farsi) strings for the bot UI.

All user-facing copy lives here. Keep keys stable
only edit values.
"""

from __future__ import annotations

STR = {
    # ── GENERIC ───────────────────────────────────────────────
    "back": "🔙 بازگشت",
    "cancel": "❌ لغو",
    "yes": "بله",
    "no": "خیر",
    "done": "انجام شد",
    "error": "خطایی رخ داد. لطفاً دوباره تلاش کنید.",
    "not_authorized": "حسابتان به کانفیگی وصل نیست.\nاز دکمه «درخواست عضویت» استفاده کنید تا مدیر بررسی کند.",
    "unknown_command": "دستور ناشناخته. از دکمه‌ها استفاده کنید.",
    "join_btn": "📝 درخواست عضویت",
    "join_received": "درخواست شما ثبت شد و برای مدیر ارسال شد.\nپس از تایید، کانفیگ شما همین‌جا می‌آید.",
    "join_pending": "درخواست شما در انتظار بررسی مدیر است.",
    "join_approved": "درخواست شما تایید شد! حساب: {peer}",
    "join_rejected": "درخواست شما رد شد. با پشتیبانی در تماس باشید.",
    "join_admin_title": "درخواست‌های عضویت ({n}):",
    "join_admin_empty": "درخواست جدیدی وجود ندارد.",
    "join_admin_row": "{name} — {user}",
    "join_admin_gone": "این درخواست قبلاً بررسی شده است.",
    "join_busy": "تراکم درخواست‌ها زیاد است؛ کمی بعد دوباره تلاش کنید.",
    "join_admin_approved": "تایید و ساخته شد: {peer}",
    "join_admin_rejected": "رد شد.",
    "join_approve_btn": "✅ تایید",
    "join_reject_btn": "❌ رد",
    "admin_joins_btn": "📥 درخواست‌ها",
    # ── START / EPHEMERAL ─────────────────────────────────────
    "welcome_unbound": (
        "سلام!\n"
        "به بایمکس | Bymax خوش آمدید.\n"
        "برای شروع، درخواست عضویت بدهید تا مدیر بررسی کند."
    ),
    "welcome_admin": ("سلام مدیر گرامی\nبایمکس | Bymax — حالت: مدیر\nاز منوی مدیریت استفاده کنید."),
    "link_expired": (
        "این لینک منقضی شده است.\nاز «درخواست عضویت» استفاده کنید."
    ),
    "link_used": (
        "این لینک قبلاً استفاده شده است.\n"
        "اگر حساب شماست، از منوی اصلی وارد شوید."
    ),
    "link_bound": "حساب شما با موفقیت به پیکربندی {peer} متصل شد.",
    # ── USER MENU (2 buttons) ─────────────────────────────────
    "menu_config": "⚙️ دریافت کانفیگ",
    "menu_account": "📊 حساب من",
    "menu_hint": "منوی اصلی:",
    # ── ADMIN MENU (v2: users / add / broadcast / tools) ───────
    "menu_admin": "پنل مدیریت",
    "admin_add_user": "➕ کاربر جدید",
    "admin_list_users": "👥 کاربران",
    # ── HOME / ACTIVE-USER SUMMARY ─────────────────────────────
    "home_greeting": "👋 سلام {name}",
    "home_status_active": "🟢 سرویس فعال",
    "home_status_blocked": "🔴 سرویس مسدود",
    "home_usage_title": "📊 مصرف این ماه",
    "home_usage_warn": "⚠️ مصرف این ماه",
    "home_usage_over": "🔴 مصرف این ماه",
    "home_usage_with_cap": "{used} / {cap} GB",
    "home_usage_no_cap": "{used} GB",
    "home_debt_title": "💳 بدهی کل",
    "home_debt_amount": "{amount} تومان",
    "home_account_settled": "۰ تومان — تسویه شده ✅",
    "home_last_payment": "📅 آخرین پرداخت",
    "home_last_payment_row": "{date} — {amount} تومان",
    "home_support": "پشتیبانی: {handle}",
    "debt_formula": "🧮 محاسبه: {gb} گیگ × {price} تومان − پرداخت {paid} تومان",
    "debt_note": "ℹ️ بدهی با مصرف یا پرداخت جدید بلافاصله به‌روز می‌شود.",
    # ── CONFIG (دریافت کانفیگ) ─────────────────────────────────
    "connect_pick": "پروفایل مورد نظر را انتخاب کنید:",
    "config_caption": "فایل کانفیگ WireGuard شما (محرمانه است، آن را به اشتراک نگذارید):",
    "config_missing": "فایل کانفیگ یافت نشد. با مدیر تماس بگیرید.",
    # ── BILLING (مصرف و حساب) ──────────────────────────────────
    "billing_title": "📊 مصرف و حساب",
    "billing_month": "📅 ماه: {period}",
    "billing_month_usage": "📈 مصرف ماه: {gb} گیگ",
    "billing_month_cost": "💰 هزینه ماه: {amount} تومان",
    "billing_separator": "────────────────────",
    "billing_total": "🧾 هزینه کل: {amount} تومان",
    "billing_total_parts": "   (این ماه {month} + مانده از قبل {prev})",
    "billing_paid": "💰 پرداخت‌ها: {amount} تومان",
    "billing_current_due": "💳 بدهی فعلی: {amount} تومان",
    "billing_settled": "بدهی فعلی: ۰ تومان — تسویه شده ✅",
    "billing_pay_btn": "💰 پرداخت کردم",
    # ── SELF-CONFIRM PAYMENT ──────────────────────────────────
    "pay_confirmed": "✅ پرداخت ثبت شد.\nبدهی فعلی: {due} تومان\nآخرین پرداخت: {date}",
    "pay_already_settled": "بدهی شما تسویه است ✅",
    "pay_self_note": "تأیید پرداخت توسط کاربر",
    # ── MONTHLY BILLING NOTICE ────────────────────────────────
    "monthly_notice_title": "🧾 صورت‌حساب بایمکس | Bymax",
    "monthly_notice_cta": "اگر پرداخت کرده‌اید، دکمه «💰 پرداخت کردم» را بزنید تا بدهی صفر شود.",
    # ── ADMIN / FLOWS ─────────────────────────────────────────
    "admin_prompt_name": (
        "نام کاربر جدید را بفرستید.\n"
        "فقط حروف لاتین کوچک، عدد، نقطه و خط تیره — حداکثر ۱۵ کاراکتر.\n"
        "نمونه: ali.01"
    ),
    "admin_invalid_name": "این نام مجاز نیست. نام دیگری بفرستید (نمونه: ali.01):",
    "admin_name_taken": "کاربری با نام {name} از قبل وجود دارد. نام دیگری بفرستید:",
    "admin_prompt_cap": "سقف حجم این کاربر را به گیگابایت بفرستید (برای نامحدود ۰):",
    "admin_prompt_payment_amount": "مبلغ پرداختی به تومان را وارد کنید:",
    "admin_invalid_number": "فقط عدد وارد کنید. نمونه: ۵۰",
    "admin_add_ok": "✅ کاربر {name} ساخته شد.\nسقف: {cap}",
    "admin_add_fail": (
        "ساخت کاربر ناموفق بود. اگر نام تکراری است، نام دیگری بفرستید.\n"
        "جزئیات فنی: {err}"
    ),
    "admin_link_ok": (
        "🔗 لینک یکبارمصرف (اعتبار {ttl}):\n"
        "{url}\n\n"
        "این لینک را برای مشتری بفرستید؛ با اولین بار باز کردن، به حسابش وصل می‌شود "
        "و بعد از آن باطل است."
    ),
    "admin_link_ready": "📋 متن آمادهٔ ارسال به مشتری:",
    "admin_link_revoke_btn": "🗑 لغو لینک",
    "admin_link_new_btn": "♻️ لینک جدید",
    "admin_link_revoked": "✅ لینک‌های استفاده‌نشدهٔ این کاربر لغو شد.",
    "admin_link_revoke_none": "لینک فعالی برای لغو نبود.",
    "admin_link_unavailable": (
        "نام کاربری ربات مشخص نیست؛ لینک ساخته نشد. کمی بعد دوباره تلاش کنید."
    ),
    "admin_user_not_found": "کاربر یافت نشد.",
    "admin_nav_detail": "🧾 جزئیات کاربر",
    "admin_cap_unlimited": "نامحدود",
    "admin_ttl_days": "{n} روز",
    "admin_ttl_hours": "{n} ساعت",
    "admin_cap_ok": "سقف {peer} برای {period} برابر {cap} گیگ ثبت شد.",
    "admin_payment_ok": "پرداخت برای {peer} ({period}) ثبت شد.",
    "admin_payment_notice": "💰 پرداخت {amount} تومان توسط مدیر ثبت شد.\nبدهی فعلی: {due} تومان",
    "admin_no_users": "هیچ کاربری ثبت نشده است.",
    # ── ADMIN / ADD PROFILE ───────────────────────────────────
    "admin_op_link": "🔗 لینک",
    "admin_op_cap": "📈 سقف",
    "admin_op_pay": "💰 پرداخت",
    "admin_op_block": "🚫 مسدود",
    "admin_link_msg_text": (
        "سلام.\n"
        "این لینک اختصاصی مدیریت VPN بایمکس | Bymax شماست:\n"
        "{url}\n\n"
        "با باز کردن لینک، ربات بایمکس وضعیت مصرف، صورت‌حساب و کانفیگ‌های شما را نشان می‌دهد.\n"
        "حساب: {owner}\n"
        "پروفایل‌ها: {profiles}\n"
        "تعرفه فعلی: هر گیگ {price} تومان\n"
        "اعتبار لینک: {ttl}\n"
        "این لینک یکبارمصرف است؛ لطفاً آن را برای شخص دیگری نفرستید."
    ),
}


def t(key: str, **kw) -> str:
    s = STR.get(key, key)
    try:
        return s.format(**kw) if kw else s
    except (KeyError, IndexError):
        return s
