"""Directory's MCP tools: how Amy looks people up and keeps their details (``/mcp``).

The AI Platform calls them as the person Amy is helping, so she works in their contacts and sees
the public Directory, and what she adds is private to them unless they ask otherwise.
"""

import inspect

from amy_common.mcp import McpTool, ToolFailed

from app import names as name_parts
from app.directory import KINDS, RELATIONS, Directory, DirectoryError, as_amy, fold
from app.immich import Immich, ImmichError

INSTRUCTIONS = (
    "Directory holds contact details: the person's own contacts (private to them) and the public "
    "Directory everyone on this install shares, including each member's own card. It is where "
    "emails, phone numbers, addresses, birthdays, organizations and roles live. Before asking "
    "the person for someone's email or number, or saying you don't know it, search_contacts. "
    "When they give you someone's details, save them (add_contact, or update_contact for someone "
    "already there) rather than only remembering them in chat. Everything you add is private; "
    "make a contact public, or a detail public, only when the person asks. Never share a private "
    "detail of someone else's contact: you only see public details of other people's contacts. "
    "Usernames in other apps (assignees, @mentions, comment authors) are members: who_is gives "
    "their own card. When one of the person's contacts is someone on this install, link_contact "
    "ties it to their card so their details stay current. When the person has connected their "
    "Immich, contact_photos finds recent photos of someone, and link_immich ties a contact to "
    "the person Immich recognises by face."
)

CONTACT = {"type": "string", "description": "The contact's id or exact name"}
FIELDS = {
    "type": "array",
    "description": "Details to add",
    "items": {
        "type": "object",
        "properties": {
            "kind": {
                "type": "string",
                "enum": list(KINDS),
                "description": "org: value is the organization, label the role",
            },  # fmt: skip
            "value": {"type": "string"},
            "label": {"type": "string", "description": "work, home, mobile... or the role for org"},
            "public": {"type": "boolean", "description": "Only if the person asked to share it"},
        },
        "required": ["kind", "value"],
    },
}


NAMES = {
    "type": "object",
    "description": "The name in parts, only as the person gave them (never guessed): prefix, "
    "given, middle, family, suffix, and how to say them (phonetic_given, phonetic_middle, "
    "phonetic_family). Nicknames and previous names are fields.",
    "properties": {k: {"type": "string"} for k in name_parts.COLUMNS},
}


def line(c: dict) -> str:
    where = "mine" if c["mine"] else f"{c['owner_name']}'s, public"
    if c["you"]:
        where = "the person's own card"
    elif c["member"]:
        where = f"{c['member']}'s own card" if not c["mine"] else "mine, their member card"
    if c["mine"] and c["visibility"] == "public" and not c["member"]:
        where += ", public"
    bits = []
    for f in c["fields"]:
        if f["kind"] == "org":
            bits.append(f"{f['label']} at {f['value']}" if f["label"] else f["value"])
        elif f["kind"] in ("email", "phone"):
            bits.append(f"{f['label'] + ' ' if f['label'] else ''}{f['kind']} {f['value']}")
    return f"- {c['name']} ({where}; id {c['id']})" + (": " + "; ".join(bits[:6]) if bits else "")


def tools(directory: Directory, immich: Immich | None = None) -> list[McpTool]:
    def run(fn):
        async def wrapped(args: dict) -> str:
            with as_amy():
                try:
                    out = fn(args)
                    return await out if inspect.isawaitable(out) else out
                except (DirectoryError, ImmichError) as exc:
                    raise ToolFailed(str(exc)) from exc

        return wrapped

    def resolve(ref: str, edit: bool = False) -> dict:
        ref = ref.strip()
        if not ref:
            raise DirectoryError("Name the contact (its id or exact name).")
        c = directory.db.contact(ref)
        if c is not None and directory.can_see(c):
            return directory.get(c["id"], edit)
        found = [x for x in directory.find(ref, "all") if fold(x["name"]) == fold(ref)]
        found.sort(key=lambda x: not x["mine"])
        if not found:
            raise DirectoryError(
                f"No contact called {ref!r}. search_contacts to find the right one."
            )
        if len(found) > 1 and found[0]["mine"] == found[1]["mine"]:
            raise DirectoryError(
                f"More than one contact is called {ref!r}; use the id: "
                + ", ".join(x["id"] for x in found[:5])
            )
        return directory.get(found[0]["id"], edit)

    def search(where: str):
        def go(args: dict) -> str:
            query = str(args.get("query") or "").strip()
            found = directory.find(query, where, str(args.get("tag") or ""), limit=25)
            if not found:
                return "No contacts match." if query else "There are no contacts yet."
            return "\n".join(line(c) for c in found)

        return go

    def read_contact(args: dict) -> str:
        c = directory.detail(resolve(str(args.get("contact") or ""))["id"])
        out = [line(c)]
        parts = ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in c["names"].items() if v)
        if parts:
            out.append(f"  name parts: {parts}")
        for f in c["fields"]:
            label = f" ({f['label']})" if f["label"] else ""
            private = (
                ", private" if c["mine"] and c["visibility"] == "public" and not f["public"] else ""
            )
            out.append(f"  {f['kind']}{label}: {f['value']}{private}")
        if c["tags"]:
            out.append("  tags: " + ", ".join(c["tags"]))
        for r in c["relations"]:
            out.append(f"  {r['label']} {r['other']['name']} (id {r['other']['id']})")
        if c["notes"]:
            out.append("  notes: " + c["notes"][:1500])
        return "\n".join(out)

    def add_contact(args: dict) -> str:
        name = str(args.get("name") or "").strip()
        same = [c for c in directory.find(name, "mine") if fold(c["name"]) == fold(name)]
        if same and not args.get("even_if_exists"):
            return (
                f"{name} is already a contact (id {same[0]['id']}). Use update_contact to add to "
                "it, or call again with even_if_exists=true if it's a different person."
            )
        c = directory.create(
            {
                "name": name,
                "names": args.get("names") or None,
                "fields": args.get("fields") or [],
                "notes": str(args.get("notes") or ""),
                "tags": args.get("tags") or [],
                "visibility": "public" if args.get("public") else "private",
            }
        )
        return "Saved: " + line(c)

    def update_contact(args: dict) -> str:
        c = resolve(str(args.get("contact") or ""), edit=True)
        if args.get("fields") or args.get("remove"):
            directory.add_fields(c["id"], args.get("fields") or [], args.get("remove") or [])
        patch: dict = {}
        if args.get("name"):
            patch["name"] = str(args["name"])
        if args.get("names"):
            patch["names"] = dict(args["names"])
        if args.get("notes") is not None:
            patch["notes"] = str(args["notes"])
        if args.get("add_notes"):
            current = directory.db.contact(c["id"])["notes"]
            patch["notes"] = "\n\n".join(n for n in (current, str(args["add_notes"])) if n.strip())
        if args.get("tags") is not None:
            patch["tags"] = list(args["tags"])
        if args.get("public") is not None:
            patch["visibility"] = "public" if args["public"] else "private"
        if patch:
            directory.update(c["id"], patch)
        return "Updated: " + line(directory.one(directory.db.contact(c["id"])))

    def relate_contacts(args: dict) -> str:
        a = resolve(str(args.get("from") or ""), edit=True)
        b = resolve(str(args.get("to") or ""))
        directory.relate(a["id"], b["id"], str(args.get("type") or ""))
        return f"Linked: {a['name']} {RELATIONS[str(args['type'])][0]} {b['name']}."

    def upcoming_birthdays(args: dict) -> str:
        days = max(1, min(int(args.get("days") or 30), 366))
        found = directory.birthdays(days)
        if not found:
            return f"No birthdays in the next {days} days."
        return "\n".join(
            f"- {b['contact']['name']}: {b['date']}"
            + (f", turning {b['age']}" if b["age"] else "")
            + (" (today)" if b["in_days"] == 0 else f" (in {b['in_days']} days)")
            for b in found
        )

    def who_is(args: dict) -> str:
        names = [n.strip().lstrip("@") for n in str(args.get("usernames") or "").split(",")]
        found = directory.people([n for n in names if n])
        lines = []
        for n in [n for n in names if n]:
            p = found.get(n.lower())
            lines.append(
                f"- @{n}: {p['name']}"
                + (f" ({p['title']})" if p["title"] else "")
                + f", card id {p['card']}"
                if p
                else f"- @{n}: no card you can see"
            )
        return "\n".join(lines) or "Name at least one username."

    def link_contact(args: dict) -> str:
        c = resolve(str(args.get("contact") or ""), edit=True)
        user = str(args.get("username") or "").strip().lstrip("@") or None
        out = directory.link(c["id"], user)
        if out["linked"]:
            return f"Linked {c['name']} to @{out['linked']['username']}'s own card."
        return f"{c['name']} is no longer linked to a member's card."

    def own_immich() -> tuple[Immich, str]:
        owner = directory.mine()
        if immich is None or not immich.status(owner).get("connected"):
            raise DirectoryError(
                "The person hasn't connected their Immich; they can in Directory's Settings."
            )
        return immich, owner

    async def contact_photos(args: dict) -> str:
        c = resolve(str(args.get("contact") or ""), edit=True)
        im, owner = own_immich()
        if not c.get("immich_id"):
            raise DirectoryError(f"{c['name']} isn't linked to Immich yet; link_immich first.")
        limit = max(1, min(int(args.get("limit") or 6), 24))
        photos = await im.photos(owner, c["immich_type"], c["immich_id"], limit)
        where = im.open_url(owner, c["immich_type"], c["immich_id"])
        if not photos:
            return f"Immich has no photos of {c['name']} yet. All of them: {where}"
        lines = [f"- {(p['taken_at'] or '')[:10] or 'undated'}: {p['open_url']}" for p in photos]
        return f"Newest photos of {c['name']} in Immich (all: {where}):\n" + "\n".join(lines)

    async def link_immich(args: dict) -> str:
        c = resolve(str(args.get("contact") or ""), edit=True)
        im, owner = own_immich()
        name = str(args.get("immich_name") or "").strip() or c["name"]
        found = await im.people(owner, name)
        exact = [p for p in found if fold(p["name"]) == fold(name)]
        if len(exact) != 1:
            options = ", ".join(p["name"] for p in found[:8])
            if not found:
                return f"Immich has no named person matching {name!r}. Name them in Immich first."
            return f"More than one or no exact match for {name!r}; pick one of: {options}"
        p = exact[0]
        directory.link_immich(c["id"], "person", p["id"], p["name"])
        return (
            f"Linked {c['name']} to {p['name']} in Immich; new photos of them show up on their own."
        )

    def delete_contact(args: dict) -> str:
        c = resolve(str(args.get("contact") or ""), edit=True)
        directory.delete(c["id"], bool(args.get("not_person")))
        return f"Deleted {c['name']}. The person can undo it in Directory's Activity."

    def merge_contacts(args: dict) -> str:
        gone = resolve(str(args.get("duplicate") or ""), edit=True)
        keep = resolve(str(args.get("into") or ""), edit=True)
        out = directory.merge(gone["id"], keep["id"])
        return f"Merged {gone['name']} into {out['name']}. The person can undo it in Activity."

    return [
        McpTool(
            "search_contacts", "Search contacts",
            "Find people by name, organization, email, phone, tag or notes, in the person's own "
            "contacts and the public Directory. Empty query lists them.",
            run(search("all")),
            {"query": {"type": "string"}, "tag": {"type": "string"}},
            read_only=True,
        ),
        McpTool(
            "search_directory", "Search the public Directory",
            "Find people in the public Directory only: members' own cards and contacts people "
            "shared, with their public details.",
            run(search("directory")),
            {"query": {"type": "string"}, "tag": {"type": "string"}},
            read_only=True,
        ),
        McpTool(
            "read_contact", "Read a contact",
            "Every detail of a contact you can see, its tags, relationships and notes.",
            run(read_contact), {"contact": CONTACT}, ["contact"], read_only=True,
        ),
        McpTool(
            "upcoming_birthdays", "Upcoming birthdays",
            "Birthdays coming up among the person's contacts and the Directory.",
            run(upcoming_birthdays),
            {"days": {"type": "integer", "description": "How far ahead, default 30"}},
            read_only=True,
        ),
        McpTool(
            "add_contact", "Add a contact",
            "Save a new contact for the person, private unless they asked to make it public.",
            run(add_contact),
            {
                "name": {"type": "string"},
                "names": NAMES,
                "fields": FIELDS,
                "notes": {"type": "string"},
                "tags": {"type": "array", "items": {"type": "string"}},
                "public": {"type": "boolean", "description": "Only if the person asked"},
                "even_if_exists": {"type": "boolean"},
            },
            ["name"],
        ),
        McpTool(
            "update_contact", "Update a contact",
            "Add details to one of the person's contacts (ones it has are skipped), remove "
            "details by value, rename it, change notes or tags, or make it public or private.",
            run(update_contact),
            {
                "contact": CONTACT,
                "fields": FIELDS,
                "remove": {"type": "array", "items": {"type": "string"},
                           "description": "Values of details to remove"},  # fmt: skip
                "name": {"type": "string"},
                "names": NAMES,
                "notes": {"type": "string", "description": "Replaces the notes"},
                "add_notes": {"type": "string", "description": "Added to the notes"},
                "tags": {"type": "array", "items": {"type": "string"}, "description": "Replaces the tags"},
                "public": {"type": "boolean", "description": "Only if the person asked"},
            },
            ["contact"],
        ),
        McpTool(
            "relate_contacts", "Relate two contacts",
            "Record how two people are related, e.g. Sam manages Kim. The relationship is "
            "private to the person.",
            run(relate_contacts),
            {
                "from": CONTACT,
                "to": CONTACT,
                "type": {"type": "string", "enum": list(RELATIONS),
                         "description": "; ".join(f"{k}: {v[0]}" for k, v in RELATIONS.items())},  # fmt: skip
            },
            ["from", "to", "type"],
        ),
        McpTool(
            "who_is", "Who is a member",
            "Names, roles and card ids for usernames seen in other apps (comma-separated).",
            run(who_is), {"usernames": {"type": "string"}}, ["usernames"], read_only=True,
        ),
        McpTool(
            "link_contact", "Link a contact to a member's card",
            "Tie one of the person's contacts to the own card of someone on this install, so "
            "their public details show on it and stay current. Empty username unlinks.",
            run(link_contact),
            {"contact": CONTACT, "username": {"type": "string"}},
            ["contact"],
        ),
        McpTool(
            "contact_photos", "Recent photos of a contact",
            "The newest photos of one of the person's contacts in their own Immich, as links. "
            "The contact must be linked to an Immich person or album (link_immich).",
            run(contact_photos),
            {"contact": CONTACT, "limit": {"type": "integer", "description": "1-24, default 6"}},
            ["contact"], read_only=True,
        ),
        McpTool(
            "link_immich", "Link a contact to their face in Immich",
            "Tie one of the person's contacts to the person their Immich recognises by face, "
            "found by name (the contact's own name unless immich_name is given).",
            run(link_immich),
            {"contact": CONTACT, "immich_name": {"type": "string"}},
            ["contact"],
        ),
        McpTool(
            "delete_contact", "Delete a contact",
            "Delete one of the person's contacts (they can undo it). Only when they ask. "
            "not_person: it isn't a person at all (a character, a code name), so Brain stops "
            "treating it as one.",
            run(delete_contact), {"contact": CONTACT, "not_person": {"type": "boolean"}},
            ["contact"], destructive=True,
        ),
        McpTool(
            "merge_contacts", "Mark a contact as a duplicate",
            "Fold a duplicate contact into the one to keep (their own card included): details, "
            "tags, notes and relationships move over. Only when the person says they're the "
            "same. Undoable.",
            run(merge_contacts), {"duplicate": CONTACT, "into": CONTACT},
            ["duplicate", "into"], destructive=True,
        ),
    ]  # fmt: skip
