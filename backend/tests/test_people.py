"""Members' cards as the suite's people: names and faces for usernames, and contacts linked to a
member's card (AMY-196, AMY-197)."""

import base64
import io

from PIL import Image

from tests.conftest import AUTH, Mcp, bot, person


def photo() -> str:
    out = io.BytesIO()
    Image.new("RGB", (400, 300), (200, 40, 40)).save(out, "PNG")
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()


def card(client, headers) -> str:
    return client.get("/api/system", headers=headers).json()["me"]["card"]


def test_people_gives_names_and_small_photos_for_usernames(client):
    person(client, "alex", "admin")
    kim = person(client, "kim")
    jo = person(client, "jo")
    kim_card = card(client, kim)
    card(client, jo)
    r = client.patch(
        f"/api/contacts/{kim_card}",
        json={"name": "Kim Park", "photo": photo(),
              "fields": [{"kind": "org", "value": "Acme", "label": "Designer", "public": True}]},
        headers=kim,
    )  # fmt: skip
    assert r.status_code == 200, r.text
    got = client.get("/api/people?u=kim,jo&u=nobody", headers=AUTH).json()["people"]
    assert set(got) == {"kim", "jo"}
    assert got["kim"]["name"] == "Kim Park" and got["kim"]["card"] == kim_card
    assert got["kim"]["title"] == "Designer · Acme"
    assert got["kim"]["photo"].startswith("data:image/jpeg;base64,")
    assert len(got["kim"]["photo"]) < 20_000
    assert got["jo"]["photo"] == ""


def test_a_private_own_card_is_hidden_from_others_but_not_from_yourself(client):
    person(client, "alex", "admin")
    kim = person(client, "kim")
    jo = person(client, "jo")
    kim_card = card(client, kim)
    client.patch(f"/api/contacts/{kim_card}", json={"visibility": "private"}, headers=kim)
    assert client.get("/api/people?u=kim", headers=jo).json()["people"] == {}
    assert "kim" in client.get("/api/people?u=kim", headers=kim).json()["people"]


def test_a_directory_reader_bot_may_look_people_up(client):
    person(client, "alex", "admin")
    kim = person(client, "kim")
    card(client, kim)
    reader = bot(client, "tasks-app", ["directory:read"])
    r = client.get("/api/people?u=kim", headers=reader)
    assert r.status_code == 200 and "kim" in r.json()["people"]
    assert client.get("/api/contacts", headers=reader).status_code in (200, 403)


def test_linking_a_contact_to_a_members_card_shows_their_details_current(client):
    person(client, "alex", "admin")
    kim = person(client, "kim")
    jo = person(client, "jo")
    kim_card = card(client, kim)
    client.patch(
        f"/api/contacts/{kim_card}",
        json={"name": "Kim Park", "fields": [
            {"kind": "email", "value": "kim@acme.test", "public": True},
            {"kind": "phone", "value": "+1 555 0101", "public": False}]},
        headers=kim,
    )  # fmt: skip
    mine = client.post(
        "/api/contacts",
        json={"name": "Kimmy", "fields": [{"kind": "email", "value": "KIM@acme.test"},
                                          {"kind": "birthday", "value": "1991-02-03"}]},
        headers=jo,
    ).json()  # fmt: skip
    match = client.get(f"/api/contacts/{mine['id']}", headers=jo).json()["member_match"]
    assert match["username"] == "kim" and "kim@acme.test" in match["why"]
    assert [m["contact"]["id"] for m in client.get("/api/member-matches", headers=jo).json()] == [
        mine["id"]
    ]

    r = client.post(f"/api/contacts/{mine['id']}/link", json={"username": "kim"}, headers=jo)
    assert r.status_code == 200, r.text
    linked = r.json()
    assert linked["linked"]["username"] == "kim" and linked["member_match"] is None
    assert not any(f.get("from_card") and f["kind"] == "phone" for f in linked["fields"])

    client.patch(
        f"/api/contacts/{kim_card}",
        json={"fields": [{"kind": "email", "value": "kim@acme.test", "public": True},
                         {"kind": "link", "value": "https://kim.test", "public": True}]},
        headers=kim,
    )  # fmt: skip
    now = client.get(f"/api/contacts/{mine['id']}", headers=jo).json()
    from_card = [f["value"] for f in now["fields"] if f.get("from_card")]
    assert from_card == ["https://kim.test"]
    assert client.get("/api/member-matches", headers=jo).json() == []

    undo = client.get("/api/activity", headers=jo).json()[0]
    assert undo["action"] == "link"
    client.post(f"/api/activity/{undo['id']}/undo", headers=jo)
    assert client.get(f"/api/contacts/{mine['id']}", headers=jo).json()["linked"] is None


def test_a_card_cannot_be_linked_and_unknown_members_are_refused(client):
    person(client, "alex", "admin")
    kim = person(client, "kim")
    jo = person(client, "jo")
    kim_card = card(client, kim)
    mine = client.post("/api/contacts", json={"name": "Someone"}, headers=jo).json()
    r = client.post(f"/api/contacts/{mine['id']}/link", json={"username": "nobody"}, headers=jo)
    assert r.status_code == 404
    r = client.post(f"/api/contacts/{kim_card}/link", json={"username": "jo"}, headers=kim)
    assert r.status_code == 400


def test_amy_can_look_members_up_and_link_contacts(client):
    person(client, "alex", "admin")
    kim = person(client, "kim")
    jo = person(client, "jo")
    kim_card = card(client, kim)
    client.patch(f"/api/contacts/{kim_card}", json={"name": "Kim Park"}, headers=kim)
    client.post("/api/contacts", json={"name": "Kim from work"}, headers=jo)
    amy = Mcp(client, jo)
    text, err = amy.call("who_is", usernames="@kim, ghost")
    assert not err and "@kim: Kim Park" in text and "@ghost: no card" in text
    text, err = amy.call("link_contact", contact="Kim from work", username="kim")
    assert not err and "Linked Kim from work" in text


def test_apps_asking_with_the_key_get_only_public_cards(client):
    alex = person(client, "alex", "admin")
    own = card(client, alex)
    client.patch(f"/api/contacts/{own}", json={"visibility": "private"}, headers=alex)
    assert "alex" in client.get("/api/people?u=alex", headers=AUTH).json()["people"]
    assert client.get("/api/people?u=alex&public=1", headers=AUTH).json()["people"] == {}


def test_a_wrong_member_match_can_be_dismissed(client):
    person(client, "alex", "admin")
    kim = person(client, "kim")
    jo = person(client, "jo")
    kim_card = card(client, kim)
    client.patch(f"/api/contacts/{kim_card}", json={"name": "Kim Park"}, headers=kim)
    other = client.post("/api/contacts", json={"name": "Kim Park"}, headers=jo).json()
    assert len(client.get("/api/member-matches", headers=jo).json()) == 1
    r = client.post("/api/duplicates/dismiss", json={"a": other["id"], "b": kim_card}, headers=jo)
    assert r.status_code == 204
    assert client.get("/api/member-matches", headers=jo).json() == []


def test_the_key_can_work_as_one_person_and_add_details(client):
    person(client, "alex", "admin")
    kim = person(client, "kim")
    mine = client.post("/api/contacts", json={"name": "Sam"}, headers=kim).json()
    as_kim = AUTH | {"X-Amy-As": "kim"}
    assert [c["id"] for c in client.get("/api/contacts?where=mine", headers=as_kim).json()] == [
        mine["id"]
    ]
    assert client.get("/api/contacts?where=mine", headers=AUTH).json() == []
    r = client.post(
        f"/api/contacts/{mine['id']}/fields",
        json={"fields": [{"kind": "email", "value": "sam@x.test"}]},
        headers=as_kim,
    )
    assert r.status_code == 200 and r.json()["fields"][0]["value"] == "sam@x.test"
    assert client.get("/api/contacts", headers=AUTH | {"X-Amy-As": "no spaces"}).status_code == 400
