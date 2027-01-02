"""Directory's part of Home's Activity and Trash (AMY-271, AMY-275, ``amy_common.activity`` and
``amy_common.trash``).

Activity is the signed-in person's own log with its own Undo. A change Directory made only to
keep up with Brain (a ripple that started in Brain, ADR-0022) mirrors Brain's change, so Home
undoes it by undoing Brain's. Directory has no trash of its own: a deleted contact is the
``delete`` change in the log, so Restore undoes it and Delete forever drops its saved copy.
Deletes older than the trash period are dropped the same way.
"""

import json

from amy_common.activity import UndoRefused
from amy_common.trash import TrashMissing, purge_before

from app.directory import Directory, DirectoryError

KEPT_IN_STEP_WITH = "brain"


def _open(contact_ids: str) -> str:
    ids = json.loads(contact_ids or "[]")
    return f"/c/{ids[0]}" if ids else ""


def activity_source(d: Directory):
    def entries(limit: int) -> list[dict]:
        rows = d.db.rows(
            "SELECT id, by, action, summary, contact_ids, at, undone, ripple, started_in "
            "FROM activity WHERE owner = ? ORDER BY at DESC LIMIT ?",
            (d.mine(), limit),
        )
        return [{"id": r["id"], "what": r["summary"], "kind": "contact", "by": r["by"],
                 "at": r["at"], "open": "" if r["action"] == "delete" else _open(r["contact_ids"]),
                 "ripple": r["ripple"], "started_in": r["started_in"],
                 "mirrors": r["started_in"] == KEPT_IN_STEP_WITH, "can_undo": True,
                 "undone": r["undone"]} for r in rows]  # fmt: skip

    def undo(activity_id: str) -> None:
        try:
            d.undo(activity_id)
        except DirectoryError as exc:
            raise UndoRefused(str(exc)) from exc

    return entries, undo


def trash_source(d: Directory):
    def _purge_old() -> None:
        d.db.run(
            "DELETE FROM activity WHERE owner = ? AND action = 'delete' AND undone = 0 AND at < ?",
            (d.mine(), purge_before()),
        )

    def _deleted(item_id: str) -> dict:
        row = d.db.one(
            "SELECT * FROM activity WHERE id = ? AND owner = ? AND action = 'delete' "
            "AND undone = 0",
            (item_id, d.mine()),
        )
        if row is None:
            raise TrashMissing()
        return row

    def items() -> list[dict]:
        _purge_old()
        rows = d.db.rows(
            "SELECT id, by, summary, contact_ids, before, at FROM activity WHERE owner = ? "
            "AND action = 'delete' AND undone = 0 ORDER BY at DESC LIMIT 500",
            (d.mine(),),
        )
        out = []
        for r in rows:
            before = json.loads(r["before"] or "{}")
            contacts = before.get("contacts") or []
            name = contacts[0].get("name") if contacts and isinstance(contacts[0], dict) else ""
            out.append({"id": r["id"], "title": name or r["summary"], "kind": "contact",
                        "deleted_at": r["at"], "deleted_by": r["by"]})  # fmt: skip
        return out

    def restore(item_id: str) -> str:
        row = _deleted(item_id)
        try:
            d.undo(item_id)
        except DirectoryError as exc:
            raise TrashMissing(str(exc)) from exc
        return _open(row["contact_ids"])

    def forget(item_id: str) -> None:
        _deleted(item_id)
        d.db.run("DELETE FROM activity WHERE id = ?", (item_id,))

    return items, restore, forget
