# Development Guide

این سند نکات عملی توسعه محلی Bymax Bot VPN را جمع‌بندی می‌کند. برای قواعد مشارکت، تست و استانداردهای کدنویسی به [CONTRIBUTING.md](../CONTRIBUTING.md) مراجعه کنید.

## پیش‌نیازها

- Python 3.10+
- [uv](https://docs.astral.sh/uv/)
- Git

## راه‌اندازی سریع

```bash
uv sync
./scripts/setup-hooks.sh
```

هوک‌ها:
- `pre-commit`: اجرای `uv run ruff check --fix .`
- `pre-push`: اجرای تست‌ها و بررسی سینتکس اسکریپت‌ها (`bash -n`)

## اجرای محلی

### حالت توسعه (بدون PiVPN/wg واقعی)

```bash
make dev
# یا جداگانه
make dev-telegram
make dev-soroush
```

- `make dev*` از `scripts/dev_watch.py` برای hot-reload استفاده می‌کند.
- در حالت dev از pivpn/wg جعلی و دیتابیس موقت/محلی (`DEV_DIR`, پیش‌فرض `.devdata/` برای حالت‌های split) استفاده می‌شود.
- برای اجرای بدون make: `uv run python -m vpnmeter dev` (مطابق پیاده‌سازی CLI پروژه).

### حالت production محلی

```bash
make production
make production-telegram
make production-soroush
# یا مستقیم
uv run python -m vpnmeter
```

در این حالت تنظیمات از `.env` خوانده می‌شود و نیازمندی‌های واقعی (توکن‌ها، دسترسی‌های سیستم، pivpn/wg) باید فراهم باشند.

## تست و lint

```bash
uv run pytest -q
uv run ruff check .
```

نکات:
- تست‌ها باید آفلاین و بدون `sudo`/شبکه اجرا شوند.
- برای سناریوهای pivpn/wg و Telegram از fake/temp DB موجود در `tests/` استفاده کنید.

## ساختار مهم کد

- `vpnmeter/bot/`: لایه UI/جریان‌های ربات (core, users, admin, flows, payments, profiles, helpers, callbacks)
- `vpnmeter/db.py`: اسکیمای SQLite و دسترسی thread-safe
- `vpnmeter/pivpn.py`: تنها لایه مجاز برای اجرای دستورات سیستمی (بدون `shell=True`, با allowlist)
- `vpnmeter/meter.py`: نمونه‌گیری مصرف، محاسبه دلتا/صورتحساب، اعمال cap/unpaid
- `vpnmeter/i18n.py`: تمام متن‌های فارسی رابط کاربری
- `vpnmeter/timeutil.py`: دوره‌های جلالی، فرمت اعداد/حجم، ابزارهای زمانی

## نکات طراحی هنگام تغییر

- تغییرات پیام کاربر را با ساختار موجود و بدون جداکننده‌های خطی (`────`) هماهنگ کنید.
- محاسبات مالی باید با integer تومان انجام شود.
- هر دسترسی سیستمی جدید باید از مسیر `pivpn.py` و با ملاحظات امنیتی/sudoers طراحی شود.
- هنگام تغییر callbackها، محدودیت 64 بایت `callback_data` تلگرام را رعایت کنید.