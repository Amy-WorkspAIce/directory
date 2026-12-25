"""AMY-212: Home's search reaches contacts through the shared search API: all of your own,
and other people's only by what they made public."""

import json
from pathlib import Path

from tests.conftest import person
from tests.test_directory import SAM


def test_the_manifest_declares_search():
    manifest = json.loads((Path(__file__).parents[2] / "amy-app.json").read_text("utf-8"))
    assert manifest["search"] == "/api/search"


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
