"""What Directory's hub service accounts may be given: every API route and MCP tool belongs to a
scope. The main key isn't limited."""

from amy_common.hub_accounts import HubAccounts
from amy_common.scopes import NEVER, PUBLIC, TOOLS, Scope, ScopeMap

SCOPES = ScopeMap(
    [
        Scope(
            "directory:read",
            "Read the public Directory",
            "Contacts people made public, and everyone's own card (only their public details)",
        ),
        Scope(
            "contacts:read",
            "Read contacts",
            "The sponsor's own contacts, private ones included, and the public Directory",
        ),
        Scope(
            "contacts:write",
            "Change contacts",
            "Add, edit, relate, merge, import and delete the sponsor's contacts",
        ),
    ],
    [
        *HubAccounts.RULES,
        ("POST /api/auth/*", PUBLIC),
        ("* /api/backup*", NEVER),
        ("* /api/export*", NEVER),
        ("* /api/me/export", NEVER),
        ("PUT /api/immich", NEVER),
        ("PUT /api/immich/hosts", NEVER),
        ("DELETE /api/immich", NEVER),
        ("GET /mcp", PUBLIC),
        ("POST /mcp", TOOLS),
        ("GET /api/directory*", "directory:read"),
        ("GET /api/people", "directory:read"),
        ("GET /api/*", "contacts:read"),
        ("* /api/*", "contacts:write"),
    ],
    tools=[
        ("search_directory", "directory:read"),
        ("who_is", "directory:read"),
        ("search_*", "contacts:read"),
        ("read_*", "contacts:read"),
        ("upcoming_*", "contacts:read"),
        ("contact_photos", "contacts:read"),
        ("*", "contacts:write"),
    ],
)
