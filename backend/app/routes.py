"""Directory's web API (``/api``) and the MCP endpoint (``/mcp``)."""

import base64
import binascii
from typing import Literal

import httpx
from amy_common.create import CreateIn, created
from amy_common.fetch import FetchError
from amy_common.identity import current
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from app import __version__, search_api
from app.directory import RELATIONS, Directory, DirectoryError
from app.immich import Immich, ImmichError, as_photo
from app.security import require_api_key
from app.vcard import parse_csv, parse_vcards, to_csv, to_vcard

public = APIRouter()
router = APIRouter(prefix="/api", dependencies=[Depends(require_api_key)])
mcp = APIRouter(dependencies=[Depends(require_api_key)])

Visibility = Literal["private", "public"]
Where = Literal["all", "mine", "directory"]


def _dir(request: Request) -> Directory:
    return request.app.state.directory


def _run(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except DirectoryError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


@public.get("/health")
async def health() -> dict:
    return {"status": "ok", "version": __version__}


@router.get("/system")
async def system(request: Request) -> dict:
    d = _dir(request)
    person = d.person()
    card = d.ensure_member(person) if person else None
    return {
        "version": __version__,
        "accounts": bool(request.app.state.settings.hub_secret),
        "me": {"username": person, "card": card["id"] if card else None} if person else None,
        "counts": d.counts(),
        "relations": [{"id": k, "label": v[0], "reverse": v[1]} for k, v in RELATIONS.items()],
    }


class FieldIn(BaseModel):
    kind: str = Field(max_length=20)
    value: str = Field(max_length=2000)
    label: str = Field(default="", max_length=60)
    public: bool | None = None


class NamesIn(BaseModel):
    prefix: str | None = Field(default=None, max_length=100)
    given: str | None = Field(default=None, max_length=100)
    middle: str | None = Field(default=None, max_length=100)
    family: str | None = Field(default=None, max_length=100)
    suffix: str | None = Field(default=None, max_length=100)
    phonetic_given: str | None = Field(default=None, max_length=100)
    phonetic_middle: str | None = Field(default=None, max_length=100)
    phonetic_family: str | None = Field(default=None, max_length=100)


class ContactIn(BaseModel):
    name: str = Field(default="", max_length=200)
    names: NamesIn | None = None
    name_auto: bool | None = None
    fields: list[FieldIn] = Field(default_factory=list, max_length=100)
    notes: str = Field(default="", max_length=20000)
    tags: list[str] = Field(default_factory=list, max_length=20)
    photo: str = Field(default="", max_length=400_000)
    visibility: Visibility = "private"


class ContactPatch(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    names: NamesIn | None = None
    name_auto: bool | None = None
    fields: list[FieldIn] | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=20000)
    tags: list[str] | None = Field(default=None, max_length=20)
    photo: str | None = Field(default=None, max_length=400_000)
    visibility: Visibility | None = None


@router.get("/contacts")
async def contacts(
    request: Request, q: str = "", where: Where = "all", tag: str = ""
) -> list[dict]:
    return _run(_dir(request).find, q, where, tag)


@router.get("/directory")
async def directory(request: Request, q: str = "", tag: str = "") -> list[dict]:
    return _run(_dir(request).find, q, "directory", tag)


@router.get("/directory/{contact_id}")
async def directory_contact(request: Request, contact_id: str) -> dict:
    d = _dir(request)
    c = _run(d.get, contact_id)
    if c["visibility"] != "public":
        raise HTTPException(404, "No such contact.")
    return d.one(c)


@router.post("/contacts", status_code=201)
async def create(request: Request, body: ContactIn) -> dict:
    return _run(_dir(request).create, body.model_dump())


@router.get("/create")
async def create_kinds() -> dict:
    """What Home's New menu can make here (AMY-267, ``amy_common.create``)."""
    return {"kinds": ["contact"]}


@router.post("/create/{kind}", status_code=201)
async def create_from_home(request: Request, kind: str, body: CreateIn) -> dict:
    """A private contact made from Home's New menu (``title`` is the name, ``text`` notes),
    opened right on its card."""
    if kind != "contact":
        raise HTTPException(404, f"Directory can't make a {kind} from Home.")
    data = ContactIn(name=body.title or "New contact", notes=body.text).model_dump()
    c = _run(_dir(request).create, data)
    return created({"id": c["id"], "title": c.get("name") or "", "open": f"/c/{c['id']}"})


@router.get("/contacts/removed")
async def removed(request: Request, ids: str = "") -> dict:
    """Which of these contacts were deleted (and whether as "not a person")."""
    return {"removed": _run(_dir(request).removed, [i for i in ids.split(",") if i])}


@router.get("/contacts/{contact_id}")
async def contact(request: Request, contact_id: str) -> dict:
    return _run(_dir(request).detail, contact_id)


@router.patch("/contacts/{contact_id}")
async def update(request: Request, contact_id: str, body: ContactPatch) -> dict:
    patch = body.model_dump(exclude_unset=True)
    d = _dir(request)
    _run(d.update, contact_id, patch)
    return _run(d.detail, contact_id)


@router.delete("/contacts/{contact_id}", status_code=204)
async def delete(request: Request, contact_id: str, not_person: bool = False) -> Response:
    """Delete a contact. ``not_person`` says it isn't a person at all, which Brain reads so it
    stops treating them as one. The ``X-Activity-Id`` header is the change, for undoing it."""
    activity_id = _run(_dir(request).delete, contact_id, not_person)
    return Response(status_code=204, headers={"X-Activity-Id": activity_id})


@router.get("/contacts.csv")
async def contacts_csv(request: Request, where: Where = "mine") -> Response:
    found = _run(_dir(request).find, "", where)
    return Response(
        to_csv(found), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="contacts.csv"'},
    )  # fmt: skip


@router.post("/contacts/{contact_id}/copy", status_code=201)
async def copy(request: Request, contact_id: str) -> dict:
    return _run(_dir(request).copy, contact_id)


def _vcf(text: str, filename: str) -> Response:
    return Response(
        text,
        media_type="text/vcard; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/contacts/{contact_id}/vcard")
async def vcard(request: Request, contact_id: str) -> Response:
    d = _dir(request)
    c = _run(d.detail, contact_id)
    safe = "".join(ch for ch in c["name"] if ch.isalnum() or ch in " -_").strip() or "contact"
    return _vcf(to_vcard(c), f"{safe}.vcf")


@router.get("/vcards")
async def vcards(request: Request, where: Where = "mine") -> Response:
    d = _dir(request)
    found = _run(d.export) if where == "mine" else _run(d.find, "", where)
    return _vcf("".join(to_vcard(c) for c in found), "contacts.vcf")


class ImportIn(BaseModel):
    format: Literal["vcard", "csv"]
    text: str = Field(max_length=20_000_000)
    visibility: Visibility = "private"


@router.post("/import")
async def import_contacts(request: Request, body: ImportIn) -> dict:
    try:
        items = parse_vcards(body.text) if body.format == "vcard" else parse_csv(body.text)
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(400, f"Couldn't read that file: {exc}") from exc
    if not items:
        raise HTTPException(400, "No contacts found in that file.")
    return _run(_dir(request).import_contacts, items, body.visibility)


@router.get("/tags")
async def tags(request: Request) -> list[dict]:
    return _run(_dir(request).tags)


@router.get("/birthdays")
async def birthdays(request: Request, days: int = 60) -> list[dict]:
    return _run(_dir(request).birthdays, max(1, min(days, 366)))


@router.get("/duplicates")
async def duplicates(request: Request) -> list[dict]:
    return _run(_dir(request).duplicates)


class MergeIn(BaseModel):
    merge: str = Field(max_length=40)
    into: str = Field(max_length=40)


@router.post("/duplicates/merge")
async def merge(request: Request, body: MergeIn) -> dict:
    return _run(_dir(request).merge, body.merge, body.into)


class PairIn(BaseModel):
    a: str = Field(max_length=40)
    b: str = Field(max_length=40)


@router.post("/duplicates/dismiss", status_code=204)
async def dismiss(request: Request, body: PairIn) -> Response:
    _run(_dir(request).not_duplicate, body.a, body.b)
    return Response(status_code=204)


class FieldsIn(BaseModel):
    fields: list[FieldIn] = Field(default_factory=list, max_length=100)
    remove: list[str] = Field(default_factory=list, max_length=100)


@router.post("/contacts/{contact_id}/fields")
async def add_fields(request: Request, contact_id: str, body: FieldsIn) -> dict:
    """Add details to a contact (ones it has are skipped) and remove details by value."""
    fields = [f.model_dump() for f in body.fields]
    d = _dir(request)
    _run(d.add_fields, contact_id, fields, body.remove)
    return _run(d.detail, contact_id)


@router.get("/member-matches")
async def member_matches(request: Request) -> list[dict]:
    return _run(_dir(request).member_matches)


class LinkIn(BaseModel):
    username: str | None = Field(default=None, max_length=60)


@router.post("/contacts/{contact_id}/link")
async def link(request: Request, contact_id: str, body: LinkIn) -> dict:
    return _run(_dir(request).link, contact_id, body.username)


@router.get("/people")
async def people(
    request: Request, u: list[str] = Query(default=[], max_length=200), public: bool = False
) -> dict:
    """Names, small photos and card ids for usernames (other apps show people with these).
    ``public=1`` leaves out cards their owner made private, for apps showing them to anyone."""
    found = _run(_dir(request).people, [x for v in u for x in v.split(",")], public)
    return {"people": found}


class RelationIn(BaseModel):
    from_id: str = Field(max_length=40)
    to_id: str = Field(max_length=40)
    type: str = Field(max_length=30)


@router.get("/relations")
async def relations(request: Request) -> list[dict]:
    return _run(_dir(request).relations)


@router.post("/relations", status_code=201)
async def relate(request: Request, body: RelationIn) -> dict:
    return _run(_dir(request).relate, body.from_id, body.to_id, body.type)


@router.delete("/relations/{relation_id}", status_code=204)
async def unrelate(request: Request, relation_id: str) -> Response:
    _run(_dir(request).unrelate, relation_id)
    return Response(status_code=204)


@router.get("/activity")
async def activity(request: Request) -> list[dict]:
    return _run(_dir(request).activity)


@router.post("/activity/{activity_id}/undo", status_code=204)
async def undo(request: Request, activity_id: str) -> Response:
    _run(_dir(request).undo, activity_id)
    return Response(status_code=204)


@router.get("/me/export")
async def my_export(request: Request) -> dict:
    d = _dir(request)
    return {"contacts": [c | {"relations": d.relations_of(d.db.contact(c["id"]))} for c in _run(d.export)],
            "activity": _run(d.activity, 500)}  # fmt: skip


def _immich(request: Request) -> Immich:
    return request.app.state.immich


async def _irun(coro):
    """Run an Immich call: anything that goes wrong reaching Immich is a message to show,
    never a server error (AMY-258)."""
    try:
        return await coro
    except (ImmichError, DirectoryError) as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    except FetchError as exc:
        raise HTTPException(502, f"Couldn't reach Immich: {exc}") from exc
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        raise HTTPException(502, f"Couldn't reach Immich ({type(exc).__name__}).") from exc


def _picture(raw: bytes, media: str) -> Response:
    return Response(raw, media_type=media, headers={"Cache-Control": "private, max-age=3600"})


class ImmichIn(BaseModel):
    url: str = Field(default="", max_length=500)
    api_key: str = Field(min_length=1, max_length=200)


@router.get("/immich")
async def immich_status(request: Request) -> dict:
    """Whether the caller's Immich is connected, and where (the key is never sent back), and the
    hosts inside the network an Immich may be at, which an admin may change."""
    d = _dir(request)
    im = _immich(request)
    return im.status(_run(d.mine)) | {"hosts": im.hosts(), "can_allow": _is_admin(d)}


def _is_admin(d: Directory) -> bool:
    return d.person() is not None and current().admin


class HostsIn(BaseModel):
    hosts: list[str] = Field(default_factory=list, max_length=50)


@router.put("/immich/hosts")
async def immich_hosts(request: Request, body: HostsIn) -> dict:
    """Hosts inside the network that people's Immich addresses may point at (admins only)."""
    d = _dir(request)
    if not _is_admin(d):
        raise HTTPException(403, "Only an admin can let Directory reach into the network.")
    try:
        return _immich(request).set_hosts(body.hosts, d.person() or "")
    except ImmichError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


def _person_only(d: Directory) -> str:
    if d.person() is None:
        raise HTTPException(403, "Only a person can connect their own Immich.")
    return d.mine()


@router.put("/immich")
async def immich_connect(request: Request, body: ImmichIn) -> dict:
    owner = _person_only(_dir(request))
    return await _irun(_immich(request).connect_account(owner, body.url, body.api_key))


@router.delete("/immich", status_code=204)
async def immich_disconnect(request: Request) -> Response:
    _immich(request).disconnect(_person_only(_dir(request)))
    return Response(status_code=204)


@router.get("/immich/people")
async def immich_people(
    request: Request, q: str = "", limit: int = 30, unnamed: bool = False
) -> list[dict]:
    """People in my Immich; ``unnamed`` also lists faces nobody has named yet."""
    owner = _run(_dir(request).mine)
    found = await _irun(_immich(request).people(owner, q, unnamed))
    return found[: max(1, min(limit, 500))]


@router.get("/immich/people/{person_id}/summary")
async def immich_person_summary(request: Request, person_id: str) -> dict:
    """How many of my photos a person (named or not) is in, and some albums they're in."""
    owner = _run(_dir(request).mine)
    return await _irun(_immich(request).summary(owner, person_id))


@router.get("/immich/albums")
async def immich_albums(request: Request, q: str = "", limit: int = 30) -> list[dict]:
    owner = _run(_dir(request).mine)
    found = await _irun(_immich(request).albums(owner, q))
    return found[: max(1, min(limit, 200))]


@router.get("/immich/people/{person_id}/face")
async def immich_face(request: Request, person_id: str) -> Response:
    owner = _run(_dir(request).mine)
    return _picture(*await _irun(_immich(request).image(owner, "person", person_id)))


@router.get("/immich/assets/{asset_id}/thumbnail")
async def immich_thumbnail(request: Request, asset_id: str, size: str = "thumbnail") -> Response:
    owner = _run(_dir(request).mine)
    return _picture(*await _irun(_immich(request).image(owner, "asset", asset_id, size)))


def _linked(d: Directory, contact_id: str) -> dict:
    c = _run(d.get, contact_id, True)
    if not c.get("immich_id"):
        raise HTTPException(409, f"{c['name']} isn't linked to Immich.")
    return c


class ImmichLinkIn(BaseModel):
    type: Literal["person", "album"]
    id: str = Field(min_length=8, max_length=64)


@router.post("/contacts/{contact_id}/immich")
async def immich_link(request: Request, contact_id: str, body: ImmichLinkIn) -> dict:
    """Link one of my contacts to a person or album in my Immich. For a person Immich has a
    birthday for, and the contact has none, ``immich_birthday`` offers it."""
    d = _dir(request)
    _run(d.get, contact_id, True)
    owner = _run(d.mine)
    found = await _irun(_immich(request).lookup(owner, body.type, body.id))
    out = _run(d.link_immich, contact_id, body.type, found["id"], found["name"])
    has_birthday = any(f["kind"] == "birthday" for f in out["fields"])
    out["immich_birthday"] = None if has_birthday else found["birth_date"]
    return out


@router.delete("/contacts/{contact_id}/immich")
async def immich_unlink(request: Request, contact_id: str) -> dict:
    return _run(_dir(request).link_immich, contact_id, None)


@router.get("/contacts/{contact_id}/immich/photos")
async def immich_photos(request: Request, contact_id: str, limit: int = 24) -> dict:
    d = _dir(request)
    c = _linked(d, contact_id)
    im = _immich(request)
    owner = _run(d.mine)
    photos = await _irun(im.photos(owner, c["immich_type"], c["immich_id"], limit))
    return {
        "type": c["immich_type"],
        "name": c["immich_name"],
        "open_url": im.open_url(owner, c["immich_type"], c["immich_id"]),
        "photos": photos,
    }


@router.get("/contacts/{contact_id}/face")
async def contact_face(request: Request, contact_id: str) -> Response:
    """A contact's picture for other apps (Brain, Home): their photo, or else the face of the
    Immich person they're linked to. Directory keeps the Immich connection; callers never do."""
    d = _dir(request)
    c = _run(d.get, contact_id)
    head, _, data = (c["photo"] or "").partition(",")
    if head.startswith("data:image/") and head.endswith(";base64"):
        try:
            return _picture(base64.b64decode(data, validate=True), head[5:].split(";")[0])
        except (binascii.Error, ValueError):
            pass
    if c["owner"] == _run(d.mine) and c.get("immich_type") == "person" and c.get("immich_id"):
        owner = _run(d.mine)
        return _picture(*await _irun(_immich(request).image(owner, "person", c["immich_id"])))
    raise HTTPException(404, f"There's no picture of {c['name']}.")


@router.get("/contacts/{contact_id}/face/small")
async def contact_face_small(request: Request, contact_id: str) -> Response:
    """A small square picture of a contact, for lists such as Home's search and My day."""
    c = _run(_dir(request).get, contact_id)
    head, _, data = (c.get("thumb") or "").partition(",")
    if head.startswith("data:image/") and head.endswith(";base64"):
        try:
            return _picture(base64.b64decode(data, validate=True), head[5:].split(";")[0])
        except (binascii.Error, ValueError):
            pass
    return await contact_face(request, contact_id)


@router.get("/my-day")
async def my_day(request: Request) -> dict:
    """Home's My day card: birthdays this week (AMY-236)."""
    return _run(search_api.my_day, _dir(request))


class ImmichPhotoIn(BaseModel):
    asset_id: str | None = Field(default=None, max_length=64)


@router.post("/contacts/{contact_id}/immich/photo")
async def immich_use_photo(request: Request, contact_id: str, body: ImmichPhotoIn) -> dict:
    """Use a photo from Immich as the contact's photo: one of their photos (``asset_id``), or
    the face Immich shows for the linked person."""
    d = _dir(request)
    c = _linked(d, contact_id)
    owner = _run(d.mine)
    if body.asset_id:
        raw, _ = await _irun(_immich(request).image(owner, "asset", body.asset_id, "preview"))
    elif c["immich_type"] == "person":
        raw, _ = await _irun(_immich(request).image(owner, "person", c["immich_id"]))
    else:
        raise HTTPException(400, "Pick one of the album's photos.")
    try:
        photo = as_photo(raw)
    except ImmichError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    _run(d.update, contact_id, {"photo": photo})
    return _run(d.detail, contact_id)


@mcp.post("/mcp")
async def mcp_post(request: Request) -> Response:
    return await request.app.state.mcp.handle(request)


@public.get("/mcp")
async def mcp_get() -> Response:
    return Response(status_code=405, headers={"Allow": "POST"})
