"""A person's own Immich (self-hosted photos), so a contact can show photos of them (AMY-211).

Immich isn't part of the suite: people who already run it connect it here with its address and
an API key they make in Immich. The key belongs to that person, is kept on the server, and is
never sent back. Every request uses it, so Directory only ever sees what that person can see in
Immich. A contact is linked to an Immich **person** (the faces Immich recognises, so new photos
show up by themselves) or to an **album**.

The address is typed by a person, so the server must not be used to reach into its own network:
only http(s), no redirects, size and time limits, and the host must resolve to public internet
addresses unless an admin allows the host, in Directory's Settings or with
``AMY_DIRECTORY_ALLOW_HOSTS``. A home Immich is inside the network, so it needs allowing. One
shared safe fetch for every app is AMY-191.
"""

import asyncio
import base64
import io
import ipaddress
import json
import re
import socket
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import httpx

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
HOST = re.compile(r"^[a-z0-9]([a-z0-9-]{0,62}\.)*[a-z0-9-]{1,63}$|^[0-9a-f:.]+$")


class ImmichError(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def allowed(host: str, allow: set[str]) -> bool:
    host = host.lower().rstrip(".")
    return any(host == a or host.endswith("." + a) for a in allow)


async def public_only(host: str, port: int) -> None:
    """Refuse a host that resolves to anything but public internet addresses."""
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ImmichError(f"Couldn't find {host}.") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global or ip.is_multicast:
            raise ImmichError(
                f"{host} is inside your network, so Directory won't reach it until an admin "
                f"allows {host} in Directory's Settings."
            )


def clean_url(url: str) -> str:
    """The Immich address as its base (``https://photos.example.com``), whatever page of Immich
    was pasted."""
    url = url.strip()
    if "://" not in url:
        url = "http://" + url
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ImmichError("Immich's address starts with http:// or https://.")
    if parts.username or parts.password:
        raise ImmichError("Leave the user name and password out of the address.")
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
    def __init__(self, path: Path, allow: set[str]):
        self.path = path
        self.env_allow = allow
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
        return self.env_allow | saved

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
        if row is None:
            return {"connected": False}
        return {
            "connected": True,
            "url": row["url"],
            "user": row["user_name"] or row["user_email"],
            "connected_at": row["connected_at"],
        }

    def _need(self, owner: str) -> dict:
        row = self._row(owner)
        if row is None:
            raise ImmichError("Connect your Immich first, under Settings.", 409)
        return row

    async def _check(self, url: str) -> None:
        parts = urlsplit(url)
        if not allowed(parts.hostname or "", self.allow):
            port = parts.port or (443 if parts.scheme == "https" else 80)
            await public_only(parts.hostname or "", port)

    async def _call(self, base: str, key: str, method: str, path: str, *, image: bool = False,
                    **kw) -> tuple[bytes, str]:  # fmt: skip
        await self._check(base)
        limit = MAX_IMAGE if image else MAX_JSON
        headers = {"x-api-key": key, "Accept": "image/*" if image else "application/json"}
        try:
            async with httpx.AsyncClient(transport=self.transport, timeout=SECONDS) as http:
                async with http.stream(method, base + path, headers=headers,
                                       follow_redirects=False, **kw) as resp:  # fmt: skip
                    if resp.status_code in (401, 403):
                        raise ImmichError(
                            "Immich didn't accept the API key. Make a new one in Immich "
                            "(Account settings → API keys) and connect again.",
                            502,
                        )
                    if resp.status_code == 404:
                        raise ImmichError("Immich doesn't have that any more.", 404)
                    if 300 <= resp.status_code < 400:
                        raise ImmichError(
                            "Immich's address redirects somewhere else. Use the address you "
                            "open Immich at, as it appears after it loads.",
                            502,
                        )
                    if resp.status_code >= 400:
                        raise ImmichError(f"Immich answered {resp.status_code}.", 502)
                    body = bytearray()
                    async for chunk in resp.aiter_bytes():
                        body += chunk
                        if len(body) > limit:
                            raise ImmichError("Immich sent more than Directory will take.", 502)
                    return bytes(body), resp.headers.get("content-type", "")
        except httpx.HTTPError as exc:
            raise ImmichError(
                f"Couldn't reach Immich at {base} ({exc.__class__.__name__}).", 502
            ) from exc

    async def _json(self, owner: str, method: str, path: str, **kw):
        row = self._need(owner)
        raw, _ = await self._call(row["url"], row["api_key"], method, path, **kw)
        try:
            return json.loads(raw)
        except ValueError as exc:
            raise ImmichError("Immich sent something Directory couldn't read.", 502) from exc

    async def connect_account(self, owner: str, url: str, api_key: str) -> dict:
        """Check the address and key against Immich, then keep them for this person."""
        base = clean_url(url)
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
        return f"{row['url']}/{PAGES[kind]}/{ref}"

    async def people(self, owner: str, q: str = "") -> list[dict]:
        """Named people Immich recognised, best match for ``q`` first."""
        found: list[dict] = []
        for page in range(1, 21):
            data = await self._json(
                owner, "GET", "/api/people",
                params={"withHidden": "false", "page": page, "size": 500},
            )  # fmt: skip
            batch = data.get("people", []) if isinstance(data, dict) else []
            found += [p for p in batch if isinstance(p, dict) and (p.get("name") or "").strip()]
            if not (isinstance(data, dict) and data.get("hasNextPage")):
                break
        return rank(
            [{"id": p["id"], "name": p["name"].strip(), "birth_date": p.get("birthDate") or None,
              "open_url": self.open_url(owner, "person", p["id"])} for p in found],
            q,
        )  # fmt: skip

    async def albums(self, owner: str, q: str = "") -> list[dict]:
        data = await self._json(owner, "GET", "/api/albums")
        albums = [a for a in data if isinstance(a, dict)] if isinstance(data, list) else []
        return rank(
            [{"id": a["id"], "name": (a.get("albumName") or "").strip() or "Untitled",
              "count": a.get("assetCount", 0), "open_url": self.open_url(owner, "album", a["id"])}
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
        raw, kind_ = await self._call(row["url"], row["api_key"], "GET", path, image=True,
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
