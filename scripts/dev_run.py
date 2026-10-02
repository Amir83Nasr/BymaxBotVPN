#!/usr/bin/env python3
"""Live mock loop: drive the real bot handlers for both platforms, offline.

No tokens, no network, no sudo. FakePivpn seeds demo peers/usage/payments,
TagTg prints every outgoing message tagged with its platform, and lines you
type become incoming updates for telegram or soroush.

Run:  uv run python scripts/dev_run.py
"""

from __future__ import annotations

import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from dev_smoke import PrintTg  # noqa: E402
from fakes import FakePivpn  # noqa: E402

from vpnmeter.bot import Bot  # noqa: E402
from vpnmeter.config import Config  # noqa: E402
from vpnmeter.dev import make_dev_bot  # noqa: E402

# ── TRANSPORT ─────────────────────────────────────────────────
# Same Bot API shape on both platforms; only the tag differs. Soroush
# ids arrive raw-positive and are stored negative (see core `_uid`).


class TagTg(PrintTg):
    """Printing transport tagged with its platform, numbers buttons."""

    def __init__(self, tag: str, sink: DevLoop) -> None:
        self._tag = tag
        self._sink = sink

    def send_message(self, chat_id, text, **kw):
        print(f"[{self._tag} -> {chat_id}]")
        print(text)
        self._sink.remember((kw.get("reply_markup") or {}).get("inline_keyboard", []))
        print()
        return {}

    def send_document(self, chat_id, file_bytes, filename="", caption="", **kw):
        print(f"[{self._tag} doc -> {chat_id}]")
        return super().send_document(chat_id, file_bytes, filename, caption=caption)

    def send_photo(self, chat_id, photo_bytes, caption="", **kw):
        print(f"[{self._tag} photo -> {chat_id}]")
        return super().send_photo(chat_id, photo_bytes, caption=caption)


IDENTITIES = {
    # alias: (platform, raw_id). Soroush raw ids stay positive here;
    # the namespace negation happens inside _dispatch_on.
    "tg": ("telegram", 100),
    "sr": ("soroush", 200),
    "admin": ("telegram", 1),
    "sadmin": ("soroush", 300),
}

# ── SEED ──────────────────────────────────────────────────────


def build_bot(sink: DevLoop) -> tuple[Bot, FakePivpn]:
    d = tempfile.mkdtemp(prefix="bymax-devrun-")
    cfg = Config(
        bot_token="123456:DEV-FAKE-TOKEN",
        admin_ids=(1,),
        proxy_url="",
        poll_timeout=1,
        support_handle="support",
        data_dir=d,
        db_path=os.path.join(d, "dev.db"),
        state_path=os.path.join(d, "offset.state"),
        soroush_state_path=os.path.join(d, "offset.soroush.state"),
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
        brand_logo_path="",
        soroush_bot_token="123456:DEV-FAKE-SOROUSH",
        soroush_admin_ids=(300,),
        soroush_proxy_url="",
    )
    bot, fake = make_dev_bot(cfg)
    bot.tg = TagTg("telegram", sink)
    bot.soroush = TagTg("soroush", sink)
    bot.db.bind_user(100, "dev.alice", "آلیس (تلگرام)", False)
    bot.db.bind_user(-200, "dev.bob", "باب (سروش)", False)
    return bot, fake


# ── LOOP ──────────────────────────────────────────────────────


class DevLoop:
    def __init__(self) -> None:
        self.bot: Bot | None = None
        self.fake: FakePivpn | None = None
        self._n = 0
        self.current = ("telegram", 100)
        self.last_kb: list[tuple[str, str]] = []

    def remember(self, rows: list[list[dict]]) -> None:
        self.last_kb = [(b["text"], b["callback_data"]) for r in rows for b in r]
        for i, (text, _data) in enumerate(self.last_kb, 1):
            print(f"  [{i}] {text}")

    def _send_text(self, platform: str, raw_id: int, text: str) -> None:
        assert self.bot is not None
        self._n += 1
        self.bot._dispatch_on(
            platform,
            {
                "update_id": self._n,
                "message": {
                    "message_id": self._n,
                    "chat": {"id": raw_id},
                    "from": {
                        "id": raw_id,
                        "first_name": "Demo",
                        "last_name": platform,
                    },
                    "text": text,
                },
            },
        )
        self.current = (platform, raw_id)

    def _send_cb(self, platform: str, raw_id: int, data: str) -> None:
        assert self.bot is not None
        self._n += 1
        self.bot._dispatch_on(
            platform,
            {
                "update_id": self._n,
                "callback_query": {
                    "id": f"q{self._n}",
                    "from": {"id": raw_id},
                    "message": {"message_id": self._n, "chat": {"id": raw_id}},
                    "data": data,
                },
            },
        )

    def cmd_users(self) -> None:
        assert self.bot is not None
        for _alias, (_platform, raw) in IDENTITIES.items():
            for uid in (raw, -raw):
                u = self.bot.db.get_user(uid)
                if u:
                    print(
                        f"  id={u.telegram_id} owner={u.peer_name} admin={u.is_admin}"
                    )

    def cmd_tick(self) -> None:
        assert self.bot is not None
        res = self.bot.meter.tick()
        print(
            f"meter: live={res.live} peers={res.peers} "
            f"sampled={res.sampled} applied={res.deltas_applied}"
        )

    def run(self) -> int:
        self.bot, self.fake = build_bot(self)
        print("demo identities: tg=100 alice(user) / sr=200 bob(user)")
        print("                 admin=1 / sadmin=300 (admin+user, toggle via buttons)")
        print("type `help` for commands, `quit` to exit.\n")
        while True:
            try:
                line = input("dev> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not line or line == "help":
                print(
                    "  tg <text> | sr <text> | admin <text> | sadmin <text>\n"
                    "  press <n>              tap button [n] as current user\n"
                    "  cb <data>              raw callback data as current user\n"
                    "  tick                   run one Meter.tick()\n"
                    "  traffic <peer> <rx_mb> <tx_mb>\n"
                    "  users                  list bound demo users\n"
                    "  quit"
                )
                continue
            if line == "quit":
                break
            parts = line.split(None, 1)
            cmd, rest = parts[0], (parts[1] if len(parts) > 1 else "")
            if cmd in IDENTITIES:
                platform, raw = IDENTITIES[cmd]
                self._send_text(platform, raw, rest or "/start")
            elif cmd == "press":
                try:
                    text, data = self.last_kb[int(rest) - 1]
                except (ValueError, IndexError):
                    print("no such button; send a message first")
                    continue
                print(f"(tap [{rest}] {text})")
                platform, raw = self.current
                self._send_cb(platform, raw, data)
            elif cmd == "cb":
                platform, raw = self.current
                self._send_cb(platform, raw, rest)
            elif cmd == "tick":
                self.cmd_tick()
            elif cmd == "traffic":
                try:
                    name, rx_mb, tx_mb = rest.split()
                    assert self.fake is not None
                    self.fake.set_counters(
                        name, int(float(rx_mb) * 1024**2), int(float(tx_mb) * 1024**2)
                    )
                    print(f"counters set for {name}")
                except (ValueError, KeyError, AssertionError):
                    print("usage: traffic <peer> <rx_mb> <tx_mb>")
            elif cmd == "users":
                self.cmd_users()
            else:
                print("unknown command; type `help`")
        assert self.bot is not None
        self.bot.db.close()
        return 0


if __name__ == "__main__":
    raise SystemExit(DevLoop().run())
