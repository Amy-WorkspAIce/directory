"""AMY-212: Home's search reaches contacts through the shared search API: all of your own,
and other people's only by what they made public."""

import base64
import datetime as dt
import json
from pathlib import Path

from tests.conftest import person
from tests.test_directory import SAM


def test_the_manifest_declares_search():
    manifest = json.loads((Path(__file__).parents[2] / "amy-app.json").read_text("utf-8"))
    assert manifest["search"] == "/api/search"
    assert manifest["myday"] == "/api/my-day"


PNG = (
    "data:image/png;base64,"
    + base64.b64encode(
        bytes.fromhex(
            "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
            "0000000d49444154789c6360f8cf00000301010018dd8db00000000049454e44ae426082"
        )
    ).decode()
)


def test_search_and_my_day_carry_a_face_amy_241_236(client):
    kim, jo = person(client, "kim"), person(client, "jo")
    today = dt.date.today()
    born = f"{today.year - 30}-{today.month:02d}-{today.day:02d}"
    ada = client.post("/api/contacts", headers=kim, json={
        "name": "Ada Face", "photo": PNG,
        "fields": [{"kind": "birthday", "value": born}]}).json()  # fmt: skip
    bo = client.post("/api/contacts", headers=kim, json={"name": "Bo Plain"}).json()

    items = {i["title"]: i for i in client.get("/api/search", params={"q": "a"},
                                               headers=kim).json()["items"]}  # fmt: skip
    assert items["Ada Face"]["image"] == f"/api/contacts/{ada['id']}/face/small"
    assert items["Bo Plain"]["image"] == ""
    small = client.get(items["Ada Face"]["image"], headers=kim)
    assert small.status_code == 200 and small.headers["content-type"].startswith("image/")
    assert client.get(f"/api/contacts/{bo['id']}/face/small", headers=kim).status_code == 404
    assert client.get(f"/api/contacts/{ada['id']}/face/small", headers=jo).status_code == 404

    day = client.get("/api/my-day", headers=kim).json()
    [card] = day["cards"]
    assert card["id"] == "birthdays" and card["open"] == "/birthdays"
    [item] = card["items"]
    assert item["title"] == "Ada Face" and item["badge"] == "Today"
    assert item["snippet"] == "Turns 30" and item["image"].endswith("/face/small")
    assert client.get("/api/my-day", headers=jo).json()["cards"] == []


def test_search_respects_private_and_public(client):
    kim, jo = person(client, "kim"), person(client, "jo")
    client.post("/api/contacts", json=SAM, headers=kim)
    client.post("/api/contacts", json=SAM | {"name": "Pat Public", "visibility": "public"},
                headers=kim)  # fmt: skip

    def search(who, q):
        return client.get("/api/search", params={"q": q}, headers=who).json()["items"]

    mine = search(kim, "0100")
    assert {i["title"] for i in mine} == {"Sam Lee", "Pat Public"}
    assert all(i["kind"] == "contact" and i["open"] == f"/c/{i['id']}" for i in mine)
    assert search(jo, "0100") == []
    assert search(jo, "sam lee") == []
    [pat] = search(jo, "acme")
    assert pat["title"] == "Pat Public" and "0100" not in pat["snippet"]
    assert "Acme" in pat["snippet"] and "sam@example.com" in pat["snippet"]
    assert search(jo, "") == []
