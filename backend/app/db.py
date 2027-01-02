"""SQLite storage: contacts, their fields, relationships between contacts, and activity.

``contacts.owner`` is the account a contact belongs to (``@owner`` for the install's owner and
the app key). ``visibility`` is 'private' (only the owner, and Amy when she helps them) or
'public' (everyone signed in to the install sees it in the Directory). ``member`` is set on the
one card each person has about themselves, made when they first sign in. ``linked`` ties a
contact in someone's own address book to a member's card ("this is Kim"), so Kim's public
details show on it and stay current. ``thumb`` is a small copy of the photo for lists of people
in other apps. ``immich_type``/``immich_id``/``immich_name`` tie one of my contacts to a person
or album in my own Immich (AMY-211), shown only to me.

Each ``contact_fields`` row is one detail (an email, a phone, an organization and role, an
address, a birthday, a link). ``public`` says whether it shows to others when the contact is
public, so a card can share an email and keep the phone private.

``prefix``, ``given``, ``middle``, ``family``, ``suffix`` and the ``phonetic_*`` columns are the
parts of the contact's name (AMY-253); ``name`` is the display name, kept in step with the parts
while ``name_auto`` is 1. ``removed_contacts`` remembers contacts deleted by their owner, and
whether they said it wasn't a person at all, so Brain can tell why one it knew went away.

``activity`` keeps a snapshot of what a change touched before it happened, so it can be undone.
"""

import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from amy_common.activity import add_ripple_columns, ripple_fields

from app.names import COLUMNS as NAME_COLUMNS

SCHEMA = """
CREATE TABLE IF NOT EXISTS contacts (
    id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    name TEXT NOT NULL,
    sort_name TEXT NOT NULL,
    photo TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '[]',
    visibility TEXT NOT NULL DEFAULT 'private',
    member TEXT,
    linked TEXT,
    thumb TEXT NOT NULL DEFAULT '',
    immich_type TEXT,
    immich_id TEXT,
    immich_name TEXT,
    search TEXT NOT NULL DEFAULT '',
    search_public TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS contacts_by_owner ON contacts(owner, sort_name);
CREATE INDEX IF NOT EXISTS contacts_public ON contacts(visibility, sort_name);
CREATE UNIQUE INDEX IF NOT EXISTS contacts_member ON contacts(member) WHERE member IS NOT NULL;
CREATE TABLE IF NOT EXISTS contact_fields (
    id TEXT PRIMARY KEY,
    contact_id TEXT NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    value TEXT NOT NULL,
    public INTEGER NOT NULL DEFAULT 0,
    position INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS fields_of ON contact_fields(contact_id, position);
CREATE TABLE IF NOT EXISTS relations (
    id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    from_id TEXT NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
    to_id TEXT NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
    type TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS relations_from ON relations(from_id);
CREATE INDEX IF NOT EXISTS relations_to ON relations(to_id);
CREATE TABLE IF NOT EXISTS not_duplicates (
    owner TEXT NOT NULL,
    a TEXT NOT NULL,
    b TEXT NOT NULL,
    PRIMARY KEY (owner, a, b)
);
CREATE TABLE IF NOT EXISTS activity (
    id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    by TEXT NOT NULL,
    action TEXT NOT NULL,
    summary TEXT NOT NULL,
    contact_ids TEXT NOT NULL,
    before TEXT NOT NULL,
    at REAL NOT NULL,
    undone INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS activity_by_owner ON activity(owner, at);
CREATE TABLE IF NOT EXISTS removed_contacts (
    contact_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    not_person INTEGER NOT NULL DEFAULT 0,
    activity_id TEXT,
    at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS merged_into (
    old_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    into_id TEXT NOT NULL,
    at REAL NOT NULL
);
"""


def new_id() -> str:
    return uuid.uuid4().hex[:16]


def now() -> float:
    return time.time()


class Database:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
            add_ripple_columns(db)
            have = {r[1] for r in db.execute("PRAGMA table_info(contacts)")}
            for col, kind in (
                ("linked", "TEXT"),
                ("thumb", "TEXT NOT NULL DEFAULT ''"),
                ("immich_type", "TEXT"),
                ("immich_id", "TEXT"),
                ("immich_name", "TEXT"),
                *((col, "TEXT NOT NULL DEFAULT ''") for col in NAME_COLUMNS),
                ("name_auto", "INTEGER NOT NULL DEFAULT 0"),
            ):
                if col not in have:
                    db.execute(f"ALTER TABLE contacts ADD COLUMN {col} {kind}")
            db.execute("CREATE INDEX IF NOT EXISTS contacts_linked ON contacts(linked)")
            db.execute(
                "UPDATE contact_fields SET kind = 'nickname', label = '' "
                "WHERE kind = 'other' AND lower(label) = 'nickname'"
            )

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def rows(self, sql: str, params: tuple | dict = ()) -> list[dict]:
        with self.connect() as db:
            return [dict(r) for r in db.execute(sql, params).fetchall()]

    def one(self, sql: str, params: tuple | dict = ()) -> dict | None:
        with self.connect() as db:
            row = db.execute(sql, params).fetchone()
        return dict(row) if row else None

    def run(self, sql: str, params: tuple | dict = ()) -> int:
        with self.connect() as db:
            return db.execute(sql, params).rowcount

    def contact(self, contact_id: str) -> dict | None:
        return self.one("SELECT * FROM contacts WHERE id = ?", (contact_id,))

    def fields(self, contact_ids: list[str]) -> dict[str, list[dict]]:
        """Each contact's fields, in order."""
        out: dict[str, list[dict]] = {i: [] for i in contact_ids}
        for chunk in range(0, len(contact_ids), 500):
            ids = contact_ids[chunk : chunk + 500]
            marks = ",".join("?" * len(ids))
            for r in self.rows(
                f"SELECT * FROM contact_fields WHERE contact_id IN ({marks}) ORDER BY position",
                tuple(ids),
            ):
                out[r["contact_id"]].append(r)
        return out

    def snapshot(self, contact_ids: list[str]) -> dict:
        """Everything about these contacts, to put back on undo."""
        ids = list(dict.fromkeys(contact_ids))
        if not ids:
            return {"contacts": [], "fields": [], "relations": []}
        marks = ",".join("?" * len(ids))
        return {
            "contacts": self.rows(f"SELECT * FROM contacts WHERE id IN ({marks})", tuple(ids)),
            "fields": self.rows(
                f"SELECT * FROM contact_fields WHERE contact_id IN ({marks})", tuple(ids)
            ),
            "relations": self.rows(
                f"SELECT * FROM relations WHERE from_id IN ({marks}) OR to_id IN ({marks})",
                tuple(ids) * 2,
            ),
        }

    def restore(self, contact_ids: list[str], before: dict) -> None:
        """Put these contacts back as ``before`` had them; ones it doesn't have are removed."""
        ids = list(dict.fromkeys(contact_ids))
        marks = ",".join("?" * len(ids))
        with self.connect() as db:
            db.execute(f"DELETE FROM contacts WHERE id IN ({marks})", tuple(ids))
            for row in before["contacts"]:
                _insert(db, "contacts", row)
            for row in before["fields"]:
                _insert(db, "contact_fields", row)
            for row in before["relations"]:
                ends = db.execute(
                    "SELECT COUNT(*) FROM contacts WHERE id IN (?, ?)",
                    (row["from_id"], row["to_id"]),
                ).fetchone()[0]
                if ends == 2 or (row["from_id"] == row["to_id"] and ends == 1):
                    db.execute("DELETE FROM relations WHERE id = ?", (row["id"],))
                    _insert(db, "relations", row)

    def log(
        self, owner: str, by: str, action: str, summary: str, ids: list[str], before: dict
    ) -> str:
        activity_id = new_id()
        with self.connect() as db:
            _insert(
                db,
                "activity",
                {
                    "id": activity_id,
                    "owner": owner,
                    "by": by,
                    "action": action,
                    "summary": summary[:300],
                    "contact_ids": json.dumps(list(dict.fromkeys(ids))),
                    "before": json.dumps(before),
                    "at": now(),
                    "undone": 0,
                    **ripple_fields(),
                },
            )
            db.execute(
                "DELETE FROM activity WHERE owner = ? AND id NOT IN "
                "(SELECT id FROM activity WHERE owner = ? ORDER BY at DESC LIMIT 500)",
                (owner, owner),
            )
        return activity_id


def _insert(db: sqlite3.Connection, table: str, row: dict) -> None:
    cols = ", ".join(row)
    marks = ", ".join(f":{k}" for k in row)
    db.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", row)
