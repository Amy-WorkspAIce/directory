"""Directory in the suite's one inbox: birthdays today and duplicates to review (AMY-261)."""

import asyncio
import datetime as dt

from tests.conftest import person


def test_birthdays_and_duplicates_in_the_inbox(client):
    person(client, "alex", "admin")
    kim, jo = person(client, "kim"), person(client, "jo")
    today = dt.date(2027, 3, 4)
    client.post("/api/contacts", json={"name": "Ana", "fields": [{"kind": "birthday",
                "value": "1990-03-04"}]}, headers=kim)  # fmt: skip
    a = client.post("/api/contacts", json={"name": "Sam Lee"}, headers=kim).json()
    b = client.post("/api/contacts", json={"name": "Sam Lee"}, headers=kim).json()
    inbox = client.app.state.inbox
    assert asyncio.run(inbox.scan(today)) == 2
    assert asyncio.run(inbox.scan(today)) == 0
    box = client.get("/api/inbox", headers=kim).json()
    kinds = {n["kind"]: n for n in box["notices"]}
    assert box["app"] == "directory" and set(kinds) == {"birthday", "duplicate"}
    assert (
        kinds["birthday"]["title"] == "Ana's birthday" and "Turns 37" in kinds["birthday"]["body"]
    )
    dup = kinds["duplicate"]
    assert dup["importance"] == "low" and dup["actions"][0]["id"] == "not_same"
    assert client.get("/api/inbox", headers=jo).json()["notices"] == []
    r = client.post(f"/api/inbox/{dup['id']}/act", json={"action": "not_same"}, headers=kim)
    assert r.status_code == 200
    assert client.get("/api/duplicates", headers=kim).json() == []
    c = client.post("/api/contacts", json={"name": "Bo Ray"}, headers=kim).json()
    client.post("/api/contacts", json={"name": "Bo Ray"}, headers=kim)
    asyncio.run(inbox.scan(today))
    pair = next(n for n in client.get("/api/inbox", headers=kim).json()["notices"]
                if n["kind"] == "duplicate")  # fmt: skip
    assert "Bo Ray" in pair["title"]
    other = next(x for x in client.get("/api/duplicates", headers=kim).json())
    client.post("/api/duplicates/dismiss", json={"a": other["a"]["id"], "b": other["b"]["id"]},
                headers=kim)  # fmt: skip
    asyncio.run(inbox.scan(today))
    left = [n["kind"] for n in client.get("/api/inbox", headers=kim).json()["notices"]]
    assert left == ["birthday"]
    assert a["id"] and b["id"] and c["id"]
