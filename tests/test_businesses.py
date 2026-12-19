from conftest import client, auth_header, random_phone, register_user

GSTIN = "27AAPFU0939F1ZV"


def _create(user, **over):
    body = {"legal_name": "Test Traders", "city": "Surat", "pincode": "395003"} | over
    return client.post("/businesses", json=body, headers=auth_header(user))


def test_new_user_gets_a_personal_business_as_owner():
    user = register_user(random_phone())
    res = client.get("/businesses/me", headers=auth_header(user))
    assert res.status_code == 200
    items = res.json()
    assert len(items) == 1
    assert items[0]["role"] == "owner"


def test_create_business_derives_pan_from_gstin():
    user = register_user(random_phone())
    res = _create(user, gstin=GSTIN)
    assert res.status_code == 201
    assert res.json()["pan"] == "AAPFU0939F"
    assert len(client.get("/businesses/me", headers=auth_header(user)).json()) == 2


def test_invalid_gstin_rejected():
    user = register_user(random_phone())
    assert _create(user, gstin="27AAPFU0939F1ZX").status_code == 422


def test_pan_must_match_gstin():
    user = register_user(random_phone())
    assert _create(user, gstin=GSTIN, pan="ABCDE1234F").status_code == 422


def test_bad_pincode_rejected():
    user = register_user(random_phone())
    assert _create(user, pincode="12").status_code == 422


def test_duplicate_gstin_returns_409():
    first = register_user(random_phone())
    second = register_user(random_phone())
    assert _create(first, gstin=GSTIN).status_code == 201
    assert _create(second, gstin=GSTIN).status_code == 409


def test_owner_can_update_business():
    user = register_user(random_phone())
    business = _create(user).json()
    res = client.patch(f"/businesses/{business['id']}",
                       json={"trade_name": "TT", "default_terms_days": 45},
                       headers=auth_header(user))
    assert res.status_code == 200
    assert res.json()["default_terms_days"] == 45
    assert res.json()["trade_name"] == "TT"


def test_other_users_cannot_see_or_edit_a_business():
    owner = register_user(random_phone())
    stranger = register_user(random_phone())
    business = _create(owner).json()

    assert client.get(f"/businesses/{business['id']}", headers=auth_header(stranger)).status_code == 404
    res = client.patch(f"/businesses/{business['id']}", json={"trade_name": "X"},
                       headers=auth_header(stranger))
    assert res.status_code == 404


def test_my_list_only_contains_my_businesses():
    mine = register_user(random_phone())
    theirs = register_user(random_phone())
    _create(theirs, legal_name="Their Company")
    names = [b["legal_name"] for b in client.get("/businesses/me", headers=auth_header(mine)).json()]
    assert "Their Company" not in namess