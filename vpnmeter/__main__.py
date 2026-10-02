"""Entry point: `python -m vpnmeter` starts the bot."""

from __future__ import annotations

import os
import signal
import sys

from .bot import Bot
from .config import Config
from .db import DB
from .log import setup_logging
from .meter import Meter
from .pivpn import Pivpn


def main() -> int:
    cfg = Config.from_env()
    log = setup_logging(
        cfg.log_level, os.path.join(cfg.data_dir, "errors.log")
    )

    if len(sys.argv) > 1 and sys.argv[1] == "dev":
        from .dev import run as dev_run

        return dev_run(cfg)

    if len(sys.argv) > 1 and sys.argv[1] == "snapshot":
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
