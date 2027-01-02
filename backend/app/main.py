"""Application entrypoint: ``uvicorn app.main:create_app --factory``."""

import asyncio
import contextlib
import json
import logging
from contextlib import asynccontextmanager

from amy_common.activity import RippleMiddleware, activity_router
from amy_common.backup import apply_pending_restore, backup_router, sqlite_export
from amy_common.dav import DavStore, dav_router
from amy_common.hub_accounts import HubAccounts
from amy_common.mcp import McpServer
from amy_common.notify import Courier
from amy_common.people import People
from amy_common.search import search_router
from amy_common.trash import trash_router
from fastapi import FastAPI, HTTPException
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import __version__, routes, tools
from app.config import Settings, get_settings
from app.dav import DirectoryDav
from app.db import Database
from app.directory import OWNER, Directory
from app.immich import Immich
from app.inbox import DirectoryInbox
from app.scopes import SCOPES
from app.search_api import finder
from app.security import load_or_create_api_key, require_api_key
from app.suite_api import activity_source, trash_source

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    apply_pending_restore(settings.data_dir)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        scan = asyncio.create_task(app.state.inbox.run())
        yield
        scan.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await scan

    app = FastAPI(title="Directory", version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.api_key = load_or_create_api_key(settings)
    app.state.hub_accounts = HubAccounts(
        settings.data_dir / "service-accounts.db", "Directory", SCOPES
    )
    app.state.people = People(
        settings.data_dir / "accounts.db", settings.hub_secret, "directory", "Directory", "dir_"
    )
    identity = app.state.people.identity
    app.state.directory = Directory(
        Database(settings.data_dir / "directory.db"),
        identity.owner,
        app.state.hub_accounts.sponsor_of,
    )
    app.state.directory.backfill_thumbs()
    app.state.inbox = DirectoryInbox(app.state.directory, identity, settings.data_dir,
                                     Courier.from_env(identity))  # fmt: skip
    app.state.immich = Immich(
        settings.data_dir / "immich.db", settings.allow_hosts(), settings.immich_url
    )
    app.state.mcp = McpServer(
        "Directory", __version__, tools.INSTRUCTIONS,
        tools.tools(app.state.directory, app.state.immich),
        scopes=SCOPES,
    )  # fmt: skip

    app.add_middleware(GZipMiddleware, minimum_size=2048)
    app.add_middleware(RippleMiddleware)
    app.include_router(
        backup_router(
            settings.data_dir, "directory", __version__, exporter=_exporter(app.state.directory)
        )
    )
    app.include_router(routes.public)
    app.state.dav = DavStore(settings.data_dir / "dav.db")
    app.include_router(
        app.state.people.router(
            on_deleted=_on_deleted(app),
            databases=[settings.data_dir / "directory.db", settings.data_dir / "immich.db"],
            dav=app.state.dav,
            owner_alias=OWNER,
        )
    )
    app.include_router(routes.router)
    app.include_router(app.state.inbox.notices.router(require_api_key, app.state.inbox.whoami))
    app.include_router(search_router("Directory", finder(app.state.directory), require_api_key))
    app.include_router(activity_router("directory", *activity_source(app.state.directory),
                                       require_api_key))  # fmt: skip
    app.include_router(trash_router("directory", *trash_source(app.state.directory),
                                    require_api_key))  # fmt: skip
    app.include_router(app.state.hub_accounts.router(require_api_key))
    app.include_router(routes.mcp)
    app.include_router(
        dav_router(
            DirectoryDav(app.state.directory, identity),
            app.state.dav,
            "Directory",
            require_api_key,
            app.state.directory.person,
        )
    )
    _mount_frontend(app, settings)
    return app


def _on_deleted(app: FastAPI):
    """When the hub deletes an account: their contacts, and their Immich connection."""

    def deleted(username: str) -> dict:
        app.state.immich.disconnect(app.state.directory.key_of(username))
        app.state.dav.forget_person(username)
        return app.state.directory.delete_person(username)

    return deleted


def _exporter(directory: Directory):
    """The open-format export (``GET /api/export``): every contact, field and relationship."""

    def files():
        db = directory.db
        data = {
            "contacts": db.rows("SELECT * FROM contacts ORDER BY created_at"),
            "fields": db.rows("SELECT * FROM contact_fields ORDER BY contact_id, position"),
            "relations": db.rows("SELECT * FROM relations ORDER BY created_at"),
        }
        for c in data["contacts"]:
            c.pop("search", None)
            c.pop("search_public", None)
        yield "directory.json", json.dumps(data, indent=2).encode()
        yield from sqlite_export(db.path)

    return files


def _mount_frontend(app: FastAPI, settings: Settings) -> None:
    """Serve the built React app, falling back to index.html for client-side routes."""
    static = settings.static_dir
    index = static / "index.html"
    if not index.exists():
        return

    if (static / "assets").is_dir():
        app.mount("/assets", ImmutableStaticFiles(directory=static / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str) -> FileResponse:
        if path.split("/", 1)[0] in ("api", "mcp", "dav", ".well-known"):
            raise HTTPException(404, "Not found")
        candidate = (static / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(static.resolve()):
            return FileResponse(candidate, headers=NO_CACHE)
        return FileResponse(index, headers=NO_CACHE)


NO_CACHE = {"Cache-Control": "no-cache"}


class ImmutableStaticFiles(StaticFiles):
    """Vite bundles have content hashes in their names, so they can be cached forever."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if response.status_code == 200:
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response
