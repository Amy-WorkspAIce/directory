import { useEffect, useState } from "react";
import { Icon } from "@amy-workspaice/suite/icons";
import type { Ctx } from "../App";
import type { Contact } from "../api";
import { Avatar, subtitle } from "./common";

/** My contacts (``where="mine"``) or the public Directory, with search and tags. */
export function ContactsView({ ctx, where }: { ctx: Ctx; where: "mine" | "directory" }) {
  const [q, setQ] = useState("");
  const [tag, setTag] = useState("");
  const [tags, setTags] = useState<{ tag: string; count: number }[]>([]);
  const [contacts, setContacts] = useState<Contact[] | null>(null);
  const { api, onError, changed, open } = ctx;

  useEffect(() => {
    const t = setTimeout(() => {
      api.contacts(where, q, tag).then(setContacts).catch(onError);
    }, 150);
    return () => clearTimeout(t);
  }, [api, onError, where, q, tag, changed]);

  useEffect(() => {
    if (where === "mine") api.tags().then(setTags).catch(onError);
  }, [api, onError, where, changed]);

  const mine = where === "mine";
  return (
    <div className="page">
      <div className="page-head">
        <h1>{mine ? "My contacts" : "Directory"}</h1>
        {mine && (
          <button className="primary" onClick={() => open("new")}>
            <Icon name="plus" /> New contact
          </button>
        )}
      </div>
      <p className="muted small intro">
        {mine
          ? "Only you see these, and Amy when she helps you. Make one public to put it in the Directory."
          : "Everyone on this install sees the Directory: each person's own card and the contacts people made public, with only their public details."}
      </p>
      <div className="toolbar">
        <input type="search" placeholder={mine ? "Search name, email, organization, notes…" : "Search the Directory…"} value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      {mine && tags.length > 0 && (
        <div className="chips tag-filter">
          {tags.map((t) => (
            <button key={t.tag} className={`chip ${tag === t.tag ? "active" : ""}`} onClick={() => setTag(tag === t.tag ? "" : t.tag)}>
              {t.tag} <span className="faint">{t.count}</span>
            </button>
          ))}
        </div>
      )}
      {contacts === null ? (
        <p className="muted">Loading…</p>
      ) : contacts.length === 0 ? (
        <div className="empty">
          {q || tag ? (
            <p className="muted">Nothing matches.</p>
          ) : mine ? (
            <>
              <p>No contacts yet.</p>
              <p className="muted">Add one, import a .vcf or .csv file from your phone or email (Import and export), or tell Amy someone's details in chat.</p>
            </>
          ) : (
            <p className="muted">Nobody has shared anything yet. Open your own card (your name, bottom left) to fill it in.</p>
          )}
        </div>
      ) : (
        <ul className="contacts">
          {contacts.map((c) => (
            <li key={c.id}>
              <button className="contact-row" onClick={() => open(c.id)}>
                <Avatar contact={c} />
                <span className="contact-text">
                  <span className="name">{c.name}</span>
                  {subtitle(c) && <span className="small muted clamp1">{subtitle(c)}</span>}
                </span>
                <span className="badges">
                  {c.you && <span className="tag you">You</span>}
                  {mine && c.visibility === "public" && !c.you && (
                    <span className="tag">
                      <Icon name="eye" /> Public
                    </span>
                  )}
                  {!mine && !c.mine && !c.member && <span className="tag">{c.owner_name}'s</span>}
                  {!mine && c.member && !c.you && <span className="tag">Member</span>}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
