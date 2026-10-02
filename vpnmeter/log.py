"""Central logging setup: one style for every log line.

``[TAG]`` lines, soft 256-color palette on TTY (tag only, rest dim),
plain under systemd/journald. stdlib only.

Usage: `setup_logging(cfg.log_level)` once in `__main__.main()`.
"""

from __future__ import annotations

import logging
import sys

# Soft 256-color tags: muted, not neon. Only the tag is colored;
# timestamp + logger stay dim so long `key=value` lines stay readable.
_TAG = {
    "DEBUG": "DEBUG",
    "INFO": "INFO",
    "WARNING": "WARN",
    "ERROR": "ERROR",
    "CRITICAL": "FATAL",
}
_TAG_WIDTH = 7  # len("[DEBUG]"); shorter tags pad AFTER the bracket
_INK = {
    "DEBUG": "\x1b[38;5;245m",  # quiet gray
    "INFO": "\x1b[38;5;114m",  # sage green
    "WARNING": "\x1b[38;5;221m",  # soft amber
    "ERROR": "\x1b[38;5;203m",  # soft coral
    "CRITICAL": "\x1b[1;38;5;231;48;5;124m",  # white on muted crimson
}
_DIM = "\x1b[2;38;5;242m"
_RESET = "\x1b[0m"
_DATEFMT = "%H:%M:%S"
_MOD_WIDTH = 12


def _short(name: str) -> str:
    if name == "vpnmeter":
        return name
    if name.startswith("vpnmeter."):
        return name[len("vpnmeter."):]
    return name.rsplit(".", 1)[-1]


class _PrettyFormatter(logging.Formatter):
    """`ts [TAG] mod - msg`. Color (TTY) or plain (journald)."""

    def __init__(self, *, color: bool) -> None:
        super().__init__(datefmt=_DATEFMT)
        self._color = color

    def format(self, record: logging.LogRecord) -> str:
        tag = _TAG.get(record.levelname, record.levelname)
        field = f"[{tag}]".ljust(_TAG_WIDTH)
        ts = self.formatTime(record, self.datefmt)
        mod = _short(record.name)[:_MOD_WIDTH].ljust(_MOD_WIDTH)
        msg = record.getMessage()
        if record.exc_info:
            msg += "\n" + self.formatException(record.exc_info)
        if not self._color:
            return f"{ts} {field} {mod} - {msg}"
        ink = _INK.get(record.levelname, "")
        pad = " " * (_TAG_WIDTH - len(f"[{tag}]"))
        return (
            f"{_DIM}{ts}{_RESET} {ink}[{tag}]{_RESET}{pad} "
            f"{_DIM}{mod}{_RESET}- {msg}"
        )


def setup_logging(level: str) -> logging.Logger:
    """Configure the root logger once; return the `vpnmeter` logger."""
    name = (level or "INFO").upper()
    lvl = getattr(logging, name, None)
    if not isinstance(lvl, int):
        lvl = logging.INFO
        name = "INFO"
    root = logging.getLogger()
    root.setLevel(lvl)
    for h in list(root.handlers):
        root.removeHandler(h)
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(_PrettyFormatter(color=sys.stderr.isatty()))
    root.addHandler(handler)
    # ponytail: no JSON/file handlers; add when log shipping needs it.
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    log = logging.getLogger("vpnmeter")
    if name != (level or "").upper():
        log.warning("invalid LOG_LEVEL=%r, using INFO", level)
    return log
