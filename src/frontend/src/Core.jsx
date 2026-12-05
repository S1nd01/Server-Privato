import React, { useEffect, useRef, useState } from "react";
import { api } from "./api.js";

export default function CorePage() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const request = useRef(false);

  async function refresh() {
    try {
      setData(await api("/core"));
      setError("");
    } catch (e) {
      setError(e.message);
    }
  }

  useEffect(() => {
    let alive = true;
    let loading = false;
    async function poll() {
      if (!alive || loading || document.hidden) return;
      loading = true;
      try {
        const result = await api("/core");
        if (alive) setData(result);
      } catch (e) {
        if (alive) setError(e.message);
      } finally {
        loading = false;
      }
    }
    poll();
    const timer = setInterval(poll, 5000);
    return () => { alive = false; clearInterval(timer); };
  }, []);

  async function change(target) {
    if (request.current) return;
    request.current = true;
    setPending(true);
    setError("");
    try {
      const plan = await api("/core/plan/" + target);
      const stop = plan.stop.join(", ") || "nessuno";
      const start = plan.start.join(", ") || "nessuno";
      if (!window.confirm("Arresto: " + stop + "\nAvvio/mantenimento: " + start +
          "\nVerifica che download, streaming, sincronizzazioni e altre attività siano terminate. Procedere?")) return;
      await api("/core/switch/" + target, { method: "POST", json: { confirm: true, plan_id: plan.plan_id } });
      await refresh();
    } catch (e) {
      setError(e.message);
    } finally {
      request.current = false;
      setPending(false);
    }
  }

  if (!data) return <p role="status">{error || "Caricamento moduli…"}</p>;
  const disabled = !data.enabled || data.busy || pending;
  return <section className="core-page">
    <h2>HomeServer Core</h2>
    <p>{data.enabled ? "Pilota esclusivo attivo" : "Pilota in sola lettura (abilitazione dal server)"}</p>
    <p>Servizi esclusi dalla commutazione: {data.unmanaged.join(", ")}.</p>
    {data.conflict && <p role="alert">Più moduli attivi. Scegli un modulo o Eco dopo aver verificato le attività in corso.</p>}
    {error && <p role="alert">{error}</p>}
    {data.last_job && <p role="status">Ultima transizione: {data.last_job.target} — {data.last_job.state}
      {data.last_job.error ? " — " + data.last_job.error : ""}</p>}
    <button disabled={disabled} onClick={() => change("eco")}>Modalità Eco</button>
    <div className="core-grid">
      {data.modules.map(m => <article key={m.id} className="core-module">
        <h3>{m.name}</h3>
        <p>{!m.installed ? "Da predisporre" : m.running ? "In esecuzione" : m.active ? "Parziale" : "Spento"}</p>
        <ul>{Object.entries(m.containers).map(([name, state]) => <li key={name}>{name}: {state}</li>)}</ul>
        <button disabled={disabled || !m.installed} onClick={() => change(m.id)}>Attiva esclusivamente</button>
      </article>)}
    </div>
    <p>Il pilota non crea container e non rileva automaticamente le attività applicative in corso.</p>
  </section>;
}
