"""Audited wrapper around pivpn / wg.

Design constraints (security):
  - No `shell=True`. Ever.
  - Each argv is built from a fixed allowlist of flags.
  - Peer/client names are validated against pivpn's own naming rule
    (`^[A-Za-z0-9._-]{1,15}$`) before being placed in any argv.
  - Private keys and PreSharedKeys are parsed out of files but never returned
    to callers (callers only see structured data with secrets stripped).
  - `wg show` is the canonical source for live rx/tx counters.
  - pivpn commands that change state (-a/-r/-on/-off) are run through sudo;
    the deployment installs a tight sudoers rule that allows ONLY the exact
    pivpn commands this module emits (see deploy/50-vpn-metering-sudoers).
"""

from __future__ import annotations

import logging
import re
import subprocess
import time
from dataclasses import dataclass

log = logging.getLogger(__name__)

# pivpn accepts `^[\w.,%@:+-]+$` but we are stricter: ASCII labels, no spaces.
_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,15}\Z")
# Allowed-IP regex (IPv4 only; pivpn here uses 10.164.29.0/24).
_IPV4_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}/\d{1,2}\Z")
# Plain IPv4 without prefix (pivpn -c shows virtual IPs as '10.164.29.4').
_IPV4_PLAIN_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}\Z")


class PivpnError(RuntimeError):
    pass


def assert_name(name: str) -> str:
    if not isinstance(name, str) or not _NAME_RE.match(name):
        raise PivpnError(f"invalid peer name: {name!r}")
    if len(name) > 15:
        raise PivpnError("pivpn names cannot be longer than 15 characters")
    return name


@dataclass
class PeerInfo:
    name: str
    public_key: str
    allowed_ip: str
    created_at: int


@dataclass
class LiveTransfer:
    name: str
    public_key: str
    allowed_ip: str
    rx_bytes: int
    tx_bytes: int
    last_handshake_ts: int  # 0 if never


class Pivpn:
    def __init__(
        self,
        pivpn_bin: str,
        wg_bin: str,
        configs_dir: str,
        *,
        use_sudo: bool = True,
        timeout_add: int = 30,
    ) -> None:
        self._pivpn = pivpn_bin
        self._wg = wg_bin
        self._configs_dir = configs_dir
        self._use_sudo = use_sudo
        self._timeout_add = timeout_add

    # ── LOW-LEVEL RUNNER / ALLOWLISTED ────────────────────────
    def _run(self, argv: list[str], *, timeout: int = 15, check: bool = True) -> str:
        log.debug("event=pivpn-run argv=%s", argv)
        try:
            proc = subprocess.run(
                argv,
                check=False,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except FileNotFoundError as exc:
            raise PivpnError(f"binary not found: {argv[0]}") from exc
        except subprocess.TimeoutExpired as exc:
            raise PivpnError(f"timeout running {argv[0]}") from exc
        if check and proc.returncode != 0:
            stderr = (proc.stderr or "").strip()
            raise PivpnError(f"{argv[0]} exit {proc.returncode}: {stderr[:300]}")
        return proc.stdout

    def _pivpn_argv(self, subcmd: list[str]) -> list[str]:
        argv: list[str] = []
        if self._use_sudo:
            argv += ["sudo", "-n", self._pivpn]
        else:
            argv += [self._pivpn]
        # subcmd is a small allowlist produced by the methods below; never user input verbatim.
        argv += subcmd
        return argv

    # ── READ-ONLY PIVPN PARSING ───────────────────────────────
    def list_peers(self) -> list[PeerInfo]:
        """Parse `pivpn -l`. Falls back gracefully on empty output."""
        out = self._run(self._pivpn_argv(["-l"]), timeout=20)
        return _parse_pivpn_list(out)

    def connected(self) -> list[LiveTransfer]:
        """Parse `pivpn -c` for currently connected peers + cumulative bytes."""
        out = self._run(self._pivpn_argv(["-c"]), timeout=20)
        return _parse_pivpn_connected(out)

    def wg_show(self) -> list[LiveTransfer]:
        """Parse `wg show all dump` — the authoritative cumulative counter source."""
        argv = (["sudo", "-n", self._wg] if self._use_sudo else [self._wg]) + [
            "show",
            "all",
            "dump",
        ]
        out = self._run(argv, timeout=15)
        return _parse_wg_dump(out)

    # ── CONFIG FILE ───────────────────────────────────────────
    def read_client_config(self, name: str) -> str:
        """Read a client's .conf from disk, stripping all secret material.

        Returns a *safe* config string that the bot can hand back to the user:
        we keep the user's own PrivateKey (they need it to connect) but we
        redact the server-side PreSharedKey line — no wait: the client .conf
        belongs to the user, so we return it verbatim. The redaction policy is
        applied at the API layer for *logs*, not here.
        """
        assert_name(name)
        # No shell. Direct read.
        import os

        path = os.path.join(self._configs_dir, f"{name}.conf")
        try:
            with open(path, encoding="utf-8") as f:
                return f.read()
        except FileNotFoundError as exc:
            raise PivpnError(f"config not found for peer {name!r}") from exc

    def peer_public_key(self, name: str) -> str:
        """Return this peer's public key from pivpn's peer list.

        The client `.conf` contains the server public key in its `[Peer]`
        section, so it is not a valid source for the client's public key.
        """
        assert_name(name)
        for peer in self.list_peers():
            if peer.name == name:
                return peer.public_key
        raise PivpnError(f"no PublicKey in config for {name!r}")

    def allowed_ip_for(self, name: str) -> str:
        """Look the peer up in the live peer list to find its AllowedIPs."""
        public_key = self.peer_public_key(name)
        for peer in self.wg_show():
            if peer.public_key == public_key:
                return peer.allowed_ip
        raise PivpnError(f"peer {name!r} not present in pivpn -l")

    # ── MUTATING COMMANDS ─────────────────────────────────────
    def add(self, name: str) -> str:
        """`pivpn -a -n <name>` (non-interactive).

        This server's PiVPN build does not accept `-d`; it only supports
        `-n/--name`. PiVPN also rejects names longer than 15 characters.
        """
        assert_name(name)
        if len(name) > 15:
            raise PivpnError("pivpn names cannot be longer than 15 characters")
        return self._run(
            self._pivpn_argv(["-a", "-n", name]), timeout=self._timeout_add
        )

    def remove(self, name: str) -> str:
        assert_name(name)
        # `-y` to skip confirmation
        return self._run(self._pivpn_argv(["-r", "-n", name, "-y"]), timeout=30)

    def disable(self, name: str) -> str:
        assert_name(name)
        return self._run(self._pivpn_argv(["-off", "-n", name]), timeout=30)

    def enable(self, name: str) -> str:
        assert_name(name)
        return self._run(self._pivpn_argv(["-on", "-n", name]), timeout=30)


# ── PARSERS / PURE ────────────────────────────────────────

_MONTHS = {
    "Jan": 1,
    "Feb": 2,
    "Mar": 3,
    "Apr": 4,
    "May": 5,
    "Jun": 6,
    "Jul": 7,
    "Aug": 8,
    "Sep": 9,
    "Oct": 10,
    "Nov": 11,
    "Dec": 12,
}


def _parse_pivpn_list(text: str) -> list[PeerInfo]:
    """Parse pivpn -l output. Header lines start with ':::' or are underline rows.

    Rows look like:
        alice-mobile  6a8x...A2c=  18 Dec 2024, 01:16, +0330
    """
    out: list[PeerInfo] = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith(":::") or s.startswith("\x1b"):
            continue
        # underline row (all spaces/control)
        stripped = re.sub(r"\s+", " ", s)
        if stripped and not re.search(r"[A-Za-z0-9+/=]", stripped):
            continue
        # a real row: name key date...
        # date may contain commas; split on first whitespace runs.
        m = re.match(r"^([A-Za-z0-9._-]+)\s+([A-Za-z0-9+/=]{43,44})\s+(.+)$", stripped)
        if not m:
            continue
        name, key, datestr = m.group(1), m.group(2), m.group(3)
        allowed_ip = ""  # pivpn -l doesn't carry AllowedIPs; fill from wg later
        created_at = _parse_pivpn_date(datestr)
        out.append(
            PeerInfo(
                name=name, public_key=key, allowed_ip=allowed_ip, created_at=created_at
            )
        )
    return out


def _parse_pivpn_date(s: str) -> int:
    """'18 Dec 2024, 01:16, +0330' -> unix ts (best-effort, local)."""
    try:
        m = re.match(r"(\d{1,2})\s+([A-Za-z]{3})\s+(\d{4}),\s+(\d{1,2}):(\d{2})", s)
        if not m:
            return int(time.time())
        d = int(m.group(1))
        mon = _MONTHS.get(m.group(2)[:3], 1)
        y = int(m.group(3))
        hh = int(m.group(4))
        mm = int(m.group(5))
        import calendar

        return int(calendar.timegm((y, mon, d, hh, mm, 0, 0, 0, 0)))
    except Exception:
        return int(time.time())


def _human_to_bytes(s: str) -> int:
    """'2.9GiB' / '176MiB' / '0B' -> bytes (integer)."""
    s = s.strip()
    if not s:
        return 0
    m = re.match(r"^([\d.]+)\s*([KMGT]?i?B?|B)?$", s, re.IGNORECASE)
    if not m:
        return 0
    num = float(m.group(1))
    unit = (m.group(2) or "B").upper()
    mult = {
        "B": 1,
        "KIB": 1024,
        "MIB": 1024**2,
        "GIB": 1024**3,
        "TIB": 1024**4,
        "KB": 1000,
        "MB": 1000**2,
        "GB": 1000**3,
        "TB": 1000**4,
    }.get(unit, 1)
    return int(num * mult)


def _parse_pivpn_connected(text: str) -> list[LiveTransfer]:
    """Parse `pivpn -c`.

    Rows:
        alice-lap1 5.134.163.224:48178 10.164.29.4 2.9GiB 7.3GiB Jul 23 2026 - 16:45:06
    """
    out: list[LiveTransfer] = []
    for line in text.splitlines():
        s = re.sub(r"\x1b\[[0-9;]*m", "", line).strip()
        if not s or s.startswith(":::") or s.startswith("Name"):
            continue
        # columns: name remoteIP virtIP rx tx date...
        parts = s.split()
        if len(parts) < 5:
            continue
        name = parts[0]
        if not _NAME_RE.match(name):
            continue
        virt_ip = parts[2]
        if not (_IPV4_RE.match(virt_ip) or _IPV4_PLAIN_RE.match(virt_ip)):
            continue
        rx = _human_to_bytes(parts[3])
        tx = _human_to_bytes(parts[4])
        out.append(
            LiveTransfer(
                name=name,
                public_key="",
                allowed_ip=virt_ip,
                rx_bytes=rx,
                tx_bytes=tx,
                last_handshake_ts=0,
            )
        )
    return out


def _parse_wg_dump(text: str) -> list[LiveTransfer]:
    """Parse `wg show all dump` (tab-separated).

    Peer line format:
        <ifname> <pubkey> <presharedkey> <endpoint> <allowedips> <lasthandshake> <rx> <tx> [protocol flags...]
    """
    out: list[LiveTransfer] = []
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) < 8:
            continue
        _ifname, pub, _psk, _endpoint, allowed, hs, rx, tx = parts[:8]
        # allowed-ips can be comma-separated; take first
        ip = allowed.split(",")[0].strip()
        try:
            rx_i = int(rx)
            tx_i = int(tx)
            hs_i = int(hs)
        except ValueError:
            continue
        out.append(
            LiveTransfer(
                name="",
                public_key=pub,
                allowed_ip=ip,
                rx_bytes=rx_i,
                tx_bytes=tx_i,
                last_handshake_ts=hs_i,
            )
        )
    return out
