from conftest import auth_header, business_id, client, join_business, random_phone, register_user
from test_audit import _add
from test_cheques import create_cheque


def audit_url(bid):
    return f"/businesses/{bid}/audit"


def test_newest_entries_come_first(drawer, payee):
    bid = business_id(drawer)
    create_cheque(drawer, payee["phone"])

    res = client.get(audit_url(bid), headers=auth_header(drawer))
    assert res.status_code == 200
    items = res.json()["items"]
    assert [i["action"] for i in items] == ["cheque.create", "business.create_personal"]
    assert items[0]["seq"] > items[1]["seq"]
    assert items[0]["actor_id"] == drawer["user_id"]


def test_filter_by_entity_returns_one_cheques_history(drawer, payee):
    bid = business_id(drawer)
    first = create_cheque(drawer, payee["phone"]).json()
    create_cheque(drawer, payee["phone"])
    client.post(f"/cheques/{first['id']}/cancel", json={}, headers=auth_header(drawer))

    res = client.get(audit_url(bid), params={"entity_type": "cheque", "entity_id": first["id"]},
                     headers=auth_header(drawer))
    items = res.json()["items"]
    assert [i["action"] for i in items] == ["cheque.cancelled", "cheque.create"]
    assert all(i["entity_id"] == first["id"] for i in items)


def test_action_prefix_filter(drawer, payee):
    bid = business_id(drawer)
    create_cheque(drawer, payee["phone"])

    res = client.get(audit_url(bid), params={"action": "cheque."}, headers=auth_header(drawer))
    items = res.json()["items"]
    assert items and all(i["action"].startswith("cheque.") for i in items)

    exact = client.get(audit_url(bid), params={"action": "business.create_personal"},
                       headers=auth_header(drawer)).json()["items"]
    assert len(exact) == 1


def test_pagination_walks_every_entry_once(drawer, db_session):
    bid = business_id(drawer)
    for n in range(1, 6):
        _add(db_session, bid, drawer, n)

    seen, cursor = [], None
    for _ in range(10):  # guard against an endless loop
        params = {"limit": 2}
        if cursor:
            params["before_seq"] = cursor
        page = client.get(audit_url(bid), params=params, headers=auth_header(drawer)).json()
        seen.extend(i["seq"] for i in page["items"])
        cursor = page["next_before_seq"]
        if cursor is None:
            break

    assert seen == sorted(seen, reverse=True)
    assert len(seen) == len(set(seen)) == 6  # 5 added here + the personal-business entry


def test_filter_by_actor_and_time_window(drawer, db_session):
    bid = business_id(drawer)
    _add(db_session, bid, drawer, 1)

    mine = client.get(audit_url(bid), params={"actor_id": drawer["user_id"]},
                      headers=auth_header(drawer)).json()["items"]
    assert len(mine) >= 2

    future = client.get(audit_url(bid), params={"since": "2999-01-01T00:00:00Z"},
                        headers=auth_header(drawer)).json()["items"]
    assert future == []


def test_permissions(drawer):
    bid = business_id(drawer)
    accountant = join_business(drawer, "accountant")
    staff = join_business(drawer, "staff")
    stranger = register_user(random_phone())

    assert client.get(audit_url(bid), headers=auth_header(accountant)).status_code == 200
    assert client.get(audit_url(bid), headers=auth_header(staff)).status_code == 403
    assert client.get(audit_url(bid), headers=auth_header(stranger)).status_code == 404


def test_network_details_are_for_owners_only(drawer, payee):
    bid = business_id(drawer)
    accountant = join_business(drawer, "accountant")
    create_cheque(drawer, payee["phone"])

    as_owner = client.get(audit_url(bid), params={"action": "cheque.create"},
                          headers=auth_header(drawer)).json()["items"][0]
    as_accountant = client.get(audit_url(bid), params={"action": "cheque.create"},
                               headers=auth_header(accountant)).json()["items"][0]
    assert as_owner["ip"] is not None
    assert as_accountant["ip"] is None and as_accountant["device"] is None


def test_no_phone_numbers_in_the_response(drawer, payee):
    bid = business_id(drawer)
    create_cheque(drawer, payee["phone"])
    body = client.get(audit_url(bid), headers=auth_header(drawer)).text
    assert drawer["phone"] not in body
    assert payee["phone"] not in body


def test_limit_is_validated(drawer):
    bid = business_id(drawer)
    assert client.get(audit_url(bid), params={"limit": 0}, headers=auth_header(drawer)).status_code == 422
    assert client.get(audit_url(bid), params={"limit": 500}, headers=auth_header(drawer)).status_code == 422