import React, { useEffect, useState } from "react";
import { api, formatDate } from "./api.js";

const CONFIG = {
  photos: {
    title: "Foto e video", provider: "Immich", port: 2283,
    description: "Album, foto, video e backup dal telefono. La galleria e i caricamenti restano nell'interfaccia Immich.",
    counters: { images: "Foto", videos: "Video", total: "Totale" },
    section: "Album aggiornati di recente",
    keyHelp: "Nelle impostazioni account Immich crea una chiave con i soli permessi album.read e asset.statistics.",
  },
  media: {
    title: "Film e serie", provider: "Jellyfin", port: 8096,
    description: "Catalogo locale di film e serie. Riproduzione e account in Jellyfin, richieste in Seerr.",
    counters: { MovieCount: "Film", SeriesCount: "Serie", EpisodeCount: "Episodi" },
    section: "Aggiunti di recente",
    keyHelp: "Nel pannello amministratore Jellyfin crea una chiave API dedicata a HomeServer. È una credenziale potente: non condividerla.",
  },
};

function serviceURL(port) {
  const host = location.hostname;
  if (host.endsWith(".ts.net")) return "https://" + host + ":" + port;
  if (["localhost", "127.0.0.1", "[::1]"].includes(host)) return "http://127.0.0.1:" + port;
  return null;
}

function LibraryPage({ mode }) {
  const c = CONFIG[mode];
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    let loading = false;
    async function refresh() {
      if (!alive || loading || document.hidden) return;
      loading = true;
      try {
        const result = await api("/" + mode);
        if (alive) { setData(result); setError(""); }
      } catch (e) {
        if (alive) { setData(null); setError(e.message); }
      } finally { loading = false; }
    }
    refresh();
    const timer = setInterval(refresh, 30000);
    return () => { alive = false; clearInterval(timer); };
  }, [mode]);
  const url = serviceURL(c.port);
  return <section className="core-page">
    <h2>{c.title}</h2>
    <p>{c.description}</p>
    <section className="core-module">
      <h3>Stato del modulo</h3>
      <p>{!data ? "In attesa di informazioni" : !data.installed ? "Da predisporre" : !data.running ? "Spento o parziale" : "In esecuzione"}</p>
      <p><a href="#/core">Gestisci attivazione da Moduli</a></p>
      {data && Object.entries(data.containers).map(([name, state]) => <div key={name}>{name}: {state}</div>)}
      {data?.containers[mode === "photos" ? "immich_server" : "jellyfin"] === "running" && url &&
        <p><a href={url} target="_blank" rel="noopener noreferrer">Apri {c.provider} ↗</a></p>}
      {mode === "media" && data?.containers.seerr === "running" && serviceURL(5055) &&
        <p><a href={serviceURL(5055)} target="_blank" rel="noopener noreferrer">Apri Seerr ↗</a></p>}
      {!url && <p>Accesso dal server locale o tramite HTTPS Tailscale.</p>}
    </section>
    {(error || data?.error) && <p role="alert">{error || data.error}</p>}
    <details open={data?.configured === false ? true : undefined}>
      <summary>Configurazione iniziale</summary>
      <p>Predisponi <code>python3 src/scripts/core-admin.py prepare {mode} --apply</code> e attiva il modulo da Moduli.</p>
      <p>{c.keyHelp}</p>
      <p><code>docker exec -it hs_backend python -m app.core.libraries {mode}</code></p>
    </details>
    {data?.reachable && <>
      <div className="core-grid">
        {Object.entries(c.counters).map(([key, label]) => <article key={key} className="core-module">
          <h3>{label}</h3>
          <p><strong>{data.counts[key] == null ? "—" : data.counts[key].toLocaleString("it-IT")}</strong></p>
        </article>)}
      </div>
      <h3>{c.section}</h3>
      {data.listing_error ? <p role="alert">{data.listing_error}</p> :
        !data.items.length ? <p>Nessun contenuto da mostrare.</p> :
        <div className="core-grid">
          {data.items.map(item => <article key={item.id} className="core-module">
            <h3>{item.name}</h3>
            {mode === "photos" ? <p>{item.asset_count ?? "—"} elementi · {formatDate(item.updated_at)}</p> :
              <p>{item.type === "Movie" ? "Film" : "Serie"}{item.year ? " · " + item.year : ""}</p>}
          </article>)}
        </div>}
    </>}
    {mode === "photos" ?
      <p>Il backup automatico del telefono e il riconoscimento operano soltanto mentre Foto è attivo. Prima di cambiare modulo termina i caricamenti e i lavori in corso.</p> :
      <p>In modalità esclusiva Radarr e Sonarr sono spenti mentre Film e serie è attivo. Le richieste automatiche Seerr non sono ancora inoltrate tramite Event Bus: non considerarle accodate dal Core.</p>}
  </section>;
}

export function PhotosPage() { return <LibraryPage mode="photos" />; }
export function MediaPage() { return <LibraryPage mode="media" />; }
