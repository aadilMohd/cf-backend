from datetime import date, timedelta

from conftest import (
    client, auth_header, random_phone, register_user,
    business_id, second_business, join_business,
)


def hdr(user, business=None):
    headers = auth_header(user)
    if business:
        headers["X-Business-Id"] = business
    return headers


def new_cheque(user, payee_phone, business=None):
    body = {
        "payee_phone": payee_phone,
        "amount_paise": 150000,
        "memo": "test",
        "due_date": (date.today() + timedelta(days=14)).isoformat(),
    }
    return client.post("/cheques", json=body, headers=hdr(user, business))


def test_unrelated_business_cannot_see_a_cheque(drawer, payee):
    cheque = new_cheque(drawer, payee["phone"]).json()
    stranger = register_user(random_phone())

    assert client.get(f"/cheques/{cheque['id']}", headers=hdr(stranger)).status_code == 404
    assert client.get("/cheques", params={"role": "issued"}, headers=hdr(stranger)).json() == []
    assert client.get("/cheques", params={"role": "received"}, headers=hdr(stranger)).json() == []


def test_two_businesses_require_the_header(drawer):
    second_business(drawer)
    res = client.get("/cheques", params={"role": "issued"}, headers=hdr(drawer))
    assert res.status_code == 400


def test_header_selects_the_active_business(drawer, payee):
    b1 = business_id(drawer)
    b2 = second_business(drawer)
    assert new_cheque(drawer, payee["phone"], business=b1).status_code == 200

    in_b1 = client.get("/cheques", params={"role": "issued"}, headers=hdr(drawer, b1)).json()
    in_b2 = client.get("/cheques", params={"role": "issued"}, headers=hdr(drawer, b2)).json()
    assert len(in_b1) == 1
    assert in_b2 == []


def test_header_for_a_business_you_are_not_in_is_404(drawer, payee):
    foreign = business_id(payee)
    res = client.get("/cheques", params={"role": "issued"}, headers=hdr(drawer, foreign))
    assert res.status_code == 404


def test_staff_can_view_but_not_create(drawer, payee):
    staff = join_business(drawer, "staff")
    staff_business = business_id(drawer)  # the owner's business, where the staff member works
    # joining gives the staff member two businesses, so they must pick one
    assert new_cheque(staff, payee["phone"], business=staff_business).status_code == 403
    listing = client.get("/cheques", params={"role": "issued"}, headers=hdr(staff, staff_business))
    assert listing.status_code == 200


def test_accountant_can_prepare_but_not_sign(drawer, payee):
    accountant = join_business(drawer, "accountant")
    bid = business_id(drawer)

    created = new_cheque(accountant, payee["phone"], business=bid)
    assert created.status_code == 200
    cheque_id = created.json()["id"]

    res = client.post(f"/cheques/{cheque_id}/sign", json={"signature_hex": "00"},
                      headers=hdr(accountant, bid))
    assert res.status_code == 403


def test_payee_business_members_see_the_received_cheque(drawer, payee):
    cheque = new_cheque(drawer, payee["phone"]).json()
    payee_member = join_business(payee, "accountant")
    payee_bid = business_id(payee)
    outsider = register_user(random_phone())

    seen = client.get("/cheques", params={"role": "received"}, headers=hdr(payee_member, payee_bid)).json()
    assert [c["id"] for c in seen] == [cheque["id"]]
    assert client.get("/cheques", params={"role": "received"}, headers=hdr(outsider)).json() == []


def test_signing_under_the_wrong_business_is_404(drawer, payee):
    b1 = business_id(drawer)
    b2 = second_business(drawer)
    cheque = new_cheque(drawer, payee["phone"], business=b1).json()

    res = client.post(f"/cheques/{cheque['id']}/sign", json={"signature_hex": "00"},
                      headers=hdr(drawer, b2))
    assert res.status_code == 404


def test_new_cheque_records_both_businesses(drawer, payee):
    cheque = new_cheque(drawer, payee["phone"]).json()
    assert cheque["drawer_business_id"] == business_id(drawer)
    assert cheque["payee_business_id"] == business_id(payee)