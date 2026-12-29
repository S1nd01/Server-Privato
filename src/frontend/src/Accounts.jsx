import React, { useEffect, useState } from "react";
import { api } from "./api.js";
import { Card, ErrorMessage } from "./ui.jsx";

export function StandardServices({ username, onLogout, logoutError }) {
  const [services, setServices] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      if (document.hidden) return;
      try {
        const result = await api("/services", { signal: controller.signal });
        if (!controller.signal.aborted) {
          setServices(result);
          setError("");
        }
      } catch (failure) {
        if (!controller.signal.aborted) setError(failure.message);
      }
    }
    load();
    const timer = window.setInterval(load, 5000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, []);

  const onTailnet = location.hostname.endsWith(".ts.net");
  return (
    <main className="content page-stack">
      <div className="page-heading">
        <div><h1>I tuoi servizi</h1><p>{username}</p></div>
        <button className="button subtle" onClick={onLogout}>Esci dal pannello</button>
      </div>
      {(error || logoutError) && <ErrorMessage>{error || logoutError}</ErrorMessage>}
      {!services && !error && <p>Caricamento servizi…</p>}
      {services?.length === 0 && <p>Nessun servizio assegnato o disponibile.</p>}
      <div className="action-row">
        {services?.map((service) => {
          const url = (!service.ts_only || onTailnet) &&
            `${onTailnet ? "https" : service.scheme}://${location.hostname}:${service.url_port}${service.path || ""}`;
          const active = ["running", "partial"].includes(service.status);
          return (
            <Card key={service.id} title={service.name}>
              {active && url ? <a className="button subtle" href={url}>Apri {service.name}</a>
                : <p>{active ? "Disponibile tramite Tailscale." : "Servizio al momento non disponibile."}</p>}
            </Card>
          );
        })}
      </div>
    </main>
  );
}

export function AccountPage() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [services, setServices] = useState([]);

  async function load() {
    setData(await api("/users"));
  }

  useEffect(() => { load().catch((failure) => setError(failure.message)); }, []);

  async function create(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api("/users", { method: "POST", json: { username, password, services } });
      setUsername("");
      setPassword("");
      setServices([]);
      await load();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  async function remove(name) {
    if (!window.confirm(`Rimuovere l’account ${name} e revocare le sue sessioni?`)) return;
    setBusy(true);
    setError("");
    try {
      await api("/users/" + encodeURIComponent(name), { method: "DELETE" });
      await load();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="page-stack">
      {error && <ErrorMessage>{error}</ErrorMessage>}
      {data && (
        <>
          <Card title="Crea utente standard">
            <form className="page-stack" onSubmit={create}>
              <div className="control-input">
                <label htmlFor="new-username">Username</label>
                <input id="new-username" autoComplete="off" minLength={3} maxLength={32} required
                  value={username} onChange={(event) => setUsername(event.target.value)} />
                <label htmlFor="new-password">Password iniziale</label>
                <input id="new-password" type="password" autoComplete="new-password" minLength={15} maxLength={128} required
                  value={password} onChange={(event) => setPassword(event.target.value)} />
              </div>
              <fieldset>
                <legend>Categorie e servizi autorizzati</legend>
                <p>Seleziona un'intera categoria oppure assegna soltanto i singoli servizi.</p>
                {data.categories.map((category) => {
                  const ids = category.services.map((service) => service.id);
                  const allSelected = ids.length > 0 && ids.every((id) => services.includes(id));
                  return (
                    <fieldset className="page-stack" key={category.id}>
                      <legend>{category.name}</legend>
                      {category.description && <small>{category.description}</small>}
                      <label>
                        <input type="checkbox" checked={allSelected}
                          onChange={(event) => setServices(event.target.checked
                            ? [...new Set([...services, ...ids])]
                            : services.filter((id) => !ids.includes(id)))} />
                        {" "}Tutta la categoria
                      </label>
                      <div className="action-row">
                        {category.services.map(({ id, name }) => (
                          <label key={id}>
                            <input type="checkbox" checked={services.includes(id)}
                              onChange={(event) => setServices(event.target.checked
                                ? [...services, id]
                                : services.filter((item) => item !== id))} />
                            {" "}{name}
                          </label>
                        ))}
                      </div>
                    </fieldset>
                  );
                })}
              </fieldset>
              <button className="button primary" disabled={busy}>Crea utente</button>
            </form>
          </Card>
          <Card title="Utenti standard">
            {!data.users.length && <p>Nessun utente standard.</p>}
            <ul>
              {data.users.map((user) => (
                <li key={user.username}>
                  <strong>{user.username}</strong>{" · "}
                  {data.categories
                    .map((category) => {
                      const assigned = category.services.filter((service) => user.services.includes(service.id));
                      return assigned.length === category.services.length && assigned.length > 0
                        ? category.name
                        : assigned.map((service) => service.name).join(", ");
                    })
                    .filter(Boolean)
                    .join(" · ") || "Nessun servizio"}
                  {" "}<button className="text-button" disabled={busy} onClick={() => remove(user.username)}>Rimuovi</button>
                </li>
              ))}
            </ul>
          </Card>
        </>
      )}
    </div>
  );
}
