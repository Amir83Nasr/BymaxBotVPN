#!/usr/bin/env python3
"""Mac dev smoke: drive the bot UI fully offline, print messages to stdout.

No token, no network, no sudo. Uses an in-memory Pivpn fake + a printing
Telegram fake, so Persian UI output is visible in the terminal.

Run:  uv run python scripts/dev_smoke.py
"""
# ponytail: dev-only script; if it needs the real Telegram API,
# use a test-bot token + `python -m vpnmeter` instead.

from __future__ import annotations

import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from fakes import FakePivpn  # noqa: E402

from vpnmeter import timeutil  # noqa: E402
from vpnmeter.bot import Bot  # noqa: E402
from vpnmeter.config import Config  # noqa: E402


class PrintTg:
    """Telegram stand-in that prints instead of hitting the network."""

    def send_message(self, chat_id, text, **kw):
        print(f"--- to {chat_id} ---")
        print(text)
        rows = (kw.get("reply_markup") or {}).get("inline_keyboard", [])
        if rows:
            print(
                "[ "
                + " ] [ ".join(" | ".join(b["text"] for b in r) for r in rows)
                + " ]"
            )
        print()
        return {}

    def send_document(self, chat_id, file_bytes, filename="", caption="", **kw):
        print(f"--- doc to {chat_id}: {filename} ({len(file_bytes)}B) {caption}\n")
        return {}

    def send_photo(self, chat_id, photo_bytes, caption="", **kw):
        print(f"--- photo to {chat_id} ({len(photo_bytes)}B) {caption}\n")
        return {}

    def answer_callback(self, *a, **k):
        return {}

    @staticmethod
    def keyboard(rows, **k):
        return {"inline_keyboard": rows}

    @staticmethod
    def btn(text, callback_data):
        return {"text": text, "callback_data": callback_data}


def main() -> int:
    d = tempfile.mkdtemp(prefix="bymax-dev-")
    cfg = Config(
        bot_token="123456:DEV-FAKE-TOKEN",
        admin_ids=(1,),
        proxy_url="",
        poll_timeout=1,
        support_handle="support",
        data_dir=d,
        db_path=os.path.join(d, "dev.db"),
        state_path=os.path.join(d, "offset.state"),
        pivpn_bin="/bin/true",
        wg_bin="/bin/true",
        configs_dir=d,
        price_per_gb_toman=10_000,
        billing_day=1,
        enforce_pay_before_use=False,
        block_exempt_owner_prefixes=(),
        cap_default_gb=0,
        meter_interval_sec=60,
        ephemeral_ttl_hours=168,
        log_level="WARNING",
    )
    bot = Bot(cfg, dry_run_pivpn=True)
    bot._bot_username = "devbot"
    bot.pivpn = FakePivpn()
    bot.meter._pivpn = bot.pivpn
    bot.pivpn.add_test_peer(
        "amir-m1", "K1", "10.164.29.10", cfg="Address = 10.164.29.10/32\n"
    )
    bot.pivpn.add_test_peer(
        "amir-m2", "K2", "10.164.29.11", cfg="Address = 10.164.29.11/32\n"
    )
    now = timeutil.now_ts()
    bot.db.upsert_peer("amir-m1", "K1", "10.164.29.10", now)
    bot.db.upsert_peer("amir-m2", "K2", "10.164.29.11", now)
    bot.db.bind_user(100, "amir", "امیر", False)
    period = timeutil.current_period()
    bot.db.add_month_delta("amir-m1", period, int(2.5 * 1024**3), int(1024**3))
    bot.db.set_owner_cap("amir", period, 10)
    bot.tg = PrintTg()

    user = bot.db.get_user(100)
    bot._show_status(100, user)
    bot._show_invoice(100, user)
    bot._show_usage_history(100, user)
    bot._admin_report(1)
    bot._admin_owner_detail(1, "amir")

    bot.pivpn.set_counters("amir-m1", int(3 * 1024**3), int(1.2 * 1024**3))
    res = bot.meter.tick()
    print(
        f"meter: live={res.live} peers={res.peers} sampled={res.sampled} applied={res.deltas_applied}"
    )
    bot.db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
