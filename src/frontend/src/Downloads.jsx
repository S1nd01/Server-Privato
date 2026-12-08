import React, { useEffect, useState } from "react";
import { api, formatBytes, formatDuration } from "./api.js";
import { Card, Empty, Progress } from "./ui.jsx";

const STATES = {
  downloading: "In download", forcedDL: "Download forzato", stalledDL: "In attesa di peer",
  queuedDL: "In coda", pausedDL: "In pausa", stoppedDL: "Fermato", metaDL: "Metadati",
  forcedMetaDL: "Metadati", checkingDL: "Verifica", checkingResumeData: "Verifica",
  allocating: "Allocazione", moving: "Spostamento", error: "Errore", missingFiles: "File mancanti",
  uploading: "Completato / seeding", stalledUP: "Completato / seeding", queuedUP: "Completato / in coda",
  pausedUP: "Completato / in pausa", stoppedUP: "Completato / fermato", forcedUP: "Completato / seeding",
};

function useDownloads() {
  const [data, setData] = useState(null);
  useEffect(() => {
    const controller = new AbortController();
    let timer;
    let pending = false;
    async function refresh() {
      if (document.hidden || controller.signal.aborted || pending) return;
      pending = true;
      try {
        const response = await api("/downloads", { signal: controller.signal });
        if (!controller.signal.aborted) setData(response);
      } catch {
        if (!controller.signal.aborted) setData({ status: "unavailable" });
      } finally {
        pending = false;
      }
    }
    refresh();
    timer = window.setInterval(refresh, 15000);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      controller.abort();
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, []);
  return data;
}

function Transfer({ item }) {
  const percent = Math.max(0, Math.min(100, item.progress * 100));
  const eta = item.speed > 0 && item.eta >= 0 && item.eta < 8640000 ? formatDuration(item.eta) : "—";
  return (
    <li className="download-transfer">
      <div className="resource-heading">
        <strong className="download-name">{item.name}</strong>
        <span>{percent.toFixed(1)}%</span>
      </div>
      <Progress value={percent} />
      <div className="download-meta">
        <span>{STATES[item.state] || item.state || "Sconosciuto"}</span>
        {item.category && <span>{item.category}</span>}
        <span>{formatBytes(Math.max(0, item.size - item.remaining))} / {formatBytes(item.size)}</span>
        <span>{formatBytes(item.speed)}/s</span>
        <span>ETA {eta}</span>
      </div>
    </li>
  );
}

export default function Downloads({ compact = false }) {
  const data = useDownloads();
  const status = data?.status;
  const ready = status === "ready";
  const active = data?.active_count || 0;
  if (compact && (!ready || !active)) return null;
  const rows = data?.downloads || [];
  const notifications = { ready: "Pubblicazione ntfy attiva", not_configured: "Token ntfy da configurare", unavailable: "ntfy non raggiungibile: invii in coda", unknown: "Stato notifiche sconosciuto" };
  return (
    <Card title="Download in corso" subtitle={ready ? active + " non completati · " + formatBytes(data.total_speed) + "/s" : "Monitoraggio qBittorrent"}>
      {!data ? <Empty>Caricamento…</Empty> : status === "not_configured" ? (
        <Empty>Monitor non ancora configurato. Segui docs/download-monitor.md sul server.</Empty>
      ) : !ready ? (
        <Empty>{status === "stale" ? "Dati non aggiornati: verifica il container download-monitor." : "qBittorrent o monitor non raggiungibile. Verifica le credenziali e lo stato dei servizi."}</Empty>
      ) : (
        <>
          {!rows.length ? <Empty>Nessun download da completare.</Empty> : (
            <ul className="download-list">
              {(compact ? rows.slice(0, 3) : rows).map((item) => <Transfer key={item.id} item={item} />)}
            </ul>
          )}
          {active > (compact ? Math.min(rows.length, 3) : rows.length) && <small>Altri {active - (compact ? Math.min(rows.length, 3) : rows.length)} download non mostrati.</small>}
          {compact ? <a className="button subtle" href="#/downloads">Tutti i download →</a> : (
            <>
              <p className="download-meta">{notifications[data.notifications] || "Stato notifiche sconosciuto"} · {data.pending_notifications || 0} in coda</p>
              <small>Ultimo rilevamento: {new Date(data.updated_at * 1000).toLocaleString("it-IT")}</small>
              <h3>Completati di recente</h3>
              {!data.recent?.length ? <Empty>Nessun torrent completato presente nel client.</Empty> : (
                <ul className="download-list">
                  {data.recent.map((item) => <li key={item.id} className="download-transfer">
                    <strong className="download-name">{item.name}</strong>
                    <small>{new Date(item.completed_at * 1000).toLocaleString("it-IT")} · {formatBytes(item.size)}</small>
                  </li>)}
                </ul>
              )}
              <small>Completato indica fine del download in qBittorrent, non ancora necessariamente importato in Jellyfin.</small>
            </>
          )}
        </>
      )}
    </Card>
  );
}
