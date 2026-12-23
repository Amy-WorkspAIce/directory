"""Amy's tools work as the person she's helping."""

from tests.conftest import Mcp, access, bot, person


def test_amy_saves_and_finds_contacts_for_the_person(client):
    person(client, "alex", "admin")
    kim_ui = person(client, "kim")
    kim = Mcp(client, access("kim"))
    jo = Mcp(client, access("jo"))
    text, err = kim.call(
        "add_contact",
        name="Sam Lee",
        fields=[
            {"kind": "email", "value": "sam@example.com"},
            {"kind": "org", "value": "Acme", "label": "Designer"},
        ],
        tags=["work"],
    )
    assert not err and "Saved" in text
    assert "already a contact" in kim.call("add_contact", name="sam lee")[0]
    assert "Designer at Acme" in kim.call("search_contacts", query="acme")[0]
    assert "No contacts" in jo.call("search_contacts", query="acme")[0]
    text, err = kim.call(
        "update_contact",
        contact="Sam Lee",
        fields=[{"kind": "phone", "value": "555 0100"}],
        add_notes="Prefers email",
    )
    assert not err
    detail = kim.call("read_contact", contact="Sam Lee")[0]
    assert "555 0100" in detail and "Prefers email" in detail
    contacts = client.get("/api/contacts?where=mine", headers=kim_ui).json()
    sam = next(c for c in contacts if c["name"] == "Sam Lee")
    assert sam["visibility"] == "private" and sam["created_by"] == "amy"
    kim.call("add_contact", name="Pat")
    assert not kim.call("relate_contacts", **{"from": "Pat", "to": "Sam Lee", "type": "manages"})[1]
    assert "reports to Pat" in kim.call("read_contact", contact="Sam Lee")[0]
    assert kim.call("read_contact", contact="Nobody")[1]


def test_directory_only_bots_see_only_the_directory_tools(client):
    person(client, "alex", "admin")
    reader = Mcp(client, bot(client, "Reader", ["directory:read"]))
    assert reader.names() == {"search_directory", "who_is"}
