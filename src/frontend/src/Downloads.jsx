import React, { useEffect, useRef, useState } from "react";
import { api, formatBytes, formatDuration } from "./api.js";
import FileHostingManager from "./FileHostingManager.jsx";

function HttpDownloads() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let alive = true, busy = false;
    async function refresh() {
      if (!alive || busy || document.hidden) return;
      busy = true;
      try {
        const value = await api("/downloads/http");
        if (alive) { setData(value); setError(""); }
      } catch (e) {
        if (alive) { setData(null); setError(e.message); }
      } finally { busy = false; }
    }
    refresh();
    const timer = setInterval(refresh, 15000);
    return () => { alive = false; clearInterval(timer); };
  }, []);
  const host = location.hostname;
  const url = host.endsWith(".ts.net") ? "https://" + host + ":5800/" : null;
  return <section className="core-module">
    <h3>Download HTTP · JDownloader 2</h3>
    <p>Motore separato da qBittorrent: seleziona Download HTTP dalla pagina Moduli.</p>
    {error && <p role="alert">{error}</p>}
    <p role="status">Container: {data?.state || "non verificato"}</p>
    <p>Archivio: <code>data/media/downloads/jdownloader</code></p>
    <p>Internet: connessione diretta, non protetta da una VPN di uscita. Tailscale cifra l'accesso alla GUI.</p>
    {data?.vpn_required && <p role="alert">VPN obbligatoria: l'avvio di questo motore è bloccato.</p>}
    <p><a href="#/core">Gestisci attivazione da Moduli</a> · <a href="#/storage">Storage Manager</a></p>
    {data?.running && url && <p><a href={url} target="_blank" rel="noopener noreferrer">Apri stato download e gestione JDownloader ↗</a></p>}
    {!url && <p>Apri HomeServer dal suo indirizzo HTTPS Tailscale per accedere alla GUI.</p>}
    <p>La vista nativa mostra coda, progressi, velocità, tempo residuo ed errori. Il pannello non ricava percentuali dal filesystem. Accedi con l'account JDownloader dedicato.</p>
    <details>
      <summary>Prima configurazione</summary>
      <p>In Eco: <code>python3 src/scripts/core-admin.py prepare download_http --apply</code></p>
      <p>Prima di aggiungere contenuti autorizzati, imposta /output come directory, disattiva estrazione automatica e avvio automatico; limita download simultanei a 1 e controlla spazio e temperatura.</p>
      <p>Nessun account MyJDownloader necessario. Nessuna porta del router da aprire.</p>
    </details>
  </section>;
}

export default function DownloadsPage() {
  const [engine, setEngine] = useState("torrent");
  return <section className="core-page">
    <h2>Download Center</h2>
    <div role="group" aria-label="Motore download">
      <button type="button" aria-pressed={engine === "torrent"} onClick={() => setEngine("torrent")}>qBittorrent</button>{" "}
      <button type="button" aria-pressed={engine === "http"} onClick={() => setEngine("http")}>JDownloader 2</button>{" "}
      <button type="button" aria-pressed={engine === "hosting"} onClick={() => setEngine("hosting")}>File Hosting Manager</button>
    </div>
    {engine === "hosting" ? <FileHostingManager onSelectHttp={() => setEngine("http")} onSelectTorrent={() => setEngine("torrent")}/> : engine === "http" ? <HttpDownloads/> : <TorrentDownloads/>}
  </section>;
}

function TorrentDownloads() {
  const [data, setData] = useState(null);
  const [vpn, setVpn] = useState(null);
  const [vpnError, setVpnError] = useState("");
  const [error, setError] = useState("");
  const [pollError, setPollError] = useState("");
  const [magnet, setMagnet] = useState("");
  const [authorized, setAuthorized] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const inflight = useRef(false);

  async function refresh() {
    if (inflight.current) return;
    inflight.current = true;
    try {
      await Promise.all([
        api("/downloads").then(value => { setData(value); setPollError(""); }).catch(e => setPollError(e.message)),
        api("/vpn").then(value => { setVpn(value); setVpnError(""); }).catch(e => { setVpn(null); setVpnError(e.message); })
      ]);
    } finally { inflight.current = false; }
  }

  useEffect(() => {
    refresh();
    const timer = setInterval(() => { if (!document.hidden) refresh(); }, 10000);
    return () => clearInterval(timer);
  }, []);

  async function action(path, json) {
    if (busy) return;
    setBusy(true); setError(""); setMessage("");
    try {
      await api("/downloads" + path, { method: "POST", json });
      setMessage(path.endsWith("/record") ? "Evento registrato." : "Richiesta accettata. Lo stato si aggiorna dal motore.");
      if (!path) { setMagnet(""); setAuthorized(false); }
      await refresh();
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  const disabled = busy || !!pollError || !data;
  const networkDisabled = disabled || !vpn?.traffic_allowed || !!vpnError;
  return <section className="core-page">
    <h3>qBittorrent</h3>
    <p>Download personali · qBittorrent 5 · nessuna modifica ai torrent di altre categorie.</p>
    <p>Attiva Download automatici dalla pagina Moduli. I magnet vengono aggiunti in stato fermo: avviali manualmente.</p>
    <article className="core-module">
      <h3>VPN · WireGuard / Gluetun</h3>
      {vpnError && <p role="alert">{vpnError}</p>}
      {!vpn && !vpnError && <p>Verifica VPN in corso…</p>}
      {vpn && <>
        <p role={vpn.state === "ready" ? "status" : "alert"}>{vpn.detail}</p>
        <p>Politica VPN: {vpn.required ? "obbligatoria" : "opzionale"} · Gluetun: {vpn.gluetun} · Salute: {vpn.health || "—"}</p>
        <p>Rete condivisa: {vpn.attached ? "sì" : "no"} · Firewall configurato: {vpn.firewall_configured ? "sì" : "non confermato"}</p>
      </>}
      <p>VPN del browser e Tailscale non proteggono automaticamente il traffico Internet di qBittorrent. Serve un endpoint WireGuard esterno autorizzato; nessun servizio a pagamento viene attivato.</p>
      <p>Lo stato non certifica l'IP pubblico né l'assenza di perdite. Configurazione e test dal terminale; Tailscale indipendente.</p>
    </article>
    {pollError && <p role="alert">{pollError}</p>}
    {error && <p role="alert">{error}</p>}
    {message && <p role="status">{message}</p>}
    <details>
      <summary>Configurazione iniziale</summary>
      <p>Predisponi il modulo download con core-admin.py, attivalo e crea in qBittorrent la categoria hs-personal con percorso /media/downloads/hs-personal.</p>
      <p>Salva le credenziali WebUI sul server: <code>docker exec -it hs_backend python -m app.core.downloads</code></p>
      <p>Non disabilitare autenticazione, verifica host o CSRF di qBittorrent.</p>
    </details>
    <form className="core-module" onSubmit={e => { e.preventDefault(); action("", { magnet, authorized }); }}>
      <label htmlFor="personal-magnet">Magnet BitTorrent v1</label>
      <input id="personal-magnet" value={magnet} onChange={e => setMagnet(e.target.value)}
        placeholder="magnet:?xt=urn:btih:..." maxLength={4096} required style={{width:"100%"}} />
      <p>Viene usato solo l'infohash: eventuali URL tracker e webseed nel magnet vengono rimossi.</p>
      <label><input type="checkbox" checked={authorized} onChange={e => setAuthorized(e.target.checked)} /> Sono autorizzato a scaricare e condividere il contenuto.</label>
      <p><button disabled={networkDisabled || !authorized || !magnet.trim()}>Aggiungi in pausa</button></p>
    </form>
    {data && <>
      <div className="core-module">
        <p>{data.total} torrent personali · Ricezione {formatBytes(data.download_speed)}/s · Invio {formatBytes(data.upload_speed)}/s</p>
        <p>Archivio: <code>{data.save_path}</code></p>
      </div>
      {!data.jobs.length && <p>Nessun download personale.</p>}
      <div className="core-grid">
        {data.jobs.map(job => <article key={job.hash} className="core-module">
          <h3>{job.name || job.hash}</h3>
          <p>{job.state} · {formatBytes(job.size)}</p>
          <progress max={1} value={Math.max(0, Math.min(1, job.progress || 0))} style={{width:"100%"}} />
          <p>{((job.progress || 0) * 100).toFixed(1)}% · {formatBytes(job.dlspeed)}/s · ETA {job.eta >= 0 && job.eta < 8640000 ? formatDuration(job.eta) : "—"}</p>
          <button type="button" disabled={networkDisabled} onClick={() => action("/" + job.hash + "/start")}>Avvia</button>{" "}
          <button type="button" disabled={disabled} onClick={() => action("/" + job.hash + "/stop")}>Ferma</button>{" "}
          <button type="button" disabled={disabled} onClick={() => {
            if (window.confirm("Rimuovere il torrent dalla coda, conservando i file?")) action("/" + job.hash + "/remove");
          }}>Rimuovi dalla coda</button>{" "}
          {job.completed && <button type="button" disabled={disabled} onClick={() => action("/" + job.hash + "/record")}>Registra completamento</button>}
        </article>)}
      </div>
    </>}
    <p>La verifica dello spazio avviene prima dell'aggiunta e dell'avvio; non è una quota continua. Nessuna esecuzione automatica dei file.</p>
  </section>;
}
