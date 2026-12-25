"""Home's one search box (AMY-212): contacts in the shared search shape (``amy_common.search``).
Your own contacts match on everything; other people's only on what they made public."""

import datetime as dt

from amy_common.search import search_item

from app.directory import Directory, face_path


def finder(d: Directory):
    def find(q: str, limit: int) -> list[dict]:
        return [_contact(c) for c in d.find(q, "all", "", limit)] if q.strip() else []

    return find


def _badge(in_days: int, date: str) -> str:
    if in_days == 0:
        return "Today"
    if in_days == 1:
        return "Tomorrow"
    return dt.date.fromisoformat(date).strftime("%A")


def my_day(d: Directory, days: int = 7, limit: int = 8) -> dict:
    """Home's My day (AMY-236): birthdays this week, as one card in the shared shape."""
    found = d.birthdays(days)
    items = [
        search_item({"id": b["contact"]["id"], "title": b["contact"]["name"], "kind": "birthday",
                     "when": b["date"], "snippet": f"Turns {b['age']}" if b.get("age") else "",
                     "open": f"/c/{b['contact']['id']}", "image": b["contact"]["image"]})
        | {"badge": _badge(b["in_days"], b["date"])}
        for b in found[:limit]
    ]  # fmt: skip
    if not items:
        return {"app": "Directory", "cards": []}
    card = {"id": "birthdays", "title": "Birthdays this week", "items": items,
            "more": max(0, len(found) - limit), "open": "/birthdays"}  # fmt: skip
    return {"app": "Directory", "cards": [card]}


def _contact(c: dict) -> dict:
    fields = c.get("fields") or []
    org = next((f["value"] for f in fields if f.get("kind") == "org"), "")
    email = next((f["value"] for f in fields if f.get("kind") == "email"), "")
    whose = "" if c.get("mine") else (c.get("owner_name") or "Directory")
    return search_item({"id": c["id"], "title": c.get("name"), "kind": "contact",
                        "snippet": " · ".join(x for x in (org, email, whose) if x),
                        "open": f"/c/{c['id']}", "image": face_path(c)})  # fmt: skip
