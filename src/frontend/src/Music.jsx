import React, { useEffect, useState } from "react";

import { api, formatDuration } from "./api.js";

export default function MusicPage() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    let loading = false;
    async function refresh() {
      if (!alive || loading || document.hidden) return;
      loading = true;
      try {
        const result = await api("/music");
        if (alive) { setData(result); setError(""); }
      } catch (e) {
        if (alive) setError(e.message);
      } finally { loading = false; }
    }
    refresh();
    const timer = setInterval(refresh, 20000);
    return () => { alive = false; clearInterval(timer); };
  }, []);
  const tailnet = location.hostname.endsWith(".ts.net");
  const local = ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname);
  const url = tailnet ? "https://" + location.hostname + ":4533" : local ? "http://127.0.0.1:4533" : null;
  return <section className="core-page">
    <h2>Music Center</h2>
    <p>La tua musica, senza catalogo commerciale esterno. Navidrome gestisce riproduzione, ricerca, playlist e preferiti.</p>
    <div className="core-module">
      <h3>Stato del modulo</h3>
      <p>{!data ? "In attesa di informazioni" : !data.installed ? "Da predisporre" : !data.running ? "Spento o parziale" : "In esecuzione"}</p>
      <p><a href="#/core">Gestisci attivazione esclusiva da Moduli</a></p>
      {data?.running && !error && url && <p><a href={url} target="_blank" rel="noopener noreferrer">Apri il lettore Navidrome ↗</a></p>}
      {data?.running && error && url && <p><a href={url} target="_blank" rel="noopener noreferrer">Apri Navidrome per verificare la configurazione ↗</a></p>}
      {!url && <p>Apri dal server locale o dall'indirizzo HTTPS Tailscale.</p>}
      <p>La riproduzione richiede un account Navidrome separato.</p>
    </div>
    {error && <p role="alert">{error}</p>}
    <details open={data?.configured === false ? true : undefined}>
      <summary>Prima configurazione</summary>
      <p>Predisponi <code>python3 src/scripts/core-admin.py prepare music --apply</code>, poi attiva Musica da Moduli.</p>
      <p>Copia i tuoi brani nella cartella music sotto DATA_DIR. Apri Navidrome e crea il primo account sul server locale. Per il Core crea una chiave in Players &amp; API keys, preferibilmente con un account normale.</p>
      <p><code>docker exec -it hs_backend python -m app.core.music</code></p>
    </details>
    {data?.reachable && !error && <section>
      <h3>Album aggiunti di recente</h3>
      <p>Navidrome {data.version} · fino a 30 album</p>
      {!data.albums.length && <p>Libreria vuota. Aggiungi i tuoi file audio e attendi la scansione.</p>}
      <div className="core-grid">
        {data.albums.map(album => <article key={album.id} className="core-module">
          <h3>{album.name || "Album"}</h3>
          <p>{album.artist || "Artista sconosciuto"} {album.year ? "· " + album.year : ""}</p>
          <p>{album.songCount ?? "—"} brani · {formatDuration(album.duration)}</p>
        </article>)}
      </div>
    </section>}
    <p>Prima di cambiare modulo termina la riproduzione. Nessuna importazione automatica dal downloader in questa versione.</p>
  </section>;
}
