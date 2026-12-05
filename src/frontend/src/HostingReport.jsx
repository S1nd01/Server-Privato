import React, {useState} from "react";
import {formatBytes} from "./api.js";
import {parseHostingReport, groupArchiveParts, MAX_REPORT} from "./hosting-report.js";

const avail = {ONLINE:"Online", OFFLINE:"Offline", UNKNOWN:"Non noto", TEMP_UNKNOWN:"Temporaneamente non noto"};
const states = {finished:"Completato",running:"In corso",skipped:"Saltato",disabled:"Disattivato",waiting:"Non in corso",unknown:"Non noto"};
const bytes = v => v === null ? "—" : formatBytes(v);

function Groups({rows}) {
  const groups = groupArchiveParts(rows);
  if (!groups.length) return null;
  return <div><h4>Possibili archivi multipart</h4>
    <p>Raggruppamento per nome e dominio nella stessa lista: nessuna prova di completezza o integrità.</p>
    {groups.map(g => <p key={JSON.stringify([g.host,g.type,g.name])}><strong>{g.name}</strong> · {g.host} · parti osservate: {g.parts.join(", ")}{g.gaps.length ? " · intervalli non osservati: "+g.gaps.map(([a,b])=>a===b ? a : a+"–"+b).join(", ") : ""}</p>)}
  </div>;
}

export default function HostingReport() {
  const [input,setInput] = useState("");
  const [report,setReport] = useState(null);
  const [error,setError] = useState("");
  function load(e) {
    e.preventDefault();
    try {setReport(parseHostingReport(input));setInput("");setError("");}
    catch (err) {setReport(null);setError(err.message);}
  }
  return <article className="core-module">
    <h3>Report JDownloader · sola lettura</h3>
    <p>Facoltativo: importa una fotografia del motore ottenuta tramite MyJDownloader. Richiede un account esterno; non è una connessione attiva dal pannello. La GUI nativa resta disponibile senza account.</p>
    <details><summary>Generare il report dal terminale</summary>
      <p>Configurare MyJDownloader soltanto se si accetta il servizio esterno. Usare il venv dedicato con myjdapi 1.1.11 e seguire docs/jdownloader.md. Nessuna API legacy o porta aggiuntiva.</p>
      <p><code>python3 src/scripts/jd-report.py --device "NOME_DISPOSITIVO" --allow-myjd</code></p>
      <p>Usare l'interprete del venv. Copiare solo il JSON, mai password o token. Il report contiene nomi di file e domini, non pubblicarlo.</p>
    </details>
    <form onSubmit={load}>
      <label htmlFor="jd-report">JSON del report</label>
      <textarea id="jd-report" rows={4} maxLength={MAX_REPORT} value={input} onChange={e=>setInput(e.target.value)}
        style={{width:"100%",boxSizing:"border-box"}}/>
      <p><button disabled={!input.trim()}>Importa report</button>{" "}
      <button type="button" onClick={()=>{setInput("");setReport(null);setError("");}}>Svuota report</button></p>
    </form>
    {error && <p role="alert">{error}</p>}
    {report && <>
      <p role="status">Fotografia del {new Date(report.captured_at).toLocaleString("it-IT")} · non in tempo reale · origine non verificata dal pannello</p>
      {(report.linkgrabber_truncated || report.downloads_truncated) && <p role="alert">Report parziale: almeno una lista supera 50 voci.</p>}
      <h4>LinkGrabber · {report.linkgrabber.length} voci</h4>
      <div className="core-grid">{report.linkgrabber.map((r,i)=><div className="core-module" key={i}>
        <strong>{r.name || "Nome non disponibile"}</strong>
        <p>{r.host || "Hosting non noto"} · {avail[r.availability]} · {bytes(r.total)}</p>
      </div>)}</div>
      <Groups rows={report.linkgrabber}/>
      <h4>Coda download · {report.downloads.length} voci</h4>
      <div className="core-grid">{report.downloads.map((r,i)=>{
        const progress = r.loaded !== null && r.total > 0 ? Math.min(1,r.loaded/r.total) : null;
        return <div className="core-module" key={i}>
          <strong>{r.name || "Nome non disponibile"}</strong>
          <p>{r.host || "Hosting non noto"} · {states[r.state]}</p>
          {progress !== null && <progress aria-label="Avanzamento al momento del report" value={progress} max={1} style={{width:"100%"}}/>}
          <p>{bytes(r.loaded)} / {bytes(r.total)} · {r.speed===null?"—":bytes(r.speed)+"/s"}{progress!==null?" · "+(progress*100).toFixed(1)+"%":""}</p>
        </div>;
      })}</div>
      <Groups rows={report.downloads}/>
    </>}
    <p>Il report non aggiunge o avvia download, non verifica i plugin, non prova l'integrità dei file e non modifica i moduli Core. Nessun dato inviato al backend.</p>
  </article>;
}
