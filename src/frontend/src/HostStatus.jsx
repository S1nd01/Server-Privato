import React from "react";
import { formatBytes, formatDate, formatDuration } from "./api.js";
import { Card, Empty, Progress } from "./ui.jsx";

const number = (v, suffix = "") => v == null ? "Non disponibile" : v.toLocaleString("it-IT", { maximumFractionDigits: 1 }) + suffix;
const pct = (used, total) => used == null || !total ? null : used / total * 100;
const diff = (total, free) => total == null || free == null ? null : Math.max(0, total - free);
const states = { Charging: "In carica", Discharging: "In scarica", Full: "Carica completa", "Not charging": "Non in carica", Unknown: "Sconosciuto" };

function Metric({ name, value, detail, progress }) {
  return (
    <div className="resource">
      <div className="resource-heading"><span>{name}</span><strong>{value}</strong></div>
      {progress != null && <Progress value={progress} />}
      {detail && <small>{detail}</small>}
    </div>
  );
}

export default function HostStatusPage({ data }) {
  if (!data) return <Card title="Telemetria del PC"><Empty>In attesa dei dati del sistema…</Empty></Card>;
  const { cpu, memory, disks, monitor, smart } = data;
  // Preferire il campione host quando il container non vede i sensori fisici.
  const fallbackPower = !data.power.batteries.length && data.power.ac_online == null && monitor?.power;
  const power = fallbackPower || data.power;
  const temperatures = data.temperatures.length ? data.temperatures : (monitor?.temperatures || []);
  const fans = data.fans?.length ? data.fans : (monitor?.fans || []);
  const ram = diff(memory.total, memory.available);
  const swap = diff(memory.swap_total, memory.swap_free);
  const ac = power.ac_online;
  const cpuTemps = temperatures.filter(t => t.kind === "cpu").map(t => t.celsius);
  const warnings = [];
  if (ac === false && power.batteries.length) warnings.push("Alimentazione esterna assente: controlla l’autonomia.");
  if (cpuTemps.some(t => t >= 85)) warnings.push("Temperatura CPU elevata (soglia indicativa 85 °C).");
  if (power.batteries.some(b => b.charge_percent != null && b.charge_percent <= 20 && b.status === "Discharging")) warnings.push("Batteria in scarica con carica al 20% o inferiore.");
  if (disks.some(d => pct(d.used, d.used + d.available) >= 80)) warnings.push("Spazio dati utilizzato oltre la soglia dell’80%.");
  return (
    <div className="page-stack">
      <Card title="Panoramica PC" subtitle={"Rilevamento: " + formatDate(data.sampled_at)}>
        <p>Telemetria in sola lettura. Non sono attive azioni automatiche di arresto o riavvio.</p>
        <div className="resource-grid">
          <Metric name="Processore" value={cpu.model || "Non disponibile"} detail={number(cpu.logical_cores) + " processori logici"} />
          <Metric name="CPU utilizzata" value={number(cpu.percent, "%")} progress={cpu.percent} detail={"Carico 1 / 5 / 15 min: " + (cpu.load?.map(v => number(v)).join(" / ") || "Non disponibile")} />
          <Metric name="Tempo di attività" value={formatDuration(data.uptime_seconds)} />
          <Metric name="Alimentazione" value={ac === true ? "Rete elettrica" : ac === false ? "Alimentazione esterna assente" : "Non disponibile"} />
        </div>
        {warnings.length > 0 && <div className="warning-box" role="status">{warnings.map(w => <p key={w}>{w}</p>)}</div>}
      </Card>
      <Card title="Batteria e alimentazione" subtitle={"Carica attuale e capacità residua sono misure distinte." + (fallbackPower ? " Campione host: " + formatDate(new Date(monitor.timestamp * 1000)) : "")}>
        {!power.batteries.length && <Empty>Nessuna batteria rilevata o sensori non accessibili.</Empty>}
        {power.batteries.map(b => (
          <section key={b.name} className="page-stack" aria-label={"Batteria " + b.name}>
            <h3>{b.name} · {states[b.status] || "Stato non disponibile"}</h3>
            <div className="resource-grid">
              <Metric name="Carica attuale" value={number(b.charge_percent, "%")} progress={b.charge_percent} />
              <Metric name="Salute batteria" value={number(b.health_percent, "%")} detail="Capacità massima rispetto alla capacità di fabbrica." />
              <Metric name="Capacità massima" value={b.energy_full_wh != null ? number(b.energy_full_wh, " Wh") : number(b.charge_full_mah, " mAh")} detail={"Nominale: " + (b.energy_design_wh != null ? number(b.energy_design_wh, " Wh") : number(b.charge_design_mah, " mAh"))} />
              <Metric name="Autonomia stimata" value={b.remaining_seconds == null ? "Non disponibile" : formatDuration(b.remaining_seconds)} detail="Stima istantanea disponibile solo durante la scarica." />
              <Metric name="Cicli di carica" value={number(b.cycles)} />
              <Metric name="Soglie di ricarica" value={b.charge_start_percent == null && b.charge_stop_percent == null ? "Non esposte dal driver" : number(b.charge_start_percent, "%") + " / " + number(b.charge_stop_percent, "%")} />
            </div>
          </section>
        ))}
      </Card>
      <Card title="Memoria e swap">
        <div className="resource-grid">
          <Metric name="RAM utilizzata" value={number(pct(ram, memory.total), "%")} progress={pct(ram, memory.total)} detail={formatBytes(ram) + " / " + formatBytes(memory.total) + " · disponibili " + formatBytes(memory.available)} />
          <Metric name="Swap utilizzata" value={memory.swap_total === 0 ? "Non configurata" : number(pct(swap, memory.swap_total), "%")} progress={pct(swap, memory.swap_total)} detail={formatBytes(swap) + " / " + formatBytes(memory.swap_total) + " · l’occupazione non misura da sola la pressione RAM."} />
        </div>
      </Card>
      <Card title="Temperature" subtitle={"Sensori identificati dal driver Linux; i sensori generici non vengono attribuiti alla CPU." + (!data.temperatures.length && temperatures.length ? " Campione host: " + formatDate(new Date(monitor.timestamp * 1000)) : "")}>
        {temperatures.length ? <div className="resource-table"><table><thead><tr><th>Sensore</th><th>Tipo</th><th>Temperatura</th></tr></thead><tbody>
          {temperatures.map(t => <tr key={t.id}><th scope="row">{t.label}</th><td>{{cpu:"CPU", storage:"Disco", other:"Altro"}[t.kind]}</td><td>{number(t.celsius, " °C")}</td></tr>)}
        </tbody></table></div> : <Empty>Sensori non disponibili su questo sistema.</Empty>}
        {fans.length > 0 && <div className="resource-grid">{fans.map(f => <Metric key={f.id} name={f.label} value={number(f.rpm, " RPM")} />)}</div>}
      </Card>
      <Card title="Spazio disco" subtitle="Filesystem delle cartelle dati e foto, senza duplicare lo stesso disco.">
        {disks.length ? <div className="resource-grid">{disks.map(d => (
          <Metric key={d.labels.join(", ")} name={d.labels.join(" / ")} value={number(pct(d.used, d.used + d.available), "%")} progress={pct(d.used, d.used + d.available)} detail={formatBytes(d.available) + " disponibili · " + formatBytes(d.total) + " totali"} />
        ))}</div> : <Empty>Filesystem dei dati non rilevati.</Empty>}
      </Card>
      <Card title="Salute dei dischi (SMART)" subtitle="Report opzionale letto sul sistema host; nessun dispositivo montato nel backend.">
        {!smart?.devices?.length ? <Empty>Nessun report SMART recente. Configura il monitor host (docs/stato-pc.md).</Empty> : <>
          <p>Ultimo rilevamento: {formatDate(new Date(smart.timestamp * 1000))}</p>
          {smart.devices.map(d => <section key={d.device} className="page-stack">
            <h3>{d.model || d.device}</h3>
            {d.error ? <Empty>{d.error}</Empty> : <div className="resource-grid">
              <Metric name="Esito SMART" value={d.passed === true ? "Superato" : d.passed === false ? "Errore" : "Non disponibile"} />
              <Metric name="Usura nominale" value={number(d.percentage_used, "%")} />
              <Metric name="Riserva disponibile" value={number(d.available_spare, "%")} />
              <Metric name="Errori integrità" value={number(d.media_errors)} />
              <Metric name="Spegnimenti non sicuri" value={number(d.unsafe_shutdowns)} />
              <Metric name="Ore accensione" value={number(d.power_on_hours, " h")} />
            </div>}
          </section>)}
        </>}
      </Card>
      <Card title="Monitoraggio H24" subtitle="Controlli anche a pannello chiuso tramite pianificazione sul PC.">
        <p>{monitor ? "Ultimo campione host: " + formatDate(new Date(monitor.timestamp * 1000)) : "Monitor host non configurato o campione scaduto."}</p>
        <p>Notifiche ntfy: {monitor?.notifications_enabled ? "Abilitate" : "Non attive"}.</p>
        {monitor?.notification_errors?.length > 0 && <div className="inline-error" role="alert">Invio di uno o più avvisi non riuscito.</div>}
        <p>Le azioni automatiche sui servizi e lo spegnimento del PC non sono abilitate.</p>
      </Card>
      <Card title="Monitoraggio storico">
        <p>Per serie temporali, storico dei consumi e notifiche, usa Beszel dalla pagina dei servizi. Questa pagina mostra lo stato istantaneo.</p>
        <a className="button subtle" href="#/services/beszel">Apri dettagli Beszel</a>
      </Card>
    </div>
  );
}
