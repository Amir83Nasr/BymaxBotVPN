"""Test doubles for offline testing."""

from __future__ import annotations

import time

from vpnmeter.pivpn import LiveTransfer, PeerInfo


class FakePivpn:
    """In-memory replacement for the audited Pivpn wrapper."""

    def __init__(self) -> None:
        self.peers: dict[str, PeerInfo] = {}
        self.live: dict[str, LiveTransfer] = {}  # pubkey -> live
        self.configs: dict[str, str] = {}
        self.disabled: set[str] = set()
        self.add_calls: list[str] = []
        self.remove_calls: list[str] = []
        self.disable_calls: list[str] = []
        self.enable_calls: list[str] = []

    # helpers for tests
    def add_test_peer(self, name: str, pubkey: str, ip: str, cfg: str = "") -> None:
        self.peers[name] = PeerInfo(
            name=name, public_key=pubkey, allowed_ip=ip, created_at=int(time.time())
        )
        self.live[pubkey] = LiveTransfer(
            name=name,
            public_key=pubkey,
            allowed_ip=ip,
            rx_bytes=0,
            tx_bytes=0,
            last_handshake_ts=0,
        )
        if cfg:
            self.configs[name] = cfg

    # API surface used by the codebase
    def list_peers(self):
        return list(self.peers.values())

    def wg_show(self):
        return list(self.live.values())

    def connected(self):
        return [lt for lt in self.live.values() if lt.last_handshake_ts > 0]

    def read_client_config(self, name):
        return self.configs.get(name, "")

    def peer_public_key(self, name):
        return self.peers[name].public_key

    def allowed_ip_for(self, name):
        return self.peers[name].allowed_ip

    def add(self, name):
        self.add_calls.append(name)
        ip = "10.164.29.99"
        self.add_test_peer(name, f"PUBKEY-{name}", ip)
        self.configs[name] = f"[Interface]\nAddress = {ip}/32\n"
        return "ok"

    def remove(self, name):
        self.remove_calls.append(name)
        self.peers.pop(name, None)
        return "ok"

    def disable(self, name):
        self.disable_calls.append(name)
        self.disabled.add(name)
        return "ok"

    def enable(self, name):
        self.enable_calls.append(name)
        self.disabled.discard(name)
        return "ok"

    # let tests simulate traffic: set cumulative rx/tx for a peer's pubkey
    def set_counters(self, name: str, rx: int, tx: int) -> None:
        lt = self.live[self.peers[name].public_key]
        self.live[self.peers[name].public_key] = LiveTransfer(
            name=lt.name,
            public_key=lt.public_key,
            allowed_ip=lt.allowed_ip,
            rx_bytes=rx,
            tx_bytes=tx,
            last_handshake_ts=int(time.time()),
        )
