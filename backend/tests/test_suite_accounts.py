from amy_common.account_tests import send
from amy_common.dav import password_hash

from tests.conftest import SECRET, person
from tests.test_directory import SAM


def _names(client, who):
    return [c["name"] for c in client.get("/api/contacts", headers=who).json()]


def test_rename_moves_contacts_and_phone_sync(client):
    kim = person(client, "kim")
    assert client.post("/api/contacts", json=SAM, headers=kim).status_code in (200, 201)
    send(client, SECRET, "directory", "devices", "kim",
         devices=[{"id": "phone1", "label": "Phone", "hash": password_hash("abcd-efgh")}])  # fmt: skip
    send(client, SECRET, "directory", "account-renamed", "kim", new_name="kimberly")
    assert "Sam Lee" in _names(client, person(client, "kimberly"))
    assert client.app.state.dav.check("kimberly", "abcd-efgh")


def test_hand_over_gives_contacts_to_the_owner(client):
    alex = person(client, "alex", "admin")
    kim = person(client, "kim")
    client.post("/api/contacts", json=SAM, headers=kim)
    send(client, SECRET, "directory", "account-deleted", "kim", hand_to="alex")
    assert "Sam Lee" in _names(client, alex)
