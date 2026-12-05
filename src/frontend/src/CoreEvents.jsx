import React, { useEffect, useState } from "react";
import { api } from "./api.js";

const STATES = { recorded: "Registrato", pending: "In coda", leased: "In consegna",
  acked: "Confermato", failed: "Fallito" };

export default function CoreEvents() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    let loading = false;
    async function refresh() {
      if (!alive || loading || document.hidden) return;
      loading = true;
      try {
        const result = await api("/core/events?limit=20");
        if (alive) { setData(result); setError(""); }
      } catch (e) {
        if (alive) setError(e.message);
      } finally { loading = false; }
    }
    refresh();
    const timer = setInterval(refresh, 10000);
    return () => { alive = false; clearInterval(timer); };
  }, []);
  return <section className="core-module">
    <h3>Event Bus</h3>
    <p>Registro delle transizioni e coda persistente di consegna tra moduli.</p>
    {error && <p role="alert">Archivio eventi: {error}</p>}
    {!data && !error && <p>Caricamento eventi…</p>}
    {data && <>
      <p>{data.counts.pending || 0} in coda · {data.counts.leased || 0} in consegna · {data.counts.acked || 0} confermati · {data.counts.failed || 0} falliti</p>
      <p>{Object.values(data.counts).reduce((a, b) => a + b, 0)} / {data.capacity} eventi archiviati</p>
      {!data.events.length && <p>Nessun evento registrato.</p>}
      <ul>{data.events.map(event => <li key={event.event_id}>
        <strong>{event.topic}</strong> · {event.source}{event.destination ? " → " + event.destination : ""}
        {event.payload.target ? " · " + event.payload.target : ""} · {STATES[event.state] || event.state}
        {" · "}{new Date(event.created_at * 1000).toLocaleString("it-IT")}
      </li>)}</ul>
    </>}
    <p>I destinatari applicativi saranno collegati nelle prossime fasi. Nessun evento avvia automaticamente un servizio.</p>
  </section>;
}
