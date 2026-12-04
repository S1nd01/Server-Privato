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
import Controls from "./Controls.jsx";
import Login from "./Login.jsx";
import { AccessPage, NetworkPage } from "./Network.jsx";
import { ResourcesPage, ServiceDetail, ServicesPage } from "./Services.jsx";
import Welcome from "./Welcome.jsx";
import { useDashboardData } from "./hooks/useDashboardData.js";
import { useDashboardActions } from "./hooks/useDashboardActions.js";
import { useInstallPrompt } from "./hooks/useInstallPrompt.js";

const NAV = [
  { id: "users", label: "Utenti" },
  { id: "controls", label: "Controlli" },
  { id: "backup", label: "Backup" },
  { id: "network", label: "Rete" },
  { id: "access", label: "Accessi" },
  { id: "resources", label: "Admin", title: "Dashboard amministratore" },
];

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
  const [toast, setToast] = useState("");
  const notify = useCallback((message) => {
    setToast(message);
    window.setTimeout(() => setToast(""), 3500);
  }, []);

  const {
    services, setServices, stats, modes, backup, snapshots, logs, network, access,
    lastUpdated, refreshError, loadServices, loadStats, loadBackup, refresh,
  } = useDashboardData(page, admin);
  const { busyServices, busyMode, busyJob, serviceAction, applyMode, startJob } =
    useDashboardActions({ loadServices, loadStats, loadBackup, setServices, notify });
  const installPrompt = useInstallPrompt();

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
      setAuthMessage("Sessione scaduta. Accedi di nuovo.");
    };
    window.addEventListener("hs:auth-lost", onLost);
    return () => window.removeEventListener("hs:auth-lost", onLost);
  }, [authenticated, setServices]);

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
      <header className="homeserver-header">
        <a
          className="home-link"
          href="#/services"
          aria-current={page === "services" ? "page" : undefined}
        >
          <img className="brand-mark" alt="" src="/icons/icon.svg" />
          <strong>HomeServer</strong>
        </a>
        <nav className="top-nav" aria-label="Navigazione principale">
          {NAV.map((item) => (
            <a
              key={item.id}
              title={item.title}
              href={"#/" + item.id}
              aria-current={page === item.id ? "page" : undefined}
            >
              {item.label}
            </a>
          ))}
        </nav>
      </header>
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
