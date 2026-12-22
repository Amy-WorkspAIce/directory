"""vCard and CSV in, vCard out, and importing adds to matching contacts instead of duplicating."""

from app.vcard import parse_csv, parse_vcards, to_vcard
from tests.conftest import person

VCF = (
    "BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Sam Lee\r\nN:Lee;Sam;;;\r\nORG:Acme\\, Inc.;Design\r\n"
    "TITLE:Designer\r\nEMAIL;TYPE=INTERNET,WORK:sam@example.com\r\nTEL;TYPE=CELL:+1 555 0100\r\n"
    "ADR;TYPE=HOME:;;1 Main St;Springfield;;12345;USA\r\nBDAY:19900402\r\n"
    "NOTE:Likes tea\\nand cake\r\nCATEGORIES:work,friends\r\nURL:https://example.com/sa\r\n"
    " m\r\nEND:VCARD\r\n"
    "BEGIN:VCARD\r\nVERSION:2.1\r\nN:Park;Kim\r\nTEL;HOME;VOICE:555-0111\r\n"
    "NOTE;ENCODING=QUOTED-PRINTABLE;CHARSET=UTF-8:Caf=C3=A9 owner\r\nBDAY:--0712\r\nEND:VCARD\r\n"
)


def test_parse_vcards():
    sam, kim = parse_vcards(VCF)
    assert sam["name"] == "Sam Lee" and sam["tags"] == ["work", "friends"]
    assert {"kind": "org", "label": "Designer", "value": "Acme, Inc., Design"} in sam["fields"]
    assert {"kind": "email", "label": "work", "value": "sam@example.com"} in sam["fields"]
    assert {"kind": "phone", "label": "mobile", "value": "+1 555 0100"} in sam["fields"]
    assert {"kind": "link", "label": "", "value": "https://example.com/sam"} in sam["fields"]
    assert sam["notes"] == "Likes tea\nand cake"
    assert kim["name"] == "Kim Park" and kim["notes"] == "Café owner"
    assert {"kind": "phone", "label": "home", "value": "555-0111"} in kim["fields"]


def test_vcard_round_trip():
    c = {"id": "x1", "name": "Ana María Ruiz", "notes": "a;b,c", "tags": ["vip"], "photo": "",
         "fields": [{"kind": "email", "label": "home", "value": "ana@example.com"},
                    {"kind": "org", "label": "CTO", "value": "Ruiz; Co"},
                    {"kind": "birthday", "label": "", "value": "--03-01"}]}  # fmt: skip
    text = to_vcard(c)
    assert all(len(line.encode()) <= 75 for line in text.split("\r\n"))
    back = parse_vcards(text)[0]
    assert back["name"] == "Ana María Ruiz" and back["notes"] == "a;b,c" and back["tags"] == ["vip"]
    assert {"kind": "org", "label": "CTO", "value": "Ruiz; Co"} in back["fields"]


def test_parse_google_and_outlook_csv():
    google = (
        "Name,Given Name,Family Name,E-mail 1 - Type,E-mail 1 - Value,Phone 1 - Type,Phone 1 - Value,"
        "Organization 1 - Name,Organization 1 - Title,Group Membership\n"
        "Sam Lee,Sam,Lee,* Work,sam@example.com ::: sam@home.example,Mobile,555 0100,Acme,Designer,"
        "* myContacts ::: Friends\n"
    )
    (sam,) = parse_csv(google)
    assert sam["name"] == "Sam Lee" and sam["tags"] == ["Friends"]
    emails = [f for f in sam["fields"] if f["kind"] == "email"]
    assert [e["value"] for e in emails] == ["sam@example.com", "sam@home.example"]
    assert emails[0]["label"] == "work"
    outlook = "First Name,Last Name,Company,Business Phone,Business Street,Business City\nKim,Park,Café,555 0111,1 Main St,Springfield\n"
    (kim,) = parse_csv(outlook)
    assert kim["name"] == "Kim Park"
    assert {"kind": "phone", "label": "work", "value": "555 0111"} in kim["fields"]
    assert {"kind": "address", "label": "work", "value": "1 Main St, Springfield"} in kim["fields"]


def test_import_adds_to_matching_contacts_and_undoes_in_one_step(client):
    kim = person(client, "kim", "admin")
    client.post(
        "/api/contacts",
        json={"name": "Someone", "fields": [{"kind": "email", "value": "sam@example.com"}]},
        headers=kim,
    )
    r = client.post("/api/import", json={"format": "vcard", "text": VCF}, headers=kim)
    assert r.status_code == 200, r.text
    assert r.json() == {"created": 1, "updated": 1, "problems": []}
    again = client.post("/api/import", json={"format": "vcard", "text": VCF}, headers=kim).json()
    assert again == {"created": 0, "updated": 0, "problems": []}
    mine = {c["name"]: c for c in client.get("/api/contacts?where=mine", headers=kim).json()}
    assert set(mine) == {"Someone", "Kim Park"}
    assert len(mine["Someone"]["fields"]) == 6
    step = client.get("/api/activity", headers=kim).json()[0]
    client.post(f"/api/activity/{step['id']}/undo", headers=kim)
    mine = {c["name"]: c for c in client.get("/api/contacts?where=mine", headers=kim).json()}
    assert set(mine) == {"Someone"} and len(mine["Someone"]["fields"]) == 1
    vcf = client.get("/api/vcards", headers=kim)
    assert vcf.headers["content-type"].startswith("text/vcard") and "FN:Someone" in vcf.text


def test_import_keeps_good_details_when_one_is_bad(client):
    kim = person(client, "kim", "admin")
    csv = "Name,Email,Birthday\nAna,ana@example.com,someday\n"
    r = client.post("/api/import", json={"format": "csv", "text": csv}, headers=kim).json()
    assert r["created"] == 1 and "isn't a date" in r["problems"][0]
