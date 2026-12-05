import React, { useEffect, useRef, useState } from "react";
import { api, formatBytes } from "./api.js";
import CoreEvents from "./CoreEvents.jsx";

export default function CorePage() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const [pollError, setPollError] = useState("");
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
        if (alive) { setData(result); setPollError(""); }
      } catch (e) {
        if (alive) setPollError(e.message);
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

  if (!data) return <p role="status">{error || pollError || "Caricamento moduli…"}</p>;
  const disabled = !data.enabled || data.busy || pending || Boolean(pollError);
  const telemetry = data.resources?.sample;
  const policy = data.resources?.policy;
  return <section className="core-page">
    <h2>HomeServer Core</h2>
    <p>{data.enabled ? "Pilota esclusivo attivo" : "Pilota in sola lettura (abilitazione dal server)"}</p>
    <p>Servizi esclusi dalla commutazione: {data.unmanaged.join(", ")}.</p>
    {data.conflict && <p role="alert">Conflitto tra moduli attivi. Scegli un modulo o Eco dopo aver verificato le attività in corso.</p>}
    {!!data.retired_active?.length && <p role="alert">Container ritirati ancora attivi: {data.retired_active.join(", ")}. Il prossimo piano li include nell'arresto.</p>}
    {error && <p role="alert">{error}</p>}
    {pollError && <p role="alert">Inventario non aggiornato: {pollError}</p>}
    {telemetry && policy && <section className="core-module">
      <h3>Resource Manager</h3>
      <div className="core-grid">
        <p>RAM disponibile: <strong>{formatBytes(telemetry.memory_available)}</strong> / {formatBytes(telemetry.memory_total)}</p>
        <p>Disco dati libero: <strong>{formatBytes(telemetry.disk_available)}</strong></p>
        <p>Temperatura CPU: <strong>{telemetry.cpu_temperature == null ? "—" : telemetry.cpu_temperature + " °C"}</strong></p>
        <p>Carico 1 min: <strong>{telemetry.load?.[0]?.toFixed(2) ?? "—"}</strong> / {telemetry.logical_cores ?? "—"} CPU logiche</p>
      </div>
      <p>Protezione avvio: {policy.enabled ? "attiva" : "disattivata"} · Riserva RAM {policy.reserve_memory_mib} MiB · Disco {policy.reserve_disk_gib} GiB · CPU {policy.max_cpu_temp_c} °C</p>
      <p>La verifica avviene dopo lo spegnimento degli altri moduli. I budget sono prudenziali, non misure di consumo.</p>
    </section>}
    {data.last_job && <p role="status">Ultima transizione: {data.last_job.target} — {data.last_job.state}
      {data.last_job.error ? " — " + data.last_job.error : ""}</p>}
    <button disabled={disabled} onClick={() => change("eco")}>Modalità Eco</button>
    <div className="core-grid">
      {data.modules.map(m => <article key={m.id} className="core-module">
        <h3>{m.name}</h3>
        <p>{!m.installed ? "Da predisporre" : m.running ? "In esecuzione" : m.active ? "Parziale" : "Spento"}</p>
        <ul>{Object.entries(m.containers).map(([name, state]) => <li key={name}>{name}: {state}</li>)}</ul>
        {policy && <p>Budget avvio: {policy.budgets_mib[m.id]} MiB + riserva</p>}
        {!m.installed && <p>Dal terminale: <code>python3 src/scripts/core-admin.py prepare {m.id} --apply</code></p>}
        <button disabled={disabled || !m.installed} onClick={() => change(m.id)}>Attiva esclusivamente</button>
      </article>)}
    </div>
    <CoreEvents />
    <p>Il pilota non crea container e non rileva automaticamente le attività applicative in corso.</p>
  </section>;
}
