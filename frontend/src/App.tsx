import { useCallback, useEffect, useMemo, useState } from "react";
import { Api, AuthError, getApiKey, setApiKey, type SystemInfo } from "./api";
import { useSuiteTheme } from "@amy-workspaice/suite/theme";
import { Icon, type IconName } from "@amy-workspaice/suite/icons";
import { DialogHost } from "@amy-workspaice/suite/dialog";
import { ContactsView } from "./views/ContactsView";
import { ContactDrawer } from "./views/ContactDrawer";
import { ActivityView, BirthdaysView, DuplicatesView, ImportView } from "./views/Other";
import { SettingsView } from "./views/Immich";

export type View = "mine" | "directory" | "birthdays" | "duplicates" | "import" | "activity" | "settings";
const VIEWS: View[] = ["mine", "directory", "birthdays", "duplicates", "import", "activity", "settings"];

function parse(path: string): { view: View; contact: string | null; member?: string } {
  const [, first = "", second = ""] = path.split("/");
  if (first === "c" && second) return { view: "mine", contact: second };
  if (first === "member" && second) return { view: "directory", contact: null, member: decodeURIComponent(second) };
  return { view: (VIEWS as string[]).includes(first) ? (first as View) : "mine", contact: null };
}

const pathOf = (v: View) => (v === "mine" ? "/" : `/${v}`);

export type Ctx = {
  api: Api;
  system: SystemInfo | null;
  onError: (e: unknown) => void;
  open: (id: string) => void;
  changed: number;
  touch: () => void;
  go: (v: View) => void;
};

export function App({ signInError = "" }: { signInError?: string }) {
  const [key, setKey] = useState(getApiKey);
  const api = useMemo(() => new Api(key), [key]);
  const [{ view, contact: first, member }] = useState(() => parse(location.pathname));
  const [current, setCurrent] = useState<View>(view);
  const [contact, setContact] = useState<string | null>(first);
  const [error, setError] = useState(signInError);
  const [system, setSystem] = useState<SystemInfo | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [changed, setChanged] = useState(0);

  const logout = useCallback(() => {
    setApiKey("");
    setKey("");
  }, []);

  const onError = useCallback(
    (e: unknown) => {
      if (e instanceof AuthError) logout();
      setError(e instanceof Error ? e.message : String(e));
    },
    [logout],
  );

  const touch = useCallback(() => setChanged((n) => n + 1), []);

  useEffect(() => {
    if (!key) return;
    api.system().then(setSystem).catch(onError);
  }, [api, key, onError, changed]);

  useEffect(() => {
    if (!key || !member) return;
    api
      .people([member])
      .then((found) => {
        const card = found[member.toLowerCase()];
        if (card) {
          history.replaceState(null, "", `/c/${card.card}`);
          setContact(card.card);
        } else {
          history.replaceState(null, "", "/directory");
          setError(`${member} has no card you can see in the Directory.`);
        }
      })
      .catch(onError);
  }, [api, key, member, onError]);

  useEffect(() => {
    const onPop = () => {
      const r = parse(location.pathname);
      setCurrent(r.view);
      setContact(r.contact);
    };
    addEventListener("popstate", onPop);
    return () => removeEventListener("popstate", onPop);
  }, []);

  const go = (v: View) => {
    history.pushState(null, "", pathOf(v));
    setCurrent(v);
    setContact(null);
    setMenuOpen(false);
    setError("");
  };

  const open = useCallback((id: string) => {
    history.pushState(null, "", `/c/${id}`);
    setContact(id);
    setMenuOpen(false);
  }, []);

  const close = () => {
    history.pushState(null, "", pathOf(current));
    setContact(null);
  };

  if (!key) {
    return (
      <KeyPrompt
        error={error}
        onSubmit={(k) => {
          setError("");
          setApiKey(k);
          setKey(k);
        }}
      />
    );
  }

  const ctx: Ctx = { api, system, onError, open, changed, touch, go };
  const nav = (v: View, icon: IconName, label: string, count?: number) => (
    <button className={current === v ? "active" : ""} onClick={() => go(v)}>
      <Icon name={icon} /> {label}
      {count !== undefined && <span className="count">{count}</span>}
    </button>
  );

  return (
    <div className="shell">
      <aside className={`sidebar ${menuOpen ? "open" : ""}`}>
        <div className="brand">
          <Logo />
          {system && <span className="version">v{system.version}</span>}
        </div>
        <p className="readout product">Directory</p>
        <nav>
          {nav("mine", "user", "My contacts", system?.counts.mine)}
          {nav("directory", "users", "Directory", system?.counts.directory)}
          {nav("birthdays", "calendar", "Birthdays")}
          {nav("duplicates", "copy", "Duplicates")}
          {nav("import", "upload", "Import and export")}
          {nav("activity", "history", "Activity")}
          {nav("settings", "settings", "Settings")}
        </nav>
        {system?.me && (
          <div className="signed-in">
            <span className="small muted">
              {system.me.card ? (
                <button className="link small" onClick={() => open(system.me!.card!)}>
                  <Icon name="user" /> {system.me.username}
                </button>
              ) : (
                system.me.username
              )}
            </span>
            <button className="link small" onClick={() => void api.signOut().then(logout)}>
              Sign out
            </button>
          </div>
        )}
      </aside>
      {menuOpen && <div className="scrim" onClick={() => setMenuOpen(false)} />}
      <div className="main">
        <button className="menu-toggle" aria-label="Menu" onClick={() => setMenuOpen((o) => !o)}>
          <Icon name="menu" size={20} />
        </button>
        {error && (
          <p className="error banner" onClick={() => setError("")}>
            {error}
          </p>
        )}
        {(current === "mine" || current === "directory") && <ContactsView key={current} ctx={ctx} where={current} />}
        {current === "birthdays" && <BirthdaysView ctx={ctx} />}
        {current === "duplicates" && <DuplicatesView ctx={ctx} />}
        {current === "import" && <ImportView ctx={ctx} />}
        {current === "activity" && <ActivityView ctx={ctx} />}
        {current === "settings" && <SettingsView ctx={ctx} />}
      </div>
      {contact && <ContactDrawer key={contact} ctx={ctx} id={contact} onClose={close} onOpen={open} />}
      <DialogHost />
    </div>
  );
}

function KeyPrompt({ error, onSubmit }: { error: string; onSubmit: (key: string) => void }) {
  const [value, setValue] = useState("");
  return (
    <form
      className="key-prompt"
      onSubmit={(e) => {
        e.preventDefault();
        if (value.trim()) onSubmit(value.trim());
      }}
    >
      <div className="brand big">
        <Logo />
        <p className="readout product">Directory</p>
      </div>
      <p className="muted">
        Installed from the hub? Use its <strong>Open</strong> button and you're signed in automatically. Otherwise enter Directory's API key:
        it's printed in the container logs on first start and saved to <code>/data/secrets/api_key</code>.
      </p>
      <input type="password" autoFocus placeholder="amy-..." value={value} onChange={(e) => setValue(e.target.value)} />
      <button type="submit" className="primary">
        Continue
      </button>
      {error && <p className="error">{error}</p>}
    </form>
  );
}

function Logo() {
  const suite = useSuiteTheme();
  if (suite?.brand.logo || suite?.brand.name) {
    return (
      <span className="brand-custom">
        {suite.brand.logo && <img className="brand-logo custom" src={suite.brand.logo} alt={suite.brand.name ?? "Logo"} />}
        {suite.brand.name && !suite.brand.logo && <span className="brand-name">{suite.brand.name}</span>}
      </span>
    );
  }
  return (
    <>
      <img className="brand-logo on-dark" src="/brand/amy-workspaice-lockup.svg" alt="Amy-WorkspAIce" />
      <img className="brand-logo on-light" src="/brand/amy-workspaice-lockup-light.svg" alt="Amy-WorkspAIce" />
    </>
  );
}
