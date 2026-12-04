import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api.js";

// Dati remoti del pannello, aggiornamenti periodici e cache delle snapshot.
export function useDashboardData(page, admin) {
  const [services, setServices] = useState([]);
  const [stats, setStats] = useState(null);
  const [modes, setModes] = useState([]);
  const [backup, setBackup] = useState(null);
  const [snapshots, setSnapshots] = useState(null);
  const [logs, setLogs] = useState("");
  const [network, setNetwork] = useState(null);
  const [access, setAccess] = useState(null);
  const refreshPending = useRef(false);
  const snapshotKey = useRef(null);
  const [lastUpdatedByPage, setLastUpdatedByPage] = useState({});
  const lastUpdated = lastUpdatedByPage[page];
  const [refreshError, setRefreshError] = useState("");

  const loadServices = useCallback(async () => {
    const result = await api("/services");
    setServices(result);
    return result;
  }, []);
  const loadStats = useCallback(async () => {
    const result = await api("/stats");
    setStats(result);
  }, []);
  const loadBackup = useCallback(async () => {
    const result = await api("/backup/status");
    setBackup(result);
    if (
      page === "backup" &&
      result.initialized &&
      result.job?.result !== "running"
    ) {
      const key = JSON.stringify([
        result.repo,
        result.last_backup_at,
        result.job?.finished_at,
      ]);
      if (snapshotKey.current !== key) {
        setSnapshots(await api("/backup/snapshots"));
        snapshotKey.current = key;
      }
    } else {
      setSnapshots(null);
      snapshotKey.current = null;
    }
    if (page === "backup" && result.job) {
      const jobLogs = await api("/backup/jobs/current/logs?tail=60");
      setLogs(jobLogs.logs || "");
    } else setLogs("");
  }, [page]);
  const loadNetwork = useCallback(async () => {
    const result = await api("/tailscale/status");
    setNetwork(result);
  }, []);
  const loadAccess = useCallback(async () => {
    const result = await api("/access");
    setAccess(result);
  }, []);

  const refresh = useCallback(
    async (full = false) => {
      if (refreshPending.current) return;
      refreshPending.current = true;
      try {
        const jobs = [loadServices()];
        if (full) jobs.push(loadStats());
        if (page === "backup" || full) jobs.push(loadBackup());
        if (page === "network" || full) jobs.push(loadNetwork());
        if (page === "access" || full) jobs.push(loadAccess());
        const results = await Promise.allSettled(jobs);
        const failed = results.find((result) => result.status === "rejected");
        setRefreshError(
          failed ? failed.reason?.message || "Aggiornamento parziale" : "",
        );
        if (!failed) {
          const updatedAt = new Date();
          setLastUpdatedByPage((previous) => ({ ...previous, [page]: updatedAt }));
        }
      } catch (error) {
        setRefreshError(error.message || "Aggiornamento non riuscito");
      } finally {
        refreshPending.current = false;
      }
    },
    [page, loadServices, loadStats, loadBackup, loadNetwork, loadAccess],
  );

  useEffect(() => {
    if (!admin) return;
    let alive = true;
    const run = async (full) => {
      if (document.hidden || !alive) return;
      try {
        await refresh(full);
      } catch (error) {
        if (alive) setRefreshError(error.message || "Errore di aggiornamento");
      }
    };
    run(true);
    const timer = window.setInterval(() => run(false), 5000);
    const statsTimer = window.setInterval(() => {
      if (!document.hidden)
        loadStats().catch((error) => setRefreshError(error.message));
    }, 15000);
    const onVisible = () => {
      if (!document.hidden) run(true);
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      alive = false;
      window.clearInterval(timer);
      window.clearInterval(statsTimer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [admin, refresh, loadStats]);

  useEffect(() => {
    if (!admin) return;
    api("/modes")
      .then(setModes)
      .catch(() => setModes([]));
  }, [admin]);

  return {
    services, setServices, stats, modes, backup, snapshots, logs, network, access,
    lastUpdated, refreshError, loadServices, loadStats, loadBackup, refresh,
  };
}
