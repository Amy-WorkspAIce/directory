import { useCallback, useEffect, useState } from "react";
import { Icon } from "@amy-workspaice/suite/icons";
import { confirmDialog } from "@amy-workspaice/suite/dialog";
import { PhoneSync } from "@amy-workspaice/suite/phonesync";
import "@amy-workspaice/suite/phonesync.css";
import type { Ctx } from "../App";
import { birthdayText, type ContactDetail, type ImmichItem, type ImmichKind, type ImmichPhotos, type ImmichStatus } from "../api";

/** Settings: connect your own Immich, so contacts can show photos of the people in them; and, for
 * admins, which hosts inside the network Directory may reach. */
export function SettingsView({ ctx }: { ctx: Ctx }) {
  const { api, onError, system } = ctx;
  const [status, setStatus] = useState<ImmichStatus | null>(null);
  const [url, setUrl] = useState("");
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const [hostsText, setHostsText] = useState("");

  const load = useCallback(
    () =>
      api
        .immich()
        .then((s) => {
          setStatus(s);
          setHostsText(s.hosts.saved.join(", "));
        })
        .catch(onError),
    [api, onError],
  );

  useEffect(() => {
    void load();
  }, [load]);

  const hostOf = (address: string) => {
    try {
      return new URL(address.includes("://") ? address : `http://${address}`).hostname;
    } catch {
      return "";
    }
  };
  const linked = !!status?.linked;
  const blockedHost = problem.includes("inside your network") ? hostOf(url) : "";

  const connect = async () => {
    setBusy(true);
    setProblem("");
    try {
      await api.immichConnect(url.trim(), key.trim());
      setKey("");
      await load();
    } catch (e) {
      setProblem(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const saveHosts = async (hosts: string[]) => {
    const saved = await api.immichHosts(hosts);
    setHostsText(saved.saved.join(", "));
    setStatus((s) => (s ? { ...s, hosts: saved } : s));
  };

  const allowAndConnect = async () => {
    if (!status) return;
    try {
      await saveHosts([...status.hosts.saved, blockedHost]);
      await connect();
    } catch (e) {
      onError(e);
    }
  };

  const disconnect = async () => {
    if (!(await confirmDialog({ title: "Disconnect Immich?", text: "Contacts keep their links and photos; photos from Immich stop showing until you connect again.", ok: "Disconnect" })))
      return;
    await api.immichDisconnect().catch(onError);
    await load();
  };

  return (
    <div className="page settings">
      <h1>Settings</h1>
      <section className="card">
        <h2>
          <Icon name="image" /> Immich photos
        </h2>
        <p className="muted">
          If you run <a href="https://immich.app" target="_blank" rel="noreferrer">Immich</a> for your photos, connect it to link a contact to a person
          Immich recognises (or an album). Their newest photos then show on the contact, and you can use one as their photo. Only you see them: Directory
          uses your own Immich key, so it sees what you see in Immich.
        </p>
        {!system?.me && <p className="small muted">Open Directory from Home to connect your own Immich.</p>}
        {status?.connected ? (
          <div className="immich-status">
            <p>
              <Icon name="check" /> Connected to <a href={status.url} target="_blank" rel="noreferrer">{status.url}</a>
              {status.user ? ` as ${status.user}` : ""}.
            </p>
            <button className="secondary" onClick={() => void disconnect()}>
              Disconnect
            </button>
          </div>
        ) : (
          system?.me && (
            <form
              className="immich-form"
              onSubmit={(e) => {
                e.preventDefault();
                if ((linked || url.trim()) && key.trim()) void connect();
              }}
            >
              <ol className="small steps">
                <li>In Immich, open your picture (top right) → <strong>Account Settings</strong> → <strong>API Keys</strong> → <strong>New API Key</strong>.</li>
                <li>Name it "Directory". If it asks for permissions, tick <strong>person.read</strong>, <strong>album.read</strong>, <strong>asset.read</strong> and <strong>asset.view</strong> (or all).</li>
                <li>{linked ? "Paste the key below." : "Paste the key and the address you open Immich at below."}</li>
              </ol>
              {linked ? (
                <p className="small muted">
                  Your admin linked Immich at <a href={status?.linked_url} target="_blank" rel="noreferrer">{status?.linked_url}</a>.
                </p>
              ) : (
                <label>
                  <span className="label">Immich address</span>
                  <input placeholder="http://192.168.1.10:2283" value={url} onChange={(e) => setUrl(e.target.value)} />
                  <span className="small muted">
                    Not localhost: that's Directory's own container. {status?.can_allow ? "You can also link Immich once for everyone in the Admin Dashboard (Settings → Linked services)." : ""}
                  </span>
                </label>
              )}
              <label>
                <span className="label">API key</span>
                <input type="password" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} />
              </label>
              <button className="primary" type="submit" disabled={busy || (!linked && !url.trim()) || !key.trim()}>
                {busy ? "Checking…" : "Connect"}
              </button>
              {problem && <p className="error">{problem}</p>}
              {blockedHost && status?.can_allow && (
                <button type="button" className="secondary" onClick={() => void allowAndConnect()}>
                  Allow {blockedHost} and connect
                </button>
              )}
            </form>
          )
        )}
      </section>
      {status?.can_allow && !linked && (
        <section className="card">
          <h2>
            <Icon name="lock" /> Hosts inside your network (admins)
          </h2>
          <p className="muted small">
            Directory only reaches addresses on the internet, unless they're listed here. Easier: link Immich once in the Admin Dashboard (Settings →
            Linked services), which allows its address for you. Or add the host of a home Immich here (for example <code>192.168.1.10</code> or{" "}
            <code>nas.local</code>). Comma-separated.
          </p>
          <form
            className="immich-form"
            onSubmit={(e) => {
              e.preventDefault();
              void saveHosts(hostsText.split(/[\s,]+/).filter(Boolean)).catch(onError);
            }}
          >
            <input aria-label="Allowed hosts" placeholder="192.168.1.10" value={hostsText} onChange={(e) => setHostsText(e.target.value)} />
            {status.hosts.from_setting.length > 0 && (
              <p className="small muted">Also allowed by the install's AMY_DIRECTORY_ALLOW_HOSTS setting: {status.hosts.from_setting.join(", ")}.</p>
            )}
            <button className="secondary" type="submit" disabled={hostsText === status.hosts.saved.join(", ")}>
              Save
            </button>
          </form>
        </section>
      )}
      <section className="card">
        <h2>Phone sync</h2>
        <PhoneSync api={api} appName="Directory" onError={onError} />
      </section>
    </div>
  );
}

/** On one of my contacts: link it to a person or album in my Immich, and see their photos. */
export function ImmichSection({ ctx, contact, onChange, goSettings }: { ctx: Ctx; contact: ContactDetail; onChange: (c: ContactDetail) => void; goSettings: () => void }) {
  const { api, onError, touch } = ctx;
  const [status, setStatus] = useState<ImmichStatus | null>(null);
  const [kind, setKind] = useState<ImmichKind>("person");
  const [q, setQ] = useState("");
  const [found, setFound] = useState<ImmichItem[]>([]);
  const [suggest, setSuggest] = useState<ImmichItem | null>(null);
  const [searching, setSearching] = useState(false);
  const [photos, setPhotos] = useState<ImmichPhotos | null>(null);
  const [problem, setProblem] = useState("");
  const [birthday, setBirthday] = useState<string | null>(contact.immich_birthday ?? null);
  const linked = contact.immich;

  useEffect(() => {
    api.immich().then(setStatus).catch(() => setStatus(null));
  }, [api]);

  useEffect(() => {
    if (!status?.connected || linked) return;
    const first = contact.name.trim().split(/\s+/)[0] ?? "";
    api
      .immichFind("person", contact.name)
      .then(async (people) => {
        if (people.length) return people[0]!;
        if (!first || first === contact.name.trim()) return null;
        const byFirst = (await api.immichFind("person", first)).filter((p) => p.name.toLowerCase().split(/\s+/)[0] === first.toLowerCase());
        return byFirst.length === 1 ? byFirst[0]! : null;
      })
      .then(setSuggest)
      .catch(() => setSuggest(null));
  }, [api, status, linked, contact.name]);

  useEffect(() => {
    if (!searching) return;
    const t = setTimeout(
      () =>
        api
          .immichFind(kind, q)
          .then(setFound)
          .catch((e) => setProblem(e instanceof Error ? e.message : String(e))),
      200,
    );
    return () => clearTimeout(t);
  }, [api, searching, kind, q]);

  useEffect(() => {
    setPhotos(null);
    setProblem("");
    if (!status?.connected || !linked) return;
    api
      .immichPhotos(contact.id)
      .then(setPhotos)
      .catch((e) => setProblem(e instanceof Error ? e.message : String(e)));
  }, [api, status, linked?.id, contact.id]);

  if (!status) return null;

  const link = (k: ImmichKind, ref: string) =>
    api
      .immichLink(contact.id, k, ref)
      .then((c) => {
        setBirthday(c.immich_birthday ?? null);
        onChange(c);
        touch();
        setSearching(false);
        setQ("");
      })
      .catch(onError);

  const unlink = () => api.immichUnlink(contact.id).then(onChange).catch(onError);

  const usePhoto = (assetId: string | null) =>
    api
      .immichUsePhoto(contact.id, assetId)
      .then((c) => {
        onChange(c);
        touch();
      })
      .catch(onError);

  const addBirthday = () =>
    birthday &&
    api
      .addFields(contact.id, [{ kind: "birthday", label: "", value: birthday.slice(0, 10), public: false }])
      .then((c) => {
        setBirthday(null);
        onChange(c);
        touch();
      })
      .catch(onError);

  if (!status.connected)
    return (
      <section className="immich">
        <h3 className="label">Photos</h3>
        <p className="small muted">
          Use Immich for your photos?{" "}
          <button className="link small" onClick={goSettings}>
            Connect it
          </button>{" "}
          to see photos of {contact.name} here.
        </p>
      </section>
    );

  return (
    <section className="immich">
      <h3 className="label">Photos from Immich (only you)</h3>
      {linked ? (
        <>
          <div className="row">
            <span>
              <Icon name={linked.type === "person" ? "user" : "image"} /> {linked.type === "person" ? "Person" : "Album"}{" "}
              <strong>{linked.name || "without a name"}</strong>
            </span>
            <span className="row-actions">
              {photos?.open_url && (
                <a className="link small" href={photos.open_url} target="_blank" rel="noreferrer">
                  <Icon name="external" /> Open in Immich
                </a>
              )}
              <button className="link small" onClick={() => void unlink()}>
                Unlink
              </button>
            </span>
          </div>
          {birthday && (
            <div className="small notice">
              Immich has a birthday for {linked.name}: {birthdayText(birthday.slice(0, 10))}.{" "}
              <button className="link small" onClick={() => void addBirthday()}>
                Add it
              </button>{" "}
              <button className="link small" onClick={() => setBirthday(null)}>
                No thanks
              </button>
            </div>
          )}
          {problem && <p className="small error">{problem}</p>}
          {photos && photos.photos.length === 0 && <p className="small muted">No photos yet.</p>}
          {photos && photos.photos.length > 0 && (
            <ul className="immich-grid">
              {photos.photos.map((p) => (
                <li key={p.id}>
                  <Thumb ctx={ctx} path={`/api/immich/assets/${p.id}/thumbnail`} alt={p.taken_at ? new Date(p.taken_at).toLocaleDateString() : "Photo"} />
                  <span className="thumb-actions">
                    <a href={p.open_url} target="_blank" rel="noreferrer" aria-label="Open in Immich">
                      <Icon name="external" />
                    </a>
                    <button aria-label="Use as their photo" title="Use as their photo" onClick={() => void usePhoto(p.id)}>
                      <Icon name="user" />
                    </button>
                  </span>
                </li>
              ))}
            </ul>
          )}
          {linked.type === "person" && (
            <button className="link small" onClick={() => void usePhoto(null)}>
              <Icon name="user" /> Use Immich's face for {linked.name || "them"} as the photo
            </button>
          )}
        </>
      ) : searching ? (
        <div className="link-form">
          <div className="row">
            <select aria-label="Link to" value={kind} onChange={(e) => setKind(e.target.value as ImmichKind)}>
              <option value="person">A person Immich recognises</option>
              <option value="album">An album</option>
            </select>
          </div>
          <input type="search" autoFocus placeholder={kind === "person" ? "Find a person…" : "Find an album…"} value={q} onChange={(e) => setQ(e.target.value)} />
          {problem && <p className="small error">{problem}</p>}
          <ul className="links">
            {found.map((item) => (
              <li key={item.id}>
                <button className="link" onClick={() => void link(kind, item.id)}>
                  {item.name}
                  {item.count !== undefined && <span className="small muted"> · {item.count} items</span>}
                </button>
              </li>
            ))}
            {found.length === 0 && <li className="small muted">{kind === "person" ? "Only people you've named in Immich are listed." : "No albums found."}</li>}
          </ul>
          <button className="link small" onClick={() => setSearching(false)}>
            Cancel
          </button>
        </div>
      ) : (
        <>
          {suggest && (
            <div className="suggest row">
              <Thumb ctx={ctx} path={`/api/immich/people/${suggest.id}/face`} alt={suggest.name} round />
              <span className="small">
                <strong>{suggest.name}</strong> in Immich looks like {contact.name}.
              </span>
              <button className="secondary small" onClick={() => void link("person", suggest.id)}>
                Link
              </button>
            </div>
          )}
          <button className="link" onClick={() => setSearching(true)}>
            <Icon name="image" /> {suggest ? "Someone else…" : "Link to a person or album in Immich"}
          </button>
        </>
      )}
    </section>
  );
}

function Thumb({ ctx, path, alt, round = false }: { ctx: Ctx; path: string; alt: string; round?: boolean }) {
  const [src, setSrc] = useState("");
  useEffect(() => {
    let url = "";
    let live = true;
    ctx.api
      .picture(path)
      .then((u) => {
        url = u;
        if (live) setSrc(u);
        else URL.revokeObjectURL(u);
      })
      .catch(() => undefined);
    return () => {
      live = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [ctx.api, path]);
  return src ? <img className={round ? "thumb round" : "thumb"} src={src} alt={alt} loading="lazy" /> : <span className={round ? "thumb round blank" : "thumb blank"} />;
}
