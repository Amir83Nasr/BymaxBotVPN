"""Central logging setup: one style for every log line.

``[TAG]`` lines, soft 256-color palette on TTY (tag only, rest dim),
plain under systemd/journald. stdlib only.

Console stays one line per record (trimmed); full tracebacks go to
``<data_dir>/errors.log`` (rotated) when `setup_logging` gets an
`error_path`.

Usage: `setup_logging(cfg.log_level, os.path.join(cfg.data_dir, "errors.log"))`
once in `__main__.main()`.
"""

from __future__ import annotations

import logging
import logging.handlers
import os
import re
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
_MAX_MSG = 160  # one line stays one line; overflow ends with …

_TOKEN_RE = re.compile(r"\b\d+:[A-Za-z0-9_-]{10,}\b")


def _redact(text: str) -> str:
    """Strip bot tokens (`123:SECRET`) so logs never leak them."""
    return _TOKEN_RE.sub("<token>", text)


def _short(name: str) -> str:
    if name == "vpnmeter":
        return name
    if name.startswith("vpnmeter."):
        return name[len("vpnmeter."):]
    return name.rsplit(".", 1)[-1]


def _tidy(text: str, limit: int = _MAX_MSG) -> str:
    """One line, collapsed whitespace, cut with … past limit."""
    one = " ".join(text.split())
    if len(one) > limit:
        return one[: limit - 1].rstrip() + "…"
    return one


class _PrettyFormatter(logging.Formatter):
    """`ts [TAG] mod - msg`. Trimmed console line or full file record."""

    def __init__(self, *, color: bool, full: bool = False) -> None:
        super().__init__(datefmt=_DATEFMT)
        self._color = color
        self._full = full

    def format(self, record: logging.LogRecord) -> str:
        tag = _TAG.get(record.levelname, record.levelname)
        field = f"[{tag}]".ljust(_TAG_WIDTH)
        ts = self.formatTime(record, self.datefmt)
        mod = _short(record.name)[:_MOD_WIDTH].ljust(_MOD_WIDTH)
        if self._full:
            msg = _redact(record.getMessage())
            if record.exc_info:
                msg += "\n" + _redact(self.formatException(record.exc_info))
            return f"{ts} {field} {mod} - {msg}"
        msg = _tidy(_redact(record.getMessage()))
        if record.exc_info:
            tb = self.formatException(record.exc_info).strip().splitlines()
            last = tb[-1].strip() if tb else ""
            if last:
                msg = f"{msg} | exc={_tidy(_redact(last), 120)}"
        if not self._color:
            return f"{ts} {field} {mod} - {msg}"
        ink = _INK.get(record.levelname, "")
        pad = " " * (_TAG_WIDTH - len(f"[{tag}]"))
        return (
            f"{_DIM}{ts}{_RESET} {ink}[{tag}]{_RESET}{pad} "
            f"{_DIM}{mod}{_RESET}- {msg}"
        )


def setup_logging(level: str, error_path: str = "") -> logging.Logger:
    """Configure the root logger once; return the `vpnmeter` logger.

    Console gets the trimmed one-line style; `error_path` (when given)
    gets a rotated file with full tracebacks (WARNING+).
    """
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
    if error_path:
        try:
            parent = os.path.dirname(error_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            fh = logging.handlers.RotatingFileHandler(
                error_path, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
            )
            fh.setLevel(logging.WARNING)
            fh.setFormatter(_PrettyFormatter(color=False, full=True))
            root.addHandler(fh)
        except OSError as exc:
            logging.getLogger("vpnmeter").warning(
                "event=log-file-error path=%s err=%s", error_path, exc
            )
    # ponytail: no JSON handler; add when log shipping needs it.
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    log = logging.getLogger("vpnmeter")
    if name != (level or "").upper():
        log.warning("invalid LOG_LEVEL=%r, using INFO", level)
    return log
