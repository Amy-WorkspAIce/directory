"""Home's one search box (AMY-212): contacts in the shared search shape (``amy_common.search``).
Your own contacts match on everything; other people's only on what they made public."""

from amy_common.search import search_item

from app.directory import Directory


def finder(d: Directory):
    def find(q: str, limit: int) -> list[dict]:
        return [_contact(c) for c in d.find(q, "all", "", limit)] if q.strip() else []

    return find


def _contact(c: dict) -> dict:
    fields = c.get("fields") or []
    org = next((f["value"] for f in fields if f.get("kind") == "org"), "")
    email = next((f["value"] for f in fields if f.get("kind") == "email"), "")
    whose = "" if c.get("mine") else (c.get("owner_name") or "Directory")
    return search_item({"id": c["id"], "title": c.get("name"), "kind": "contact",
                        "snippet": " · ".join(x for x in (org, email, whose) if x),
                        "open": f"/c/{c['id']}"})  # fmt: skip
