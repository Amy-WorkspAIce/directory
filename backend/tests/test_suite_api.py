import time

from tests.conftest import AUTH, person


def test_activity_in_the_suite_shape_with_ripples(client):
    kim = person(client, "kim", "admin")
    c = client.post("/api/contacts", json={"name": "Ada"}, headers=kim).json()
    client.patch(f"/api/contacts/{c['id']}", json={"name": "Ada L."}, headers=kim)
    brain_sync = {**AUTH, "X-Amy-Ripple": "ripple-from-brain", "X-Amy-Ripple-From": "brain"}
    client.post("/api/contacts", json={"name": "Grace"}, headers=brain_sync)
    got = client.get("/api/suite/activity", headers=kim).json()
    assert got["app"] == "directory"
    first = got["entries"][0]
    assert first["ripple"] == "ripple-from-brain" and first["started_in"] == "brain"
    assert first["mirrors"] is True
    own = got["entries"][-1]
    assert own["started_in"] == "" and own["mirrors"] is False and own["open"] == f"/c/{c['id']}"
    assert own["ripple"] and own["ripple"] != first["ripple"]
    renamed = got["entries"][1]
    assert client.post(f"/api/suite/activity/{renamed['id']}/undo", headers=kim).status_code == 200
    assert client.get(f"/api/contacts/{c['id']}", headers=kim).json()["name"] == "Ada"
    again = client.post(f"/api/suite/activity/{renamed['id']}/undo", headers=kim)
    assert again.status_code == 409


def test_deleted_contacts_are_in_the_trash(client):
    kim = person(client, "kim", "admin")
    sam = person(client, "sam")
    c = client.post("/api/contacts", json={"name": "Ada"}, headers=kim).json()
    d = client.post("/api/contacts", json={"name": "Old"}, headers=kim).json()
    client.delete(f"/api/contacts/{c['id']}", headers=kim)
    client.delete(f"/api/contacts/{d['id']}", headers=kim)
    got = client.get("/api/suite/trash", headers=kim).json()
    assert got["keep_days"] == 30
    assert [i["title"] for i in got["items"]] == ["Old", "Ada"]
    assert client.get("/api/suite/trash", headers=sam).json()["items"] == []
    ada = got["items"][1]
    assert client.post(f"/api/suite/trash/{ada['id']}/restore", headers=sam).status_code == 404
    back = client.post(f"/api/suite/trash/{ada['id']}/restore", headers=kim).json()
    assert back == {"restored": True, "open": f"/c/{c['id']}"}
    assert client.get(f"/api/contacts/{c['id']}", headers=kim).json()["name"] == "Ada"
    old = got["items"][0]
    assert client.delete(f"/api/suite/trash/{old['id']}", headers=kim).json() == {"deleted": True}
    assert client.get("/api/suite/trash", headers=kim).json()["items"] == []


def test_trash_keeps_deletes_for_thirty_days(client):
    kim = person(client, "kim", "admin")
    c = client.post("/api/contacts", json={"name": "Ada"}, headers=kim).json()
    client.delete(f"/api/contacts/{c['id']}", headers=kim)
    db = client.app.state.directory.db
    db.run("UPDATE activity SET at = ? WHERE action = 'delete'", (time.time() - 31 * 86400,))
    assert client.get("/api/suite/trash", headers=kim).json()["items"] == []
    assert db.one("SELECT COUNT(*) AS n FROM activity WHERE action = 'delete'")["n"] == 0
