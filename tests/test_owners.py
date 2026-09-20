from vpnmeter.owners import owner_id_for_peer


def test_owner_id_groups_multiple_device_profiles():
    assert owner_id_for_peer("a.ayyouman-m1") == "a.ayyouman"
    assert owner_id_for_peer("a.ayyouman-m2") == "a.ayyouman"
    assert owner_id_for_peer("a.radmard-mob-1") == "a.radmard"
    assert owner_id_for_peer("a.radmard-mob-2") == "a.radmard"
    assert owner_id_for_peer("alice-lap1") == "alice"
    assert owner_id_for_peer("alice-tab-1") == "alice"


def test_owner_id_normalizes_separators():
    assert owner_id_for_peer("moj-rezaei-m-2") == "moj.rezaei"
    assert owner_id_for_peer("moj.rezaei-m-1") == "moj.rezaei"


def test_owner_id_aliases():
    assert owner_id_for_peer("alice-lap1") == "alice"
    assert owner_id_for_peer("alice-tab-1") == "alice"
    assert owner_id_for_peer("alice-pc-1") == "alice"
