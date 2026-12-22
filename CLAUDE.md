# Notes for AI coding assistants

**Directory** is an Amy-WorkspAIce app: each person's contacts plus the public Directory
everyone on the install shares (epic in the AMY backlog, ADR-0019 in the strategy repo).

- Same stack as the other suite apps: Python/FastAPI backend, React/Vite/TS frontend, SQLite in
  `/data`, one container, port 8560.
- **Private by default** is the core rule. Who sees and changes what lives in one place,
  `Directory.me` / `can_see` / `get` / `shown` in `app/directory.py`; every route and tool goes
  through them. Another person sees a public contact's name, photo, tags and fields marked
  `public`, never its notes or relationships. Search matches others' contacts on
  `search_public` only, so a private detail can't be found by searching for it. Add a test in
  `tests/test_directory.py` for any change to these rules.
- Owners: a username, or `@owner` (the install's owner and the app key). A hub service account
  works in its sponsor's contacts (AMY-183); one with only `directory:read` gets `me() is None`
  and sees just the public Directory.
- Every change logs a snapshot of the contacts it touches (`Database.snapshot`) in `activity`;
  Undo restores it. Keep that true for new kinds of change.
- Directory is the source of truth for contact details (emails, phones, addresses, birthdays,
  roles). Brain keeps knowledge about people and should link to Directory contacts rather than
  copy their details.
- Amy's tools are in `app/tools.py` (`amy_common.mcp`), run as the signed-in person inside
  `as_amy()` so changes are credited to Amy. Keep results short and errors written as advice to
  the model. What Amy adds is private unless the person asks.
- vCard and CSV parsing is `app/vcard.py`, with no dependencies.
- Shared code comes from `amy-common` (https://github.com/Amy-WorkspAIce/common), pinned to a
  release tag in `backend/pyproject.toml` and `frontend/package.json`. Fix bugs there, not with
  a local copy. Icons and dialogs come from `@amy-workspaice/suite`.
- Brand: follow https://github.com/Amy-WorkspAIce/brand (vendored in `frontend/src/brand` and
  `frontend/public/brand`). Name: `Amy-WorkspAIce`.
- Checks: `ruff check . && ruff format --check . && pytest` in `backend/`; `npm run build` in
  `frontend/`.
- License is AGPL-3.0-or-later; only add dependencies with compatible licenses.
- **No comments in code** (ADR-0018). Explain with clear names, and Python docstrings or JSDoc
  on declarations. A workaround, to-do or known limit goes on a card in the AMY backlog, never
  in a comment. Linter directives are fine. CI enforces it: `python scripts/no_comments.py` and
  `node ../scripts/no-comments.mjs` from `frontend/`.
- Scripts print UTF-8 (AMY-186): every Python script's entry point calls `utf8_output()` first, which reconfigures stdout and stderr to UTF-8 with `errors="replace"` (copy it from `scripts/no_comments.py`), so non-ASCII text can't crash on a Windows console or a pipe. Node scripts already write UTF-8.
