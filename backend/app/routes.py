"""Directory's web API (``/api``) and the MCP endpoint (``/mcp``)."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from app import __version__
from app.directory import RELATIONS, Directory, DirectoryError
from app.security import require_api_key
from app.vcard import parse_csv, parse_vcards, to_vcard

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


class ContactIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    fields: list[FieldIn] = Field(default_factory=list, max_length=100)
    notes: str = Field(default="", max_length=20000)
    tags: list[str] = Field(default_factory=list, max_length=20)
    photo: str = Field(default="", max_length=400_000)
    visibility: Visibility = "private"


class ContactPatch(BaseModel):
    name: str | None = Field(default=None, max_length=200)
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
async def delete(request: Request, contact_id: str) -> Response:
    _run(_dir(request).delete, contact_id)
    return Response(status_code=204)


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
    return _run(_dir(request).add_fields, contact_id, fields, body.remove)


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


@mcp.post("/mcp")
async def mcp_post(request: Request) -> Response:
    return await request.app.state.mcp.handle(request)


@public.get("/mcp")
async def mcp_get() -> Response:
    return Response(status_code=405, headers={"Allow": "POST"})
