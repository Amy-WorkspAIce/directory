"""Who sees and changes which contacts, and every change to them.

**Private by default.** A contact belongs to one person. Private contacts are only theirs (and
Amy's when she helps them). A public contact is in the Directory for everyone signed in to the
install, showing only the fields marked public: notes and relationships are never shown to
anyone else. Only the owner changes a contact; anyone can copy a public one into their own.

**Whose contacts.** A person works in their own. The app key and the install's owner share one
set (``@owner``). A hub service account works in its sponsor's contacts (AMY-183), and one with
only ``directory:read`` sees just the public Directory.

**Your card.** Everyone who signs in gets one public card about themselves (``member``), with
only their username until they fill it in: the hub keeps no name or email to copy from, so the
card is where a person's profile lives. It can be made private but not deleted.

**Linked contacts.** A contact in my own address book can be linked to a member's card ("this
is Kim"). It then shows Kim's public details next to mine, kept current, and other apps can find
it from Kim's username. ``people()`` is how the suite turns usernames into names and faces.
"""

import base64
import datetime as dt
import io
import json
import re
from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar

from amy_common.identity import current

from app import names as name_parts
from app.db import Database, new_id, now

OWNER = "@owner"
KINDS = (
    "email",
    "phone",
    "org",
    "address",
    "birthday",
    "link",
    "nickname",
    "previous_name",
    "other",
)
PUBLIC_BY_DEFAULT = {"email", "org", "link"}
MAX_VALUE = {"address": 1000, "other": 2000, "nickname": 200, "previous_name": 200}
MAX_PHOTO = 400_000
PHOTO = re.compile(r"^data:image/(png|jpeg|webp|gif);base64,[A-Za-z0-9+/=]+$")
RELATIONS = {
    "works_with": ("works with", "works with"),
    "manages": ("manages", "reports to"),
    "partner": ("partner of", "partner of"),
    "parent": ("parent of", "child of"),
    "sibling": ("sibling of", "sibling of"),
    "family": ("family of", "family of"),
    "friend": ("friend of", "friend of"),
    "assistant": ("assistant to", "has as assistant"),
    "client": ("client of", "has as client"),
    "introduced": ("introduced", "was introduced by"),
}
READ_SCOPES = {"contacts:read", "contacts:write"}
GUESSED_BY = {"amy", "brain"}
THUMB = 96


def face_path(c: dict) -> str:
    """Where Home can load a small picture of the contact (AMY-241): their photo, or the Immich
    face of the person they're linked to; "" when there's none."""
    linked = (c.get("immich") or {}).get("type") == "person"
    return f"/api/contacts/{c['id']}/face/small" if c.get("photo") or linked else ""


def thumbnail(photo: str) -> str:
    """A small square JPEG of a photo, as a data URL, for lists of people; '' if it can't."""
    if not photo:
        return ""
    try:
        from PIL import Image, ImageOps

        raw = base64.b64decode(photo.split(",", 1)[1])
        with Image.open(io.BytesIO(raw)) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            im = ImageOps.fit(im, (THUMB, THUMB))
            out = io.BytesIO()
            im.save(out, "JPEG", quality=80)
    except Exception:
        return ""
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()


_for_amy: ContextVar[bool] = ContextVar("directory_for_amy", default=False)


class DirectoryError(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@contextmanager
def as_amy():
    """Changes made inside are credited to Amy."""
    token = _for_amy.set(True)
    try:
        yield
    finally:
        _for_amy.reset(token)


def fold(text: str) -> str:
    return " ".join(text.casefold().split())


def digits(text: str) -> str:
    return re.sub(r"\D", "", text)


def birthday(value: str) -> str:
    """``YYYY-MM-DD`` or ``--MM-DD`` (no year), from the forms people and vCards use."""
    v = value.strip().replace("/", "-").replace(".", "-")
    m = re.fullmatch(r"(\d{4})-?(\d{2})-?(\d{2})(?:T.*)?", v)
    if m:
        y, mo, d = (int(x) for x in m.groups())
        return dt.date(y, mo, d).isoformat()
    m = re.fullmatch(r"-{0,2}(\d{2})-?(\d{2})", v)
    if m:
        mo, d = (int(x) for x in m.groups())
        dt.date(2000, mo, d)
        return f"--{mo:02d}-{d:02d}"
    raise ValueError(v)


def next_birthday(value: str, today: dt.date) -> tuple[dt.date, int | None]:
    """The next time a birthday comes round, and the age then (None without a year)."""
    year = None if value.startswith("--") else int(value[:4])
    mo, d = int(value[-5:-3]), int(value[-2:])
    for y in (today.year, today.year + 1):
        try:
            day = dt.date(y, mo, d)
        except ValueError:
            day = dt.date(y, 3, 1)
        if day >= today:
            return day, (day.year - year if year else None)
    raise AssertionError(value)


def clean_tags(tags) -> list[str]:
    out: dict[str, str] = {}
    for t in tags or []:
        t = " ".join(str(t).split())[:40]
        if t and t.casefold() not in out:
            out[t.casefold()] = t
    return list(out.values())[:20]


def clean_fields(fields) -> list[dict]:
    """Fields as given (dicts with kind, value, label, public), checked and tidied."""
    out = []
    for f in fields or []:
        kind = str(f.get("kind") or "other").strip().lower()
        kind = kind if kind in KINDS else "other"
        value = str(f.get("value") or "").strip()
        if not value:
            continue
        if kind != "address" and kind != "other":
            value = " ".join(value.split())
        if kind == "birthday":
            try:
                value = birthday(value)
            except ValueError as exc:
                raise DirectoryError(
                    f"'{value}' isn't a date. Use YYYY-MM-DD, or MM-DD without a year."
                ) from exc
        if kind == "email" and "@" not in value:
            raise DirectoryError(f"'{value}' isn't an email address.")
        limit = MAX_VALUE.get(kind, 500)
        if len(value) > limit:
            raise DirectoryError(f"A {kind} can be at most {limit} characters.")
        public = f.get("public")
        out.append(
            {
                "kind": kind,
                "label": " ".join(str(f.get("label") or "").split())[:60],
                "value": value,
                "public": int(kind in PUBLIC_BY_DEFAULT if public is None else bool(public)),
            }
        )
    if len(out) > 100:
        raise DirectoryError("A contact can have at most 100 details.")
    return out


def same_value(kind: str, value: str) -> str:
    if kind == "phone":
        return digits(value)[-9:]
    return fold(value)


def sort_name(name: str) -> str:
    return fold(name)


def _unique(fields: list[dict]) -> list[dict]:
    """Fields without repeats (the same kind and value), first one kept."""
    seen: set[tuple[str, str]] = set()
    out = []
    for f in fields:
        key = (f["kind"], same_value(f["kind"], f["value"]))
        if key not in seen:
            seen.add(key)
            out.append(f)
    return out[:100]


def _display_name(wanted: str | None, parts: dict, auto) -> tuple[str, int]:
    """The display name and whether it follows the parts: it does when asked to (``auto``),
    when no name is written, or when the written one is exactly what the parts spell."""
    spelled = name_parts.full(parts)
    written = " ".join((wanted or "").split())
    if auto and spelled:
        return spelled, 1
    if not written:
        return spelled, int(bool(spelled))
    return written, int(bool(spelled) and written == spelled)


class Directory:
    def __init__(
        self,
        db: Database,
        owner_name: Callable[[], str | None] = lambda: None,
        sponsor_of: Callable[[str], str | None] = lambda name: None,
    ):
        self.db = db
        self.owner_name = owner_name
        self.sponsor_of = sponsor_of

    def key_of(self, username: str) -> str:
        owner = self.owner_name()
        return OWNER if owner and owner.lower() == username.lower() else username

    def me(self) -> str | None:
        """Whose contacts this request works in; None for a key that may only read the
        public Directory."""
        a = current()
        if a.service:
            return OWNER
        if a.bot:
            if a.scopes is not None and not (READ_SCOPES & set(a.scopes)):
                return None
            sponsor = self.sponsor_of(a.username)
            return self.key_of(sponsor) if sponsor else OWNER
        return self.key_of(a.username)

    def mine(self) -> str:
        me = self.me()
        if me is None:
            raise DirectoryError("This key may only read the public Directory.", 403)
        return me

    def person(self) -> str | None:
        """The signed-in person's username (not a key or a bot)."""
        a = current()
        return None if a.service or a.bot else a.username

    def by(self) -> str:
        if _for_amy.get():
            return "amy"
        a = current()
        return "you" if a.service else a.username

    def label_of(self, owner: str) -> str:
        return (self.owner_name() or "the owner") if owner == OWNER else owner

    def can_see(self, c: dict) -> bool:
        return c["owner"] == self.me() or c["visibility"] == "public"

    def get(self, contact_id: str, edit: bool = False) -> dict:
        c = self.db.contact(contact_id)
        if c is None or not self.can_see(c):
            raise DirectoryError("No such contact.", 404)
        if edit and c["owner"] != self.me():
            raise DirectoryError(
                f"This is {self.label_of(c['owner'])}'s contact; only they can change it. "
                "Copy it to your contacts to keep your own version.",
                403,
            )
        return c

    def shown(self, c: dict, fields: list[dict]) -> dict:
        mine = c["owner"] == self.me()
        out = {
            "id": c["id"],
            "name": c["name"],
            "names": name_parts.of(c),
            "name_auto": bool(c.get("name_auto")),
            "photo": c["photo"],
            "tags": json.loads(c["tags"]),
            "visibility": c["visibility"],
            "member": c["member"],
            "owner_name": self.label_of(c["owner"]),
            "mine": mine,
            "can_edit": mine,
            "you": bool(c["member"]) and c["member"] == (self.person() or "").lower(),
            "notes": c["notes"] if mine else "",
            "fields": [
                {k: f[k] for k in ("id", "kind", "label", "value")} | {"public": bool(f["public"])}
                for f in fields
                if mine or f["public"]
            ],
            "created_by": c["created_by"],
            "created_at": c["created_at"],
            "updated_at": c["updated_at"],
            "linked": None,
            "immich": (
                {"type": c["immich_type"], "id": c["immich_id"], "name": c["immich_name"] or ""}
                if mine and c.get("immich_id")
                else None
            ),
        }
        card = self._card(c["linked"]) if mine and c.get("linked") else None
        if card is not None:
            out["linked"] = {"username": card["member"], "card": card["id"], "name": card["name"],
                             "photo": card["photo"]}  # fmt: skip
            have = {(f["kind"], same_value(f["kind"], f["value"])) for f in out["fields"]}
            for f in self.db.fields([card["id"]])[card["id"]]:
                if f["public"] and (f["kind"], same_value(f["kind"], f["value"])) not in have:
                    out["fields"].append(
                        {k: f[k] for k in ("id", "kind", "label", "value")}
                        | {"public": False, "from_card": True}
                    )
        return out

    def _card(self, username: str) -> dict | None:
        """A member's own card, if the caller may see it."""
        c = self.db.one("SELECT * FROM contacts WHERE member = ?", ((username or "").lower(),))
        return c if c is not None and self.can_see(c) else None

    def many(self, rows: list[dict]) -> list[dict]:
        fields = self.db.fields([c["id"] for c in rows])
        return [self.shown(c, fields[c["id"]]) for c in rows]

    def one(self, c: dict) -> dict:
        return self.many([c])[0]

    def find(self, q: str = "", where: str = "all", tag: str = "", limit: int = 1000) -> list[dict]:
        me = self.me()
        if me is None:
            where = "directory"
        params: list = []
        if where == "mine":
            scope = "owner = ?"
            params.append(me)
        elif where == "directory":
            scope = "visibility = 'public'"
        else:
            scope = "(owner = ? OR visibility = 'public')"
            params.append(me)
        sql = f"SELECT * FROM contacts WHERE {scope}"
        for word in fold(q).split()[:8]:
            like = "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            sql += (
                " AND ((owner = ? AND search LIKE ? ESCAPE '\\') OR "
                "(owner != ? AND search_public LIKE ? ESCAPE '\\'))"
            )
            params += [me or "", like, me or "", like]
        rows = self.db.rows(
            sql + " ORDER BY sort_name LIMIT ?", (*params, limit * 3 if tag else limit)
        )
        if tag:
            rows = [
                r for r in rows if tag.casefold() in (t.casefold() for t in json.loads(r["tags"]))
            ]
        found = self.many(rows[:limit])
        if where == "directory":
            for c in found:
                c["fields"] = [f for f in c["fields"] if f["public"]]
                c["notes"] = ""
        return found

    def detail(self, contact_id: str) -> dict:
        moved = None
        if self.db.contact(contact_id) is None:
            moved = self.merged(contact_id)
        c = self.get(moved or contact_id)
        out = self.one(c)
        out["relations"] = self.relations_of(c) if out["mine"] else []
        out["member_match"] = (
            self._match(c, self.db.fields([c["id"]])[c["id"]])
            if out["mine"] and not c["member"] and not c.get("linked")
            else None
        )
        if moved:
            out["merged_from"] = contact_id
        if out["mine"] and not name_parts.has_parts(out["names"]):
            out["names_suggested"] = name_parts.split(c["name"])
        return out

    def merged(self, contact_id: str) -> str | None:
        """The contact one of mine was merged into (following later merges too), so apps
        that kept its id (Brain) find it again."""
        seen = set()
        while contact_id not in seen:
            seen.add(contact_id)
            row = self.db.one(
                "SELECT into_id FROM merged_into WHERE old_id = ? AND owner = ?",
                (contact_id, self.mine()),
            )
            if row is None:
                return None
            contact_id = row["into_id"]
            if self.db.contact(contact_id) is not None:
                return contact_id
        return None

    def relations(self) -> list[dict]:
        """All my relationships between contacts, for apps that keep them in step (Brain)."""
        return self.db.rows(
            "SELECT id, from_id, to_id, type FROM relations WHERE owner = ? ORDER BY created_at",
            (self.mine(),),
        )

    def _members(self) -> tuple[list[dict], dict[str, list[dict]]]:
        rows = [
            r
            for r in self.db.rows("SELECT * FROM contacts WHERE member IS NOT NULL")
            if self.can_see(r)
        ]
        return rows, self.db.fields([r["id"] for r in rows])

    def _match(self, c: dict, fields: list[dict], members=None) -> dict | None:
        """The member card this contact looks like (same email, else same name), if any."""
        rows, their = members or self._members()
        mail = {fold(f["value"]) for f in fields if f["kind"] == "email"}
        by_name = None
        for r in rows:
            if r["owner"] == c["owner"] and r["member"] == (self.person() or "").lower():
                continue
            shared = {
                fold(f["value"]) for f in their[r["id"]] if f["public"] and f["kind"] == "email"
            }
            if mail & shared:
                return {"username": r["member"], "card": r["id"], "name": r["name"],
                        "why": f"both have {sorted(mail & shared)[0]}"}  # fmt: skip
            if (
                by_name is None
                and fold(r["name"]) == fold(c["name"])
                and fold(r["name"]) != r["member"]
            ):
                by_name = {"username": r["member"], "card": r["id"], "name": r["name"],
                           "why": "same name"}  # fmt: skip
        return by_name

    def member_matches(self, limit: int = 50) -> list[dict]:
        """My contacts that look like someone on the install, to link to their card."""
        owner = self.mine()
        rows = self.db.rows(
            "SELECT * FROM contacts WHERE owner = ? AND member IS NULL AND linked IS NULL "
            "ORDER BY sort_name",
            (owner,),
        )
        fields = self.db.fields([r["id"] for r in rows])
        members = self._members()
        dismissed = {
            (d["a"], d["b"])
            for d in self.db.rows("SELECT a, b FROM not_duplicates WHERE owner = ?", (owner,))
        }
        out = []
        for r in rows:
            m = self._match(r, fields[r["id"]], members)
            if m and tuple(sorted((r["id"], m["card"]))) not in dismissed:
                out.append({"contact": {"id": r["id"], "name": r["name"]}, "member": m})
        return out[:limit]

    def link(self, contact_id: str, username: str | None) -> dict:
        """Tie one of my contacts to a member's card (or untie it with None)."""
        c = self.get(contact_id, edit=True)
        if c["member"]:
            raise DirectoryError("This is someone's own card; link your contacts to it instead.")
        card = None
        if username:
            card = self._card(username)
            if card is None:
                raise DirectoryError(f"No one called {username} has a card you can see.", 404)
        before = self.db.snapshot([contact_id])
        self.db.run(
            "UPDATE contacts SET linked = ?, updated_at = ? WHERE id = ?",
            (card["member"] if card else None, now(), contact_id),
        )
        summary = (
            f"Linked {c['name']} to {card['name']}'s card" if card else f"Unlinked {c['name']}"
        )
        self.db.log(c["owner"], self.by(), "link", summary, [contact_id], before)
        return self.detail(contact_id)

    def people(self, usernames: list[str], public_only: bool = False) -> dict[str, dict]:
        """Names and faces for usernames, from their own cards, as the caller may see them."""
        wanted = list(dict.fromkeys(u.lower() for u in usernames if u))[:200]
        if not wanted:
            return {}
        marks = ",".join("?" * len(wanted))
        rows = [
            r
            for r in self.db.rows(
                f"SELECT * FROM contacts WHERE member IN ({marks})", tuple(wanted)
            )
            if (r["visibility"] == "public" if public_only else self.can_see(r))
        ]
        fields = self.db.fields([r["id"] for r in rows])
        out = {}
        for r in rows:
            org = next((f for f in fields[r["id"]] if f["kind"] == "org" and f["public"]), None)
            out[r["member"]] = {
                "username": r["member"],
                "name": r["name"],
                "photo": r["thumb"] or "",
                "card": r["id"],
                "title": " · ".join(
                    x for x in ((org or {}).get("label", ""), (org or {}).get("value", "")) if x
                ),
            }
        return out

    def relations_of(self, c: dict) -> list[dict]:
        rels = self.db.rows(
            "SELECT * FROM relations WHERE owner = ? AND (from_id = ? OR to_id = ?) ORDER BY created_at",
            (self.me(), c["id"], c["id"]),
        )
        out = []
        for r in rels:
            outward = r["from_id"] == c["id"]
            other = self.db.contact(r["to_id"] if outward else r["from_id"])
            if other is None or not self.can_see(other):
                continue
            names = RELATIONS.get(r["type"], (r["type"], r["type"]))
            out.append(
                {
                    "id": r["id"],
                    "type": r["type"],
                    "label": names[0] if outward else names[1],
                    "other": {"id": other["id"], "name": other["name"]},
                }
            )
        return out

    def _search_text(
        self, name: str, tags: list[str], fields: list[dict], notes: str, names: dict | None = None
    ) -> tuple[str, str]:
        parts = name_parts.search_words(names or {})
        public = [name, *parts, *tags, *(f["value"] for f in fields if f["public"])]
        public += [f["label"] for f in fields if f["public"] and f["kind"] == "org"]
        everything = [
            name,
            *parts,
            *tags,
            notes,
            *(f["value"] for f in fields),
            *(f["label"] for f in fields),
        ]
        return fold(" ".join(everything)), fold(" ".join(public))

    def _write(self, contact_id: str, base: dict, fields: list[dict] | None) -> None:
        """Save a contact row (insert or update) and, if given, replace its fields."""
        with self.db.connect() as db:
            if fields is None:
                fields = [
                    dict(r) for r in db.execute(
                        "SELECT * FROM contact_fields WHERE contact_id = ? ORDER BY position", (contact_id,)
                    )
                ]  # fmt: skip
                replace = False
            else:
                replace = True
            search, search_public = self._search_text(
                base["name"], json.loads(base["tags"]), fields, base["notes"], name_parts.of(base)
            )
            row = base | {"id": contact_id, "search": search, "search_public": search_public}
            if "thumb" not in row or row["thumb"] is None:
                row["thumb"] = thumbnail(row.get("photo") or "")
            cols = ", ".join(row)
            marks = ", ".join(f":{k}" for k in row)
            sets = ", ".join(f"{k} = excluded.{k}" for k in row if k != "id")
            db.execute(
                f"INSERT INTO contacts ({cols}) VALUES ({marks}) ON CONFLICT(id) DO UPDATE SET {sets}",
                row,
            )
            if replace:
                db.execute("DELETE FROM contact_fields WHERE contact_id = ?", (contact_id,))
                for i, f in enumerate(fields):
                    db.execute(
                        "INSERT INTO contact_fields (id, contact_id, kind, label, value, public, position) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (new_id(), contact_id, f["kind"], f["label"], f["value"], f["public"], i),
                    )

    def _check(self, name: str | None, photo: str | None, visibility: str | None) -> None:
        if name is not None and not name.strip():
            raise DirectoryError("A contact needs a name.")
        if name is not None and len(name) > 200:
            raise DirectoryError("A name can be at most 200 characters.")
        if photo and (len(photo) > MAX_PHOTO or not PHOTO.match(photo)):
            raise DirectoryError("The photo must be a PNG, JPEG, WebP or GIF under 300 KB.")
        if visibility is not None and visibility not in ("private", "public"):
            raise DirectoryError("Visibility is private or public.")

    def create(self, data: dict, log: bool = True) -> dict:
        owner = self.mine()
        parts = name_parts.empty() | name_parts.clean(data.get("names"))
        name, auto = _display_name(data.get("name"), parts, data.get("name_auto"))
        self._check(name or None, data.get("photo"), data.get("visibility"))
        if not name:
            raise DirectoryError("A contact needs a name.")
        cid = new_id()
        t = now()
        base = parts | {
            "name_auto": auto,
            "owner": owner,
            "name": name,
            "sort_name": sort_name(name),
            "photo": data.get("photo") or "",
            "notes": (data.get("notes") or "").strip()[:20000],
            "tags": json.dumps(clean_tags(data.get("tags"))),
            "visibility": data.get("visibility") or "private",
            "member": data.get("member"),
            "created_by": self.by(),
            "created_at": t,
            "updated_at": t,
        }
        self._write(cid, base, clean_fields(data.get("fields")))
        if log:
            self.db.log(owner, self.by(), "create", f"Added {name}", [cid], self.db.snapshot([]))
        return self.one(self.db.contact(cid))

    def update(self, contact_id: str, patch: dict) -> dict:
        c = self.get(contact_id, edit=True)
        self._check(patch.get("name"), patch.get("photo"), patch.get("visibility"))
        before = self.db.snapshot([contact_id])
        base = {k: v for k, v in c.items() if k not in ("id", "search", "search_public")}
        parts = name_parts.of(c) | name_parts.clean(patch.get("names"))
        if (
            patch.get("name") is not None
            or patch.get("names") is not None
            or patch.get("name_auto") is not None
        ):
            wanted = patch.get("name")
            auto = patch.get("name_auto")
            if wanted is None and auto is None and c.get("name_auto"):
                auto = True
            if wanted is None and not auto:
                wanted = c["name"]
            name, base["name_auto"] = _display_name(wanted, parts, auto)
            if not name:
                raise DirectoryError("A contact needs a name, or a given or family name.")
            base |= parts | {"name": name, "sort_name": sort_name(name)}
        if patch.get("notes") is not None:
            base["notes"] = patch["notes"].strip()[:20000]
        if patch.get("tags") is not None:
            base["tags"] = json.dumps(clean_tags(patch["tags"]))
        if patch.get("photo") is not None and patch["photo"] != c["photo"]:
            base["photo"] = patch["photo"]
            base["thumb"] = None
        if patch.get("visibility") is not None:
            base["visibility"] = patch["visibility"]
        fields = clean_fields(patch["fields"]) if patch.get("fields") is not None else None
        base["updated_at"] = now()
        self._write(contact_id, base, fields)
        what = (
            "Made public"
            if patch.get("visibility") == "public" and c["visibility"] != "public"
            else "Changed"
        )
        if patch.get("visibility") == "private" and c["visibility"] != "private":
            what = "Made private"
        self.db.log(c["owner"], self.by(), "update", f"{what} {base['name']}", [contact_id], before)
        return self.one(self.db.contact(contact_id))

    def add_fields(self, contact_id: str, fields: list[dict], remove: list[str] = ()) -> dict:
        """Add details to a contact (skipping ones it has) and remove details by value."""
        c = self.get(contact_id, edit=True)
        have = self.db.fields([contact_id])[contact_id]
        drop = {fold(v) for v in remove}
        keep = [
            f
            for f in have
            if fold(f["value"]) not in drop and same_value(f["kind"], f["value"]) not in drop
        ]
        if len(keep) == len(have) and remove:
            missing = ", ".join(remove)
            raise DirectoryError(f"{c['name']} has no detail {missing!r} to remove.")
        known = {(f["kind"], same_value(f["kind"], f["value"])) for f in keep}
        new = [
            f
            for f in clean_fields(fields)
            if (f["kind"], same_value(f["kind"], f["value"])) not in known
        ]
        merged = [{k: f[k] for k in ("kind", "label", "value", "public")} for f in keep] + new
        return self.update(contact_id, {"fields": merged})

    def link_immich(self, contact_id: str, kind: str | None, ref: str = "", name: str = "") -> dict:
        """Tie one of my contacts to a person or album in my Immich (``kind`` None unties it).
        Undoable like any change."""
        c = self.get(contact_id, edit=True)
        before = self.db.snapshot([contact_id])
        base = {k: v for k, v in c.items() if k not in ("id", "search", "search_public")}
        base |= {
            "immich_type": kind,
            "immich_id": (ref or None) if kind else None,
            "immich_name": name[:200] if kind else None,
        }
        self._write(contact_id, base, None)
        what = (
            f"Linked {c['name']} to {'Immich person' if kind == 'person' else 'Immich album'} "
            f"{name}"
            if kind
            else f"Unlinked {c['name']} from Immich"
        )
        self.db.log(c["owner"], self.by(), "update", what, [contact_id], before)
        return self.detail(contact_id)

    def delete(self, contact_id: str, not_person: bool = False) -> str:
        """Delete one of my contacts (undoable). ``not_person`` says it isn't a person at all
        (a character, a code name Brain took for one), so Brain stops treating it as one.
        Returns the activity id, for undoing it from another app."""
        c = self.get(contact_id, edit=True)
        if c["member"]:
            raise DirectoryError(
                "This is your own card in the Directory. Make it private instead of deleting it."
            )
        before = self.db.snapshot([contact_id])
        self.db.run("DELETE FROM contacts WHERE id = ?", (contact_id,))
        what = f"Removed {c['name']}: not a person" if not_person else f"Deleted {c['name']}"
        activity_id = self.db.log(c["owner"], self.by(), "delete", what, [contact_id], before)
        self.db.run(
            "INSERT OR REPLACE INTO removed_contacts (contact_id, owner, not_person, activity_id, "
            "at) VALUES (?, ?, ?, ?, ?)",
            (contact_id, c["owner"], int(not_person), activity_id, now()),
        )
        return activity_id

    def removed(self, contact_ids: list[str]) -> dict[str, dict]:
        """Which of these contacts of mine were deleted, and whether as "not a person"."""
        ids = [i for i in dict.fromkeys(contact_ids) if i][:500]
        if not ids:
            return {}
        marks = ",".join("?" * len(ids))
        rows = self.db.rows(
            f"SELECT * FROM removed_contacts WHERE owner = ? AND contact_id IN ({marks})",  # noqa: S608
            (self.mine(), *ids),
        )
        return {
            r["contact_id"]: {"not_person": bool(r["not_person"]), "activity_id": r["activity_id"],
                              "at": r["at"]}
            for r in rows
        }  # fmt: skip

    def copy(self, contact_id: str) -> dict:
        """Someone's public contact, copied into mine (its public details only), private."""
        c = self.get(contact_id)
        if c["owner"] == self.me():
            raise DirectoryError("It's already one of your contacts.")
        shown = self.one(c)
        return self.create(
            {
                "name": shown["name"],
                "names": shown["names"],
                "photo": shown["photo"],
                "tags": shown["tags"],
                "fields": [f | {"public": False} for f in shown["fields"]],
            }
        )

    def relate(self, from_id: str, to_id: str, type_: str) -> dict:
        a = self.get(from_id, edit=True)
        b = self.get(to_id)
        if type_ not in RELATIONS:
            raise DirectoryError(f"Relationships are: {', '.join(RELATIONS)}.")
        if a["id"] == b["id"]:
            raise DirectoryError("A contact can't be related to itself.")
        owner = self.mine()
        exists = self.db.one(
            "SELECT id FROM relations WHERE owner = ? AND type = ? AND "
            "((from_id = ? AND to_id = ?) OR (from_id = ? AND to_id = ? AND ? IN "
            "('works_with','partner','sibling','family','friend')))",
            (owner, type_, a["id"], b["id"], b["id"], a["id"], type_),
        )
        relation_id = exists["id"] if exists else new_id()
        if exists is None:
            before = self.db.snapshot([a["id"]])
            self.db.run(
                "INSERT INTO relations (id, owner, from_id, to_id, type, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (relation_id, owner, a["id"], b["id"], type_, now()),
            )
            label = RELATIONS[type_][0]
            self.db.log(
                owner, self.by(), "relate", f"{a['name']} {label} {b['name']}", [a["id"]], before
            )
        return self.detail(a["id"]) | {"relation_id": relation_id}

    def unrelate(self, relation_id: str) -> None:
        r = self.db.one("SELECT * FROM relations WHERE id = ?", (relation_id,))
        if r is None or r["owner"] != self.me():
            raise DirectoryError("No such relationship.", 404)
        before = self.db.snapshot([r["from_id"]])
        self.db.run("DELETE FROM relations WHERE id = ?", (relation_id,))
        a = self.db.contact(r["from_id"])
        b = self.db.contact(r["to_id"])
        self.db.log(
            r["owner"], self.by(), "unrelate",
            f"{a['name'] if a else '?'} no longer {RELATIONS.get(r['type'], (r['type'],))[0]} {b['name'] if b else '?'}",
            [r["from_id"]], before,
        )  # fmt: skip

    def tags(self) -> list[dict]:
        counts: dict[str, list] = {}
        for r in self.db.rows("SELECT tags FROM contacts WHERE owner = ?", (self.mine(),)):
            for t in json.loads(r["tags"]):
                counts.setdefault(t.casefold(), [t, 0])[1] += 1
        return [
            {"tag": t, "count": n} for t, n in sorted(counts.values(), key=lambda x: fold(x[0]))
        ]

    def birthdays(self, days: int = 60, today: dt.date | None = None) -> list[dict]:
        today = today or dt.date.today()
        out = []
        for c in self.find(where="all"):
            for f in c["fields"]:
                if f["kind"] != "birthday":
                    continue
                day, age = next_birthday(f["value"], today)
                gap = (day - today).days
                if gap <= days:
                    out.append(
                        {"contact": {"id": c["id"], "name": c["name"], "photo": c["photo"], "mine": c["mine"],
                                     "image": face_path(c)},
                         "date": day.isoformat(), "in_days": gap, "age": age}
                    )  # fmt: skip
                break
        return sorted(out, key=lambda b: (b["in_days"], fold(b["contact"]["name"])))

    def duplicates(self, limit: int = 50) -> list[dict]:
        owner = self.mine()
        rows = self.db.rows(
            "SELECT id, name, created_by, tags FROM contacts WHERE owner = ?", (owner,)
        )
        fields = self.db.fields([r["id"] for r in rows])
        groups: dict[tuple, list[str]] = {}
        for r in rows:
            groups.setdefault(("name", fold(r["name"])), []).append(r["id"])
            for f in fields[r["id"]]:
                if f["kind"] in ("nickname", "previous_name"):
                    groups.setdefault(("name", fold(f["value"])), []).append(r["id"])
                elif f["kind"] == "email":
                    groups.setdefault(("email", fold(f["value"])), []).append(r["id"])
                elif f["kind"] == "phone" and len(digits(f["value"])) >= 7:
                    groups.setdefault(("phone", digits(f["value"])[-9:]), []).append(r["id"])
        dismissed = {
            (d["a"], d["b"])
            for d in self.db.rows("SELECT a, b FROM not_duplicates WHERE owner = ?", (owner,))
        }
        names = {r["id"]: r["name"] for r in rows}
        pairs: dict[tuple[str, str], str] = {}
        own = self._own_card()
        if own is not None and own["owner"] == owner:
            for r in rows:
                guessed = r["created_by"] in GUESSED_BY or '"Brain"' in (r.get("tags") or "")
                if r["id"] != own["id"] and name_parts.may_be(
                    r["name"], own["member"], own["name"], loose=guessed
                ):
                    key = tuple(sorted((r["id"], own["id"])))
                    if key not in dismissed:
                        pairs[key] = "may be you"
        for (why, value), ids in groups.items():
            ids = sorted(set(ids))
            for i, a in enumerate(ids):
                for b in ids[i + 1 :]:
                    if (a, b) not in dismissed:
                        pairs.setdefault((a, b), {"name": "same name", "email": f"both have {value}",
                                                  "phone": "same phone number"}[why])  # fmt: skip
        yours = own["id"] if own is not None else None
        out = [
            {"a": {"id": a, "name": names[a], "you": a == yours},
             "b": {"id": b, "name": names[b], "you": b == yours}, "why": why}
            for (a, b), why in pairs.items()
        ]  # fmt: skip
        return sorted(out, key=lambda d: fold(d["a"]["name"]))[:limit]

    def _own_card(self) -> dict | None:
        """The signed-in person's own card (the install owner's for the app key)."""
        who = self.person() or (self.owner_name() if self.me() == OWNER else None)
        if not who:
            return None
        return self.db.one("SELECT * FROM contacts WHERE member = ?", (who.lower(),))

    def not_duplicate(self, a: str, b: str) -> None:
        owner = self.mine()
        first, second = self.get(a), self.get(b)
        if owner not in (first["owner"], second["owner"]):
            raise DirectoryError("Neither is one of your contacts.", 403)
        lo, hi = sorted((a, b))
        self.db.run("INSERT OR IGNORE INTO not_duplicates VALUES (?, ?, ?)", (owner, lo, hi))

    def merge(self, merge_id: str, into_id: str) -> dict:
        """Fold one of my contacts into another: details, tags, notes, photo and relationships
        move over, then it's removed. Undoable."""
        gone = self.get(merge_id, edit=True)
        keep = self.get(into_id, edit=True)
        if gone["id"] == keep["id"]:
            raise DirectoryError("Pick two different contacts.")
        if gone["member"]:
            raise DirectoryError(
                f"{gone['name']} is someone's own card; merge the other contact into it instead."
            )
        before = self.db.snapshot([gone["id"], keep["id"]])
        have = self.db.fields([keep["id"], gone["id"]])
        known = {(f["kind"], same_value(f["kind"], f["value"])) for f in have[keep["id"]]}
        fields = [{k: f[k] for k in ("kind", "label", "value", "public")} for f in have[keep["id"]]]
        for f in have[gone["id"]]:
            if (f["kind"], same_value(f["kind"], f["value"])) not in known:
                fields.append({k: f[k] for k in ("kind", "label", "value", "public")})
        notes = "\n\n".join(n for n in (keep["notes"], gone["notes"]) if n.strip())
        tags = json.loads(keep["tags"]) + json.loads(gone["tags"])
        base = {k: v for k, v in keep.items() if k not in ("id", "search", "search_public")}
        base |= {"notes": notes, "tags": json.dumps(clean_tags(tags)), "updated_at": now()}
        if not name_parts.has_parts(name_parts.of(keep)) and not keep["member"]:
            base |= {k: v for k, v in name_parts.of(gone).items() if v}
        else:
            base |= {k: gone[k] for k in name_parts.PHONETIC if gone.get(k) and not keep.get(k)}
        if not keep["photo"] and gone["photo"]:
            base["photo"], base["thumb"] = gone["photo"], None
        if gone["visibility"] == "public":
            base["visibility"] = "public"
        if not keep.get("linked") and gone.get("linked"):
            base["linked"] = gone["linked"]
        if not keep.get("immich_id") and gone.get("immich_id"):
            for k in ("immich_type", "immich_id", "immich_name"):
                base[k] = gone[k]
        self._write(keep["id"], base, fields)
        with self.db.connect() as db:
            db.execute(
                "UPDATE relations SET from_id = ? WHERE from_id = ?", (keep["id"], gone["id"])
            )
            db.execute("UPDATE relations SET to_id = ? WHERE to_id = ?", (keep["id"], gone["id"]))
            db.execute("DELETE FROM relations WHERE from_id = to_id")
            db.execute(
                "DELETE FROM relations WHERE rowid NOT IN "
                "(SELECT MIN(rowid) FROM relations GROUP BY owner, from_id, to_id, type)"
            )
            db.execute("DELETE FROM contacts WHERE id = ?", (gone["id"],))
            db.execute(
                "INSERT OR REPLACE INTO merged_into (old_id, owner, into_id, at) VALUES (?, ?, ?, ?)",
                (gone["id"], keep["owner"], keep["id"], now()),
            )
        activity_id = self.db.log(
            keep["owner"], self.by(), "merge", f"Merged {gone['name']} into {keep['name']}",
            [gone["id"], keep["id"]], before,
        )  # fmt: skip
        return self.detail(keep["id"]) | {"activity_id": activity_id}

    def import_contacts(self, items: list[dict], visibility: str = "private") -> dict:
        """Add contacts from a file. One that matches a contact of mine (same email, or same
        name) adds its new details to it instead of making a duplicate. Undoable as one step."""
        owner = self.mine()
        if visibility not in ("private", "public"):
            raise DirectoryError("Visibility is private or public.")
        mine = self.db.rows("SELECT * FROM contacts WHERE owner = ?", (owner,))
        have = self.db.fields([c["id"] for c in mine])
        by_email = {
            fold(f["value"]): c["id"] for c in mine for f in have[c["id"]] if f["kind"] == "email"
        }
        by_name = {fold(c["name"]): c["id"] for c in mine}
        new: dict[str, dict] = {}
        changes: dict[str, dict] = {}
        problems: list[str] = []
        for item in items[:5000]:
            parts = name_parts.empty() | name_parts.clean(item.get("names"))
            name, auto = _display_name(str(item.get("name") or ""), parts, None)
            name = name[:200]
            fields = self._lenient(item.get("fields"), problems, name)
            name = (
                name
                or next((f["value"] for f in fields if f["kind"] in ("email", "org")), "")[:200]
            )
            if not name:
                problems.append("Skipped a contact with no name or email.")
                continue
            emails = [fold(f["value"]) for f in fields if f["kind"] == "email"]
            target = next((by_email[e] for e in emails if e in by_email), by_name.get(fold(name)))
            notes = str(item.get("notes") or "").strip()[:20000]
            tags = list(item.get("tags") or [])
            if target is None:
                target = new_id()
                photo = item.get("photo") or ""
                if photo and (len(photo) > MAX_PHOTO or not PHOTO.match(photo)):
                    photo = ""
                new[target] = {"name": name, "fields": [], "notes": "", "tags": [], "photo": photo,
                               "names": parts, "name_auto": auto}  # fmt: skip
                by_name[fold(name)] = target
            for e in emails:
                by_email.setdefault(e, target)
            change = new.get(target) or changes.setdefault(
                target, {"fields": [], "notes": "", "tags": []}
            )
            change["fields"] += fields
            if notes and notes not in change["notes"]:
                change["notes"] = "\n\n".join(n for n in (change["notes"], notes) if n)
            change["tags"] += tags
        before = self.db.snapshot(list(changes))
        t = now()
        by = self.by()
        for cid, c in new.items():
            self._write(
                cid,
                c["names"] | {
                    "name_auto": c["name_auto"],
                    "owner": owner, "name": c["name"], "sort_name": sort_name(c["name"]),
                    "photo": c["photo"], "notes": c["notes"], "tags": json.dumps(clean_tags(c["tags"])),
                    "visibility": visibility, "member": None, "created_by": by,
                    "created_at": t, "updated_at": t,
                },
                _unique(c["fields"]),
            )  # fmt: skip
        updated = []
        for cid, change in changes.items():
            c = self.db.contact(cid)
            old = [{k: f[k] for k in ("kind", "label", "value", "public")} for f in have[cid]]
            fields = _unique(old + change["fields"])
            notes = c["notes"]
            if change["notes"] and change["notes"] not in notes:
                notes = "\n\n".join(n for n in (notes, change["notes"]) if n.strip())
            tags = clean_tags(json.loads(c["tags"]) + change["tags"])
            if len(fields) == len(old) and notes == c["notes"] and tags == json.loads(c["tags"]):
                continue
            base = {k: v for k, v in c.items() if k not in ("id", "search", "search_public")}
            self._write(
                cid, base | {"notes": notes, "tags": json.dumps(tags), "updated_at": t}, fields
            )
            updated.append(cid)
        if new or updated:
            self.db.log(
                owner, by, "import", f"Imported {len(new)} new, added details to {len(updated)}",
                [*new, *updated], before,
            )  # fmt: skip
        return {"created": len(new), "updated": len(updated), "problems": problems[:20]}

    def _lenient(self, fields, problems: list[str], name: str) -> list[dict]:
        """Fields from a file, keeping the good ones and noting the rest."""
        out = []
        for f in fields or []:
            try:
                out += clean_fields([f])
            except DirectoryError as exc:
                problems.append(f"{name or 'A contact'}: {exc}")
        return out

    def backfill_thumbs(self) -> int:
        """Small photos for contacts saved before thumbnails existed."""
        rows = self.db.rows("SELECT id, photo FROM contacts WHERE photo != '' AND thumb = ''")
        for r in rows:
            self.db.run(
                "UPDATE contacts SET thumb = ? WHERE id = ?", (thumbnail(r["photo"]), r["id"])
            )
        return len(rows)

    def ensure_member(self, username: str) -> dict:
        """The signed-in person's own card, made public with their username the first time."""
        c = self.db.one("SELECT * FROM contacts WHERE member = ?", (username.lower(),))
        if c is None:
            t = now()
            cid = new_id()
            self._write(
                cid,
                {
                    "owner": self.key_of(username), "name": username, "sort_name": sort_name(username),
                    "photo": "", "notes": "", "tags": "[]", "visibility": "public",
                    "member": username.lower(), "created_by": username, "created_at": t, "updated_at": t,
                },
                [],
            )  # fmt: skip
            c = self.db.contact(cid)
        return c

    def activity(self, limit: int = 100) -> list[dict]:
        rows = self.db.rows(
            "SELECT id, by, action, summary, at, undone FROM activity WHERE owner = ? "
            "ORDER BY at DESC LIMIT ?",
            (self.mine(), limit),
        )
        return [r | {"undone": bool(r["undone"])} for r in rows]

    def undo(self, activity_id: str) -> None:
        a = self.db.one("SELECT * FROM activity WHERE id = ?", (activity_id,))
        if a is None or a["owner"] != self.mine():
            raise DirectoryError("No such change.", 404)
        if a["undone"]:
            raise DirectoryError("That change was already undone.")
        ids = json.loads(a["contact_ids"])
        self.db.restore(ids, json.loads(a["before"]))
        self.db.run("UPDATE activity SET undone = 1 WHERE id = ?", (activity_id,))
        if ids:
            marks = ",".join("?" * len(ids))
            self.db.run(
                f"DELETE FROM removed_contacts WHERE contact_id IN ({marks}) AND "  # noqa: S608
                "contact_id IN (SELECT id FROM contacts)",
                tuple(ids),
            )

    def counts(self) -> dict:
        me = self.me()
        mine = self.db.one("SELECT COUNT(*) AS n FROM contacts WHERE owner = ?", (me or "",))["n"]
        public = self.db.one("SELECT COUNT(*) AS n FROM contacts WHERE visibility = 'public'")["n"]
        return {"mine": mine, "directory": public}

    def export(self) -> list[dict]:
        """All of my contacts, in full, for vCard export and the person's download."""
        rows = self.db.rows(
            "SELECT * FROM contacts WHERE owner = ? ORDER BY sort_name", (self.mine(),)
        )
        return self.many(rows)

    def delete_person(self, username: str) -> dict:
        """When the hub deletes an account: their contacts, card, relationships and history."""
        owner = self.key_of(username)
        n = self.db.run(
            "DELETE FROM contacts WHERE owner = ? OR member = ?", (owner, username.lower())
        )
        self.db.run("DELETE FROM relations WHERE owner = ?", (owner,))
        self.db.run("DELETE FROM activity WHERE owner = ?", (owner,))
        self.db.run("DELETE FROM not_duplicates WHERE owner = ?", (owner,))
        return {"contacts": n}
