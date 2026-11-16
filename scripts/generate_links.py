#!/usr/bin/env python3
"""Generate one ephemeral Telegram start link per peer/config account."""

from __future__ import annotations

import argparse
import csv
import os
import sys

from vpnmeter.config import Config
from vpnmeter.db import DB
from vpnmeter.links import build_link, make_token
from vpnmeter.tg import Telegram


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="", help="CSV output path")
    parser.add_argument(
        "--messages-out", default="", help="copy/paste message text output path"
    )
    parser.add_argument("--ttl-hours", type=int, default=0)
    parser.add_argument(
        "--bot-username", default="", help="Telegram bot username without @"
    )
    args = parser.parse_args()

    cfg = Config.from_env()
    db = DB(cfg.db_path)
    ttl = args.ttl_hours or cfg.ephemeral_ttl_hours
    bot_username = (
        args.bot_username
        or Telegram(cfg.telegram_bot_token, cfg.telegram_proxy_url).me()["username"]
    )
    rows: list[dict[str, str]] = []
    for peer in db.list_peers():
        token = make_token()
        db.create_ephemeral(token, peer.name, ttl)
        link = build_link(bot_username, token)
        display = peer.display_name or peer.name
        message = _message(peer.name, display, link, ttl, cfg.price_per_gb_toman)
        rows.append(
            {
                "peer": peer.name,
                "profile": display,
                "link": link,
                "message": message,
            }
        )
    db.close()

    out = args.out
    if out:
        os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
        with open(out, "w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(
                handle, fieldnames=["peer", "profile", "link", "message"]
            )
            writer.writeheader()
            writer.writerows(rows)
    else:
        writer = csv.DictWriter(
            sys.stdout, fieldnames=["peer", "profile", "link", "message"]
        )
        writer.writeheader()
        writer.writerows(rows)
    if args.messages_out:
        os.makedirs(os.path.dirname(args.messages_out) or ".", exist_ok=True)
        with open(args.messages_out, "w", encoding="utf-8") as handle:
            for row in rows:
                handle.write(f"===== {row['peer']} =====\n")
                handle.write(row["message"])
                handle.write("\n\n")
    print(f"generated={len(rows)} ttl_hours={ttl}", file=sys.stderr)
    return 0


def _message(
    peer_name: str, profile: str, link: str, ttl_hours: int, price_per_gb: int
) -> str:
    return (
        "سلام.\n"
        "این لینک اختصاصی مدیریت VPN شماست:\n"
        f"{link}\n\n"
        "با باز کردن لینک، ربات تلگرام وضعیت مصرف، صورت‌حساب و کانفیگ شما را نشان می‌دهد.\n"
        f"حساب: {peer_name}\n"
        f"کانفیگ: {profile}\n"
        f"تعرفه فعلی: هر گیگ {price_per_gb:,} تومان\n"
        f"اعتبار لینک: {ttl_hours} ساعت\n"
        "لطفا این لینک را برای شخص دیگری نفرستید."
    )


if __name__ == "__main__":
    raise SystemExit(main())
