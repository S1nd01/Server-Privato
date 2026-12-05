import React, { useEffect, useRef, useState } from "react";
import { api, formatBytes, formatDate } from "./api.js";

export default function StoragePage() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [root, setRoot] = useState("downloads");
  const [entries, setEntries] = useState(null);
  const [entryError, setEntryError] = useState("");
  const busy = useRef(false);
  async function refresh() {
    if (busy.current) return;
    busy.current = true;
    try { setData(await api("/storage")); setError(""); }
    catch (e) { setError(e.message); }
    finally { busy.current = false; }
  }
  useEffect(() => {
    refresh();
    const timer = setInterval(() => { if (!document.hidden) refresh(); }, 30000);
    return () => clearInterval(timer);
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    setEntries(null); setEntryError("");
    api("/storage/entries/" + root, {signal: controller.signal})
      .then(setEntries).catch(e => { if (e.name !== "AbortError") setEntryError(e.message); });
    return () => controller.abort();
  }, [root]);
  return <section className="core-page">
    <h2>Storage Manager</h2>
    <p>Inventario in sola lettura. Nessuna formattazione, cancellazione o montaggio automatico.</p>
    {error && <p role="alert">{error}</p>}
    {!data && !error && <p>Caricamento…</p>}
    {data && <>
      <h3>Filesystem delle librerie</h3>
      <div className="core-grid">
        {data.volumes.map(v => <article className="core-module" key={v.device}>
          <h4>{v.roots.join(" · ")}</h4>
          <p>Filesystem {v.device} · {formatBytes(v.available)} disponibili / {formatBytes(v.total)}</p>
          <progress value={Math.min(v.total, v.used)} max={v.total || 1} style={{width:"100%"}}/>
          <p>Riserva Core: {formatBytes(v.reserve)} {v.low_space && "· Spazio sotto soglia"}</p>
        </article>)}
      </div>
      <h3>Dischi rilevati da Linux</h3>
      <div className="core-grid">{data.devices.map(d => <article className="core-module" key={d.name}>
        <strong>{d.name} · {d.model || "Modello non disponibile"}</strong>
        <p>{formatBytes(d.bytes)} · {d.rotational === true ? "HDD" : d.rotational === false ? "Non rotazionale" : "Tipo sconosciuto"} · {d.removable ? "Rimovibile" : "—"}</p>
      </article>)}</div>
      <h3>SMART e temperature</h3>
      <p>{data.smart_timestamp ? "Report SMART: " + formatDate(data.smart_timestamp * 1000) : "Report SMART recente non disponibile: usa pc-monitor.py sul server."}</p>
      {data.smart.map((s,i) => <p key={i}>{s.device} · {s.model || ""} · {s.passed === true ? "PASSED" : s.passed === false ? "FAILED" : "Non verificabile"} · {s.temperature == null ? "—" : s.temperature + " °C"} {s.error || ""}</p>)}
      {data.temperatures.map(t => <p key={t.id}>{t.label}: {t.celsius} °C</p>)}
      <h3>Archivio Restic</h3>
      <article className="core-module">
        <p>{!data.backup.configured ? "Non configurato" : data.backup.disk ? (data.backup.disk.present ? "Disco esterno collegato" : "Disco esterno assente") : "Archivio locale"}</p>
        {data.backup.capacity && <p>{formatBytes(data.backup.capacity.available)} liberi · riserva {formatBytes(data.backup.capacity.reserve)}{data.backup.capacity.same_filesystem ? " · Stesso filesystem dei dati" : ""}</p>}
        <a href="#/backup">Apri gestione Restic</a>
      </article>
      <h3>Cartelle e importazione</h3>
      <p>{data.roots.filter(r => !r.available).map(r=>r.label).join(" · ") || "Tutte le cartelle configurate sono accessibili"}{data.roots.some(r=>!r.available) && " (non disponibili)"}</p>
      <label>Libreria <select value={root} onChange={e=>setRoot(e.target.value)}>
        {data.roots.filter(r=>["downloads","films","series","music","files"].includes(r.id)).map(r=><option key={r.id} value={r.id}>{r.label}</option>)}
      </select></label>
      {entryError && <p role="alert">{entryError}</p>}
      {entries && <><ul>{entries.entries.map(e=><li key={e.name}>{e.name} · {e.directory ? "Cartella" : formatBytes(e.bytes)}</li>)}</ul>{entries.truncated && <p>Elenco limitato, usa il terminale per il resto.</p>}</>}
      <p>Importazione verificata dal terminale in Eco: <code>python3 src/scripts/storage-import.py films "nome.mkv" --confirm-completed --apply</code>. Nessun file viene rimosso; vedi docs/storage.md.</p>
    </>}
  </section>;
}
