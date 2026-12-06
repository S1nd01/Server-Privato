import React, {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { HashRouter, useLocation, useNavigate } from "react-router-dom";
import { api } from "./api.js";
import { AccountPage, StandardServices } from "./Accounts.jsx";
import BackupPage from "./Backup.jsx";
import StoragePage from "./Storage.jsx";
import Controls from "./Controls.jsx";
import Login from "./Login.jsx";
import HostStatusPage from "./HostStatus.jsx";
import TerminalPage from "./Terminal.jsx";
import CorePage from "./Core.jsx";
import DownloadsPage from "./Downloads.jsx";
import MusicPage from "./Music.jsx";
import { PhotosPage, MediaPage } from "./Libraries.jsx";
import "./core.css";
import { AccessPage, NetworkPage } from "./Network.jsx";
import { ResourcesPage, ServiceDetail, ServicesPage } from "./Services.jsx";
import { Card, Empty } from "./ui.jsx";
import Welcome from "./Welcome.jsx";

const NAV = [
  { id: "users", label: "Utenti" },
  { id: "controls", label: "Controlli" },
  { id: "backup", label: "Backup" },
  { id: "storage", label: "Storage" },
  { id: "network", label: "Rete" },
  { id: "access", label: "Accessi" },
  { id: "security", label: "Sicurezza" },
  { id: "host", label: "Stato del PC" },
  { id: "core", label: "Moduli" },
  { id: "downloads", label: "Download" },
  { id: "music", label: "Musica" },
  { id: "photos", label: "Foto" },
  { id: "media", label: "Film e serie" },
  { id: "terminal", label: "Terminale", title: "Accesso SSH amministratore" },
  { id: "resources", label: "Admin", title: "Dashboard amministratore" },
];

function DashboardNavigation({ page, route }) {
  const [expanded, setExpanded] = useState(false);
  const toggle = useRef(null);
  const header = useRef(null);

  useEffect(() => { setExpanded(false); }, [route]);
  useEffect(() => {
    if (!expanded) return;
    function closeOutside(event) {
      if (!header.current?.contains(event.target)) setExpanded(false);
    }
    function closeOnEscape(event) {
      if (event.key === "Escape") {
        setExpanded(false);
        if (toggle.current?.getClientRects().length) toggle.current.focus();
      }
    }
    const desktop = window.matchMedia("(min-width: 1101px)");
    const closeOnDesktop = (event) => { if (event.matches) setExpanded(false); };
    document.addEventListener("pointerdown", closeOutside);
    document.addEventListener("keydown", closeOnEscape);
    desktop.addEventListener("change", closeOnDesktop);
    return () => {
      document.removeEventListener("pointerdown", closeOutside);
      document.removeEventListener("keydown", closeOnEscape);
      desktop.removeEventListener("change", closeOnDesktop);
    };
  }, [expanded]);

  return (
    <header className="homeserver-header" ref={header}>
      <a className="home-link" href="#/services"
        onClick={() => setExpanded(false)}
        aria-current={page === "services" ? "page" : undefined}>
        <img className="brand-mark" alt="" src="/icons/icon.svg" />
        <strong>HomeServer</strong>
      </a>
      <button type="button" className="nav-toggle button subtle" ref={toggle}
        aria-controls="primary-navigation" aria-expanded={expanded}
        onClick={() => setExpanded((open) => !open)}>
        <span aria-hidden="true">{expanded ? "×" : "☰"}</span>
        Menu
      </button>
      <nav id="primary-navigation" className="top-nav"
        data-expanded={expanded} aria-label="Navigazione principale">
        {NAV.map((item) => (
          <a key={item.id} title={item.title} href={"#/" + item.id}
            aria-current={page === item.id ? "page" : undefined}
            onClick={() => setExpanded(false)}>
            {item.label}
          </a>
        ))}
      </nav>
    </header>
  );
}

function SecurityPage({ service, stats, onAction, busy, access }) {
  const credentials = access?.items?.filter((item) =>
    ["vaultwarden-master", "vaultwarden-admin", "backup-vaultwarden"].includes(item.id)
  ) || [];
  return (
    <div className="page-stack">
      <Card title="Vaultwarden" subtitle="Gestione sicura delle password">
        <p>Il vault resta in Vaultwarden: questo pannello non mostra password, token o codici di recupero.</p>
        <p className="muted-copy">L'accesso al servizio richiede Tailscale e HTTPS. Usa il pulsante Apri quando sei connesso tramite il nome .ts.net del server.</p>
        <div className="action-row">
          <a className="button subtle" href="#/access">Accessi e recupero</a>
          <a className="button subtle" href="#/network">Stato Tailscale</a>
          <a className="button subtle" href="#/backup">Backup Restic</a>
        </div>
      </Card>
      {service ? <ServiceDetail service={service} stats={stats} onAction={onAction} busy={busy} />
        : <Card title="Stato Vaultwarden"><Empty>Stato del servizio non disponibile.</Empty></Card>}
      <Card title="Backup e recupero di Vaultwarden">
        <p>Il backup indipendente di Vaultwarden rimane separato da Restic e conserva, per impostazione predefinita, 14 copie.</p>
        <p>Conserva la password master, i codici di recupero della verifica in due passaggi e la passphrase del backup fuori dal server.</p>
        {credentials.length > 0 && <div className="access-list">
          {credentials.map((item) => <div className="access-item" key={item.id}>
            <div className="access-content">
              <strong>{item.name}</strong>
              <p>{item.where}</p>
              {item.note && <small>{item.note}</small>}
            </div>
          </div>)}
        </div>}
      </Card>
    </div>
  );
}

function DashboardApp() {
  const routerLocation = useLocation();
  const navigateTo = useNavigate();
  const route = routerLocation.pathname.replace(/^\//, "");
  const serviceId = /^services\/([a-z0-9-]+)$/.exec(route)?.[1];
  const legacy = { rete: "network", accessi: "access" };
  const page = serviceId
    ? "detail"
    : NAV.some((item) => item.id === route)
      ? route
      : Object.hasOwn(legacy, route)
        ? legacy[route]
        : "services";
  const gridScroll = useRef(0);
  const gridFocus = useRef(null);

  useLayoutEffect(() => {
    if (page === "services") {
      document
        .getElementById(gridFocus.current)
        ?.focus({ preventScroll: true });
      window.scrollTo(0, gridScroll.current);
    } else {
      window.scrollTo(0, 0);
    }
  }, [page, serviceId]);

  const [welcome, setWelcome] = useState(false);
  const [help, setHelp] = useState(false);
  const enter = useCallback(
    ({ go, help } = {}) => {
      if (go) navigateTo("/" + go);
      setHelp(Boolean(help));
      setWelcome(false);
    },
    [navigateTo],
  );
  const [user, setUser] = useState(null);
  const authenticated = Boolean(user);
  const admin = user?.role === "admin";
  const [checking, setChecking] = useState(true);
  const [authMessage, setAuthMessage] = useState("");
  const [services, setServices] = useState([]);
  const [stats, setStats] = useState(null);
  const [hostStatus, setHostStatus] = useState(null);
  const [modes, setModes] = useState([]);
  const [backup, setBackup] = useState(null);
  const [snapshots, setSnapshots] = useState(null);
  const [logs, setLogs] = useState("");
  const [network, setNetwork] = useState(null);
  const [access, setAccess] = useState(null);
  const [busyServices, setBusyServices] = useState(() => new Set());
  const [busyMode, setBusyMode] = useState(false);
  const refreshPending = useRef(false);
  const snapshotKey = useRef(null);
  const [busyJob, setBusyJob] = useState(false);
  const [toast, setToast] = useState("");
  const [lastUpdatedByPage, setLastUpdatedByPage] = useState({});
  const lastUpdated = lastUpdatedByPage[page];
  const [installPrompt, setInstallPrompt] = useState(null);
  const [refreshError, setRefreshError] = useState("");

  const notify = useCallback((message) => {
    setToast(message);
    window.setTimeout(() => setToast(""), 3500);
  }, []);

  const loadServices = useCallback(async () => {
    const result = await api("/services");
    setServices(result);
    return result;
  }, []);
  const loadStats = useCallback(async () => {
    const result = await api("/stats");
    setStats(result);
  }, []);
  const loadHostStatus = useCallback(async () => {
    setHostStatus(await api("/host/status"));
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
        if (page === "host") jobs.push(loadHostStatus());
        if (page === "backup" || full) jobs.push(loadBackup());
        if (page === "network" || full) jobs.push(loadNetwork());
        if (page === "access" || page === "security" || full) jobs.push(loadAccess());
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
    [page, loadServices, loadStats, loadHostStatus, loadBackup, loadNetwork, loadAccess],
  );

  useEffect(() => {
    let alive = true;
    api("/session")
      .then((session) => {
        if (alive) setUser(session);
      })
      .catch((error) => {
        if (!alive) return;
        if (error.status === 401) setWelcome(true);
        else setAuthMessage(error.message);
      })
      .finally(() => {
        if (alive) setChecking(false);
      });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    if (!authenticated) return;
    const onLost = () => {
      setUser(null);
      setServices([]);
      setHostStatus(null);
      setAuthMessage("Sessione scaduta. Accedi di nuovo.");
    };
    window.addEventListener("hs:auth-lost", onLost);
    return () => window.removeEventListener("hs:auth-lost", onLost);
  }, [authenticated]);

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
    if ("serviceWorker" in navigator && window.isSecureContext) {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    }
  }, []);

  useEffect(() => {
    const handler = (e) => {
      e.preventDefault();
      setInstallPrompt(e);
    };
    const installed = () => setInstallPrompt(null);
    window.addEventListener("beforeinstallprompt", handler);
    window.addEventListener("appinstalled", installed);
    return () => {
      window.removeEventListener("beforeinstallprompt", handler);
      window.removeEventListener("appinstalled", installed);
    };
  }, []);

  useEffect(() => {
    if (!admin) return;
    api("/modes")
      .then(setModes)
      .catch(() => setModes([]));
  }, [admin]);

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

  function openService(id) {
    gridScroll.current = window.scrollY;
    gridFocus.current = "service-" + id;
    navigateTo("/services/" + id, { state: { fromGrid: true } });
  }

  function backToServices() {
    if (routerLocation.state?.fromGrid) navigateTo(-1);
    else navigateTo("/services");
  }

  async function logout() {
    try {
      await api("/session/logout", { method: "POST" });
      setUser(null);
      setServices([]);
      setAuthMessage("");
      navigateTo("/services");
    } catch (error) {
      notify(error.message);
    }
  }

  const active = services.filter((s) => s.status === "running").length;
  const selected = services.find((service) => service.id === serviceId);
  const vaultwarden = services.find((service) => service.id === "vaultwarden");
  const pageTitle =
    page === "detail"
      ? selected?.name || "Dettaglio servizio"
      : NAV.find((item) => item.id === page)?.label || "Servizi";

  if (checking)
    return (
      <main className="loading-screen">
        <img className="brand-mark" alt="" src="/icons/icon.svg" />
        <p>Connessione a HomeServer…</p>
      </main>
    );
  if (!authenticated && welcome) return <Welcome onEnter={enter} />;
  if (!authenticated)
    return (
      <Login
        help={help}
        message={authMessage}
        onLogin={(session) => {
          setAuthMessage("");
          setUser(session);
          setWelcome(false);
        }}
      />
    );

  if (!admin)
    return <StandardServices key={user.username} username={user.username} onLogout={logout} logoutError={toast} />;

  return (
    <div className="app-shell">
      <DashboardNavigation page={page} route={route} />
      <div className="work-area">
        <main className="content">
          {(page === "detail" || page === "resources") && (
            <button
              type="button"
              className="button subtle back-link"
              onClick={backToServices}
            >
              ← Tutti i servizi
            </button>
          )}
          <div className="page-heading">
            <div>
              <h1>{pageTitle}</h1>
              {page === "services" && services.length > 0 && (
                <p>
                  {active} attivi su {services.length}
                </p>
              )}
            </div>
            <div className="page-tools">
              {lastUpdated && (
                <small>
                  Aggiornato {lastUpdated.toLocaleTimeString("it-IT")}
                </small>
              )}
              <button
                className="icon-button"
                aria-label="Aggiorna"
                title="Aggiorna"
                onClick={() => refresh(true)}
              >
                ↻
              </button>
            </div>
          </div>
          {refreshError && (
            <div className="inline-error" role="alert">
              {refreshError}
            </div>
          )}
          {(stats?.setup?.missing?.length || stats?.setup?.root_owned?.length) >
            0 &&
            (page === "resources" || page === "services") && (
              <details className="warning-box">
                <summary>Verifica le cartelle sul server</summary>
                <p>
                  Esegui <code>./src/scripts/sync-env.sh</code>.
                </p>
                {stats.setup.missing?.length > 0 && (
                  <p>Mancanti: {stats.setup.missing.join(", ")}</p>
                )}
                {stats.setup.root_owned?.length > 0 && (
                  <p>
                    Di proprietà di root: {stats.setup.root_owned.join(", ")}
                  </p>
                )}
              </details>
            )}
          {page === "services" && (
            <ServicesPage
              services={services}
              onAction={serviceAction}
              busyServices={busyServices}
              modes={modes}
              onMode={applyMode}
              busyMode={busyMode}
              onDetails={openService}
            />
          )}
          {page === "host" && <HostStatusPage data={hostStatus} />}
          {page === "terminal" && <TerminalPage />}
          {page === "core" && <CorePage />}
          {page === "storage" && <StoragePage />}
          {page === "downloads" && <DownloadsPage />}
          {page === "music" && <MusicPage />}
          {page === "photos" && <PhotosPage />}
          {page === "media" && <MediaPage />}
          {page === "resources" && (
            <ResourcesPage stats={stats} services={services} />
          )}
          {page === "detail" &&
            (selected ? (
              <ServiceDetail
                service={selected}
                stats={stats?.services?.[selected.id]}
                onAction={serviceAction}
                busy={busyServices.has(selected.id)}
              />
            ) : (
              <p className="empty-state">
                {services.length
                  ? "Servizio non disponibile."
                  : "In attesa dell’elenco dei servizi…"}
              </p>
            ))}
          {page === "controls" && <Controls services={services} onChanged={loadServices} />}
          {page === "backup" && (
            <BackupPage
              data={backup}
              snapshots={snapshots}
              logs={logs}
              onJob={startJob}
              loading={busyJob}
            />
          )}
          {page === "network" && (
            <NetworkPage
              data={network}
              onLogout={logout}
              installPrompt={installPrompt}
            />
          )}
          {page === "users" && <AccountPage />}
          {page === "access" && <AccessPage data={access} />}
          {page === "security" && (
            <SecurityPage service={vaultwarden} stats={stats?.services?.vaultwarden}
              onAction={serviceAction} busy={busyServices.has("vaultwarden")} access={access} />
          )}
          <footer className="homeserver-footer">
            <button className="text-button" onClick={logout}>
              Esci dal pannello
            </button>
          </footer>
        </main>
      </div>
      {toast && (
        <div className="toast" role="status">
          {toast}
        </div>
      )}
    </div>
  );
}

export default function App() {
  return (
    <HashRouter>
      <DashboardApp />
    </HashRouter>
  );
}
