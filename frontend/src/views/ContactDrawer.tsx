import { useEffect, useRef, useState } from "react";
import { Icon } from "@amy-workspaice/suite/icons";
import { confirmDialog } from "@amy-workspaice/suite/dialog";
import type { Ctx } from "../App";
import {
  birthdayText,
  fullName,
  KIND_LABELS,
  NAME_LABELS,
  NAME_PARTS,
  PHONETIC_PARTS,
  PUBLIC_BY_DEFAULT,
  type Contact,
  type ContactDetail,
  type Field,
  type Kind,
  type NamePart,
  type Names,
  type Visibility,
} from "../api";
import { Avatar, resizePhoto } from "./common";
import { ImmichSection } from "./Immich";

type Draft = { name: string; names: Names; nameAuto: boolean; photo: string; notes: string; tags: string; visibility: Visibility; fields: Field[] };

const NO_NAMES = Object.fromEntries([...NAME_PARTS, ...PHONETIC_PARTS].map((k) => [k, ""])) as Names;
const EMPTY: Draft = { name: "", names: NO_NAMES, nameAuto: true, photo: "", notes: "", tags: "", visibility: "private", fields: [] };
const KINDS = Object.keys(KIND_LABELS) as Kind[];
const LABEL_HINT: Record<Kind, string> = {
  email: "work, home…",
  phone: "mobile, work…",
  org: "Role",
  address: "home, work…",
  birthday: "",
  link: "website, LinkedIn…",
  nickname: "",
  previous_name: "maiden, birth, former…",
  other: "What it is",
};
const VALUE_HINT: Record<Kind, string> = {
  email: "name@example.com",
  phone: "+1 555 0100",
  org: "Organization",
  address: "Street, city, postcode, country",
  birthday: "YYYY-MM-DD, or MM-DD",
  link: "https://…",
  nickname: "What people call them",
  previous_name: "The name they had before",
  other: "",
};

function draftOf(c: ContactDetail): Draft {
  return {
    name: c.name,
    names: { ...NO_NAMES, ...c.names },
    nameAuto: c.name_auto,
    photo: c.photo,
    notes: c.notes,
    tags: c.tags.join(", "),
    visibility: c.visibility,
    fields: c.fields.filter((f) => !f.from_card).map((f) => ({ ...f })),
  };
}

/** One contact: editable if it's mine, read-only (with Copy to my contacts) if it's someone else's. */
export function ContactDrawer({ ctx, id, onClose, onOpen }: { ctx: Ctx; id: string; onClose: () => void; onOpen: (id: string) => void }) {
  const { api, onError, touch } = ctx;
  const isNew = id === "new";
  const [contact, setContact] = useState<ContactDetail | null>(null);
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [saving, setSaving] = useState(false);
  const [missing, setMissing] = useState(false);

  useEffect(() => {
    if (isNew) return;
    api
      .contact(id)
      .then((c) => {
        setContact(c);
        setDraft(draftOf(c));
      })
      .catch((e) => {
        setMissing(true);
        onError(e);
      });
  }, [api, id, isNew, onError]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && !document.querySelector("dialog[open]") && onClose();
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [onClose]);

  const editable = isNew || !!contact?.can_edit;
  const dirty = isNew ? draft.name.trim() !== "" : !!contact && JSON.stringify(draftOf(contact)) !== JSON.stringify(draft);
  const set = (patch: Partial<Draft>) =>
    setDraft((d) => {
      const next = { ...d, ...patch };
      if (patch.names && next.nameAuto) next.name = fullName(next.names) || next.name;
      return next;
    });

  const save = async () => {
    setSaving(true);
    const body = {
      name: draft.name.trim(),
      names: draft.names,
      name_auto: draft.nameAuto && !!fullName(draft.names),
      photo: draft.photo,
      notes: draft.notes,
      tags: draft.tags.split(",").map((t) => t.trim()).filter(Boolean),
      visibility: draft.visibility,
      fields: draft.fields.filter((f) => f.value.trim()).map(({ kind, label, value, public: pub }) => ({ kind, label, value, public: pub })),
    };
    try {
      if (isNew) {
        const made = await api.create(body);
        touch();
        onOpen(made.id);
      } else {
        const c = await api.update(id, body);
        setContact(c);
        setDraft(draftOf(c));
        touch();
      }
    } catch (e) {
      onError(e);
    } finally {
      setSaving(false);
    }
  };

  const remove = async (notPerson = false) => {
    if (!contact) return;
    const ok = await confirmDialog(
      notPerson
        ? {
            title: `${contact.name} isn't a person?`,
            text: "It's removed from your contacts, and Brain stops treating it as a person. You can undo this in Activity.",
            ok: "Not a person",
            danger: true,
          }
        : { title: `Delete ${contact.name}?`, text: "You can undo this in Activity.", ok: "Delete", danger: true },
    );
    if (!ok) return;
    try {
      await api.remove(contact.id, notPerson);
      touch();
      onClose();
    } catch (e) {
      onError(e);
    }
  };

  const close = async () => {
    if (dirty && editable && !(await confirmDialog({ title: "Discard your changes?", ok: "Discard", danger: true }))) return;
    onClose();
  };

  return (
    <>
      <div className="drawer-scrim" onClick={() => void close()} />
      <aside className="drawer" aria-label={contact?.name ?? "New contact"}>
        <div className="drawer-head">
          <button className="link" aria-label="Close" onClick={() => void close()}>
            <Icon name="close" size={20} />
          </button>
        </div>
        {missing ? (
          <p className="muted">This contact doesn't exist, or isn't shared with you.</p>
        ) : !isNew && !contact ? (
          <p className="muted">Loading…</p>
        ) : editable ? (
          <>
            <Editor ctx={ctx} contact={contact} draft={draft} set={set} />
            {contact?.mine && !contact.member && (
              <MemberLink
                ctx={ctx}
                contact={contact}
                onChange={(c) => {
                  setContact(c);
                  setDraft(draftOf(c));
                }}
              />
            )}
          </>
        ) : (
          <Viewer contact={contact!} />
        )}
        {(isNew || contact) && (
          <div className="drawer-actions">
            {editable && (
              <button className="primary" disabled={!dirty || saving || !draft.name.trim()} onClick={() => void save()}>
                <Icon name="check" /> {isNew ? "Add contact" : saving ? "Saving…" : "Save"}
              </button>
            )}
            {contact && !contact.mine && (
              <button
                className="secondary"
                onClick={() =>
                  void api
                    .copy(contact.id)
                    .then((c) => {
                      touch();
                      onOpen(c.id);
                    })
                    .catch(onError)
                }
              >
                <Icon name="copy" /> Copy to my contacts
              </button>
            )}
            {contact && (
              <button className="secondary" onClick={() => void api.downloadVcard(`/api/contacts/${contact.id}/vcard`, `${contact.name}.vcf`).catch(onError)}>
                <Icon name="download" /> vCard
              </button>
            )}
          </div>
        )}
        {contact?.mine && <Relations ctx={ctx} contact={contact} onChange={setContact} onOpen={onOpen} />}
        {contact?.mine && (
          <ImmichSection
            ctx={ctx}
            contact={contact}
            onChange={(c) => {
              setContact(c);
              setDraft(draftOf(c));
            }}
            goSettings={() => ctx.go("settings")}
          />
        )}
        {contact?.mine && !contact.member && <SameAs ctx={ctx} contact={contact} onMerged={onOpen} />}
        {contact?.mine && !contact.member && (
          <div className="danger-zone">
            <button className="link danger" onClick={() => void remove()}>
              <Icon name="trash" /> Delete contact
            </button>
            <button className="link danger" title="A character, a code name or anything else that was taken for a person" onClick={() => void remove(true)}>
              <Icon name="close" /> Not a person
            </button>
          </div>
        )}
      </aside>
    </>
  );
}

function Viewer({ contact }: { contact: Contact }) {
  return (
    <div className="drawer-body">
      <div className="contact-head">
        <Avatar contact={contact} size={72} />
        <div>
          <h2>{contact.name}</h2>
          <p className="small muted">{contact.member ? `${contact.member}'s own card` : `Shared by ${contact.owner_name}`}</p>
        </div>
      </div>
      {contact.fields.length === 0 ? (
        <p className="muted">No public details.</p>
      ) : (
        <dl className="details-list">
          {contact.fields.map((f, i) => (
            <div key={f.id ?? i}>
              <dt className="label">
                {KIND_LABELS[f.kind]}
                {f.label && f.kind !== "org" ? ` · ${f.label}` : ""}
              </dt>
              <dd>
                <Value field={f} />
              </dd>
            </div>
          ))}
        </dl>
      )}
      {contact.tags.length > 0 && (
        <div className="chips">
          {contact.tags.map((t) => (
            <span key={t} className="tag">
              {t}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

function Value({ field: f }: { field: Field }) {
  if (f.kind === "email") return <a href={`mailto:${f.value}`}>{f.value}</a>;
  if (f.kind === "phone") return <a href={`tel:${f.value.replace(/[^\d+]/g, "")}`}>{f.value}</a>;
  if (f.kind === "link" && /^https?:\/\//i.test(f.value))
    return (
      <a href={f.value} target="_blank" rel="noreferrer noopener">
        {f.value}
      </a>
    );
  if (f.kind === "birthday") return <>{birthdayText(f.value)}</>;
  if (f.kind === "org") return <>{f.label ? `${f.label} at ${f.value}` : f.value}</>;
  return <span className="pre">{f.value}</span>;
}

function Editor({ ctx, contact, draft, set }: { ctx: Ctx; contact: ContactDetail | null; draft: Draft; set: (p: Partial<Draft>) => void }) {
  const fileRef = useRef<HTMLInputElement>(null);
  const setField = (i: number, patch: Partial<Field>) => set({ fields: draft.fields.map((f, j) => (j === i ? { ...f, ...patch } : f)) });
  const add = (kind: Kind) => set({ fields: [...draft.fields, { kind, label: "", value: "", public: PUBLIC_BY_DEFAULT.includes(kind) }] });
  const isPublic = draft.visibility === "public";

  return (
    <div className="drawer-body">
      {contact?.you && (
        <p className="notice small">
          <Icon name="user" /> This is your own card: the profile people on this install see, here and wherever your name shows in other apps. Choose what to
          share below.
          {contact.fields.length === 0 && contact.name.toLowerCase() === (contact.member ?? "") && !contact.photo && (
            <> It only has your username so far: add your name, a photo and how to reach you.</>
          )}
        </p>
      )}
      <div className="contact-head">
        <button className="avatar-button" title="Change photo" onClick={() => fileRef.current?.click()}>
          <Avatar contact={{ name: draft.name || "?", photo: draft.photo || contact?.linked?.photo || "" }} size={72} />
        </button>
        <input
          ref={fileRef}
          type="file"
          accept="image/*"
          hidden
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = "";
            if (file) resizePhoto(file).then((photo) => set({ photo })).catch(ctx.onError);
          }}
        />
        <div className="grow">
          <input
            className="title-input"
            placeholder="Name"
            aria-label="Display name"
            autoFocus={!contact}
            value={draft.name}
            onChange={(e) => set({ name: e.target.value, nameAuto: e.target.value === fullName(draft.names) && !!e.target.value })}
          />
          {draft.photo && (
            <button className="link small" onClick={() => set({ photo: "" })}>
              Remove photo
            </button>
          )}
        </div>
      </div>
      <NameParts draft={draft} set={set} suggested={contact?.names_suggested} />

      <fieldset className="visibility">
        <legend className="label">Who sees it</legend>
        <label className="check">
          <input type="radio" checked={!isPublic} onChange={() => set({ visibility: "private" })} /> <Icon name="lock" /> Only me (and Amy for me)
        </label>
        <label className="check">
          <input type="radio" checked={isPublic} onChange={() => set({ visibility: "public" })} /> <Icon name="users" /> Everyone, in the Directory
        </label>
        {isPublic && <p className="small muted">Others see the name, photo, tags and the details marked shared. Notes and relationships stay yours.</p>}
      </fieldset>

      <h3 className="label">Details</h3>
      {draft.fields.length === 0 && <p className="small muted">No details yet.</p>}
      <ul className="field-rows">
        {draft.fields.map((f, i) => (
          <li key={i} className="field-row">
            <select aria-label="Kind" value={f.kind} onChange={(e) => setField(i, { kind: e.target.value as Kind })}>
              {KINDS.map((k) => (
                <option key={k} value={k}>
                  {KIND_LABELS[k]}
                </option>
              ))}
            </select>
            {f.kind === "address" || f.kind === "other" ? (
              <textarea aria-label={KIND_LABELS[f.kind]} rows={2} placeholder={VALUE_HINT[f.kind]} value={f.value} onChange={(e) => setField(i, { value: e.target.value })} />
            ) : (
              <input
                aria-label={KIND_LABELS[f.kind]}
                type={f.kind === "email" ? "email" : f.kind === "phone" ? "tel" : f.kind === "link" ? "url" : "text"}
                placeholder={VALUE_HINT[f.kind]}
                value={f.value}
                onChange={(e) => setField(i, { value: e.target.value })}
              />
            )}
            {f.kind === "birthday" ? (
              <span className="field-label" />
            ) : (
              <input className="field-label" aria-label="Label" placeholder={LABEL_HINT[f.kind]} value={f.label} onChange={(e) => setField(i, { label: e.target.value })} />
            )}
            <button
              className={`icon-toggle ${f.public ? "on" : ""}`}
              aria-pressed={f.public}
              title={f.public ? "Shared: shown in the Directory when this contact is public" : "Private: never shown to others"}
              aria-label={f.public ? "Shared" : "Private"}
              onClick={() => setField(i, { public: !f.public })}
            >
              <Icon name={f.public ? "eye" : "lock"} />
            </button>
            <button className="link" aria-label="Remove" onClick={() => set({ fields: draft.fields.filter((_, j) => j !== i) })}>
              <Icon name="close" />
            </button>
          </li>
        ))}
      </ul>
      <div className="chips">
        {KINDS.map((k) => (
          <button key={k} className="chip" onClick={() => add(k)}>
            <Icon name="plus" /> {KIND_LABELS[k]}
          </button>
        ))}
      </div>

      <label className="field">
        <span className="label">Tags</span>
        <input placeholder="family, work, school…" value={draft.tags} onChange={(e) => set({ tags: e.target.value })} />
      </label>
      <label className="field">
        <span className="label">Notes (only you)</span>
        <textarea rows={4} value={draft.notes} onChange={(e) => set({ notes: e.target.value })} />
      </label>
      {contact && (
        <p className="small faint">
          Added by {contact.created_by === "amy" ? "Amy" : contact.created_by}.
        </p>
      )}
    </div>
  );
}

function MemberLink({ ctx, contact, onChange }: { ctx: Ctx; contact: ContactDetail; onChange: (c: ContactDetail) => void }) {
  const { api, onError, open, touch } = ctx;
  const [picking, setPicking] = useState(false);
  const [q, setQ] = useState("");
  const [found, setFound] = useState<Contact[]>([]);
  const fromCard = contact.fields.filter((f) => f.from_card);

  useEffect(() => {
    if (!picking || !q.trim()) {
      setFound([]);
      return;
    }
    const t = setTimeout(() => api.contacts("directory", q).then((cs) => setFound(cs.filter((c) => c.member && !c.you).slice(0, 8))).catch(onError), 150);
    return () => clearTimeout(t);
  }, [api, onError, picking, q]);

  const link = (username: string | null) =>
    api
      .link(contact.id, username)
      .then((c) => {
        onChange(c);
        touch();
        setPicking(false);
        setQ("");
      })
      .catch(onError);

  if (contact.linked)
    return (
      <section className="member-link">
        <h3 className="label">From {contact.linked.name}'s own card</h3>
        <p className="small muted">
          This contact is @{contact.linked.username} on this install. What they share on their card shows here and stays current; your own details above stay
          yours.
        </p>
        {fromCard.length > 0 && (
          <dl className="details-list">
            {fromCard.map((f, i) => (
              <div key={f.id ?? i}>
                <dt className="label">
                  {KIND_LABELS[f.kind]}
                  {f.label && f.kind !== "org" ? ` · ${f.label}` : ""}
                </dt>
                <dd>
                  <Value field={f} />
                </dd>
              </div>
            ))}
          </dl>
        )}
        <div className="row">
          <button className="link small" onClick={() => open(contact.linked!.card)}>
            <Icon name="user" /> Open their card
          </button>
          <button className="link small" onClick={() => void link(null)}>
            <Icon name="close" /> Unlink
          </button>
        </div>
      </section>
    );

  return (
    <section className="member-link">
      {contact.member_match && !picking && (
        <p className="notice small">
          <Icon name="users" /> This looks like <strong>{contact.member_match.name}</strong> (@{contact.member_match.username}) on this install:{" "}
          {contact.member_match.why}.{" "}
          <button className="link small" onClick={() => void link(contact.member_match!.username)}>
            Link to their card
          </button>
        </p>
      )}
      {picking ? (
        <div className="link-form">
          <input type="search" autoFocus placeholder="Find someone on this install…" value={q} onChange={(e) => setQ(e.target.value)} />
          <ul className="links">
            {found.map((c) => (
              <li key={c.id}>
                <button className="link" onClick={() => void link(c.member)}>
                  {c.name} <span className="faint">@{c.member}</span>
                </button>
              </li>
            ))}
          </ul>
          <button className="link small" onClick={() => setPicking(false)}>
            Cancel
          </button>
        </div>
      ) : (
        <button className="link small" onClick={() => setPicking(true)}>
          <Icon name="link" /> This is someone on this install…
        </button>
      )}
    </section>
  );
}

function Relations({ ctx, contact, onChange, onOpen }: { ctx: Ctx; contact: ContactDetail; onChange: (c: ContactDetail) => void; onOpen: (id: string) => void }) {
  const { api, onError, system, touch } = ctx;
  const [adding, setAdding] = useState(false);
  const [type, setType] = useState("works_with");
  const [q, setQ] = useState("");
  const [found, setFound] = useState<Contact[]>([]);

  useEffect(() => {
    if (!adding || !q.trim()) {
      setFound([]);
      return;
    }
    const t = setTimeout(() => api.contacts("all", q).then((cs) => setFound(cs.filter((c) => c.id !== contact.id).slice(0, 8))).catch(onError), 150);
    return () => clearTimeout(t);
  }, [api, onError, adding, q, contact.id]);

  const relate = (to: string) =>
    api
      .relate(contact.id, to, type)
      .then((c) => {
        onChange(c);
        touch();
        setAdding(false);
        setQ("");
      })
      .catch(onError);

  const remove = (rid: string) =>
    api
      .unrelate(rid)
      .then(() => api.contact(contact.id))
      .then(onChange)
      .catch(onError);

  return (
    <section className="relations">
      <h3 className="label">Relationships (only you)</h3>
      {contact.relations.length === 0 && !adding && <p className="small muted">None yet.</p>}
      <ul className="links">
        {contact.relations.map((r) => (
          <li key={r.id} className="row">
            <span>
              {r.label}{" "}
              <button className="link" onClick={() => onOpen(r.other.id)}>
                {r.other.name}
              </button>
            </span>
            <button className="link small" aria-label={`Remove ${r.label} ${r.other.name}`} onClick={() => void remove(r.id)}>
              <Icon name="close" />
            </button>
          </li>
        ))}
      </ul>
      {adding ? (
        <div className="link-form">
          <div className="row">
            <span>{contact.name}</span>
            <select aria-label="Relationship" value={type} onChange={(e) => setType(e.target.value)}>
              {(system?.relations ?? []).map((r) => (
                <option key={r.id} value={r.id}>
                  {r.label}
                </option>
              ))}
            </select>
          </div>
          <input type="search" autoFocus placeholder="Find a contact…" value={q} onChange={(e) => setQ(e.target.value)} />
          <ul className="links">
            {found.map((c) => (
              <li key={c.id}>
                <button className="link" onClick={() => void relate(c.id)}>
                  {c.name}
                </button>
              </li>
            ))}
          </ul>
          <button className="link small" onClick={() => setAdding(false)}>
            Cancel
          </button>
        </div>
      ) : (
        <button className="link" onClick={() => setAdding(true)}>
          <Icon name="link" /> Add a relationship
        </button>
      )}
    </section>
  );
}

/** The name in parts (first, middle, last…) and how to say it. The display name above follows
 * the parts until you write one of your own. */
function NameParts({ draft, set, suggested }: { draft: Draft; set: (p: Partial<Draft>) => void; suggested?: Names }) {
  const filled = [...NAME_PARTS, ...PHONETIC_PARTS].some((k) => draft.names[k]);
  const [open, setOpen] = useState(filled);
  const [sayOpen, setSayOpen] = useState(PHONETIC_PARTS.some((k) => draft.names[k]));
  const spelled = fullName(draft.names);
  const part = (k: NamePart) => (
    <label key={k} className="field">
      <span className="label">{NAME_LABELS[k]}</span>
      <input value={draft.names[k]} onChange={(e) => set({ names: { ...draft.names, [k]: e.target.value } })} />
    </label>
  );
  if (!open)
    return (
      <button
        className="link small"
        onClick={() => {
          if (!filled && suggested) set({ names: { ...draft.names, ...suggested }, nameAuto: fullName(suggested) === draft.name });
          setOpen(true);
        }}
      >
        <Icon name="edit" /> First, middle and last name…
      </button>
    );
  return (
    <fieldset className="name-parts">
      <legend className="label">Name</legend>
      <div className="name-grid">{NAME_PARTS.map(part)}</div>
      {spelled && spelled !== draft.name && (
        <button className="link small" onClick={() => set({ name: spelled, nameAuto: true })}>
          Show as “{spelled}”
        </button>
      )}
      {draft.nameAuto && spelled && <p className="small faint">The display name follows these parts.</p>}
      {sayOpen ? (
        <div className="name-grid">{PHONETIC_PARTS.map(part)}</div>
      ) : (
        <button className="link small" onClick={() => setSayOpen(true)}>
          How to say it…
        </button>
      )}
      <p className="small faint">Nicknames and previous names are details below, so each can be shared or kept private.</p>
    </fieldset>
  );
}

/** "Mark as a duplicate of…": pick who this really is (your own card included) and merge. */
function SameAs({ ctx, contact, onMerged }: { ctx: Ctx; contact: ContactDetail; onMerged: (id: string) => void }) {
  const { api, onError, touch } = ctx;
  const [picking, setPicking] = useState(false);
  const [q, setQ] = useState("");
  const [found, setFound] = useState<Contact[]>([]);

  useEffect(() => {
    if (!picking) return;
    const t = setTimeout(
      () =>
        api
          .contacts("mine", q)
          .then((cs) => setFound(cs.filter((c) => c.id !== contact.id).sort((a, b) => Number(b.you) - Number(a.you)).slice(0, 8)))
          .catch(onError),
      150,
    );
    return () => clearTimeout(t);
  }, [api, contact.id, onError, picking, q]);

  const merge = async (into: Contact) => {
    const ok = await confirmDialog({
      title: `Merge ${contact.name} into ${into.you ? "your own card" : into.name}?`,
      text: "Its details, tags, notes and relationships move over, and Brain keeps them as one person. You can undo this in Activity.",
      ok: "Merge",
    });
    if (!ok) return;
    try {
      const kept = await api.merge(contact.id, into.id);
      touch();
      onMerged(kept.id);
    } catch (e) {
      onError(e);
    }
  };

  if (!picking)
    return (
      <div className="same-as">
        <button className="secondary" onClick={() => setPicking(true)}>
          <Icon name="group" /> Mark as a duplicate of…
        </button>
      </div>
    );
  return (
    <section className="same-as">
      <h3 className="label">Who is {contact.name} really?</h3>
      <input autoFocus placeholder="Search your contacts" value={q} onChange={(e) => setQ(e.target.value)} />
      <ul className="pick-list">
        {found.map((c) => (
          <li key={c.id}>
            <button className="link" onClick={() => void merge(c)}>
              {c.you ? `You (${c.name})` : c.name}
            </button>
          </li>
        ))}
        {found.length === 0 && <li className="small muted">No one matches.</li>}
      </ul>
      <button className="link small" onClick={() => setPicking(false)}>
        Cancel
      </button>
    </section>
  );
}
