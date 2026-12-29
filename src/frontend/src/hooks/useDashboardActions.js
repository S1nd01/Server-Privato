import { useState } from "react";
import { api } from "../api.js";

// Comandi del pannello e relativi stati di attesa.
export function useDashboardActions({ loadServices, loadStats, loadBackup, setServices, notify }) {
  const [busyServices, setBusyServices] = useState(() => new Set());
  const [busyMode, setBusyMode] = useState(false);
  const [busyJob, setBusyJob] = useState(false);
  async function serviceAction(service, action) {
    if (busyServices.has(service.id)) return;
    if (action === "stop" && !window.confirm("Arrestare " + service.name + "?"))
      return;
    setBusyServices((prev) => new Set(prev).add(service.id));
    try {
      await api("/services/" + service.id + "/" + action, { method: "POST" });
      notify(service.name + ": operazione completata");
      await Promise.all([loadServices(), loadStats()]);
    } catch (error) {
      notify(error.message);
    } finally {
      setBusyServices((prev) => {
        const next = new Set(prev);
        next.delete(service.id);
        return next;
      });
    }
  }

  async function applyMode(mode) {
    if (
      busyMode ||
      !window.confirm("Applicare la modalità «" + mode.name + "»?")
    )
      return;
    setBusyMode(true);
    try {
      const result = await api("/modes/" + mode.id + "/apply", {
        method: "POST",
      });
      setServices(result.services || []);
      notify("Modalità " + mode.name + " applicata");
    } catch (error) {
      notify(error.message);
    } finally {
      setBusyMode(false);
    }
  }

  async function startJob(kind) {
    if (busyJob) return;
    setBusyJob(true);
    try {
      const result = await api("/backup/jobs", {
        method: "POST",
        json: { kind },
      });
      notify(result.warnings?.join(" · ") || "Operazione backup avviata");
      await loadBackup();
    } catch (error) {
      notify(error.message);
    } finally {
      setBusyJob(false);
    }
  }

  return { busyServices, busyMode, busyJob, serviceAction, applyMode, startJob };
}
