"""Private by default, public by choice, and per-detail sharing (the Directory's core rules)."""

from tests.conftest import AUTH, bot, person

SAM = {
    "name": "Sam Lee",
    "fields": [
        {"kind": "email", "value": "sam@example.com", "label": "work"},
        {"kind": "phone", "value": "+1 555 0100", "label": "mobile"},
        {"kind": "org", "value": "Acme", "label": "Designer"},
        {"kind": "birthday", "value": "1990-04-02"},
    ],
    "notes": "Met at the conference",
    "tags": ["work"],
}


def test_contacts_start_private_and_only_the_owner_sees_them(client):
    person(client, "alex", "admin")
    kim = person(client, "kim")
    jo = person(client, "jo")
    r = client.post("/api/contacts", json=SAM, headers=kim)
    assert r.status_code == 201, r.text
    sam = r.json()
    assert sam["visibility"] == "private" and sam["mine"]
    assert client.get(f"/api/contacts/{sam['id']}", headers=jo).status_code == 404
    assert all(c["name"] != "Sam Lee" for c in client.get("/api/contacts", headers=jo).json())
    assert client.get("/api/contacts?q=acme", headers=jo).json() == []
    assert (
        client.patch(f"/api/contacts/{sam['id']}", json={"name": "x"}, headers=jo).status_code
        == 404
    )


def test_public_contacts_show_only_public_details(client):
    person(client, "alex", "admin")
    kim = person(client, "kim")
    jo = person(client, "jo")
    sam = client.post("/api/contacts", json=SAM | {"visibility": "public"}, headers=kim).json()
    seen = client.get(f"/api/contacts/{sam['id']}", headers=jo).json()
    kinds = {f["kind"] for f in seen["fields"]}
    assert kinds == {"email", "org"}
    assert seen["notes"] == "" and not seen["can_edit"] and seen["relations"] == []
    assert client.get("/api/contacts?q=0100", headers=jo).json() == []
    assert [c["name"] for c in client.get("/api/directory?q=acme", headers=jo).json()] == [
        "Sam Lee"
    ]
    own = client.get("/api/directory?q=acme", headers=kim).json()[0]
    assert {f["kind"] for f in own["fields"]} == {"email", "org"} and own["notes"] == ""
    r = client.patch(f"/api/contacts/{sam['id']}", json={"name": "x"}, headers=jo)
    assert r.status_code == 403 and "Copy it" in r.json()["detail"]
    fields = [f | {"public": True} if f["kind"] == "phone" else f for f in sam["fields"]]
    client.patch(f"/api/contacts/{sam['id']}", json={"fields": fields}, headers=kim)
    seen = client.get(f"/api/contacts/{sam['id']}", headers=jo).json()
    assert "phone" in {f["kind"] for f in seen["fields"]}
    copy = client.post(f"/api/contacts/{sam['id']}/copy", headers=jo).json()
    assert copy["mine"] and copy["visibility"] == "private"
    assert {f["kind"] for f in copy["fields"]} == {"email", "org", "phone"}


def test_everyone_gets_their_own_public_card(client):
    person(client, "alex", "admin")
    kim = person(client, "kim")
    jo = person(client, "jo")
    me = client.get("/api/system", headers=kim).json()["me"]
    client.get("/api/system", headers=jo)
    card = client.get(f"/api/contacts/{me['card']}", headers=kim).json()
    assert card["you"] and card["visibility"] == "public" and card["member"] == "kim"
    names = {c["name"] for c in client.get("/api/directory", headers=jo).json()}
    assert {"kim", "jo"} <= names
    assert client.delete(f"/api/contacts/{me['card']}", headers=kim).status_code == 400
    client.patch(f"/api/contacts/{me['card']}", json={"name": "Kim Park"}, headers=kim)
    assert client.get("/api/system", headers=kim).json()["me"]["card"] == me["card"]
    client.post("/api/auth/hub/account-deleted", json={}, headers=AUTH)


def test_relationships_merge_and_undo(client):
    kim = person(client, "kim", "admin")
    a = client.post("/api/contacts", json=SAM, headers=kim).json()
    b = client.post(
        "/api/contacts",
        json={
            "name": "Sam",
            "fields": [
                {"kind": "email", "value": "SAM@example.com"},
                {"kind": "phone", "value": "555 0199"},
            ],
        },
        headers=kim,
    ).json()
    boss = client.post("/api/contacts", json={"name": "Pat"}, headers=kim).json()
    made = client.post(
        "/api/relations",
        json={"from_id": boss["id"], "to_id": b["id"], "type": "manages"},
        headers=kim,
    ).json()
    assert client.get("/api/relations", headers=kim).json() == [
        {"id": made["relation_id"], "from_id": boss["id"], "to_id": b["id"], "type": "manages"}
    ]
    again = client.post(
        "/api/relations",
        json={"from_id": boss["id"], "to_id": b["id"], "type": "manages"},
        headers=kim,
    ).json()
    assert again["relation_id"] == made["relation_id"]
    dups = client.get("/api/duplicates", headers=kim).json()
    assert len(dups) == 1 and "sam@example.com" in dups[0]["why"]
    kept = client.post(
        "/api/duplicates/merge", json={"merge": b["id"], "into": a["id"]}, headers=kim
    ).json()
    assert [f["value"] for f in kept["fields"] if f["kind"] == "phone"] == [
        "+1 555 0100",
        "555 0199",
    ]
    assert [r["label"] for r in kept["relations"]] == ["reports to"]
    moved = client.get(f"/api/contacts/{b['id']}", headers=kim).json()
    assert moved["id"] == a["id"] and moved["merged_from"] == b["id"]
    assert client.get("/api/relations", headers=kim).json()[0]["to_id"] == a["id"]
    last = client.get("/api/activity", headers=kim).json()[0]
    assert last["action"] == "merge" and last["id"] == kept["activity_id"]
    assert client.post(f"/api/activity/{last['id']}/undo", headers=kim).status_code == 204
    back = client.get(f"/api/contacts/{b['id']}", headers=kim).json()
    assert "merged_from" not in back
    assert back["name"] == "Sam" and [r["label"] for r in back["relations"]] == ["reports to"]
    assert len(client.get(f"/api/contacts/{a['id']}", headers=kim).json()["fields"]) == 4
    client.post("/api/duplicates/dismiss", json={"a": a["id"], "b": b["id"]}, headers=kim)
    assert client.get("/api/duplicates", headers=kim).json() == []


def test_birthdays_come_round(client):
    kim = person(client, "kim", "admin")
    client.post(
        "/api/contacts",
        json={"name": "Ana", "fields": [{"kind": "birthday", "value": "02-29"}]},
        headers=kim,
    )
    r = client.post(
        "/api/contacts",
        json={"name": "Bad", "fields": [{"kind": "birthday", "value": "soon"}]},
        headers=kim,
    )
    assert r.status_code == 400 and "isn't a date" in r.json()["detail"]
    found = client.get("/api/birthdays?days=366", headers=kim).json()
    assert [b["contact"]["name"] for b in found] == ["Ana"] and found[0]["age"] is None


def test_service_accounts_work_for_their_sponsor_or_read_only_the_directory(client):
    person(client, "alex", "admin")
    kim = person(client, "kim")
    client.post("/api/contacts", json=SAM, headers=kim)
    client.post("/api/contacts", json={"name": "Open Org", "visibility": "public"}, headers=kim)
    helper = bot(client, "Helper", ["contacts:read", "contacts:write"], sponsor="kim")
    names = {c["name"] for c in client.get("/api/contacts?where=mine", headers=helper).json()}
    assert names == {"Sam Lee", "Open Org"}
    made = client.post("/api/contacts", json={"name": "Via bot"}, headers=helper).json()
    assert client.get(f"/api/contacts/{made['id']}", headers=kim).json()["mine"]
    reader = bot(client, "Reader", ["directory:read"])
    assert {c["name"] for c in client.get("/api/directory", headers=reader).json()} >= {"Open Org"}
    assert client.get("/api/contacts", headers=reader).status_code == 403
    assert client.post("/api/contacts", json={"name": "x"}, headers=reader).status_code == 403


def test_deleting_an_account_removes_its_contacts(client):
    person(client, "alex", "admin")
    kim = person(client, "kim")
    client.post("/api/contacts", json=SAM | {"visibility": "public"}, headers=kim)
    assert client.app.state.directory.delete_person("kim")["contacts"] == 1
    assert client.get("/api/directory", headers=AUTH).json() == []
