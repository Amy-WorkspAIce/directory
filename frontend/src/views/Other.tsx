import { useEffect, useState } from "react";
import { Icon } from "@amy-workspaice/suite/icons";
import type { Ctx } from "../App";
import { when, type Activity, type Birthday, type Duplicate, type ImportResult, type Visibility } from "../api";
import { Avatar } from "./common";

export function BirthdaysView({ ctx }: { ctx: Ctx }) {
  const { api, onError, changed, open } = ctx;
  const [days, setDays] = useState(60);
  const [list, setList] = useState<Birthday[] | null>(null);

  useEffect(() => {
    api.birthdays(days).then(setList).catch(onError);
  }, [api, onError, days, changed]);

  return (
    <div className="page">
      <h1>Birthdays</h1>
      <div className="toolbar">
        <label className="row small">
          Coming up in the next
          <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
            {[7, 30, 60, 180, 366].map((d) => (
              <option key={d} value={d}>
                {d === 366 ? "year" : `${d} days`}
              </option>
            ))}
          </select>
        </label>
      </div>
      {list === null ? (
        <p className="muted">Loading…</p>
      ) : list.length === 0 ? (
        <p className="muted">No birthdays coming up. Add a Birthday detail to a contact to see it here (the year is optional).</p>
      ) : (
        <ul className="contacts">
          {list.map((b) => (
            <li key={b.contact.id + b.date}>
              <button className="contact-row" onClick={() => open(b.contact.id)}>
                <Avatar contact={b.contact} />
                <span className="contact-text">
                  <span className="name">{b.contact.name}</span>
                  <span className="small muted">
                    {new Date(b.date + "T00:00").toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" })}
                    {b.age ? `, turning ${b.age}` : ""}
                  </span>
                </span>
                <span className={`tag ${b.in_days === 0 ? "ok" : ""}`}>{b.in_days === 0 ? "Today" : b.in_days === 1 ? "Tomorrow" : `In ${b.in_days} days`}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function DuplicatesView({ ctx }: { ctx: Ctx }) {
  const { api, onError, changed, open, touch } = ctx;
  const [list, setList] = useState<Duplicate[] | null>(null);
  const [members, setMembers] = useState<Awaited<ReturnType<typeof api.memberMatches>>>([]);

  useEffect(() => {
    api.duplicates().then(setList).catch(onError);
    api.memberMatches().then(setMembers).catch(onError);
  }, [api, onError, changed]);

  const act = (p: Promise<unknown>) => p.then(touch).catch(onError);

  return (
    <div className="page">
      <h1>Duplicates</h1>
      <p className="muted small intro">Your contacts that share a name, an email or a phone number. Merging keeps every detail, tag, note and relationship of both, and can be undone in Activity.</p>
      {list === null ? (
        <p className="muted">Loading…</p>
      ) : list.length === 0 ? (
        <p className="muted">No duplicates.</p>
      ) : (
        <ul className="dups">
          {list.map((d) => (
            <li key={d.a.id + d.b.id} className="card">
              <p>
                <button className="link" onClick={() => open(d.a.id)}>
                  {d.a.name}
                </button>{" "}
                and{" "}
                <button className="link" onClick={() => open(d.b.id)}>
                  {d.b.name}
                </button>{" "}
                <span className="small muted">({d.why})</span>
              </p>
              <div className="row">
                {!d.b.you && (
                  <button className="secondary" onClick={() => void act(api.merge(d.b.id, d.a.id))}>
                    {d.a.you ? `It's me: merge into my card` : `Keep ${d.a.name}`}
                  </button>
                )}
                {!d.a.you && (
                  <button className="secondary" onClick={() => void act(api.merge(d.a.id, d.b.id))}>
                    {d.b.you ? `It's me: merge into my card` : `Keep ${d.b.name}`}
                  </button>
                )}
                <button className="link" onClick={() => void act(api.notDuplicate(d.a.id, d.b.id))}>
                  They're different people
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
      {members.length > 0 && (
        <>
          <h2>People on this install</h2>
          <p className="muted small intro">
            These contacts look like someone with an account here. Linking keeps your contact and shows what they share on their own card, kept current.
          </p>
          <ul className="dups">
            {members.map((m) => (
              <li key={m.contact.id} className="card">
                <p>
                  <button className="link" onClick={() => open(m.contact.id)}>
                    {m.contact.name}
                  </button>{" "}
                  looks like{" "}
                  <button className="link" onClick={() => open(m.member.card)}>
                    {m.member.name}
                  </button>{" "}
                  <span className="small muted">
                    (@{m.member.username}, {m.member.why})
                  </span>
                </p>
                <div className="row">
                  <button className="secondary" onClick={() => void act(api.link(m.contact.id, m.member.username))}>
                    Link to their card
                  </button>
                  <button className="link" onClick={() => void act(api.notDuplicate(m.contact.id, m.member.card))}>
                    They're different people
                  </button>
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

export function ImportView({ ctx }: { ctx: Ctx }) {
  const { api, onError, touch } = ctx;
  const [visibility, setVisibility] = useState<Visibility>("private");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ImportResult | null>(null);

  const importFile = async (file: File) => {
    setBusy(true);
    setResult(null);
    try {
      const text = await file.text();
      const format = /\.csv$/i.test(file.name) || file.type === "text/csv" ? "csv" : "vcard";
      setResult(await api.importText(format, text, visibility));
      touch();
    } catch (e) {
      onError(e);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="page">
      <h1>Import and export</h1>
      <section className="card">
        <h2>Import</h2>
        <p className="muted small">
          A .vcf file (from a phone, Google Contacts, Outlook or Apple Contacts) or a .csv file. Someone you already have (same email, or the same name) gets the new details
          added instead of a second copy. One import is one step in Activity, so it can be undone.
        </p>
        <div className="row">
          <select aria-label="Who sees imported contacts" value={visibility} onChange={(e) => setVisibility(e.target.value as Visibility)}>
            <option value="private">Imported contacts are private</option>
            <option value="public">Imported contacts go in the Directory</option>
          </select>
          <label className={`button secondary ${busy ? "disabled" : ""}`}>
            <Icon name="upload" /> {busy ? "Importing…" : "Choose a file"}
            <input
              type="file"
              accept=".vcf,.vcard,.csv,text/vcard,text/csv"
              hidden
              disabled={busy}
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (file) void importFile(file);
              }}
            />
          </label>
        </div>
        {result && (
          <div className="notice ok-notice">
            <p>
              Added {result.created} new contact{result.created === 1 ? "" : "s"}; added details to {result.updated} you had.
            </p>
            {result.problems.length > 0 && (
              <ul className="small warn">
                {result.problems.map((p, i) => (
                  <li key={i}>{p}</li>
                ))}
              </ul>
            )}
          </div>
        )}
      </section>
      <section className="card">
        <h2>Export</h2>
        <p className="muted small">Every contact of yours as one vCard file, to load into a phone or another address book.</p>
        <button className="secondary" onClick={() => void api.downloadVcard("/api/vcards?where=mine", "contacts.vcf").catch(onError)}>
          <Icon name="download" /> Download my contacts (.vcf)
        </button>
      </section>
    </div>
  );
}

export function ActivityView({ ctx }: { ctx: Ctx }) {
  const { api, onError, changed, touch } = ctx;
  const [list, setList] = useState<Activity[] | null>(null);

  useEffect(() => {
    api.activity().then(setList).catch(onError);
  }, [api, onError, changed]);

  return (
    <div className="page">
      <h1>Activity</h1>
      <p className="muted small intro">Changes to your contacts, by you and by Amy. Undo puts things back as they were before that change.</p>
      {list === null ? (
        <p className="muted">Loading…</p>
      ) : list.length === 0 ? (
        <p className="muted">Nothing yet.</p>
      ) : (
        <ul className="activity">
          {list.map((a) => (
            <li key={a.id} className={a.undone ? "undone" : ""}>
              <span className={`who ${a.by === "amy" ? "amy" : ""}`}>{a.by === "amy" ? "Amy" : a.by}</span>
              <span className="what">{a.summary}</span>
              <span className="small faint">{when(a.at)}</span>
              {a.undone ? (
                <span className="small faint">Undone</span>
              ) : (
                <button className="link small" onClick={() => void api.undo(a.id).then(touch).catch(onError)}>
                  <Icon name="undo" /> Undo
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
