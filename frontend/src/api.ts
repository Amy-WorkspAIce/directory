const PREFIX = "amy.directory.";

function storageGet(key: string): string {
  try {
    return localStorage.getItem(key) ?? "";
  } catch {
    return "";
  }
}

function storageSet(key: string, value: string): void {
  try {
    localStorage.setItem(key, value);
  } catch {
    return;
  }
}

export const getApiKey = () => storageGet(`${PREFIX}apiKey`);
export const setApiKey = (key: string) => storageSet(`${PREFIX}apiKey`, key);

/** The hub's Open button (or Home) signs you in after "#": "amy-id=" a short-lived token naming
 * you, exchanged here for a session, or "amy-key=" the app's key. Returns an error to show, or "". */
export async function takeKeyFromUrl(): Promise<string> {
  const hash = window.location.hash;
  const id = hash.match(/amy-id=([^&]+)/);
  const key = hash.match(/amy-key=([^&]+)/);
  if (!id && !key) return "";
  history.replaceState(null, "", window.location.pathname + window.location.search);
  if (key) {
    setApiKey(decodeURIComponent(key[1]));
    return "";
  }
  try {
    const resp = await fetch("/api/auth/hub", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token: decodeURIComponent(id![1]) }),
    });
    const body = await resp.json().catch(() => ({}));
    if (!resp.ok) return `Couldn't sign you in: ${body.detail ?? resp.statusText}. Open it again from Home.`;
    setApiKey(body.session);
    return "";
  } catch {
    return "Couldn't sign you in. Open it again from Home.";
  }
}


export class AuthError extends Error {}

export type Visibility = "private" | "public";
export type Where = "all" | "mine" | "directory";
export type Kind = "email" | "phone" | "org" | "address" | "birthday" | "link" | "nickname" | "previous_name" | "other";

export const NAME_PARTS = ["prefix", "given", "middle", "family", "suffix"] as const;
export const PHONETIC_PARTS = ["phonetic_given", "phonetic_middle", "phonetic_family"] as const;
export type NamePart = (typeof NAME_PARTS)[number] | (typeof PHONETIC_PARTS)[number];
export type Names = Record<NamePart, string>;
export const NAME_LABELS: Record<NamePart, string> = {
  prefix: "Prefix",
  given: "First name",
  middle: "Middle name",
  family: "Last name",
  suffix: "Suffix",
  phonetic_given: "First name, as said",
  phonetic_middle: "Middle name, as said",
  phonetic_family: "Last name, as said",
};

/** The name the parts spell, as the server makes it: "Dr. Sam Lee Jr.". */
export const fullName = (n: Names) =>
  NAME_PARTS.map((k) => (n[k] ?? "").trim())
    .filter(Boolean)
    .join(" ");

export type Field = { id?: string; kind: Kind; label: string; value: string; public: boolean; from_card?: boolean };

export type Contact = {
  id: string;
  name: string;
  names: Names;
  name_auto: boolean;
  photo: string;
  tags: string[];
  visibility: Visibility;
  member: string | null;
  owner_name: string;
  mine: boolean;
  can_edit: boolean;
  you: boolean;
  notes: string;
  fields: Field[];
  created_by: string;
  created_at: number;
  updated_at: number;
  linked: { username: string; card: string; name: string; photo: string } | null;
  immich: ImmichLink | null;
};

export type ImmichKind = "person" | "album";
export type ImmichLink = { type: ImmichKind; id: string; name: string };
export type ImmichHosts = { saved: string[]; from_setting: string[] };
export type ImmichStatus = { connected: boolean; linked?: boolean; linked_url?: string; url?: string; user?: string; connected_at?: number; hosts: ImmichHosts; can_allow: boolean };
export type ImmichItem = { id: string; name: string; open_url: string; birth_date?: string | null; count?: number };
export type ImmichPhoto = { id: string; taken_at: string | null; open_url: string };
export type ImmichPhotos = { type: ImmichKind; name: string; open_url: string; photos: ImmichPhoto[] };

export type Relation = { id: string; type: string; label: string; other: { id: string; name: string } };
export type MemberMatch = { username: string; card: string; name: string; why: string };
export type ContactDetail = Contact & {
  relations: Relation[];
  member_match: MemberMatch | null;
  immich_birthday?: string | null;
  names_suggested?: Names;
};
export type PersonCard = { username: string; name: string; photo: string; card: string; title: string };
export type RelationType = { id: string; label: string; reverse: string };
export type SystemInfo = {
  version: string;
  accounts: boolean;
  me: { username: string; card: string | null } | null;
  counts: { mine: number; directory: number };
  relations: RelationType[];
};
export type Birthday = { contact: { id: string; name: string; photo: string; mine: boolean }; date: string; in_days: number; age: number | null };
export type Duplicate = { a: { id: string; name: string; you?: boolean }; b: { id: string; name: string; you?: boolean }; why: string };
export type Activity = { id: string; by: string; action: string; summary: string; at: number; undone: boolean };
export type ImportResult = { created: number; updated: number; problems: string[] };
export type NewContact = {
  name: string;
  names?: Partial<Names>;
  name_auto?: boolean;
  fields?: Field[];
  notes?: string;
  tags?: string[];
  photo?: string;
  visibility?: Visibility;
};

export class Api {
  constructor(private key: string) {}

  async raw(path: string, init: RequestInit = {}): Promise<Response> {
    const json = typeof init.body === "string";
    const resp = await fetch(path, {
      ...init,
      headers: {
        Authorization: `Bearer ${this.key}`,
        ...(json ? { "Content-Type": "application/json" } : {}),
        ...init.headers,
      },
    });
    if (resp.status === 401) throw new AuthError("You're signed out. Open Directory again from Home.");
    if (!resp.ok) {
      let detail: unknown = await resp.text();
      try {
        detail = JSON.parse(detail as string).detail ?? detail;
      } catch {
        detail = detail || resp.statusText;
      }
      throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    }
    return resp;
  }

  private async request<T>(path: string, init: RequestInit = {}): Promise<T> {
    const resp = await this.raw(path, init);
    return (resp.status === 204 ? undefined : await resp.json()) as T;
  }

  private send<T>(path: string, method: string, body?: unknown) {
    return this.request<T>(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });
  }

  system = () => this.request<SystemInfo>("/api/system");
  contacts = (where: Where, q = "", tag = "") =>
    this.request<Contact[]>(`/api/contacts?${new URLSearchParams({ where, q, tag })}`);
  contact = (id: string) => this.request<ContactDetail>(`/api/contacts/${id}`);
  create = (c: NewContact) => this.send<Contact>("/api/contacts", "POST", c);
  update = (id: string, patch: Partial<NewContact>) => this.send<ContactDetail>(`/api/contacts/${id}`, "PATCH", patch);
  remove = (id: string, notPerson = false) => this.send<void>(`/api/contacts/${id}${notPerson ? "?not_person=true" : ""}`, "DELETE");
  copy = (id: string) => this.send<Contact>(`/api/contacts/${id}/copy`, "POST");
  relate = (from_id: string, to_id: string, type: string) =>
    this.send<ContactDetail>("/api/relations", "POST", { from_id, to_id, type });
  unrelate = (id: string) => this.send<void>(`/api/relations/${id}`, "DELETE");
  tags = () => this.request<{ tag: string; count: number }[]>("/api/tags");
  birthdays = (days = 60) => this.request<Birthday[]>(`/api/birthdays?days=${days}`);
  duplicates = () => this.request<Duplicate[]>("/api/duplicates");
  merge = (merge: string, into: string) => this.send<ContactDetail>("/api/duplicates/merge", "POST", { merge, into });
  notDuplicate = (a: string, b: string) => this.send<void>("/api/duplicates/dismiss", "POST", { a, b });
  importText = (format: "vcard" | "csv", text: string, visibility: Visibility) =>
    this.send<ImportResult>("/api/import", "POST", { format, text, visibility });
  link = (id: string, username: string | null) => this.send<ContactDetail>(`/api/contacts/${id}/link`, "POST", { username });
  memberMatches = () => this.request<{ contact: { id: string; name: string }; member: MemberMatch }[]>("/api/member-matches");
  people = (usernames: string[]) =>
    this.request<{ people: Record<string, PersonCard> }>(`/api/people?u=${encodeURIComponent(usernames.join(","))}`).then((r) => r.people);
  activity = () => this.request<Activity[]>("/api/activity");
  undo = (id: string) => this.send<void>(`/api/activity/${id}/undo`, "POST");
  addFields = (id: string, fields: Field[]) => this.send<ContactDetail>(`/api/contacts/${id}/fields`, "POST", { fields });
  immich = () => this.request<ImmichStatus>("/api/immich");
  immichConnect = (url: string, api_key: string) => this.send<Omit<ImmichStatus, "hosts" | "can_allow">>("/api/immich", "PUT", { url, api_key });
  immichDisconnect = () => this.send<void>("/api/immich", "DELETE");
  immichHosts = (hosts: string[]) => this.send<ImmichHosts>("/api/immich/hosts", "PUT", { hosts });
  immichFind = (kind: ImmichKind, q: string) =>
    this.request<ImmichItem[]>(`/api/immich/${kind === "person" ? "people" : "albums"}?${new URLSearchParams({ q, limit: "12" })}`);
  immichLink = (id: string, type: ImmichKind, ref: string) => this.send<ContactDetail>(`/api/contacts/${id}/immich`, "POST", { type, id: ref });
  immichUnlink = (id: string) => this.send<ContactDetail>(`/api/contacts/${id}/immich`, "DELETE");
  immichPhotos = (id: string) => this.request<ImmichPhotos>(`/api/contacts/${id}/immich/photos?limit=12`);
  immichUsePhoto = (id: string, asset_id: string | null) =>
    this.send<ContactDetail>(`/api/contacts/${id}/immich/photo`, "POST", { asset_id });

  /** A picture behind the signed-in API (Immich's, through Directory), as an object URL. */
  async picture(path: string): Promise<string> {
    const resp = await this.raw(path);
    return URL.createObjectURL(await resp.blob());
  }

  signOut = () => this.send<void>("/api/auth/sign-out", "POST").catch(() => undefined);

  /** Download a vCard file (one contact, or all of mine) through the signed-in API. */
  async downloadVcard(path: string, filename: string): Promise<void> {
    const resp = await this.raw(path);
    const url = URL.createObjectURL(await resp.blob());
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}

export const KIND_LABELS: Record<Kind, string> = {
  email: "Email",
  phone: "Phone",
  org: "Organization",
  address: "Address",
  birthday: "Birthday",
  link: "Link",
  nickname: "Nickname",
  previous_name: "Previous name",
  other: "Other",
};

export const PUBLIC_BY_DEFAULT: Kind[] = ["email", "org", "link"];

export function when(ts: number): string {
  const d = new Date(ts * 1000);
  const days = Math.floor((Date.now() - d.getTime()) / 86400000);
  if (days < 1) return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  if (days < 7) return d.toLocaleDateString([], { weekday: "short" });
  return d.toLocaleDateString();
}

export function birthdayText(value: string): string {
  const [y, m, d] = value.startsWith("--") ? ["", value.slice(2, 4), value.slice(5, 7)] : value.split("-");
  const date = new Date(2000, Number(m) - 1, Number(d));
  const text = date.toLocaleDateString([], { month: "long", day: "numeric" });
  return y ? `${text}, ${y}` : text;
}

export function initials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]!.toUpperCase())
    .join("");
}
