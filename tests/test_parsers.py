"""Parser tests: pivpn -l / -c and wg show dump (offline, pure functions)."""

from __future__ import annotations

import pytest

from vpnmeter.pivpn import (
    PivpnError,
    _human_to_bytes,
    _parse_pivpn_connected,
    _parse_pivpn_list,
    _parse_wg_dump,
    assert_name,
)


def test_parse_pivpn_list_strips_color_and_underlines():
    txt = (
        "\x1b[1m::: Clients Summary :::\x1b[0m\n"
        "\x1b[4mClient\x1b\x1b[4mPublic key\x1b\x1b[4mCreation date\x1b\n"
        "alice-mobile  6a8x5HdCW6NOerBoAsZdGS3E0M9lvhf79ZcAA2zzA2c=  18 Dec 2024, 01:16, +0330\n"
        "alice-lap1  PlAjUzcMZtuEqV87J/IunDkRXME1erTq3W3JbwiEIGw=  19 Dec 2024, 18:39, +0330\n"
    )
    peers = _parse_pivpn_list(txt)
    assert len(peers) == 2
    assert peers[0].name == "alice-mobile"
    assert peers[0].public_key.startswith("6a8x5")
    assert peers[1].name == "alice-lap1"


def test_parse_pivpn_connected_parses_units():
    txt = (
        "::: Connected Clients List :::\n"
        "Name Remote IP Virtual IP Bytes Received Bytes Sent Last Seen\n"
        "alice-lap1 5.134.163.224:48178 10.164.29.4 2.9GiB 7.3GiB Jul 23 2026 - 16:45:06\n"
        "alice-mobile 5.117.227.138:62433 10.164.29.2 176MiB 845MiB Jul 23 2026 - 16:32:59\n"
        "zeini-mob-1 - 16:42:00\n"  # malformed, should be skipped
    )
    out = _parse_pivpn_connected(txt)
    assert len(out) == 2
    assert out[0].name == "alice-lap1"
    assert out[0].rx_bytes == int(2.9 * 1024**3)
    assert out[0].tx_bytes == int(7.3 * 1024**3)
    assert out[1].rx_bytes == 176 * 1024**2


def test_wg_dump_parses_tab_separated():
    txt = (
        "wg0\tjKMi969SrJOoI7GVbv5x6yc+1fPjW/U2iONoHHGddF4=\t(secret)\t1.2.3.4:51820\t10.164.29.1/32\t0\t0\t0\n"
        "wg0\t6a8x5HdCW6NOerBoAsZdGS3E0M9lvhf79ZcAA2zzA2c=\t(secret)\t5.117.227.138:62433\t10.164.29.2/32\t1700000000\t184549299\t886046469\toff\n"
    )
    rows = _parse_wg_dump(txt)
    # interface line has rx=0/tx=0 but still parses; we want the peer line
    peer = [r for r in rows if r.allowed_ip != "10.164.29.1/32"]
    assert len(peer) == 1
    assert peer[0].public_key.startswith("6a8x5")
    assert peer[0].rx_bytes == 184549299
    assert peer[0].tx_bytes == 886046469


@pytest.mark.parametrize(
    "s,expected",
    [
        ("0B", 0),
        ("176MiB", 176 * 1024**2),
        ("2.9GiB", int(2.9 * 1024**3)),
        ("7.3GiB", int(7.3 * 1024**3)),
        ("1TiB", 1024**4),
        ("512B", 512),
    ],
)
def test_human_to_bytes(s, expected):
    assert _human_to_bytes(s) == expected


@pytest.mark.parametrize(
    "bad",
    ["", "evil; rm -rf /", "name with space", "دلتا", "../etc", "a" * 81, "has/slash"],
)
def test_assert_name_rejects_evil(bad):
    with pytest.raises(PivpnError):
        assert_name(bad)


@pytest.mark.parametrize(
    "ok", ["alice", "alice-lap1", "user_1", "a.b.c", "X" * 15, "moj.rezaei-m-1"]
)
def test_assert_name_accepts_good(ok):
    assert assert_name(ok) == ok
