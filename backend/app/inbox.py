"""Directory in the suite's one inbox (AMY-261, ADR-0023).

Once an hour, for each person: today's birthdays among their contacts, and a few possible
duplicates to review (each can be marked "Not the same" from the inbox), kept as notices and
served at ``/api/inbox`` for Home's inbox. A duplicate that's merged or dismissed anywhere is
done here too. Duplicates are less urgent, so under the hub they wait for the daily digest.
"""

import asyncio
import datetime as dt
import logging
from pathlib import Path

from amy_common.identity import SERVICE, Actor, use
from amy_common.notify import Courier, Notices
from fastapi import HTTPException

from app.directory import OWNER, Directory, DirectoryError

log = logging.getLogger(__name__)

DUPLICATES = 3
DUP_ACTIONS = [{"id": "not_same", "label": "Not the same"}]


class DirectoryInbox:
    def __init__(self, directory: Directory, identity, data_dir: Path,
                 courier: Courier | None = None):  # fmt: skip
        self.d = directory
        self.identity = identity
        self.notices = Notices(data_dir / "notices.db", "directory", courier=courier,
                               on_action=self.act)  # fmt: skip

    def whoami(self, request) -> str:
        try:
            return self.d.mine()
        except DirectoryError as exc:
            raise HTTPException(exc.status, str(exc)) from exc

    def _as(self, username: str | None):
        return use(Actor(username, "member") if username else SERVICE)

    def _people(self) -> list[str | None]:
        names = [u["username"] for u in self.identity.users()]
        return names or [None]

    async def _add(self, key: str, to: str, *args, **kw) -> int:
        notice = self.notices.record(key, *args, **kw)
        if notice is None:
            return 0
        await self.notices.deliver(to, notice)
        return 1

    async def scan(self, today: dt.date | None = None) -> int:
        today = today or dt.date.today()
        added = 0
        wanted: set[tuple[str, str]] = set()
        for name in self._people():
            token = self._as(name)
            try:
                key = self.d.mine()
                days = self.d.birthdays(days=0, today=today)
                pairs = self.d.duplicates(limit=DUPLICATES)
            except DirectoryError:
                continue
            finally:
                token.var.reset(token)
            to = name or self.d.owner_name() or key
            for b in days:
                c = b["contact"]
                turns = f"Turns {b['age']} today." if b.get("age") else "Today."
                added += await self._add(key, to, "birthday", f"{c['name']}'s birthday", turns,
                                         link=f"/c/{c['id']}", group="birthdays",
                                         source=f"bday:{c['id']}:{b['date']}")  # fmt: skip
            for p in pairs:
                source = f"dup:{p['a']['id']}:{p['b']['id']}"
                wanted.add((key.lower(), source))
                added += await self._add(key, to, "duplicate",
                                         f"{p['a']['name']} and {p['b']['name']}: the same person?",
                                         p["why"].capitalize() + ".", link="/duplicates",
                                         importance="low", group="duplicates", source=source,
                                         actions=DUP_ACTIONS)  # fmt: skip
        for row in self.notices._rows(
            "SELECT user, source FROM notices WHERE source LIKE 'dup:%' AND done_at IS NULL"
        ):
            if (row["user"].lower(), row["source"]) not in wanted:
                self.notices.close(row["source"], row["user"])
        return added

    async def act(self, user: str, notice: dict, action: str, text: str) -> str:
        source = notice.get("source") or ""
        if action != "not_same" or not source.startswith("dup:"):
            raise HTTPException(400, "Open it in Directory to do that.")
        _, a, b = source.split(":", 2)
        token = self._as(self.d.owner_name() if user == OWNER else user)
        try:
            self.d.not_duplicate(a, b)
        except DirectoryError as exc:
            raise HTTPException(exc.status, str(exc)) from exc
        finally:
            token.var.reset(token)
        return "not the same"

    async def run(self, seconds: float = 3600, first: float = 60) -> None:
        await asyncio.sleep(first)
        while True:
            try:
                await self.scan()
            except Exception:  # noqa: BLE001
                log.exception("Putting Directory's reminders in the inbox failed")
            await asyncio.sleep(seconds)
