"""Entry point: `python -m vpnmeter [run|dev|snapshot] [options]`.

Platform selection is env-first (`PLATFORM=all|telegram|soroush`,
`METER_ENABLED=0|1`) because systemd units already pass env; the CLI flags
`--platform` and `--no-meter` are shortcuts that seed the same env vars, so
`make production-soroush` and a hand-typed command behave identically.
"""

from __future__ import annotations

import argparse
import os
import signal
import sys

from .bot import Bot
from .config import Config
from .db import DB
from .log import setup_logging
from .meter import Meter
from .pivpn import Pivpn


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="vpnmeter",
        description="Bymax Bot VPN — Telegram + Soroush Plus metering bot",
    )
    parser.add_argument(
        "command",
        nargs="?",
        default="run",
        choices=("run", "dev", "snapshot"),
        help="run (default), dev (fake pivpn/scratch DB), snapshot (final tick)",
    )
    parser.add_argument(
        "--platform",
        choices=("all", "telegram", "soroush"),
        help="serve one platform only instead of both (overrides PLATFORM)",
    )
    parser.add_argument(
        "--no-meter",
        action="store_true",
        help="do not run the wg sampling/billing thread here (METER_ENABLED=0)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(sys.argv[1:] if argv is None else argv)
    if args.platform:
        os.environ["PLATFORM"] = args.platform
    if args.no_meter:
        os.environ["METER_ENABLED"] = "0"

    cfg = Config.from_env()
    # Dev mode reconfigures logging with DEV_DIR as its data dir; writing to
    # the production path here would fail on a developer machine.
    error_path = (
        "" if args.command == "dev" else os.path.join(cfg.data_dir, "errors.log")
    )
    log = setup_logging(cfg.log_level, error_path)
    log.info(
        "event=boot platforms=%s meter=%s",
        cfg.platform,
        "on" if cfg.meter_enabled else "off",
    )

    if args.command == "dev":
        from .dev import run as dev_run

        return dev_run(cfg)

    if args.command == "snapshot":
        db = DB(cfg.db_path)
        pivpn = Pivpn(cfg.pivpn_bin, cfg.wg_bin, cfg.configs_dir, use_sudo=True)
        try:
            result = Meter(db, pivpn).tick()
            db.set_meta("last_shutdown_snapshot_tick", str(result.sampled))
            log.info(
                "event=shutdown-snapshot live=%d peers=%d sampled=%d applied=%d",
                result.live,
                result.peers,
                result.sampled,
                result.deltas_applied,
            )
            return 0 if result.error == "" else 1
        finally:
            db.close()

    bot = Bot(cfg, dry_run_pivpn=False)
    signal.signal(
        signal.SIGTERM, lambda *_: (log.info("event=signal sig=SIGTERM"), bot.stop())
    )
    signal.signal(
        signal.SIGINT, lambda *_: (log.info("event=signal sig=SIGINT"), bot.stop())
    )
    try:
        bot.start()
    except Exception:
        log.exception("event=fatal")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
