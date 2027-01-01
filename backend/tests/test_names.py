"""Names in parts, nicknames and previous names, "not a person" removals and "may be you"
duplicates (AMY-253)."""

from app.names import may_be, split
from app.vcard import parse_csv, parse_vcards, to_csv, to_vcard
from tests.conftest import AUTH, Mcp, person


def test_display_name_follows_the_parts_until_written(client):
    alex = person(client, "alex", "admin")
    r = client.post(
        "/api/contacts",
        json={"names": {"given": "Lauren", "middle": "Marie", "family": "Smith"}},
        headers=alex,
    )
    assert r.status_code == 201, r.text
    c = r.json()
    assert c["name"] == "Lauren Marie Smith" and c["name_auto"]
    assert c["names"]["middle"] == "Marie"
    c = client.patch(
        f"/api/contacts/{c['id']}", json={"names": {"family": "Jones"}}, headers=alex
    ).json()
    assert c["name"] == "Lauren Marie Jones" and c["name_auto"]
    c = client.patch(f"/api/contacts/{c['id']}", json={"name": "Laurie"}, headers=alex).json()
    assert c["name"] == "Laurie" and not c["name_auto"]
    c = client.patch(
        f"/api/contacts/{c['id']}", json={"names": {"suffix": "Jr."}}, headers=alex
    ).json()
    assert c["name"] == "Laurie" and c["names"]["suffix"] == "Jr."
    c = client.patch(f"/api/contacts/{c['id']}", json={"name_auto": True}, headers=alex).json()
    assert c["name"] == "Lauren Marie Jones Jr." and c["name_auto"]
    bad = client.post("/api/contacts", json={"names": {"middle": ""}}, headers=alex)
    assert bad.status_code == 400


def test_search_finds_every_name(client):
    alex = person(client, "alex", "admin")
    client.post(
        "/api/contacts",
        json={
            "name": "Lauren Smith",
            "names": {"given": "Lauren", "middle": "Marie", "family": "Smith",
                      "phonetic_given": "LOR-en"},
            "fields": [{"kind": "nickname", "value": "Lolo"},
                       {"kind": "previous_name", "label": "maiden", "value": "Lauren Baker"}],
        },
        headers=alex,
    )  # fmt: skip
    for q in ("marie", "lolo", "baker", "lor-en"):
        found = client.get(f"/api/contacts?q={q}", headers=alex).json()
        assert [c["name"] for c in found] == ["Lauren Smith"], q


def test_vcard_round_trip_keeps_name_parts_nicknames_and_previous_names():
    c = {"id": "x", "name": "Dr. Lauren M. Smith", "notes": "", "tags": [], "photo": "",
         "names": {"prefix": "Dr.", "given": "Lauren", "middle": "M.", "family": "Smith",
                   "suffix": "", "phonetic_given": "LOR-en", "phonetic_middle": "",
                   "phonetic_family": ""},
         "fields": [{"kind": "nickname", "label": "", "value": "Lolo"},
                    {"kind": "previous_name", "label": "maiden", "value": "Baker"},
                    {"kind": "previous_name", "label": "former", "value": "Lauren Ng"}]}  # fmt: skip
    text = to_vcard(c, sync=True)
    assert "N:Smith;Lauren;M.;Dr.;" in text and "NICKNAME:Lolo" in text
    assert "X-MAIDENNAME:Baker" in text and "X-PHONETIC-FIRST-NAME:LOR-en" in text
    back = parse_vcards(text)[0]
    assert back["name"] == "Dr. Lauren M. Smith"
    assert back["names"]["middle"] == "M." and back["names"]["phonetic_given"] == "LOR-en"
    assert {(f["kind"], f["label"], f["value"]) for f in back["fields"]} == {
        ("nickname", "", "Lolo"),
        ("previous_name", "maiden", "Baker"),
        ("previous_name", "former", "Lauren Ng"),
    }
    guessed = to_vcard({"id": "y", "name": "Alex van der Berg", "fields": []})
    assert "N:van der Berg;Alex;;;" in guessed


def test_csv_in_and_out_keeps_name_parts():
    text = (
        "First Name,Middle Name,Last Name,Name Suffix,Nickname,Maiden Name,E-mail 1 - Value\n"
        "Sam,J,Lee,Jr.,Sammy,Park,sam@example.com\n"
    )
    [c] = parse_csv(text)
    assert c["name"] == "Sam J Lee Jr."
    assert c["names"] == {"prefix": "", "given": "Sam", "middle": "J", "family": "Lee",
                          "suffix": "Jr.", "phonetic_given": "", "phonetic_middle": "",
                          "phonetic_family": ""}  # fmt: skip
    kinds = {(f["kind"], f["value"]) for f in c["fields"]}
    assert ("nickname", "Sammy") in kinds and ("previous_name", "Park") in kinds
    shown = c | {"fields": [f | {"id": str(i)} for i, f in enumerate(c["fields"])]}
    again = parse_csv(to_csv([shown]))[0]
    assert again["names"] == c["names"] and again["name"] == c["name"]


def test_imported_and_dav_contacts_keep_their_parts(client):
    alex = person(client, "alex", "admin")
    vcf = "BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Kim Park\r\nN:Park;Kim;Soo;;\r\nEND:VCARD\r\n"
    r = client.post("/api/import", json={"format": "vcard", "text": vcf}, headers=alex)
    assert r.status_code == 200, r.text
    [kim] = [c for c in client.get("/api/contacts", headers=alex).json() if c["name"] != "alex"]
    assert kim["name"] == "Kim Park" and kim["names"]["middle"] == "Soo"
    assert not kim["name_auto"]


def test_not_a_person_removal_is_remembered_and_undone(client):
    alex = person(client, "alex", "admin")
    m3 = client.post("/api/contacts", json={"name": "M3", "tags": ["Brain"]}, headers=alex).json()
    sam = client.post("/api/contacts", json={"name": "Sam"}, headers=alex).json()
    r = client.delete(f"/api/contacts/{m3['id']}?not_person=true", headers=alex)
    assert r.status_code == 204 and r.headers["x-activity-id"]
    client.delete(f"/api/contacts/{sam['id']}", headers=alex)
    gone = client.get(
        f"/api/contacts/removed?ids={m3['id']},{sam['id']},nope", headers=alex
    ).json()["removed"]
    assert gone[m3["id"]]["not_person"] is True and gone[sam["id"]]["not_person"] is False
    assert "nope" not in gone
    activity = client.get("/api/activity", headers=alex).json()
    assert activity[1]["summary"] == "Removed M3: not a person"
    assert (
        client.post(f"/api/activity/{r.headers['x-activity-id']}/undo", headers=alex).status_code
        == 204
    )
    gone = client.get(f"/api/contacts/removed?ids={m3['id']}", headers=alex).json()["removed"]
    assert gone == {}
    assert client.get(f"/api/contacts/{m3['id']}", headers=alex).status_code == 200


def test_guesses_at_your_own_name_are_suggested_as_you(client):
    alex = person(client, "alex", "admin")
    client.get("/api/system", headers=alex)
    guess = client.post(
        "/api/contacts", json={"name": "Alex van der Veen", "tags": ["Brain"]}, headers=alex
    ).json()
    client.post("/api/contacts", json={"name": "Alex Smith"}, headers=alex)
    client.post(
        "/api/contacts",
        json={"name": "Lauren", "fields": [{"kind": "nickname", "value": "Lolo"}]},
        headers=alex,
    )
    client.post("/api/contacts", json={"name": "Lolo"}, headers=alex)
    found = client.get("/api/duplicates", headers=alex).json()
    whys = {(d["a"]["name"], d["b"]["name"], d["why"]) for d in found}
    pairs = {frozenset((d["a"]["name"], d["b"]["name"])): d["why"] for d in found}
    assert pairs[frozenset(("Alex van der Veen", "alex"))] == "may be you", whys
    assert frozenset(("Alex Smith", "alex")) not in pairs
    assert pairs[frozenset(("Lauren", "Lolo"))] == "same name"
    card = next(c for c in client.get("/api/contacts", headers=alex).json() if c["you"])
    merged = client.post(
        "/api/duplicates/merge", json={"merge": guess["id"], "into": card["id"]}, headers=alex
    )
    assert merged.status_code == 200, merged.text
    assert merged.json()["name"] == "alex"


def test_names_helpers():
    assert split("Dr. Alex van der Berg Jr.")["family"] == "van der Berg"
    assert split("Madonna") | {} == split("Madonna") and split("Madonna")["given"] == "Madonna"
    for guess in ("Alexjvan", "Alex J. Van", "Alex van"):
        assert may_be(guess, "alexjvan")
    assert may_be("Alex van der Veen", "alex", "alex", loose=True)
    assert not may_be("Alex van der Veen", "alex", "alex")
    assert not may_be("Alex Smith", "alexjvan")
    assert not may_be("alex", "alex", "alex", loose=True)


def test_amy_can_fill_name_parts_and_merge(client):
    alex = person(client, "alex", "admin")
    mcp = Mcp(client, AUTH)
    text, err = mcp.call("add_contact", name="Kim", names={"given": "Kim", "family": "Park"})
    assert not err, text
    a = client.get("/api/contacts?q=kim", headers=alex).json()[0]
    assert a["names"]["family"] == "Park"
    text, err = mcp.call("read_contact", contact=a["id"])
    assert "family Park" in text
    client.post("/api/contacts", json={"name": "Kimmy P"}, headers=alex)
    text, err = mcp.call("merge_contacts", duplicate="Kimmy P", into=a["id"])
    assert not err and "Merged Kimmy P" in text
    text, err = mcp.call("delete_contact", contact=a["id"], not_person=True)
    assert not err
