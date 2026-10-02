#!/usr/bin/env python3
"""Hot-reload wrapper for dev: restart bot on *.py change (stdlib only).

Usage: uv run python scripts/dev_watch.py [dev|mock]  (default: dev)
  dev  -> python -m vpnmeter dev (real Telegram, fake pivpn/scratch DB)
  mock -> python scripts/dev_run.py (offline mock loop)

Polls mtimes every 0.5s; kills + restarts child on change. Ctrl-C exits.
"""

# ponytail: polling (0.5s, mtime) is fine for dev; upgrade to
# watchfiles/inotify only if restart latency or CPU ever matters.

from __future__ import annotations

import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WATCH_DIRS = ("vpnmeter", "scripts", "tests")
INTERVAL = 0.5


def snapshot() -> dict[str, float]:
    out: dict[str, float] = {}
    for d in WATCH_DIRS:
        for base, _, files in os.walk(os.path.join(ROOT, d)):
            for f in files:
                if f.endswith(".py"):
                    p = os.path.join(base, f)
                    try:
                        out[p] = os.path.getmtime(p)
                    except OSError:
                        pass
    return out


def log(*a: object) -> None:
    print(*a, flush=True)


def stop(proc: subprocess.Popen) -> None:
    try:
        proc.terminate()
    except OSError:
        return
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "dev"
    if mode == "dev":
        cmd = [sys.executable, "-m", "vpnmeter", "dev"]
    elif mode == "mock":
        cmd = [sys.executable, os.path.join(ROOT, "scripts", "dev_run.py")]
    else:
        cmd = [sys.executable, *sys.argv[1:]]
    last = snapshot()
    log(f"[watch] start: {' '.join(cmd)}")
    proc = subprocess.Popen(cmd, cwd=ROOT)
    try:
        while True:
            time.sleep(INTERVAL)
            if proc.poll() is not None:
                # Child quit on its own (quit cmd / real exit): do not loop.
                return proc.returncode or 0
            if snapshot() != last:
                log("[watch] change detected, restarting...")
                stop(proc)
                last = snapshot()
                proc = subprocess.Popen(cmd, cwd=ROOT)
    except KeyboardInterrupt:
        log("\n[watch] stop")
        stop(proc)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
