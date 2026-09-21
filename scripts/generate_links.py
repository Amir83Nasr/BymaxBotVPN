#!/usr/bin/env python3
"""Generate one ephemeral Telegram start link per owner account."""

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
        args.bot_username or Telegram(cfg.bot_token, cfg.proxy_url).me()["username"]
    )
    rows: list[dict[str, str]] = []
    for owner_id in db.list_owner_ids():
        representative = db.representative_peer_for_owner(owner_id)
        if representative is None:
            continue
        token = make_token()
        db.create_ephemeral(token, representative, ttl)
        peers = db.list_peers_for_owner(owner_id)
        profiles = " ".join(peer.name for peer in peers)
        link = build_link(bot_username, token)
        message = _message(owner_id, profiles, link, ttl, cfg.price_per_gb_toman)
        rows.append(
            {
                "owner_id": owner_id,
                "profiles": profiles,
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
                handle, fieldnames=["owner_id", "profiles", "link", "message"]
            )
            writer.writeheader()
            writer.writerows(rows)
    else:
        writer = csv.DictWriter(
            sys.stdout, fieldnames=["owner_id", "profiles", "link", "message"]
        )
        writer.writeheader()
        writer.writerows(rows)
    if args.messages_out:
        os.makedirs(os.path.dirname(args.messages_out) or ".", exist_ok=True)
        with open(args.messages_out, "w", encoding="utf-8") as handle:
            for row in rows:
                handle.write(f"===== {row['owner_id']} =====\n")
                handle.write(row["message"])
                handle.write("\n\n")
    print(f"generated={len(rows)} ttl_hours={ttl}", file=sys.stderr)
    return 0


def _message(
    owner_id: str, profiles: str, link: str, ttl_hours: int, price_per_gb: int
) -> str:
    return (
        "سلام.\n"
        "این لینک اختصاصی مدیریت VPN شماست:\n"
        f"{link}\n\n"
        "با باز کردن لینک، ربات تلگرام وضعیت مصرف، صورت‌حساب و کانفیگ‌های شما را نشان می‌دهد.\n"
        f"حساب: {owner_id}\n"
        f"پروفایل‌ها: {profiles}\n"
        f"تعرفه فعلی: هر گیگ {price_per_gb:,} تومان\n"
        f"اعتبار لینک: {ttl_hours} ساعت\n"
        "لطفا این لینک را برای شخص دیگری نفرستید."
    )


if __name__ == "__main__":
    raise SystemExit(main())
