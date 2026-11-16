"""Persian (Farsi) strings for the bot UI.

All user-facing copy lives here. Keep keys stable
only edit values.
"""

from __future__ import annotations

STR = {
    # ── GENERIC ───────────────────────────────────────────────
    "back": "بازگشت",
    "cancel": "لغو",
    "yes": "بله",
    "no": "خیر",
    "done": "انجام شد",
    "error": "خطایی رخ داد. لطفاً دوباره تلاش کنید.",
    "not_authorized": "حسابتان به کانفیگی وصل نیست.\nاز دکمه «درخواست عضویت» استفاده کنید تا مدیر بررسی کند.",
    "unknown_command": "دستور ناشناخته. از دکمه‌ها استفاده کنید.",
    "join_btn": "درخواست عضویت",
    "join_prompt_name": "نام کاربری دلخواه را وارد کنید (لاتین، عدد، نقطه، خط تیره — حداکثر ۱۵ کاراکتر):",
    "join_received": "درخواست شما ثبت شد و برای مدیر ارسال شد.\nپس از تایید، کانفیگ شما همین‌جا می‌آید.",
    "join_pending": "درخواست شما در انتظار بررسی مدیر است.",
    "join_approved": "درخواست شما تایید شد! حساب: {peer}",
    "join_rejected": "درخواست شما رد شد. با پشتیبانی در تماس باشید.",
    "join_invalid_name": "نام معتبر نیست. فقط حروف لاتین، عدد، نقطه و خط تیره (حداکثر ۱۵ کاراکتر).",
    "join_name_taken": "این نام قبلاً گرفته شده است. نام دیگری بفرستید.",
    "join_admin_title": "درخواست‌های عضویت ({n}):",
    "join_admin_empty": "درخواست بازی وجود ندارد.",
    "join_admin_row": "{name} — {user}",
    "join_admin_empty_search": "چیزی یافت نشد.",
    "join_admin_gone": "این درخواست قبلاً بررسی شده است.",
    "join_busy": "تراکم درخواست‌ها زیاد است؛ کمی بعد دوباره تلاش کنید.",
    "join_admin_approved": "تایید و ساخته شد: {peer}",
    "join_admin_rejected": "رد شد.",
    "admin_joins_btn": "درخواست‌ها",
    # ── START / EPHEMERAL ─────────────────────────────────────
    "welcome_unbound": (
        "سلام!\n"
        "به بایمکس | Bymax خوش آمدید.\n"
        "برای شروع، درخواست عضویت بدهید تا مدیر بررسی کند."
    ),
    "welcome_admin": ("سلام مدیر گرامی\nبایمکس | Bymax — حالت: مدیر\nاز منوی مدیریت استفاده کنید."),
    "link_expired": (
        "این لینک منقضی شده یا قبلاً استفاده شده است.\nاز «درخواست عضویت» استفاده کنید."
    ),
    "link_bound": "حساب شما با موفقیت به پیکربندی {peer} متصل شد.",
    # ── USER MENU (v3: active user — 4 buttons) ───────────────
    "menu_connect": "⚙️ اتصال من",
    "menu_billing": "📊 مصرف و حساب",
    "menu_profiles": "👤 پروفایل‌ها",
    "menu_support": "💬 پشتیبانی",
    # ── ADMIN MENU (v2: users / add / broadcast / tools) ───────
    "menu_admin": "پنل مدیریت",
    "admin_add_user": "افزودن کاربر",
    "admin_users": "کاربران",
    "admin_list_users": "لیست کاربران",
    "admin_usage_report": "گزارش کل مصرف",
    "admin_broadcast": "پیام همگانی",
    "admin_reload": "همگام‌سازی با pivpn",
    # ── HOME / ACTIVE-USER SUMMARY ─────────────────────────────
    "home_greeting": "👋 سلام {name}",
    "home_status_active": "🟢 سرویس فعال",
    "home_status_blocked": "🔴 سرویس مسدود",
    "home_usage_title": "📊 مصرف این ماه",
    "home_usage_warn": "⚠️ مصرف این ماه",
    "home_usage_over": "🔴 مصرف این ماه",
    "home_usage_with_cap": "{used} / {cap} GB",
    "home_usage_no_cap": "{used} GB",
    "home_debt_title": "💳 بدهی",
    "home_debt_amount": "{amount} تومان",
    "home_account_title": "💳 حساب",
    "home_account_settled": "تسویه شده ✅",
    "home_last_payment": "📅 آخرین پرداخت",
    "home_last_payment_row": "{date} — {amount} تومان",
    # ── CONNECT (اتصال من) ─────────────────────────────────────
    "connect_title": "⚙️ اتصال من",
    "connect_pick": "پروفایل موردنظر را انتخاب کنید:",
    "connect_profile_title": "⚙️ اتصال — {name}",
    "connect_get_config": "📄 دریافت کانفیگ",
    "connect_show_qr": "🔳 نمایش QR",
    "connect_other": "👤 انتخاب پروفایل دیگر",
    # ── CONFIG ────────────────────────────────────────────────
    "config_caption": "فایل کانفیگ WireGuard شما (محرمانه است، آن را به اشتراک نگذارید):",
    "config_missing": "فایل کانفیگ یافت نشد. با مدیر تماس بگیرید.",
    "qr_missing_module": "ماژول QR نصب نیست (segno).",
    # ── BILLING (مصرف و حساب) ──────────────────────────────────
    "billing_title": "📊 مصرف و حساب",
    "billing_period": "{period}",
    "billing_usage": "📈 مصرف",
    "billing_usage_gb": "{gb} GB",
    "billing_cost": "💰 هزینه",
    "billing_cost_amount": "{amount} تومان",
    "billing_debt": "💳 بدهی",
    "billing_debt_amount": "{amount} تومان",
    "billing_settled": "تسویه شده ✅",
    "billing_history": "📅 تاریخچه",
    "billing_history_row": "{label}\n{used} GB — {cost} تومان",
    "billing_history_settled": "✅ تسویه",
    "billing_history_debt": "🔴 بدهکار",
    "billing_pay_btn": "💰 پرداخت بدهی",
    "billing_history_btn": "📜 سابقه پرداخت",
    # ── PAY HISTORY (سابقه پرداخت) ────────────────────────────
    "pay_history_title": "📜 سابقه پرداخت",
    "pay_history_row": "{date}\n{amount} تومان",
    "pay_history_empty": "پرداختی ثبت نشده است.",
    # ── PROFILES ──────────────────────────────────────────────
    "profiles_title": "👤 پروفایل‌های شما",
    "profile_open": "{name}",
    "profile_status_active": "🟢 فعال",
    "profile_status_blocked": "🔴 مسدود",
    "profile_usage_row": "{used} GB این ماه",
    "profile_menu_title": "{name}",
    "profile_connect_btn": "⚙️ اتصال",
    "profile_usage_btn": "📈 مصرف",
    "profile_rename_btn": "✏️ تغییر نام",
    "profile_rename_prompt": "نام جدید برای این پروفایل را ارسال کنید (حداکثر ۳۰ کاراکتر):",
    "profile_rename_ok": "نام پروفایل به {label} تغییر کرد.",
    "profile_rename_len": "نام باید بین ۱ تا ۳۰ کاراکتر باشد.",
    "profile_no_data": "برای این پروفایل هنوز داده‌ای ثبت نشده است.",
    "profile_history_title": "📈 مصرف {name}",
    # ── SELF-CONFIRM PAYMENT ──────────────────────────────────
    "pay_confirm_step1": (
        "بدهی ماه {period} شما {due} تومان است.\nآیا این مبلغ را پرداخت کرده‌اید؟"
    ),
    "pay_confirm_btn1": "پرداخت کردم",
    "pay_confirm_btn2": "بله، مطمئنم پرداخت کردم",
    "pay_confirm_cancel": "انصراف",
    "pay_confirm_step2": "تأیید نهایی: آیا واقعاً {due} تومان ماه {period} را پرداخت کرده‌اید؟",
    "pay_confirmed": "پرداخت ماه {period} ثبت شد و بدهی شما صفر شد. ممنون!",
    "pay_already_settled": "بدهی ماه {period} شما قبلاً تسویه شده است.",
    "pay_self_note": "تأیید پرداخت توسط کاربر",
    # ── MONTHLY BILLING NOTICE ────────────────────────────────
    "monthly_notice_title": "صورتحساب ماه {period}",
    "monthly_notice_body": (
        "مصرف ماه {period}: {used}\n"
        "مبلغ قابل پرداخت: {due} تومان\n\n"
        "اگر این مبلغ را پرداخت کرده‌اید، روی دکمه زیر بزنید تا بدهی شما صفر شود."
    ),
    # ── PAY-BEFORE-CONTINUE ───────────────────────────────────
    "pay_required_notice": (
        "ماه جدید آغاز شده اما ماه قبل هنوز تسویه نشده است.\n"
        "طبق تنظیمات مدیر، تا "
        "پرداخت صورت‌حساب ماه قبل، دسترسی شما متوقف می‌شود.\n"
        "مبلغ بدهی: {due} تومان"
    ),
    # ── ADMIN / FLOWS ─────────────────────────────────────────
    "admin_prompt_name": "نام کاربر جدید را وارد کنید (فقط حروف لاتین، عدد، نقطه، خط تیره):",
    "admin_prompt_cap": "سقف حجم این کاربر به گیگابایت وارد کنید (0 = نامحدود):",
    "admin_prompt_payment_amount": "مبلغ پرداختی به تومان را وارد کنید:",
    "admin_prompt_payment_gb": "این پرداخت معادل چند گیگ است؟ (عدد صحیح):",
    "admin_prompt_broadcast": "متن پیام همگانی را ارسال کنید:",
    "admin_add_ok": "کاربر {name} با موفقیت ساخته شد.",
    "admin_add_fail": "ساخت کاربر ناموفق بود:\n{err}",
    "admin_link_ok": "لینک موقت (انقضا {ttl} ساعت):\n{url}",
    "admin_cap_ok": "سقف {peer} برای {period} برابر {cap} گیگ ثبت شد.",
    "admin_payment_ok": "پرداخت برای {peer} ({period}) ثبت شد.",
    "admin_block_toggled": "وضعیت کاربر تغییر کرد.",
    "admin_reload_ok": "{n} کاربر از pivpn همگام‌سازی شد.",
    "admin_no_users": "هیچ کاربری ثبت نشده است.",
    # ── REPORTS ───────────────────────────────────────────────
    "report_monthly_title": "گزارش ماهانه {period}",
    "report_row": "{name} — {used} — بدهی: {due} تومان",
    "report_summary": "مجموع: {total_gb} گیگ — درآمد متوقع: {revenue} تومان",
    # ── SUPPORT ───────────────────────────────────────────────
    "support_text": (
        "برای پشتیبانی با مدیر تماس بگیرید:\n"
        "آیدی تلگرام: {admin_handle}\n"
        "یا از طریق همین ربات پیام بگذارید."
    ),
    # ── ADMIN / ADD PROFILE ───────────────────────────────────
    "admin_add_profile": "افزودن پروفایل",
    "admin_profile_added": (
        "پروفایل {name} برای {owner} ساخته شد.\n"
        "فایل کانفیگ در پیام بعدی ارسال می‌شود."
    ),
    "admin_send_config": "ارسال کانفیگ",
    "admin_op_link": "ساخت لینک",
    "admin_op_cap": "تنظیم سقف",
    "admin_op_pay": "ثبت پرداخت",
    "admin_op_block": "مسدود/آزاد",
    "admin_link_msg_text": (
        "سلام.\n"
        "این لینک اختصاصی مدیریت VPN بایمکس | Bymax شماست:\n"
        "{url}\n\n"
        "با باز کردن لینک، ربات تلگرام وضعیت مصرف، صورت‌حساب و کانفیگ‌های شما را نشان می‌دهد.\n"
        "حساب: {owner}\n"
        "پروفایل‌ها: {profiles}\n"
        "تعرفه فعلی: هر گیگ {price:,} تومان\n"
        "اعتبار لینک: {ttl} ساعت\n"
        "لطفا این لینک را برای شخص دیگری نفرستید."
    ),
}


def t(key: str, **kw) -> str:
    s = STR.get(key, key)
    try:
        return s.format(**kw) if kw else s
    except (KeyError, IndexError):
        return s
