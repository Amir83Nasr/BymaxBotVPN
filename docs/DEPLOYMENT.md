# Deployment Guide

این سند راه‌اندازی و عملیات اجرایی Bymax Bot VPN روی سرور (PiVPN/WireGuard) را خلاصه می‌کند.

## پیش‌نیازها

- سرور لینوکسی با PiVPN/WireGuard نصب و پیکربندی‌شده
- Python 3.10+ و دسترسی به اینترنت برای نصب وابستگی‌ها (در زمان نصب)
- کاربر سرویس با دسترسی `sudo` محدود طبق `deploy/50-vpn-metering-sudoers`
- توکن ربات(ها) و شناسه ادمین‌ها

## نصب (پیشنهادی)

از ریشه مخزن:

```bash
./scripts/install.sh
```

اسکریپت نصب (idempotent) به‌صورت خلاصه:
- مسیر داده را ایجاد می‌کند (`/var/lib/vpn-metering` به‌صورت پیش‌فرض)
- کد را به `/opt/vpn-metering` همگام‌سازی می‌کند
- محیط مجازی/وابستگی‌ها را با `uv` آماده می‌کند
- فایل sudoers و unitهای systemd را نصب می‌کند
- در اولین اجرا `.env` را از `deploy/env.example` می‌سازد (در صورت نبود)
- سرویس را فعال و راه‌اندازی می‌کند

در صورت نیاز:

```bash
SERVICE_USER=<user> ./scripts/install.sh
```

## پیکربندی محیطی

- نمونه مرجع: `deploy/env.example`
- فایل اجرایی روی سرور: `/opt/vpn-metering/.env` (مسیر پیش‌فرض نصب اسکریپت)

موارد مهم:
- `PLATFORM`: `all` | `telegram` | `soroush`
- `METER_ENABLED`: اجرای ترد metering/billing (در حالت split فقط روی یک سرویس `1` باشد)
- توکن‌ها و ادمین‌ها: `TELEGRAM_*` و در صورت استفاده `SOROUSH_*`
- مسیر داده/DB/state: `DATA_DIR`, `DB_PATH`, `TELEGRAM_STATE_PATH`, `SOROUSH_STATE_PATH`

> نام‌های قدیمی env (بدون پیشوند تلگرام) برای سازگاری به‌عنوان fallback خوانده می‌شوند، اما نام‌های `TELEGRAM_*` معیار هستند.

## اجرای جداگانه تلگرام و سروش

برای دو سرویس مجزا با یک دیتابیس مشترک:

```bash
SPLIT_PLATFORMS=1 ./scripts/install.sh
```

رفتار:
- `vpn-metering.service`: تلگرام + metering
- `vpn-metering-soroush.service`: سروش بدون metering

نکته: `METER_ENABLED=1` باید فقط در یک پردازش فعال باشد تا نمونه‌گیری/اعلان‌های دوره‌ای تکراری نشوند.

## سرویس‌ها و لاگ‌ها

بررسی وضعیت و لاگ‌ها:

```bash
sudo systemctl status vpn-metering
sudo journalctl -u vpn-metering -f

# در حالت split
sudo systemctl status vpn-metering-soroush
sudo journalctl -u vpn-metering-soroush -f
```

پس از تغییر `.env` یا کد نصب‌شده، سرویس مربوطه را restart کنید.

## امنیت و دسترسی‌ها

- مدل امنیتی بر پایه wrapper ممیزی‌شده `vpnmeter/pivpn.py` و sudoers محدود (`deploy/50-vpn-metering-sudoers`) است.
- سرویس با کاربر غیرپرiveliged اجرا می‌شود؛ sandboxهای ناسازگار با `sudo -n` در unit فعال نشده‌اند.
- فایل `.env` و دیتابیس شامل داده حساس هستند؛ دسترسی فایل‌سیستم را محدود نگه دارید.

## پشتیبان‌گیری و نگهداری

- دیتابیس SQLite (پیش‌فرض در `DATA_DIR`) را به‌صورت دوره‌ای backup بگیرید.
- پیش از به‌روزرسانی، از `.env` و DB نسخه پشتیبان داشته باشید.
- برای پاکسازی audit داده‌های مصرف قدیمی، مکانیزم prune داخلی پروژه به‌صورت دوره‌ای اجرا می‌شود (مطابق پیاده‌سازی metering).

## رفع اشکال اولیه

- سرویس بالا نمی‌آید: `journalctl -u vpn-metering -n 100` را بررسی کنید.
- خطای توکن/ادمین: مقادیر `TELEGRAM_*`/`SOROUSH_*` در `.env` را بررسی کنید.
- عدم اجرای metering/cap: مقدار `METER_ENABLED` و حالت split بودن سرویس‌ها را کنترل کنید.
- مشکلات pivpn/wg: صحت sudoers، مسیر باینری‌ها و دسترسی کاربر سرویس را بررسی کنید.