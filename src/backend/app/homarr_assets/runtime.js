"use strict";

const homeOrigin = document.documentElement.dataset.homarrOrigin;
const login = document.querySelector("#login");
const logout = document.querySelector("#logout");
const refresh = document.querySelector("#refresh-monitor");
const visualStatus = document.querySelector("#monitor-message");
const commands = document.querySelector("#admin-tools");
let controlsRole = null;
let sessionGeneration = 0;

const nativeSessionRoutes = new Set(["GET /api/session","POST /api/session/login","POST /api/session/logout"]);

class ControlsRequestError extends Error {
  constructor(status) {
    super(status === 401 || status === 403 ? "Accesso non autorizzato o sessione scaduta." :
          "Operazione non disponibile (" + status + "). Aggiorna lo stato prima di riprovare.");
    this.status = status;
  }
}

async function controlsRequest(target, method = "GET", body) {
  // All callers use known relative paths; variable path segments are validated/encoded.
  if (!/^\/api\/[a-z0-9_.\/-]+(?:\?tail=200)?$/i.test(target) ||
      !["GET","POST","DELETE"].includes(method)) throw new ControlsRequestError(400);
  const headers = {};
  if (!nativeSessionRoutes.has(method + " " + target)) {
    const issued = await fetch(homeOrigin + "/__launch/proof", {
      method:"POST", credentials:"include", cache:"no-store", redirect:"error", referrerPolicy:"no-referrer",
      headers:{"Content-Type":"application/json"}, body:JSON.stringify({method,target})
    });
    if (!issued.ok) throw new ControlsRequestError(issued.status);
    const {proof} = await issued.json();
    if (typeof proof !== "string" || !/^[A-Za-z0-9_.-]{22,2048}$/.test(proof)) throw new ControlsRequestError(403);
    headers["X-Homarr-Proof"] = proof;
  }
  if (method !== "GET") headers["X-HomeServer-Request"] = "1";
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const reply = await fetch(target, {
    method, credentials:"same-origin", cache:"no-store", redirect:"error", referrerPolicy:"no-referrer", headers,
    body:body === undefined ? undefined : JSON.stringify(body)
  });
  if (!reply.ok) throw new ControlsRequestError(reply.status);
  return reply.status === 204 ? null : reply.json();
}

const catalogue = [
  ["Streaming","▶",["jellyfin","plex","seerr","maintainerr"]],
  ["Foto","▧",["immich","immich-ml"]],
  ["Downloader","↓",["download"]],
  ["Utility","◇",["scambio","syncthing","compressione","convertx"]],
  ["Sicurezza","⬡",["vaultwarden","pihole"]],
  ["Altro","✦",["uptime-kuma","beszel","ntfy","telegram","portainer","manutenzione","tailscale"]],
];

function renderLaunch(rows) {
  const links = document.querySelector("#launch-links");
  links.replaceChildren();
  const allowed = new Map(rows.filter(row => typeof row.name === "string").map(row => [row.id, row]));
  for (const [category, symbol, ids] of catalogue) {
    const section = document.createElement("section"), heading = document.createElement("h2"), grid = document.createElement("div");
    section.className = "category"; heading.textContent = category; grid.className = "tiles";
    section.append(heading,grid);
    for (const id of ids) {
      const row = allowed.get(id);
      if (!row) continue;
      // There is intentionally no app URL or navigation until direct-origin isolation is verified.
      const tile = document.createElement("div"), icon = document.createElement("span");
      const title = document.createElement("strong"), state = document.createElement("small");
      tile.className = "tile"; tile.title = "Apertura diretta non configurata";
      icon.className = "tile-icon"; icon.textContent = symbol; icon.setAttribute("aria-hidden","true");
      title.textContent = row.name;
      state.textContent = ({running:"Attivo",stopped:"Fermo",partial:"Parziale",not_created:"Non avviato"})[row.status] || "Non disponibile";
      state.className = row.status === "running" ? "online" : row.status === "stopped" ? "offline" : "";
      tile.append(icon,title,state); grid.append(tile);
    }
    if (grid.children.length) links.append(section);
  }
}

function resetSession() {
  controlsRole = null;
  commands.hidden = true;
  commands.open = false;
  refresh.hidden = true;
  renderLaunch([]);
  window.dispatchEvent(new Event("controls-reset"));
}

async function identify() {
  const generation = ++sessionGeneration;
  resetSession();
  login.hidden = true;
  try {
    const session = await controlsRequest("/api/session");
    if (sessionGeneration !== generation) return;
    if (!["standard","admin"].includes(session?.role)) throw new ControlsRequestError(403);
    controlsRole = session.role;
    commands.hidden = false;
    refresh.hidden = false;
    refresh.click();
  } catch (err) {
    if (sessionGeneration !== generation) return;
    login.hidden = err.status !== 401;
    visualStatus.textContent = err.status === 401 ? "Accedi per visualizzare il server." : "Sessione non disponibile.";
  }
}

login.addEventListener("submit", async event => {
  event.preventDefault();
  const button = login.querySelector("button");
  if (button.disabled) return;
  const body = Object.fromEntries(new FormData(login));
  login.reset(); button.disabled = true;
  try {
    await controlsRequest("/api/session/login","POST",body);
    await identify();
  } catch { visualStatus.textContent = "Accesso non riuscito."; }
  finally { button.disabled = false; body.password = ""; }
});

logout.addEventListener("click", async () => {
  if (logout.disabled) return;
  logout.disabled = true;
  const generation = ++sessionGeneration;
  resetSession();
  try {
    await controlsRequest("/api/session/logout","POST");
    if (sessionGeneration === generation) {
      login.hidden = false;
      visualStatus.textContent = "Sessione chiusa.";
    }
  } catch {
    if (sessionGeneration === generation) {
      commands.hidden = false;
      visualStatus.textContent = "Disconnessione non confermata. Riprova.";
    }
  } finally { logout.disabled = false; }
});

window.addEventListener("DOMContentLoaded", identify, {once:true});
