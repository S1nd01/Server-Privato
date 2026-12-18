const update = document.querySelector("#refresh-monitor");
const list = document.querySelector("#monitor-services");
const resources = document.querySelector("#monitor-resources");
const message = document.querySelector("#monitor-message");
const samples = { cpu: [], ram: [] };
let generation = 0;
const labels = {
  running: "Attivo", stopped: "Fermo", partial: "Parziale",
  not_created: "Non avviato", unknown: "Sconosciuto",
};
function clearMonitor() {
  generation++;
  list.replaceChildren();
  renderLaunch([]);
  if (resources) {
    resources.hidden = true;
    for (const key of ["cpu", "ram"]) {
      samples[key].length = 0;
      document.querySelector("#chart-" + key + " polyline").removeAttribute("points");
      document.querySelector("#value-" + key).textContent = "";
    }
  }
  message.textContent = "";
}
function draw(key, value) {
  if (typeof value !== "number" || !Number.isFinite(value) || value < 0 || value > 100) {
    document.querySelector("#value-" + key).textContent = "Non disponibile";
    return;
  }
  const points = samples[key];
  points.push(value);
  if (points.length > 12) points.shift();
  const coordinates = points.map((point, index) =>
    [4 + index * 10, 52 - point * .48].join(",")
  );
  if (points.length === 1) coordinates.push([5, 52 - value * .48].join(","));
  document.querySelector("#chart-" + key + " polyline").setAttribute("points", coordinates.join(" "));
  document.querySelector("#value-" + key).textContent = value.toFixed(1) + "%";
}
async function read(path) {
  const headers = {};
  if (path === "/api/stats" || path === "/api/services") {
    const proof = await pilotAdminProof(path === "/api/stats" ? "stats" : "list");
    if (proof) headers["X-Pilot-Admin-Proof"] = proof;
  }
  const result = await fetch(path, {cache: "no-store", credentials: "same-origin", redirect: "error", headers});
  if (!result.ok) throw new Error(String(result.status));
  return result.json();
}
document.querySelector("#logout").addEventListener("click", clearMonitor);
document.querySelector("#login").addEventListener("submit", clearMonitor);
update.addEventListener("click", async () => {
  const current = ++generation;
  update.disabled = true;
  try {
    const rows = await read("/api/services");
    if (generation !== current) return;
    if (!Array.isArray(rows)) throw new Error("format");
    list.replaceChildren();
    renderLaunch(rows);
    const ordered = [...rows].sort((a,b) => Number(b.id === "jellyfin") - Number(a.id === "jellyfin"));
    for (const service of ordered) {
      if (typeof service.name !== "string" || !Object.hasOwn(labels, service.status)) continue;
      const item = document.createElement("li");
      item.textContent = service.name + ": " + labels[service.status];
      list.append(item);
    }
    message.textContent = "Stato dei servizi aggiornato.";
    if (!resources) return;
    // The existing server enforces admin access. Board URLs never grant backend privileges.
    const { host } = await read("/api/stats");
    if (generation !== current) return;
    draw("cpu", host?.cpu_percent);
    draw("ram", host?.mem_total > 0 ? 100 * host.mem_used / host.mem_total : null);
    resources.hidden = false;
  } catch {
    if (generation !== current) return;
    clearMonitor();
    message.textContent = "Dati non disponibili. Verifica l’accesso.";
  } finally {
    update.disabled = false;
  }
});
