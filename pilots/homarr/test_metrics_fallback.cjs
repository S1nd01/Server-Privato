const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const source = fs.readFileSync(path.resolve(__dirname,
  "../../src/backend/app/homarr_assets/metrics.js"), "utf8");

function boot(role, respond) {
  const elements = new Map(), events = [];
  const make = () => ({
    children: [], events: {}, textContent: "", hidden: true, disabled: false,
    append(n) { this.children.push(n); }, replaceChildren() { this.children = []; },
    addEventListener(name, fn) { this.events[name] = fn; },
    setAttribute() {}, removeAttribute() {},
  });
  const window = make();
  window.dispatchEvent = e => { events.push(e.type); window.events[e.type]?.(); };
  const lookup = id => {
    if (!elements.has(id)) elements.set(id, make());
    return elements.get(id);
  };
  vm.runInNewContext(source, {
    document: { querySelector: lookup, createElement: make },
    window, Event: class { constructor(type) { this.type = type; } },
    renderLaunch() {}, controlsRole: role, controlsRequest: respond,
  });
  return { lookup, events, refresh: lookup("#refresh-monitor").events.click };
}

(async () => {
  const cases = [
    { role: "admin", metricsFail: true, serviceFail: false, visible: true, resources: false },
    { role: "admin", metricsFail: false, serviceFail: false, visible: true, resources: true },
    { role: "admin", metricsFail: false, serviceFail: true, visible: false, resources: false },
    { role: "standard", metricsFail: false, serviceFail: false, visible: true, resources: false },
  ];
  for (const c of cases) {
    const calls = [];
    const panel = boot(c.role, async route => {
      calls.push(route);
      if (route === "/api/services") {
        if (c.serviceFail) throw Error("unavailable");
        return [{ id: "jellyfin", name: "Jellyfin", status: "running" }];
      }
      assert.equal(route, "/api/stats");
      if (c.metricsFail) throw Error("unavailable");
      return { host: { cpu_percent: 5, mem_total: 8, mem_used: 3 } };
    });
    await panel.refresh();
    assert.equal(panel.lookup("#monitor-services").children[0]?.textContent,
      c.visible ? "Jellyfin: Attivo" : undefined);
    assert.equal(panel.lookup("#monitor-resources").hidden, !c.resources);
    assert.equal(panel.events.includes("controls-admin-ready"), c.role === "admin" && c.visible);
    assert.equal(calls.includes("/api/stats"), c.role === "admin" && c.visible);
  }
  console.log("OK: 4 service-status and metrics cases");
})().catch(err => { console.error(err); process.exitCode = 1; });
