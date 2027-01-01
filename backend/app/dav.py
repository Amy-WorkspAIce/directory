"""CardDAV for phones and desktop address books (AMY-200), on amy_common.dav.

Two address books per person. "Contacts" is their own contacts, both ways: a contact added,
changed or deleted on a phone is added, changed or deleted here (and can be undone in
Activity). "Directory" is everyone else's public cards with only their public details,
read-only. A phone only knows a contact's details, so a change from one keeps what it can't
see: which details are public, the Immich link, relationships and whose card it is.
"""

import hashlib
import json

from amy_common.dav import Collection, DavError
from amy_common.identity import use

from app.directory import MAX_PHOTO, PHOTO, Directory, DirectoryError, same_value
from app.vcard import parse_vcards, to_vcard

MINE = "contacts"
PUBLIC = "directory"


def _etag(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, default=str).encode()).hexdigest()[:20]


class DirectoryDav:
    kind = "carddav"
    extension = ".vcf"
    content_type = "text/vcard; charset=utf-8"

    def __init__(self, directory: Directory, identity):
        self.directory = directory
        self.identity = identity

    @property
    def db(self):
        return self.directory.db

    def act(self, username: str) -> bool:
        actor = self.identity.user(username) if self.identity is not None else None
        if actor is None:
            return False
        use(actor)
        self.directory.ensure_member(actor.username)
        return True

    async def collections(self, username: str) -> list[Collection]:
        return [
            Collection(MINE, "Contacts", description="Your contacts in Directory"),
            Collection(
                PUBLIC, "Directory", True, description="Everyone's public cards, read-only here"
            ),  # fmt: skip
        ]

    def _rows(self, collection: str) -> list[dict]:
        me = self.directory.mine()
        if collection == MINE:
            return self.db.rows(
                "SELECT id, updated_at, visibility FROM contacts WHERE owner = ?", (me,)
            )
        if collection == PUBLIC:
            return self.db.rows(
                "SELECT id, updated_at, visibility FROM contacts "
                "WHERE visibility = 'public' AND owner != ?",
                (me,),
            )
        raise DavError("No such address book.", 404)

    async def items(self, username: str, collection: str) -> dict[str, str]:
        return {r["id"]: _etag(r["updated_at"], r["visibility"]) for r in self._rows(collection)}

    def _contact(self, collection: str, item_id: str) -> dict | None:
        c = self.db.contact(item_id)
        if c is None:
            return None
        me = self.directory.mine()
        if collection == MINE and c["owner"] == me:
            return c
        if collection == PUBLIC and c["owner"] != me and c["visibility"] == "public":
            return c
        return None

    async def get(self, username: str, collection: str, item_id: str) -> str | None:
        c = self._contact(collection, item_id)
        if c is None:
            return None
        shown = self.directory.one(c)
        shown["fields"] = [
            f for f in shown["fields"]
            if not f.get("from_card") and (collection == MINE or f["public"])
        ]  # fmt: skip
        if collection == PUBLIC:
            shown["notes"] = ""
            shown["tags"] = []
        return to_vcard(shown, sync=True)

    def _mine(self, collection: str) -> None:
        if collection != MINE:
            raise DavError("The Directory address book is read-only; change cards in Directory.",
                           403)  # fmt: skip

    async def put(self, username: str, collection: str, item_id: str | None, body: str) -> str:
        self._mine(collection)
        cards = parse_vcards(body)
        if len(cards) != 1:
            raise DavError("Send one contact (a single vCard).", 415)
        card = cards[0]
        name = " ".join((card["name"] or "").split())
        if not name:
            name = next((f["value"] for f in card["fields"] if f["kind"] in ("org", "email")), "")
        if not name:
            raise DavError("A contact needs a name.", 400)
        photo = card["photo"]
        if photo and (len(photo) > MAX_PHOTO or not PHOTO.match(photo)):
            photo = None
        existing = self._contact(MINE, item_id) if item_id else None
        try:
            if existing is None:
                made = self.directory.create(
                    {
                        "name": name,
                        "names": card["names"],
                        "fields": card["fields"],
                        "notes": card["notes"],
                        "tags": card["tags"],
                        "photo": photo or "",
                    }  # fmt: skip
                )
                return made["id"]
            old = self.db.fields([existing["id"]])[existing["id"]]
            public = {(f["kind"], same_value(f["kind"], f["value"])): f["public"] for f in old}
            fields = [
                f | {"public": public.get((f["kind"], same_value(f["kind"], f["value"])))}
                for f in card["fields"]
            ]
            patch = {"name": name, "names": card["names"], "fields": fields,
                     "notes": card["notes"], "tags": card["tags"]}  # fmt: skip
            if photo is not None:
                patch["photo"] = photo
            self.directory.update(existing["id"], patch)
            return existing["id"]
        except DirectoryError as exc:
            raise DavError(str(exc), exc.status) from exc

    async def delete(self, username: str, collection: str, item_id: str) -> None:
        self._mine(collection)
        if self._contact(MINE, item_id) is None:
            raise DavError("No such contact.", 404)
        try:
            self.directory.delete(item_id)
        except DirectoryError as exc:
            raise DavError(str(exc), 403 if exc.status == 400 else exc.status) from exc
