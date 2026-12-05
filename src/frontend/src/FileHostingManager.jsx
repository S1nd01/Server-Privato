import React, { useMemo, useState } from "react";
import HostingReport from "./HostingReport.jsx";
import HostingLive from "./HostingLive.jsx";
import { analyzeHostingLinks, eligibleHttpLinks, MAX_INPUT, MAX_LINKS } from "./hosting-links.js";

const kinds = {
  file_candidate: "Possibile file diretto",
  web_page: "Pagina web / hosting",
  magnet: "Magnet BitTorrent v1",
  invalid: "Formato non valido o non supportato",
};
const diagnostics = {
  outdated: "Controlla nella GUI nativa se JDownloader propone aggiornamenti ufficiali. Riprova con un file pubblico di test.",
  offline: "Lo stato riguarda il collegamento analizzato: verifica la disponibilità presso la fonte autorizzata.",
  no_links: "Il motore non ha riconosciuto risorse scaricabili. Il formato URL da solo non garantisce un plugin compatibile.",
  timeout: "Confronta con un piccolo download HTTPS da una fonte pubblica affidabile. Verifica DNS e connessione del container se anche quello fallisce.",
  denied: "Verifica i permessi di accesso e le condizioni del servizio. Non aggirare restrizioni o autenticazione.",
  temporary: "Consulta lo stato del servizio e riprova quando torna disponibile.",
};

export default function FileHostingManager({ onSelectHttp, onSelectTorrent }) {
  const [input, setInput] = useState("");
  const [authorized, setAuthorized] = useState(false);
  const [feedback, setFeedback] = useState("");
  const [diagnostic, setDiagnostic] = useState("");
  const { rows, error } = useMemo(() => analyzeHostingLinks(input), [input]);
  const httpLinks = eligibleHttpLinks(rows);
  const magnets = rows.filter(r => r.kind === "magnet" && !r.duplicate).length;
  async function copyLinks() {
    if (!authorized || error || !httpLinks.length) return;
    try {
      await navigator.clipboard.writeText(httpLinks.join("\n"));
      setFeedback("Link copiati. Nessun download avviato.");
    } catch {
      setFeedback("Appunti non disponibili: usa la selezione manuale nella casella di testo.");
    }
  }
  return <section className="core-page">
    <article className="core-module">
      <h3>File Hosting Manager</h3>
      <p>Analisi locale dei collegamenti. L'invio al motore avviene solo tramite la sezione collegamento MyJDownloader, dopo conferma esplicita. La compatibilità dei plugin non è deducibile dall'URL.</p>
      <label htmlFor="hosting-links">Collegamenti (uno per riga, massimo {MAX_LINKS})</label>
      <textarea id="hosting-links" rows={6} maxLength={MAX_INPUT} value={input}
        style={{width:"100%", boxSizing:"border-box", resize:"vertical"}}
        placeholder={"https://example.org/file.zip\nhttps://example.org/pagina"}
        onChange={e => { setInput(e.target.value); setAuthorized(false); setFeedback(""); }}
      />
      <p><button type="button" onClick={() => { setInput(""); setAuthorized(false); setFeedback(""); }}>Svuota</button></p>
      {error && <p role="alert">{error}</p>}
      <p role="status">{httpLinks.length} URL HTTP(S) unici · {magnets} magnet unici · {rows.filter(r => r.duplicate).length} duplicati · {rows.filter(r => r.kind === "invalid").length} non validi</p>
      <div className="core-grid">
        {rows.map(r => <article className="core-module" key={r.line}>
          <h4>Riga {r.line} · {kinds[r.kind]}</h4>
          {r.host && <p>Dominio: <code>{r.host}</code></p>}
          {r.duplicate && <p>Duplicato: escluso dalla copia.</p>}
          {["file_candidate", "web_page"].includes(r.kind) && <p>Motore suggerito: JDownloader 2. Disponibilità e plugin non verificati.</p>}
          {r.kind === "magnet" && <p>Motore suggerito: qBittorrent.</p>}
        </article>)}
      </div>
      <p><label><input type="checkbox" checked={authorized} onChange={e => { setAuthorized(e.target.checked); setFeedback(""); }}/> Sono autorizzato a scaricare i contenuti selezionati.</label></p>
      <p><button type="button" disabled={!authorized || !!error || !httpLinks.length} onClick={copyLinks}>Copia URL HTTP(S) unici</button>{" "}
      <button type="button" onClick={onSelectHttp}>Vai a JDownloader 2</button>{" "}
      <button type="button" onClick={onSelectTorrent}>Vai a qBittorrent</button></p>
      {feedback && <p role="status">{feedback}</p>}
      <p>La GUI nativa resta disponibile. Il collegamento facoltativo sotto consente invio a LinkGrabber e lettura della coda. Non vengono avviati moduli o trasferiti file automaticamente.</p>
    </article>
    <HostingLive links={httpLinks} authorized={authorized && !error && rows.every(r => r.kind !== 'invalid' && r.kind !== 'magnet')}/>
    <HostingReport/>
    <article className="core-module">
      <h3>Diagnostica LinkGrabber</h3>
      <label htmlFor="hosting-diagnostic">Errore osservato in JDownloader</label>{" "}
      <select id="hosting-diagnostic" value={diagnostic} onChange={e => setDiagnostic(e.target.value)}>
        <option value="">Seleziona un errore</option>
        <option value="outdated">Plugin outdated</option>
        <option value="offline">Offline</option>
        <option value="no_links">No links found</option>
        <option value="timeout">Connection timeout</option>
        <option value="denied">Access denied</option>
        <option value="temporary">Temporarily unavailable</option>
      </select>
      {diagnostics[diagnostic] && <p role="status">{diagnostics[diagnostic]}</p>}
      <p>Questa guida non legge i log di JDownloader e non aggira CAPTCHA o controlli del servizio.</p>
    </article>
  </section>;
}
