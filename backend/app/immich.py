"""A person's own Immich (self-hosted photos), so a contact can show photos of them (AMY-211).

Immich isn't part of the suite. An admin links it once in the Admin Dashboard (Settings → Linked
services, AMY-252): the hub then gives Directory its address (``AMY_IMMICH_URL``) and lets it
reach that host. Each person connects with an API key they make in Immich. Without a linked
Immich, each person types the address too, as before. The key belongs to that person, is kept
on the server, and is never sent back. Every request uses it, so Directory only ever sees what
that person can see in Immich. A contact is linked to an Immich **person** (the faces Immich
recognises, so new photos show up by themselves) or to an **album**.

The address is typed by a person, so the server must not be used to reach into its own network:
it's reached with the suite's one safe fetch (``amy_common.fetch``, AMY-191): only http(s), no
redirects, size and time limits, and the name resolved once and pinned to the public address
that was checked, unless an admin allows the host, in Directory's Settings or with
``AMY_FETCH_ALLOW_HOSTS`` (or the older ``AMY_DIRECTORY_ALLOW_HOSTS``). A home Immich is inside
the network, so it needs allowing.
"""

import base64
import io
import ipaddress
import json
import logging
import re
import sqlite3
import time
from contextlib import contextmanager
from json import dumps
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from amy_common.fetch import Allow, FetchError, clean_address, safe_fetch

log = logging.getLogger(__name__)
SECONDS = 10
MAX_JSON = 8 << 20
MAX_IMAGE = 8 << 20
ID = re.compile(r"^[0-9a-fA-F-]{8,64}$")
PHOTO_SIDE = 512
MAX_PHOTO = 300_000
PAGES = {"person": "people", "album": "albums", "asset": "photos"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS immich (
    owner TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    api_key TEXT NOT NULL,
    user_name TEXT NOT NULL DEFAULT '',
    user_email TEXT NOT NULL DEFAULT '',
    connected_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS allowed_hosts (
    host TEXT PRIMARY KEY,
    added_by TEXT NOT NULL,
    added_at REAL NOT NULL
);
"""
LOCAL_NAMES = {"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"}
HOST = re.compile(r"^[a-z0-9]([a-z0-9-]{0,62}\.)*[a-z0-9-]{1,63}$|^[0-9a-f:.]+$")


class ImmichError(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def is_local(host: str) -> bool:
    """Whether ``host`` means this container: inside Docker, localhost is never the server."""
    h = host.lower().strip("[]").rstrip(".")
    if h in LOCAL_NAMES or h.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_loopback or ip.is_unspecified


LOCAL_HINT = (
    "localhost means Directory's own container here, not your server, so Immich can never be "
    "reached at it. Use the address you open Immich at from another computer, such as "
    "http://192.168.1.10:2283, or ask an admin to link Immich in the Admin Dashboard (Settings → "
    "Linked services)."
)


def clean_url(url: str) -> str:
    """The Immich address as its base (``https://photos.example.com``), whatever page of Immich
    was pasted."""
    try:
        url = clean_address(url)
    except FetchError as exc:
        raise ImmichError(f"Immich's address: {exc}") from None
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ImmichError("Immich's address starts with http:// or https://.")
    if parts.username or parts.password:
        raise ImmichError("Leave the user name and password out of the address.")
    if is_local(parts.hostname):
        raise ImmichError(LOCAL_HINT)
    path = parts.path.rstrip("/")
    for tail in ("/api", "/photos", "/people", "/albums", "/explore", "/search", "/auth/login"):
        if tail in path:
            path = path[: path.index(tail)]
    return f"{parts.scheme}://{parts.netloc}{path}"


def checked_id(value: str) -> str:
    if not ID.match(value or ""):
        raise ImmichError("That isn't an Immich id.", 404)
    return value


def as_photo(raw: bytes) -> str:
    """An image from Immich as a contact photo: a JPEG data URL, at most 512px and 300 KB."""
    from PIL import Image, ImageOps

    try:
        with Image.open(io.BytesIO(raw)) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((PHOTO_SIDE, PHOTO_SIDE))
            for quality in (85, 75, 60, 45):
                out = io.BytesIO()
                im.save(out, "JPEG", quality=quality)
                url = "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()
                if len(url) <= MAX_PHOTO:
                    return url
    except Exception as exc:
        raise ImmichError("Immich sent a picture Directory couldn't read.") from exc
    raise ImmichError("That picture is too big to use as a contact photo.")


class Immich:
    def __init__(self, path: Path, allow: set[str], linked_url: str | None = None):
        self.path = path
        self.env_allow = allow
        self.linked_url: str | None = None
        self.linked_error: str | None = None
        if linked_url:
            try:
                self.linked_url = clean_url(linked_url)
            except ImmichError as exc:
                self.linked_error = str(exc)
                log.warning("The linked Immich address isn't usable: %s", exc)
        self.transport: httpx.AsyncBaseTransport | None = None
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    @property
    def allow(self) -> set[str]:
        """Hosts inside the network an Immich address may point at: the install setting's, and
        the ones admins allowed in Settings."""
        with self.connect() as db:
            saved = {r[0] for r in db.execute("SELECT host FROM allowed_hosts")}
        linked = {(urlsplit(self.linked_url).hostname or "").lower()} if self.linked_url else set()
        return self.env_allow | saved | (linked - {""})

    def base(self, row: dict) -> str:
        """Where a person's Immich is: the one the admin linked, else the address they typed."""
        return self.linked_url or row["url"]

    def hosts(self) -> dict:
        with self.connect() as db:
            saved = sorted(r[0] for r in db.execute("SELECT host FROM allowed_hosts"))
        return {"saved": saved, "from_setting": sorted(self.env_allow)}

    def set_hosts(self, hosts: list[str], by: str) -> dict:
        """Replace the hosts admins allowed (the install setting's stay as they are)."""
        clean: list[str] = []
        for h in hosts:
            h = h.strip().lower()
            if "://" in h:
                h = urlsplit(h).hostname or ""
            h = h.split("/")[0].strip("[]").rstrip(".")
            if h.count(":") == 1:
                h = h.split(":")[0]
            if not h:
                continue
            if not HOST.match(h):
                raise ImmichError(f"'{h}' isn't a host name or address.")
            if h not in clean:
                clean.append(h)
        with self.connect() as db:
            db.execute("DELETE FROM allowed_hosts")
            for h in clean[:50]:
                db.execute(
                    "INSERT INTO allowed_hosts (host, added_by, added_at) VALUES (?, ?, ?)",
                    (h, by, time.time()),
                )
        return self.hosts()

    def _row(self, owner: str) -> dict | None:
        with self.connect() as db:
            row = db.execute("SELECT * FROM immich WHERE owner = ?", (owner,)).fetchone()
        return dict(row) if row else None

    def status(self, owner: str) -> dict:
        row = self._row(owner)
        linked = {"linked": bool(self.linked_url), "linked_url": self.linked_url or ""}
        if row is None:
            return {"connected": False} | linked
        return linked | {
            "connected": True,
            "url": self.base(row),
            "user": row["user_name"] or row["user_email"],
            "connected_at": row["connected_at"],
        }

    def _need(self, owner: str) -> dict:
        row = self._row(owner)
        if row is None:
            raise ImmichError("Connect your Immich first, under Settings.", 409)
        return row

    async def _call(self, base: str, key: str, method: str, path: str, *, image: bool = False,
                    params: dict | None = None,
                    json: dict | None = None) -> tuple[bytes, str]:  # fmt: skip
        limit = MAX_IMAGE if image else MAX_JSON
        headers = {"x-api-key": key, "Accept": "image/*" if image else "application/json"}
        content = None
        if json is not None:
            content = dumps(json).encode()
            headers["Content-Type"] = "application/json"
        if self.linked_error:
            raise ImmichError(
                f"The Immich address linked in the Admin Dashboard can't be used ("
                f"{self.linked_error}). An admin can fix it under Settings → Linked services.",
                502,
            )
        try:
            url = str(httpx.URL(base + path, params=params))
            host = urlsplit(base).hostname or base
        except (httpx.InvalidURL, ValueError) as exc:
            raise ImmichError(
                f"Immich's address isn't valid ({base}). Connect again with the address you "
                "open Immich at, such as http://192.168.1.10:2283.",
                502,
            ) from exc
        try:
            async with httpx.AsyncClient(transport=self.transport, timeout=SECONDS) as http:
                resp = await safe_fetch(url, http=http, allow=Allow.parse(self.allow),
                                        method=method, headers=headers, content=content,
                                        follow_redirects=False, max_bytes=limit,
                                        timeout=SECONDS, who="Directory")  # fmt: skip
        except FetchError as exc:
            if "inside your network" in str(exc):
                raise ImmichError(
                    f"{host} is inside your network, so Directory won't reach it until an admin "
                    f"allows {host} in Directory's Settings."
                ) from exc
            if "more than" in str(exc):
                raise ImmichError("Immich sent more than Directory will take.", 502) from exc
            if "Couldn't find" in str(exc):
                raise ImmichError(str(exc)) from exc
            if is_local(host):
                raise ImmichError(LOCAL_HINT, 502) from exc
            raise ImmichError(f"Couldn't reach Immich at {base} ({exc}).", 502) from exc
        if resp.status in (401, 403):
            raise ImmichError(
                "Immich didn't accept the API key. Make a new one in Immich "
                "(Account settings → API keys) and connect again.",
                502,
            )
        if resp.status == 404:
            raise ImmichError("Immich doesn't have that any more.", 404)
        if 300 <= resp.status < 400:
            raise ImmichError(
                "Immich's address redirects somewhere else. Use the address you "
                "open Immich at, as it appears after it loads.",
                502,
            )
        if resp.status >= 400:
            raise ImmichError(f"Immich answered {resp.status}.", 502)
        return resp.content, resp.headers.get("content-type", "")

    async def _json(self, owner: str, method: str, path: str, **kw):
        row = self._need(owner)
        raw, _ = await self._call(self.base(row), row["api_key"], method, path, **kw)
        try:
            return json.loads(raw)
        except ValueError as exc:
            raise ImmichError("Immich sent something Directory couldn't read.", 502) from exc

    async def connect_account(self, owner: str, url: str, api_key: str) -> dict:
        """Check the address and key against Immich, then keep them for this person. With a
        linked Immich, its address is used and ``url`` is ignored."""
        if not self.linked_url and not url.strip():
            raise ImmichError("Type the address you open Immich at.")
        base = self.linked_url or clean_url(url)
        key = api_key.strip()
        if not key or len(key) > 200 or any(c.isspace() for c in key):
            raise ImmichError("Paste the API key Immich showed when you made it.")
        raw, _ = await self._call(base, key, "GET", "/api/users/me")
        try:
            me = json.loads(raw)
        except ValueError as exc:
            raise ImmichError(
                "That address answered, but not like Immich. Check it opens Immich.", 502
            ) from exc
        if not isinstance(me, dict) or "id" not in me:
            raise ImmichError("That address answered, but not like Immich.", 502)
        with self.connect() as db:
            db.execute(
                "INSERT INTO immich (owner, url, api_key, user_name, user_email, connected_at) "
                "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(owner) DO UPDATE SET url = excluded.url, "
                "api_key = excluded.api_key, user_name = excluded.user_name, "
                "user_email = excluded.user_email, connected_at = excluded.connected_at",
                (owner, base, key, str(me.get("name") or "")[:200],
                 str(me.get("email") or "")[:200], time.time()),
            )  # fmt: skip
        return self.status(owner)

    def disconnect(self, owner: str) -> None:
        with self.connect() as db:
            db.execute("DELETE FROM immich WHERE owner = ?", (owner,))

    def open_url(self, owner: str, kind: str, ref: str) -> str:
        row = self._row(owner)
        if row is None:
            return ""
        return f"{self.base(row)}/{PAGES[kind]}/{ref}"

    async def people(self, owner: str, q: str = "", unnamed: bool = False) -> list[dict]:
        """Named people Immich recognised, best match for ``q`` first. ``unnamed`` also lists
        the faces nobody named yet, in Immich's own order (most photos first), after the named
        ones: Brain asks who they are (AMY-279)."""
        found: list[dict] = []
        faces: list[dict] = []
        for page in range(1, 21):
            data = await self._json(
                owner, "GET", "/api/people",
                params={"withHidden": "false", "page": page, "size": 500},
            )  # fmt: skip
            batch = data.get("people", []) if isinstance(data, dict) else []
            for p in batch:
                if not isinstance(p, dict) or not ID.match(str(p.get("id", ""))):
                    continue
                (found if (p.get("name") or "").strip() else faces).append(p)
            if not (isinstance(data, dict) and data.get("hasNextPage")):
                break
        named = rank(
            [{"id": p["id"], "name": p["name"].strip(), "birth_date": p.get("birthDate") or None,
              "open_url": self.open_url(owner, "person", p["id"])} for p in found],
            q,
        )  # fmt: skip
        if not unnamed or fold(q):
            return named
        return named + [
            {"id": p["id"], "name": "", "birth_date": p.get("birthDate") or None,
             "open_url": self.open_url(owner, "person", p["id"])}
            for p in faces
        ]  # fmt: skip

    async def summary(self, owner: str, ref: str, sample: int = 8) -> dict:
        """How many photos a person (named or not) is in, and some of the albums they're in:
        a few of their photos, spread over the years, are looked up in Immich's albums."""
        ref = checked_id(ref)
        p = await self._json(owner, "GET", f"/api/people/{ref}")
        stats = await self._json(owner, "GET", f"/api/people/{ref}/statistics")
        count = int((stats or {}).get("assets") or 0) if isinstance(stats, dict) else 0
        data = await self._json(
            owner, "POST", "/api/search/metadata",
            json={"personIds": [ref], "size": 250, "page": 1, "order": "desc",
                  "type": "IMAGE", "withDeleted": False},
        )  # fmt: skip
        items = [
            a for a in (((data or {}).get("assets") or {}).get("items") or [])
            if isinstance(a, dict) and ID.match(str(a.get("id", "")))
        ]  # fmt: skip
        step = max(1, len(items) // max(1, sample))
        picked = items[::step][:sample]
        albums: dict[str, dict] = {}
        for a in picked:
            got = await self._json(owner, "GET", "/api/albums", params={"assetId": a["id"]})
            for al in got if isinstance(got, list) else []:
                if isinstance(al, dict) and ID.match(str(al.get("id", ""))):
                    albums.setdefault(al["id"], {
                        "id": al["id"], "name": (al.get("albumName") or "").strip() or "Untitled",
                        "start_date": al.get("startDate") or None,
                    })  # fmt: skip
        taken = sorted(
            (a.get("localDateTime") or a.get("fileCreatedAt") or "") for a in items
        )  # fmt: skip
        return {
            "id": ref,
            "name": (p.get("name") or "").strip() if isinstance(p, dict) else "",
            "photos": max(count, len(items)),
            "albums": sorted(albums.values(), key=lambda al: al["start_date"] or "", reverse=True),
            "first_taken": next((t for t in taken if t), None),
            "last_taken": taken[-1] if taken and taken[-1] else None,
        }

    async def albums(self, owner: str, q: str = "") -> list[dict]:
        data = await self._json(owner, "GET", "/api/albums")
        albums = [a for a in data if isinstance(a, dict)] if isinstance(data, list) else []
        return rank(
            [{"id": a["id"], "name": (a.get("albumName") or "").strip() or "Untitled",
              "count": a.get("assetCount", 0), "open_url": self.open_url(owner, "album", a["id"]),
              "start_date": a.get("startDate") or None, "end_date": a.get("endDate") or None,
              "description": (a.get("description") or "").strip()[:500]}
             for a in albums],
            q,
        )  # fmt: skip

    async def lookup(self, owner: str, kind: str, ref: str) -> dict:
        """The name (and birthday, for a person) Immich has for a person or album."""
        ref = checked_id(ref)
        if kind == "person":
            p = await self._json(owner, "GET", f"/api/people/{ref}")
            return {"id": ref, "name": (p.get("name") or "").strip(),
                    "birth_date": p.get("birthDate") or None}  # fmt: skip
        a = await self._json(owner, "GET", f"/api/albums/{ref}", params={"withoutAssets": "true"})
        return {"id": ref, "name": (a.get("albumName") or "").strip() or "Untitled",
                "birth_date": None}  # fmt: skip

    async def photos(self, owner: str, kind: str, ref: str, limit: int = 24) -> list[dict]:
        """The newest photos of a person, or in an album."""
        ref = checked_id(ref)
        limit = max(1, min(limit, 100))
        if kind == "person":
            data = await self._json(
                owner, "POST", "/api/search/metadata",
                json={"personIds": [ref], "size": limit, "page": 1, "order": "desc",
                      "type": "IMAGE", "withDeleted": False},
            )  # fmt: skip
            items = ((data or {}).get("assets") or {}).get("items") or []
        else:
            data = await self._json(owner, "GET", f"/api/albums/{ref}")
            items = sorted(
                [a for a in (data or {}).get("assets") or [] if a.get("type", "IMAGE") == "IMAGE"],
                key=lambda a: a.get("localDateTime") or a.get("fileCreatedAt") or "",
                reverse=True,
            )
        return [
            {"id": a["id"], "taken_at": a.get("localDateTime") or a.get("fileCreatedAt"),
             "open_url": self.open_url(owner, "asset", a["id"])}
            for a in items[:limit] if isinstance(a, dict) and ID.match(str(a.get("id", "")))
        ]  # fmt: skip

    async def image(
        self, owner: str, kind: str, ref: str, size: str = "thumbnail"
    ) -> tuple[bytes, str]:
        """A photo's thumbnail (``preview`` for a bigger one), or a person's face."""
        row = self._need(owner)
        ref = checked_id(ref)
        if kind == "person":
            path, params = f"/api/people/{ref}/thumbnail", {}
        else:
            path = f"/api/assets/{ref}/thumbnail"
            params = {"size": size if size in ("thumbnail", "preview") else "thumbnail"}
        raw, kind_ = await self._call(self.base(row), row["api_key"], "GET", path, image=True,
                                      params=params)  # fmt: skip
        media = kind_.split(";")[0].strip().lower()
        if media not in ("image/jpeg", "image/png", "image/webp", "image/gif"):
            raise ImmichError("Immich didn't send a picture.", 502)
        return raw, media


def fold(text: str) -> str:
    return " ".join(text.casefold().split())


def rank(items: list[dict], q: str) -> list[dict]:
    """Items matching every word of ``q``: exact name first, then names starting with it."""
    words = fold(q).split()
    if not words:
        return sorted(items, key=lambda i: fold(i["name"]))
    hits = [i for i in items if all(w in fold(i["name"]) for w in words)]
    query = " ".join(words)
    return sorted(
        hits,
        key=lambda i: (fold(i["name"]) != query, not fold(i["name"]).startswith(query),
                       fold(i["name"])),
    )  # fmt: skip
