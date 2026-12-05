import React, { useEffect, useRef, useState } from "react";
import { api, formatBytes, formatDuration } from "./api.js";

export default function DownloadsPage() {
  const [data, setData] = useState(null);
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
      setData(await api("/downloads"));
      setPollError("");
    } catch (e) { setPollError(e.message); }
    finally { inflight.current = false; }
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
  return <section className="core-page">
    <h2>Download Center</h2>
    <p>Download personali · qBittorrent 5 · nessuna modifica ai torrent di altre categorie.</p>
    <p>Attiva Download automatici dalla pagina Moduli. I magnet vengono aggiunti in stato fermo: avviali manualmente.</p>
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
      <p><button disabled={disabled || !authorized || !magnet.trim()}>Aggiungi in pausa</button></p>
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
          <button type="button" disabled={disabled} onClick={() => action("/" + job.hash + "/start")}>Avvia</button>{" "}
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
