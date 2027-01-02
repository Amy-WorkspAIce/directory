# Directory

Contacts for [Amy-WorkspAIce](https://github.com/Amy-WorkspAIce): your own address book,
private to you, and a **Directory** everyone on the install shares. Amy uses both to look
people up and to keep their details when you tell her them.

## Private by default, public by choice

- **Your contacts are private.** Only you see them, and Amy when she's helping you.
- **Make a contact public** and it's in the Directory for everyone signed in to the install
  (not the internet).
- **Choose what to share, detail by detail.** Each email, phone, address, birthday or link is
  *Shared* or *Private*. A public contact shows its name, photo, tags and shared details only.
  Emails, organizations and links start shared; phones, addresses and birthdays start private.
- **Notes and relationships are always yours**, even on a public contact.
- **Your own card**: everyone who signs in gets a public card about themselves, with just their
  username until they fill it in. It can be made private but not deleted. The hub keeps only
  your username, so this card is your profile: the other apps show your name and photo from it.
- Only the owner changes a contact. Anyone can **Copy to my contacts** to keep their own
  version of a public one.

## Sync with your phone (v0.6)

Directory speaks CardDAV, so iPhone and Mac Contacts, Android (with DAVx5) and Thunderbird
keep your contacts in step both ways (AMY-200). In **Settings > Phone sync** make an app
password for each device (shown once; revoke it there when you lose the device), then add a
CardDAV account on the device with the server address shown there (`https://your-host/dav/`),
your username and that app password. Never your hub password.

- **Contacts** is your own contacts: add, change or delete one on the phone and it changes
  here (undo it in Activity), and the other way round. The phone can't see which details are
  public, Immich links or relationships, so a change from it keeps them. Your own card can't
  be deleted from a phone.
- **Directory** is a second, read-only address book: everyone else's public cards with only
  their public details.
- **HTTPS:** iPhones expect it. Over plain `http://` turn off **Use SSL** in the account's
  Advanced settings and set the port. Putting the suite behind HTTPS (AMY-12) fixes both
  that and the password travelling unencrypted on your network.

## Features (v0.3)

- **Contacts** with a photo, any number of emails, phones, organizations and roles, addresses,
  a birthday, links and other details, plus tags and notes. Search across all of it.
- **Directory**: everyone's own card and every public contact, with only what they share.
- **Relationships** between contacts (manages / reports to, works with, partner, family,
  friend, assistant, client, introduced by), private to you.
- **Linked to people on the install**: link a contact of yours to someone's own card and it
  shows what they share there, always current, next to your own details about them. Contacts
  that look like someone here (same public email, or same name) are suggested in the contact
  and on the Duplicates page. `/member/<username>` opens a person's card.
- **People in every app**: Tasks, Docs and the other apps show members' names and photos from
  their cards (public cards only), and clicking one opens it here.
- **Photos from Immich**: if you run [Immich](https://immich.app), an admin links it once in
  the Admin Dashboard (**Settings → Linked services**, hub 0.33+), and each person connects it
  under Settings with an API key they make in Immich. Without a linked Immich, each person also
  types its address (never `localhost`: inside Docker that's Directory's own container). Then link a contact to a person Immich
  recognises (it suggests one by name) or to an album: their newest photos show on the contact,
  one click makes one their photo, and a birthday Immich knows can be added. Only you see them;
  Directory uses your own key, which stays on the server and is never shown again.
  Amy can find someone's newest photos and link a contact to their Immich face by name, and other
  apps (Brain) ask Directory for a contact's face (`GET /api/contacts/{id}/face`) rather than
  holding your Immich key. Brain also asks who the people in your photos are (AMY-279), through
  `GET /api/immich/people?unnamed=true` (faces nobody named yet too) and
  `GET /api/immich/people/{id}/summary` (how many of your photos they're in, and some albums);
  albums carry their start and end dates.
- **Names in parts** (v0.10): first, middle and last name, prefix ("Dr."), suffix ("Jr."),
  how to say each, and any number of nicknames and previous names (maiden, birth, former),
  each shared or private like other details. The display name follows the parts until you
  write your own. They go in and out of vCard (`N`, `NICKNAME`, `X-PHONETIC-*`,
  `X-MAIDENNAME`), CardDAV and CSV (`GET /api/contacts.csv`, Google's columns), and search
  finds every part.
- **Only real people** (v0.10): **Not a person** removes a contact that isn't one (a
  character, a code name Brain took for a person) and tells Brain, which keeps it as a thing
  and never adds it again; undo in either app undoes both. `GET /api/contacts/removed?ids=`
  says why contacts went. Brain is the source of truth about who people are; Directory keeps
  their names and contact details for people (ADR-0022).
- **Birthdays** coming up, from your contacts and the Directory.
- **Duplicates**: contacts sharing a name, nickname, email or phone, and contacts that may be
  you under another name ("Alexjvan", "Alex J. Van" for alexjvan). Merge keeps every detail,
  tag, note and relationship of both; or mark them as different people. **Mark as a duplicate
  of…** on any contact merges it into the one you pick, your own card included.
- **Import** .vcf (vCard 2.1, 3.0, 4.0, from phones, Google, Outlook and Apple Contacts) and
  .csv (Google and Outlook exports, or a simple sheet). Someone you already have (same email,
  or same name) gets the new details instead of a second copy.
- **Export** one contact or all of yours as vCard.
- **Activity** with **Undo** for every change, by you or by Amy. An import is one step.
- **Amy** (through the AI Platform, which the hub connects automatically): `search_contacts`,
  `search_directory`, `read_contact`, `who_is`, `upcoming_birthdays`, `add_contact`,
  `update_contact` (with name parts), `link_contact`, `relate_contacts`, `merge_contacts`,
  `delete_contact` (or "not a person"). What she adds is private unless you ask.
- **Bots** (hub service accounts) get scopes: `directory:read` (only the public Directory),
  `contacts:read` and `contacts:write` (the contacts of the admin who sponsors the bot).
  Brain uses the main key with `X-Amy-As: <username>` to keep each person's contact details in
  their own contacts.
- **Home**: its one search box finds your contacts (and public ones) with their photo or Immich face, and My day shows this week's birthdays, served by Directory itself (`/api/my-day`). Pictures for lists come from `/api/contacts/{id}/face/small`.
- **Notifications** (AMY-261): once an hour, today's birthdays and a few possible duplicates to review land in Home's one inbox (`/api/inbox`); a duplicate can be marked "Not the same" there, and one merged or dismissed here is done there too. Pushes follow each person's one setting in Home → Notifications; duplicates are less urgent, so they wait for the daily digest by default.
- When an account is deleted in the hub, its contacts and card go too.

## Install

From the hub's Admin Dashboard: **Apps → Directory → Install**. It runs on port 8560 with its
data in `/data`. Open it from Home or the hub, and you're signed in.

A linked Immich's host is allowed by the hub automatically. Otherwise Directory won't reach
into your own network unless an admin allows the host: in Directory's
**Settings → Hosts inside your network** (for a home Immich, e.g. `192.168.1.10`), or with the
suite-wide install setting `AMY_FETCH_ALLOW_HOSTS` (comma-separated; the older
`AMY_DIRECTORY_ALLOW_HOSTS` still works). Immich is reached with the suite's one safe fetch: the
name is resolved once and the connection pinned to the address that was checked.

## Develop

```
cd backend && pip install -e ".[dev]" && uvicorn app.main:create_app --factory --port 8560
cd frontend && npm ci && npm run dev
```

Checks: `ruff check . && ruff format --check . && python ../scripts/no_comments.py && pytest`
in `backend/`; `node ../scripts/no-comments.mjs && npm run build` in `frontend/`.

License: AGPL-3.0-or-later.
