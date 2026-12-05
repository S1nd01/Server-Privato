import React, {useEffect, useRef, useState} from "react";
import {api, formatBytes} from "./api.js";

const avail = {ONLINE:"Online",OFFLINE:"Offline",UNKNOWN:"Non noto",TEMP_UNKNOWN:"Temporaneamente non noto"};
const states = {finished:"Completato",running:"In corso",skipped:"Saltato",disabled:"Disattivato",waiting:"In attesa",unknown:"Non noto"};
const bytes = v => v == null ? "—" : formatBytes(v);

export default function HostingLive({links, authorized}) {
  const [config,setConfig] = useState(null);
  const [poll,setPoll] = useState(false);
  const [report,setReport] = useState(null);
  const [error,setError] = useState("");
  const [notice,setNotice] = useState("");
  const [busy,setBusy] = useState(false);
  const inflight = useRef(false);
  useEffect(()=>{
    let alive = true;
    api("/jd/configuration").then(v=>{if(alive)setConfig(v);}).catch(e=>{if(alive)setError(e.message);});
    return ()=>{alive=false;};
  },[]);
  useEffect(()=>{
    if (!poll) return;
    let alive = true;
    const controller = new AbortController();
    async function refresh() {
      if (!alive || inflight.current || document.hidden) return;
      inflight.current = true;
      try {
        const data = await api("/jd/status",{signal:controller.signal});
        if(alive){setReport(data);setError("");}
      } catch(e) {
        if(alive){setReport(null);setError(e.message);setPoll(false);}
      } finally {inflight.current=false;}
    }
    refresh();
    const timer=setInterval(refresh,30000);
    return ()=>{alive=false;controller.abort();clearInterval(timer);};
  },[poll]);
  async function submit(){
    if (busy || !authorized || !config?.configured || links.length<1 || links.length>10) return;
    if (!window.confirm("Inviare questi URL a MyJDownloader per l'analisi in LinkGrabber? Nessun avvio richiesto.")) return;
    setBusy(true);setError("");setNotice("");
    try {
      const result=await api("/jd/links",{method:"POST",json:{links,authorized:true}});
      setNotice("Richiesta accettata (job "+result.job_id+"). L'analisi è asincrona: la disponibilità non è ancora confermata.");
      setPoll(true);
    } catch(e){setError(e.message);}
    finally{setBusy(false);}
  }
  return <article className="core-module">
    <h3>Collegamento JDownloader · MyJDownloader</h3>
    <p>Facoltativo. Invia URL autorizzati a LinkGrabber tramite il servizio esterno e aggiorna la coda ogni 30 secondi mentre la pagina è visibile. Nessun avvio, estrazione o eliminazione richiesti dal pannello.</p>
    {config && !config.configured && <p>Non configurato. Dal terminale del server: <code>docker exec -it hs_backend python -m app.core.jd_live</code>. Poi ricarica questa pagina.</p>}
    {config?.configured && <>
      <p>Domini HTTPS autorizzati: {config.domains.join(", ")}</p>
      <p><button type="button" disabled={busy || !authorized || !links.length || links.length>10} onClick={submit}>Invia a LinkGrabber ({links.length})</button>{" "}
      <button type="button" onClick={()=>{setReport(null);setError("");setPoll(v=>!v);}}>{poll?"Ferma monitoraggio":"Aggiorna automaticamente la coda"}</button></p>
      <p>Massimo 10 URL per invio; per liste miste o URL non validi, correggere la selezione. Il motore mantiene le proprie impostazioni: disattivare automazioni native prima dell'uso.</p>
    </>}
    {notice && <p role="status">{notice}</p>}
    {error && <p role="alert">{error}</p>}
    {report && <>
      <p role="status">Ultima lettura: {new Date(report.captured_at).toLocaleString("it-IT")} · {poll?"aggiornamento attivo":"monitoraggio fermo"} · intera coda del dispositivo dedicato.</p>
      {(report.linkgrabber_truncated || report.downloads_truncated) && <p>Report parziale: massimo 50 voci per lista.</p>}
      <h4>LinkGrabber · {report.linkgrabber.length}</h4>
      <div className="core-grid">{report.linkgrabber.map((r,i)=><div className="core-module" key={i}>
        <strong>{r.name || "Nome non disponibile"}</strong><p>{r.host || "—"} · {avail[r.availability] || "Non noto"} · {bytes(r.total)}</p>
      </div>)}</div>
      <h4>Download · {report.downloads.length}</h4>
      <div className="core-grid">{report.downloads.map((r,i)=>{
        const progress=r.loaded!==null && r.total>0?Math.min(1,r.loaded/r.total):null;
        return <div key={i} className="core-module"><strong>{r.name||"Nome non disponibile"}</strong>
          <p>{states[r.state]||"Non noto"} · {r.host||"—"}</p>
          {progress!==null && <progress aria-label="Avanzamento download" value={progress} max={1} style={{width:"100%"}}/>}
          <p>{bytes(r.loaded)} / {bytes(r.total)} · {r.speed===null?"—":bytes(r.speed)+"/s"}{progress!==null?" · "+(progress*100).toFixed(1)+"%":""}</p>
        </div>;
      })}</div>
    </>}
    <p>Per avviare i file selezionati, risolvere richieste di accesso e gestire la coda, usa la GUI nativa. Nessuna verifica VPN o integrità continua. Non reinviare richieste dal risultato ambiguo senza controllare LinkGrabber.</p>
  </article>;
}
