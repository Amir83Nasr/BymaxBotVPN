from vpnmeter.owners import normalize_owner_id, owner_id_for_peer


def test_account_id_is_peer_name_one_to_one():
    assert owner_id_for_peer("a.ayyouman-m1") == "a.ayyouman-m1"
    assert owner_id_for_peer("a.ayyouman-m2") == "a.ayyouman-m2"
    assert owner_id_for_peer("alice-lap1") == "alice-lap1"
    assert normalize_owner_id("alice-lap1") == "alice-lap1"
