"""Connecting a person's own Immich and linking contacts to its people and albums (AMY-211),
against a fake Immich."""

import io
import json

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.config import Settings
from app.immich import clean_url
from app.main import _on_deleted, create_app
from tests.conftest import SECRET, Mcp, bot, person

KEY = "immich-key-123"
LAUREN = "11111111-1111-1111-1111-111111111111"
LAURENCE = "22222222-2222-2222-2222-222222222222"
ALBUM = "33333333-3333-3333-3333-333333333333"
ASSET1 = "44444444-4444-4444-4444-444444444444"
ASSET2 = "55555555-5555-5555-5555-555555555555"


def jpeg(color=(30, 120, 200), size=(900, 600)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "JPEG")
    return out.getvalue()


class FakeImmich:
    def __init__(self):
        self.calls: list[httpx.Request] = []
        self.redirect = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if self.redirect:
            return httpx.Response(302, headers={"location": "http://elsewhere.test/"})
        if request.headers.get("x-api-key") != KEY:
            return httpx.Response(401, json={"message": "Invalid API key"})
        path = request.url.path
        if path == "/api/users/me":
            return httpx.Response(200, json={"id": "u1", "name": "Alex", "email": "a@example.com"})
        if path == "/api/people":
            return httpx.Response(200, json={"people": [
                {"id": LAURENCE, "name": "Laurence Fox", "birthDate": None},
                {"id": LAUREN, "name": "Lauren", "birthDate": "1990-04-12"},
                {"id": "66666666-6666-6666-6666-666666666666", "name": ""},
            ], "hasNextPage": False})  # fmt: skip
        if path == f"/api/people/{LAUREN}":
            return httpx.Response(200, json={"id": LAUREN, "name": "Lauren",
                                             "birthDate": "1990-04-12"})  # fmt: skip
        if path == f"/api/people/{LAUREN}/statistics":
            return httpx.Response(200, json={"assets": 42})
        if path == f"/api/people/{LAUREN}/thumbnail":
            return httpx.Response(200, content=jpeg((200, 50, 50), (250, 250)),
                                  headers={"content-type": "image/jpeg"})  # fmt: skip
        if path == "/api/albums":
            return httpx.Response(200, json=[{"id": ALBUM, "albumName": "Lauren's wedding",
                                              "assetCount": 2, "startDate": "2024-06-01T10:00:00",
                                              "endDate": "2024-06-02T10:00:00"}])  # fmt: skip
        if path == f"/api/albums/{ALBUM}":
            return httpx.Response(200, json={"id": ALBUM, "albumName": "Lauren's wedding",
                "assets": [
                    {"id": ASSET1, "type": "IMAGE", "localDateTime": "2024-06-01T10:00:00"},
                    {"id": ASSET2, "type": "IMAGE", "localDateTime": "2024-06-02T10:00:00"},
                    {"id": "77777777-7777-7777-7777-777777777777", "type": "VIDEO"},
                ]})  # fmt: skip
        if path == "/api/search/metadata":
            body = json.loads(request.content)
            assert body["personIds"] == [LAUREN]
            return httpx.Response(200, json={"assets": {"items": [
                {"id": ASSET2, "localDateTime": "2024-06-02T10:00:00"},
                {"id": ASSET1, "localDateTime": "2024-06-01T10:00:00"},
            ]}})  # fmt: skip
        if path in (f"/api/assets/{ASSET1}/thumbnail", f"/api/assets/{ASSET2}/thumbnail"):
            return httpx.Response(200, content=jpeg(), headers={"content-type": "image/jpeg"})
        return httpx.Response(404, json={"message": "Not found"})


@pytest.fixture
def immich():
    return FakeImmich()


@pytest.fixture
def client(tmp_path, immich):
    settings = Settings(
        data_dir=tmp_path, api_key="test-key", hub_secret=SECRET,
        static_dir=tmp_path / "no-static", directory_allow_hosts="immich.test",
    )  # fmt: skip
    with TestClient(create_app(settings)) as c:
        c.app.state.immich.transport = httpx.MockTransport(immich)
        yield c


def connect(client, headers, key=KEY):
    return client.put(
        "/api/immich", json={"url": "http://immich.test/photos", "api_key": key}, headers=headers
    )


def new_contact(client, headers, name="Lauren Hart") -> str:
    r = client.post("/api/contacts", json={"name": name}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_clean_url_takes_the_base_of_any_immich_page():
    assert clean_url("immich.test:2283/photos/abc") == "http://immich.test:2283"
    assert clean_url("https://photos.example.com/api/") == "https://photos.example.com"
    assert clean_url("https://example.com/immich/people/x") == "https://example.com/immich"


def test_connect_checks_the_key_and_never_sends_it_back(client):
    alex = person(client, "alex", "admin")
    r = connect(client, alex, key="wrong")
    assert r.status_code == 502 and "API key" in r.json()["detail"]
    assert client.get("/api/immich", headers=alex).json()["connected"] is False
    r = connect(client, alex)
    assert r.status_code == 200, r.text
    assert r.json()["url"] == "http://immich.test" and r.json()["user"] == "Alex"
    status = client.get("/api/immich", headers=alex)
    assert status.json()["connected"] is True
    assert KEY not in r.text and KEY not in status.text


def test_an_address_inside_the_network_needs_an_admin_to_allow_it(client):
    alex = person(client, "alex", "admin")
    r = client.put(
        "/api/immich", json={"url": "http://192.168.1.20:2283", "api_key": KEY}, headers=alex
    )
    assert r.status_code == 400
    assert "allows 192.168.1.20 in Directory's Settings" in r.json()["detail"]

    kim = person(client, "kim")
    assert client.get("/api/immich", headers=kim).json()["can_allow"] is False
    hosts = {"hosts": ["http://192.168.1.20:2283/photos", "nas.local", "nas.local"]}
    assert client.put("/api/immich/hosts", json=hosts, headers=kim).status_code == 403
    helper = bot(client, "helper", ["contacts:read", "contacts:write"], sponsor="alex")
    assert client.put("/api/immich/hosts", json=hosts, headers=helper).status_code == 403
    assert client.put("/api/immich/hosts", json={"hosts": ["bad host!"]},
                      headers=alex).status_code == 400  # fmt: skip

    status = client.get("/api/immich", headers=alex).json()
    assert status["can_allow"] is True and status["hosts"]["from_setting"] == ["immich.test"]
    r = client.put("/api/immich/hosts", json=hosts, headers=alex)
    assert r.json() == {"saved": ["192.168.1.20", "nas.local"], "from_setting": ["immich.test"]}
    r = client.put(
        "/api/immich", json={"url": "http://192.168.1.20:2283", "api_key": KEY}, headers=kim
    )
    assert r.status_code == 200, r.text


def test_localhost_is_refused_with_what_to_use_instead(client):
    alex = person(client, "alex", "admin")
    for url in ("http://localhost:2283", "127.0.0.1:2283", "http://[::1]:2283"):
        r = client.put("/api/immich", json={"url": url, "api_key": KEY}, headers=alex)
        assert r.status_code == 400, url
        assert "Directory's own container" in r.json()["detail"]
        assert "Linked services" in r.json()["detail"]


def test_a_linked_immich_is_used_for_everyone(tmp_path, immich):
    settings = Settings(
        data_dir=tmp_path, api_key="test-key", hub_secret=SECRET,
        static_dir=tmp_path / "no-static", immich_url="http://photos.lan:2283",
    )  # fmt: skip
    with TestClient(create_app(settings)) as c:
        c.app.state.immich.transport = httpx.MockTransport(immich)
        alex = person(c, "alex", "admin")
        status = c.get("/api/immich", headers=alex).json()
        assert status["linked"] and status["linked_url"] == "http://photos.lan:2283"
        r = c.put("/api/immich", json={"api_key": KEY}, headers=alex)
        assert r.status_code == 200, r.text
        assert r.json()["url"] == "http://photos.lan:2283"
        assert str(immich.calls[-1].url).startswith("http://photos.lan:2283/api/users/me")
        assert "photos.lan" in c.app.state.immich.allow


def test_a_bad_linked_address_is_ignored_not_fatal(tmp_path):
    settings = Settings(
        data_dir=tmp_path, api_key="test-key", hub_secret=SECRET,
        static_dir=tmp_path / "no-static", immich_url="http://localhost:2283",
    )  # fmt: skip
    with TestClient(create_app(settings)) as c:
        alex = person(c, "alex", "admin")
        assert c.get("/api/immich", headers=alex).json()["linked"] is False
        r = c.put("/api/immich", json={"api_key": KEY}, headers=alex)
        assert r.status_code == 400 and "address" in r.json()["detail"]


def test_redirects_are_not_followed(client, immich):
    alex = person(client, "alex", "admin")
    immich.redirect = True
    r = connect(client, alex)
    assert r.status_code == 502 and "redirects" in r.json()["detail"]
    assert len(immich.calls) == 1


def test_link_a_contact_to_an_immich_person_and_see_their_photos(client, immich):
    alex = person(client, "alex", "admin")
    connect(client, alex)
    cid = new_contact(client, alex)
    found = client.get("/api/immich/people?q=lauren", headers=alex).json()
    assert [p["name"] for p in found] == ["Lauren", "Laurence Fox"]
    assert found[0]["open_url"] == f"http://immich.test/people/{LAUREN}"

    r = client.post(f"/api/contacts/{cid}/immich", json={"type": "person", "id": LAUREN},
                    headers=alex)  # fmt: skip
    assert r.status_code == 200, r.text
    assert r.json()["immich"] == {"type": "person", "id": LAUREN, "name": "Lauren"}
    assert r.json()["immich_birthday"] == "1990-04-12"

    photos = client.get(f"/api/contacts/{cid}/immich/photos", headers=alex).json()
    assert [p["id"] for p in photos["photos"]] == [ASSET2, ASSET1]
    assert photos["open_url"] == f"http://immich.test/people/{LAUREN}"
    thumb = client.get(f"/api/immich/assets/{ASSET1}/thumbnail", headers=alex)
    assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/jpeg"
    assert all(c.headers["x-api-key"] == KEY for c in immich.calls)


def test_use_the_immich_face_as_the_contact_photo_and_undo_it(client):
    alex = person(client, "alex", "admin")
    connect(client, alex)
    cid = new_contact(client, alex)
    client.post(f"/api/contacts/{cid}/immich", json={"type": "person", "id": LAUREN},
                headers=alex)  # fmt: skip
    r = client.post(f"/api/contacts/{cid}/immich/photo", json={}, headers=alex)
    assert r.status_code == 200, r.text
    assert r.json()["photo"].startswith("data:image/jpeg;base64,")
    r = client.post(f"/api/contacts/{cid}/immich/photo", json={"asset_id": ASSET2}, headers=alex)
    assert r.status_code == 200 and len(r.json()["photo"]) <= 300_000

    activity = client.get("/api/activity", headers=alex).json()
    assert activity[1]["summary"].startswith("Changed Lauren Hart")
    linked = next(a for a in activity if a["summary"].startswith("Linked Lauren Hart"))
    assert "Immich person Lauren" in linked["summary"]
    assert client.post(f"/api/activity/{linked['id']}/undo", headers=alex).status_code == 204
    assert client.get(f"/api/contacts/{cid}", headers=alex).json()["immich"] is None


def test_albums_work_too_and_unlink(client):
    alex = person(client, "alex", "admin")
    connect(client, alex)
    cid = new_contact(client, alex)
    albums = client.get("/api/immich/albums?q=wedding", headers=alex).json()
    assert albums[0]["name"] == "Lauren's wedding" and albums[0]["count"] == 2
    r = client.post(f"/api/contacts/{cid}/immich", json={"type": "album", "id": ALBUM},
                    headers=alex)  # fmt: skip
    assert r.json()["immich_birthday"] is None
    photos = client.get(f"/api/contacts/{cid}/immich/photos", headers=alex).json()
    assert [p["id"] for p in photos["photos"]] == [ASSET2, ASSET1]
    r = client.post(f"/api/contacts/{cid}/immich/photo", json={}, headers=alex)
    assert r.status_code == 400
    r = client.delete(f"/api/contacts/{cid}/immich", headers=alex)
    assert r.json()["immich"] is None
    assert client.get(f"/api/contacts/{cid}/immich/photos", headers=alex).status_code == 409


def test_the_link_and_the_connection_are_only_yours(client):
    alex = person(client, "alex", "admin")
    kim = person(client, "kim")
    connect(client, alex)
    cid = new_contact(client, alex)
    client.patch(f"/api/contacts/{cid}", json={"visibility": "public"}, headers=alex)
    client.post(f"/api/contacts/{cid}/immich", json={"type": "person", "id": LAUREN},
                headers=alex)  # fmt: skip
    seen = client.get(f"/api/contacts/{cid}", headers=kim).json()
    assert seen["immich"] is None
    assert client.get(f"/api/contacts/{cid}/immich/photos", headers=kim).status_code == 403
    assert client.get("/api/immich/people", headers=kim).status_code == 409
    assert client.get("/api/immich", headers=kim).json()["connected"] is False


def test_bots_cant_connect_an_immich(client):
    person(client, "alex", "admin")
    helper = bot(client, "helper", ["contacts:read", "contacts:write"], sponsor="alex")
    assert connect(client, helper).status_code == 403
    assert client.delete("/api/immich", headers=helper).status_code == 403


def test_ids_are_checked_before_they_reach_immich(client, immich):
    alex = person(client, "alex", "admin")
    connect(client, alex)
    cid = new_contact(client, alex)
    before = len(immich.calls)
    r = client.post(f"/api/contacts/{cid}/immich", json={"type": "person", "id": "../../users/me"},
                    headers=alex)  # fmt: skip
    assert r.status_code == 404
    assert client.get("/api/immich/assets/..%2Fx/thumbnail", headers=alex).status_code == 404
    assert len(immich.calls) == before


def test_merging_keeps_the_immich_link(client):
    alex = person(client, "alex", "admin")
    connect(client, alex)
    keep = new_contact(client, alex, "Lauren Hart")
    gone = new_contact(client, alex, "Lauren H.")
    client.post(f"/api/contacts/{gone}/immich", json={"type": "person", "id": LAUREN},
                headers=alex)  # fmt: skip
    r = client.post("/api/duplicates/merge", json={"merge": gone, "into": keep}, headers=alex)
    assert r.json()["immich"]["id"] == LAUREN


def test_deleting_the_account_forgets_its_immich(client):
    alex = person(client, "alex", "admin")
    kim = person(client, "kim")
    connect(client, kim)
    assert client.app.state.immich.status("kim")["connected"]
    _on_deleted(client.app)("kim")
    assert not client.app.state.immich.status("kim")["connected"]
    assert client.get("/api/immich", headers=alex).json()["connected"] is False


def test_adding_details_answers_with_the_whole_contact(client):
    alex = person(client, "alex", "admin")
    cid = new_contact(client, alex)
    r = client.post(f"/api/contacts/{cid}/fields",
                    json={"fields": [{"kind": "birthday", "value": "1990-04-12"}]}, headers=alex)  # fmt: skip
    assert r.status_code == 200
    assert r.json()["relations"] == [] and "member_match" in r.json()


def test_other_apps_get_a_face_without_the_immich_key(client, immich):
    alex = person(client, "alex", "admin")
    cid = new_contact(client, alex)
    assert client.get(f"/api/contacts/{cid}/face", headers=alex).status_code == 404
    connect(client, alex)
    client.post(f"/api/contacts/{cid}/immich", json={"type": "person", "id": LAUREN},
                headers=alex)  # fmt: skip
    face = client.get(f"/api/contacts/{cid}/face", headers=alex)
    assert face.status_code == 200 and face.headers["content-type"] == "image/jpeg"
    as_brain = {"Authorization": "Bearer test-key", "X-Amy-As": "alex"}
    assert client.get(f"/api/contacts/{cid}/face", headers=as_brain).status_code == 200
    assert client.get(f"/api/contacts/{cid}/face",
                      headers=person(client, "sam")).status_code == 404  # fmt: skip

    client.post(f"/api/contacts/{cid}/immich/photo", json={"asset_id": ASSET2}, headers=alex)
    calls = len(immich.calls)
    face = client.get(f"/api/contacts/{cid}/face", headers=alex)
    assert face.status_code == 200 and face.headers["content-type"] == "image/jpeg"
    assert len(immich.calls) == calls


def test_amy_finds_photos_and_links_a_face_by_name(client):
    alex = person(client, "alex", "admin")
    amy = Mcp(client, alex)
    cid = new_contact(client, alex, "Lauren")
    text, err = amy.call("link_immich", contact="Lauren")
    assert err and "connected their Immich" in text
    connect(client, alex)
    text, err = amy.call("contact_photos", contact=cid)
    assert err and "isn't linked" in text
    text, err = amy.call("link_immich", contact=cid)
    assert not err and "Linked Lauren to Lauren" in text
    text, err = amy.call("contact_photos", contact="Lauren", limit=1)
    assert not err and f"http://immich.test/photos/{ASSET2}" in text and ASSET1 not in text
    other = new_contact(client, alex, "Laur")
    text, err = amy.call("link_immich", contact=other)
    assert not err and "pick one of: Lauren, Laurence Fox" in text


def test_an_immich_name_that_rebinds_to_the_network_is_never_reached(client, monkeypatch):
    import asyncio

    from app.immich import ImmichError

    answers = iter([["93.184.215.14"]] + [["192.168.50.132"]] * 5)

    async def resolve(self, host, port, **kw):
        return [(2, 1, 6, "", (a, port)) for a in next(answers)]

    monkeypatch.setattr("asyncio.base_events.BaseEventLoop.getaddrinfo", resolve)
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.host, request.headers["host"]))
        return httpx.Response(200, json={"id": "u", "name": "Alex", "email": "a@x"})

    immich = client.app.state.immich
    immich.transport = httpx.MockTransport(handler)
    asyncio.run(immich._call("https://photos.example", "k", "GET", "/api/users/me"))
    assert seen == [("93.184.215.14", "photos.example")]
    with pytest.raises(ImmichError, match="inside your network"):
        asyncio.run(immich._call("https://photos.example", "k", "GET", "/api/users/me"))
    assert len(seen) == 1


def test_a_linked_address_with_a_trailing_dot_still_works(tmp_path, immich):
    settings = Settings(
        data_dir=tmp_path, api_key="test-key", hub_secret=SECRET,
        static_dir=tmp_path / "no-static", immich_url="http://photos.lan:2283.",
    )  # fmt: skip
    with TestClient(create_app(settings)) as c:
        c.app.state.immich.transport = httpx.MockTransport(immich)
        alex = person(c, "alex", "admin")
        assert c.get("/api/immich", headers=alex).json()["linked_url"] == "http://photos.lan:2283"
        assert c.put("/api/immich", json={"api_key": KEY}, headers=alex).status_code == 200
        albums = c.get("/api/immich/albums?q=wedding", headers=alex)
        assert albums.status_code == 200 and albums.json()[0]["name"] == "Lauren's wedding"


def test_a_broken_address_is_a_message_never_a_server_error(client):
    alex = person(client, "alex", "admin")
    connect(client, alex)
    immich = client.app.state.immich
    with immich.connect() as db:
        db.execute("UPDATE immich SET url = 'http://immich.test:2283.'")
    for path in ("/api/immich/albums?q=wedding", "/api/immich/people?q=lauren"):
        r = client.get(path, headers=alex)
        assert r.status_code == 502 and "address isn't valid" in r.json()["detail"], r.text
    immich.linked_error = "Immich's address: That address isn't valid"
    r = client.get("/api/immich/albums?q=wedding", headers=alex)
    assert r.status_code == 502 and "Linked services" in r.json()["detail"]


def test_brain_can_list_unnamed_faces_and_ask_how_many_photos_someone_is_in(client, immich):
    """Brain asks who people in your photos are (AMY-279): it needs the faces nobody named and
    how many photos, and which albums, each one is in."""
    me = person(client, "alex", "admin")
    assert connect(client, me).status_code == 200
    named = client.get("/api/immich/people", headers=me).json()
    assert [p["name"] for p in named] == ["Lauren", "Laurence Fox"]
    everyone = client.get("/api/immich/people?unnamed=true", headers=me).json()
    assert [p["name"] for p in everyone] == ["Lauren", "Laurence Fox", ""]
    assert everyone[2]["id"] == "66666666-6666-6666-6666-666666666666"
    s = client.get(f"/api/immich/people/{LAUREN}/summary", headers=me).json()
    assert s["photos"] == 42 and s["name"] == "Lauren"
    assert [a["name"] for a in s["albums"]] == ["Lauren's wedding"]
    assert s["first_taken"] == "2024-06-01T10:00:00"
    albums = client.get("/api/immich/albums", headers=me).json()
    assert albums[0]["start_date"] == "2024-06-01T10:00:00"
    assert client.get("/api/immich/people/not-an-id/summary", headers=me).status_code == 404
