"""CardDAV sync with phones and desktop address books (AMY-200)."""

import base64
import xml.etree.ElementTree as ET

from app.vcard import parse_vcards, to_vcard
from tests.conftest import AUTH, person

NS = {"d": "DAV:", "card": "urn:ietf:params:xml:ns:carddav"}

IOS_HOME = b"""<?xml version="1.0" encoding="UTF-8"?>
<A:propfind xmlns:A="DAV:" xmlns:C="urn:ietf:params:xml:ns:carddav">
<A:prop><C:addressbook-home-set/><A:current-user-principal/><A:displayname/></A:prop></A:propfind>"""

DAVX5_BOOKS = b"""<propfind xmlns="DAV:" xmlns:CARD="urn:ietf:params:xml:ns:carddav"><prop>
<resourcetype/><displayname/><current-user-privilege-set/><CARD:addressbook-description/>
<CARD:supported-address-data/><sync-token/></prop></propfind>"""

SYNC = """<sync-collection xmlns="DAV:"><sync-token>{}</sync-token><sync-level>1</sync-level>
<prop><getetag/></prop></sync-collection>"""

TB_MULTIGET = """<C:addressbook-multiget xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:carddav">
<D:prop><D:getetag/><C:address-data/></D:prop>{}</C:addressbook-multiget>"""

IPHONE_CARD = """BEGIN:VCARD\r
VERSION:3.0\r
PRODID:-//Apple Inc.//iPhone OS 18.2//EN\r
N:Lovelace;Ada;;;\r
FN:Ada Lovelace\r
ORG:Analytical Engines;\r
TITLE:Programmer\r
EMAIL;type=INTERNET;type=HOME;type=pref:ada@example.com\r
TEL;type=CELL;type=VOICE;type=pref:+44 20 7946 0000\r
item1.ADR;type=HOME;type=pref:;;12 St James's Square;London;;SW1Y 4JH;United Kingdom\r
item1.X-ABADR:gb\r
BDAY:1815-12-10\r
NOTE:Met at the Babbage lecture\r
UID:F1D2-PHONE-ADA\r
END:VCARD\r
"""


def basic(user, password):
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


def xml(r):
    return ET.fromstring(r.content)  # noqa: S314


def signed_in(client, name, role="member"):
    h = person(client, name, role)
    client.get("/api/system", headers=h)
    r = client.post("/api/dav/passwords", json={"label": "Phone"}, headers=h)
    assert r.status_code == 200, r.text
    return h, basic(name, r.json()["password"])


def hrefs(r) -> list[str]:
    return [e.find("d:href", NS).text for e in xml(r).findall("d:response", NS)]


def test_vcard_keeps_other_details():
    c = {"id": "x", "name": "Kim Lee", "notes": "Likes tea", "tags": ["Friends"], "photo": "",
         "fields": [{"kind": "other", "label": "Signal", "value": "@kim"},
                    {"kind": "other", "label": "nickname", "value": "Kimmy"}]}  # fmt: skip
    back = parse_vcards(to_vcard(c, sync=True))[0]
    assert back["notes"] == "Likes tea"
    assert {(f["kind"], f["label"], f["value"]) for f in back["fields"]} == {
        ("other", "Signal", "@kim"),
        ("nickname", "", "Kimmy"),
    }
    assert "NOTE:Signal: @kim" in to_vcard(c)


def test_two_way(client):
    sam, dav = signed_in(client, "sam", "admin")
    assert client.get("/api/dav", headers=AUTH).status_code == 403
    r = client.request("PROPFIND", "/.well-known/carddav", headers=dav, follow_redirects=False)
    assert r.status_code == 301
    r = client.request("PROPFIND", "/dav/principals/sam/", headers=dav, content=IOS_HOME)
    assert xml(r).find(".//card:addressbook-home-set/d:href", NS).text == "/dav/home/sam/"
    r = client.request("PROPFIND", "/dav/home/sam/", headers=dav | {"Depth": "1"},
                       content=DAVX5_BOOKS)  # fmt: skip
    books = {e.find("d:href", NS).text: e for e in xml(r).findall("d:response", NS)}
    mine = books["/dav/home/sam/contacts/"]
    assert mine.find(".//card:addressbook", NS) is not None
    assert mine.find(".//d:current-user-privilege-set//d:write", NS) is not None
    assert books["/dav/home/sam/directory/"].find(".//d:write", NS) is None
    base = "/dav/home/sam/contacts/"
    r = client.request("REPORT", base, headers=dav, content=SYNC.format("").encode())
    first = xml(r).find("d:sync-token", NS).text
    assert len(hrefs(r)) == 1

    r = client.put(base + "F1D2-PHONE-ADA.vcf", headers=dav | {"If-None-Match": "*"},
                   content=IPHONE_CARD)  # fmt: skip
    assert r.status_code == 201, r.text
    found = client.get("/api/contacts", params={"q": "ada"}, headers=sam).json()
    assert [c["name"] for c in found] == ["Ada Lovelace"]
    ada = client.get(f"/api/contacts/{found[0]['id']}", headers=sam).json()
    kinds = {(f["kind"], f["value"]) for f in ada["fields"]}
    assert ("email", "ada@example.com") in kinds and ("birthday", "1815-12-10") in kinds
    assert ("org", "Analytical Engines") in kinds
    assert ada["notes"] == "Met at the Babbage lecture"
    email = [f for f in ada["fields"] if f["kind"] == "email"][0]
    assert email["public"] is True

    client.patch(f"/api/contacts/{ada['id']}", headers=sam,
                 json={"fields": [f | {"public": f["kind"] == "phone"} for f in ada["fields"]]})  # fmt: skip
    r = client.request("REPORT", base, headers=dav, content=SYNC.format(first).encode())
    assert hrefs(r) == [base + "F1D2-PHONE-ADA.vcf"]
    token = xml(r).find("d:sync-token", NS).text
    got = client.get(base + "F1D2-PHONE-ADA.vcf", headers=dav)
    assert "FN:Ada Lovelace" in got.text and "NOTE:Met at the Babbage lecture" in got.text
    etag = got.headers["etag"]

    changed = IPHONE_CARD.replace("NOTE:Met at the Babbage lecture", "NOTE:Owes me a book")
    changed = changed.replace("END:VCARD", "item2.URL:https://example.com/ada\r\nEND:VCARD")
    r = client.put(base + "F1D2-PHONE-ADA.vcf", headers=dav | {"If-Match": etag}, content=changed)
    assert r.status_code == 204, r.text
    ada = client.get(f"/api/contacts/{ada['id']}", headers=sam).json()
    assert ada["notes"] == "Owes me a book"
    public = {f["kind"]: f["public"] for f in ada["fields"]}
    assert public["phone"] is True and public["email"] is False and public["link"] is True
    activity = client.get("/api/activity", headers=sam).json()
    assert activity[0]["summary"] == "Changed Ada Lovelace"

    made = client.post("/api/contacts", json={"name": "Grace Hopper", "fields": [
        {"kind": "other", "label": "Signal", "value": "@grace"}]}, headers=sam).json()  # fmt: skip
    r = client.request("REPORT", base, headers=dav, content=SYNC.format(token).encode())
    new = [h for h in hrefs(r) if made["id"] in h]
    assert new == [base + made["id"] + ".vcf"]
    body = TB_MULTIGET.format(f"<D:href>{new[0]}</D:href>").encode()
    r = client.request("REPORT", base, headers=dav | {"Depth": "1"}, content=body)
    card = xml(r).find(".//card:address-data", NS).text
    assert "X-AMY-OTHER" in card and "@grace" in card
    r = client.put(new[0], headers=dav, content=card.replace("Grace Hopper", "Grace B. Hopper"))
    assert r.status_code == 204
    grace = client.get(f"/api/contacts/{made['id']}", headers=sam).json()
    assert grace["name"] == "Grace B. Hopper"
    assert [(f["label"], f["value"]) for f in grace["fields"]] == [("Signal", "@grace")]
    assert grace["notes"] == ""

    assert client.delete(new[0], headers=dav).status_code == 204
    assert client.get(f"/api/contacts/{made['id']}", headers=sam).status_code == 404
    own = client.get("/api/system", headers=sam).json()["me"]["card"]
    assert client.delete(base + own + ".vcf", headers=dav).status_code == 403
    empty = "BEGIN:VCARD\r\nEND:VCARD\r\n"
    assert client.put(base + "x.vcf", headers=dav, content=empty).status_code == 400


def test_public_directory_is_read_only(client):
    sam, sam_dav = signed_in(client, "sam", "admin")
    kim, kim_dav = signed_in(client, "kim")
    client.post("/api/contacts", headers=sam, json={
        "name": "Shop", "visibility": "public", "notes": "secret notes",
        "fields": [{"kind": "phone", "value": "555 0100", "public": True},
                   {"kind": "email", "value": "hidden@example.com", "public": False}]})  # fmt: skip
    client.post("/api/contacts", headers=sam, json={"name": "Private friend"})
    r = client.request("REPORT", "/dav/home/kim/directory/", headers=kim_dav,
                       content=SYNC.format("").encode())  # fmt: skip
    cards = [client.get(h, headers=kim_dav).text for h in hrefs(r)]
    shop = [c for c in cards if "FN:Shop" in c]
    assert len(shop) == 1 and "555 0100" in shop[0]
    assert "hidden@example.com" not in shop[0] and "secret notes" not in shop[0]
    assert not any("Private friend" in c for c in cards)
    shop_href = [h for h in hrefs(r) if "Shop" in client.get(h, headers=kim_dav).text][0]
    assert client.put(shop_href, headers=kim_dav, content=shop[0]).status_code == 403
    assert client.delete(shop_href, headers=kim_dav).status_code == 403
    r = client.request("REPORT", "/dav/home/kim/contacts/", headers=kim_dav,
                       content=SYNC.format("").encode())  # fmt: skip
    assert not any("Shop" in client.get(h, headers=kim_dav).text for h in hrefs(r))
    assert client.get("/dav/home/sam/contacts/", headers=kim_dav).status_code in (403, 404)
