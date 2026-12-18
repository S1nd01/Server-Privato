/* Compact administrative microviews; proof issued independently for each request. */
const adminArea = document.querySelector("#management");
if (adminArea) {
  const view = document.querySelector("#management-view");
  const notice = document.querySelector("#management-notice");
  let version = 0;
  function clear() { version++; adminArea.hidden = true; view.replaceChildren(); notice.textContent = ""; }
  document.querySelector("#login").addEventListener("submit", clear);
  document.querySelector("#logout").addEventListener("click", clear);
  const originalMonitor = document.querySelector("#refresh-monitor");
  originalMonitor.addEventListener("click", async () => {
    const current = version;
    try { await request("control", "/api/modes"); if (current === version) adminArea.hidden = false; }
    catch { if (current === version) clear(); }
  });

  async function request(proofKind, path, method = "GET", data) {
    const proof = await pilotAdminProof(proofKind);
    if (!proof) throw new Error("Accesso amministratore richiesto.");
    const res = await fetch(path, {
      method, credentials: "same-origin", cache: "no-store", redirect: "error",
      headers: {"X-Pilot-Admin-Proof": proof, "X-HomeServer-Request": "1",
        ...(data === undefined ? {} : {"Content-Type": "application/json"})},
      body: data === undefined ? undefined : JSON.stringify(data),
    });
    if (!res.ok) throw new Error("Operazione non disponibile (" + res.status + "). Aggiorna lo stato prima di riprovare.");
    return res.status === 204 ? null : res.json();
  }
  const component = (tag, label) => Object.assign(document.createElement(tag), {textContent: label});
  const safe = /^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$/;
  const stateLabel = key => ({running: "Attivo", stopped: "Fermo", not_created: "Non avviato", partial: "Parziale", exited: "Fermo"})[key] || "Non disponibile";
  function button(where, label, fn) {
    const b = component("button", label); b.type = "button"; where.append(b);
    b.addEventListener("click", async () => {
      if (b.disabled) return;
      const current = version; b.disabled = true;
      try { await fn(current); } catch (err) { if (current === version) notice.textContent = err.message; }
      finally { b.disabled = false; }
    });
    return b;
  }
  function confirm(where, label, message, fn) {
    button(where, label, () => {
      where.querySelector("[data-confirm]")?.remove();
      const row = component("div", ""); row.dataset.confirm = "1"; row.setAttribute("role", "group"); row.setAttribute("aria-label", "Conferma operazione");
      row.append(component("p", message)); where.append(row);
      button(row, "Annulla", () => row.remove());
      button(row, "Conferma", async current => {
        if (row.dataset.sending) return;
        row.dataset.sending = "1";
        for (const control of row.querySelectorAll("button")) control.disabled = true;
        try { await fn(current); } finally { row.remove(); }
      });
    });
  }
  async function services(current) {
    const rows = await request("list", "/api/services"); if (current !== version) return;
    view.append(component("h3", "Gestione servizi"));
    const detail = component("section", ""); detail.setAttribute("aria-label", "Dettagli servizio");
    const choices = component("div", "");
    for (const row of rows) if (safe.test(row.id)) {
      button(choices, "Dettagli " + row.name, async () => {
        const selection = ++version; detail.replaceChildren();
        await service(detail, row.id, selection);
      });
    }
    view.append(choices, detail);
  }
  async function service(where, id, current, updated) {
    const base = "/api/services/" + encodeURIComponent(id);
    const row = updated || await request("control", base);
    if (version !== current) return;
    where.replaceChildren(component("h4", row.name + " · " + stateLabel(row.status)),
      component("p", row.description || ""));
    const actions = (section, path, name) => {
      for (const [action, label] of [["start","Avvia"],["stop","Ferma"],["restart","Riavvia"]]) {
        if (action !== "start" && row.can_stop !== true) continue;
        confirm(section, label + " " + name, label + " " + name + "? Il servizio potrebbe interrompersi.", async v => {
          const changed = await request("control", path + "/" + action, "POST");
          if (v === version) { notice.textContent = "Operazione completata."; await service(where, id, v, changed); }
        });
      }
    };
    const parentActions = component("div", ""); where.append(parentActions); actions(parentActions, base, row.name);
    button(parentActions, "Leggi risorse", async v => {
      const data = await request("stats", "/api/stats");
      if (version !== v) return;
      parentActions.querySelector("[data-resource-summary]")?.remove();
      const info = data.services?.[id];
      const value = (n, unit) => Number.isFinite(n) ? n + unit : "non disponibile";
      const box = component("p",info ? "CPU: " + value(info.cpu_percent,"%") + " · RAM: " +
        value(Number.isFinite(info.mem_bytes) ? Math.round(info.mem_bytes / 1048576) : null," MiB") :
        "Risorse non disponibili.");
      box.dataset.resourceSummary = "1"; parentActions.append(box);
    });
    for (const c of row.containers || []) {
      if (!safe.test(c.name)) continue;
      const details = component("details", "");
      details.append(component("summary", c.name + " · " + stateLabel(c.status)));
      const path = base + "/containers/" + encodeURIComponent(c.name);
      actions(details, path, c.name);
      button(details, "Leggi log", async v => {
        const result = await request("control", path + "/logs?tail=200");
        if (v !== version) return;
        details.querySelector("[data-log]")?.remove();
        const log = component("div",""); log.dataset.log = "1"; details.append(log);
        const filterLabel = component("label","Filtro log ");
        const filter = component("select","");
        for (const label of ["Tutti","Errori","Avvisi"]) filter.append(component("option",label));
        filterLabel.append(filter); log.append(filterLabel);
        if (result.truncated) log.append(component("p","Log troncato dal server."));
        const pre = component("pre",""); log.append(pre);
        function display() {
          const pattern = filter.value === "Errori" ? /error|errore|fatal|exception/i : filter.value === "Avvisi" ? /warn|avviso/i : null;
          pre.textContent = String(result.text || "").split("\n").slice(-200).filter(line => !pattern || pattern.test(line)).join("\n");
        }
        filter.addEventListener("change", display); display();
      });
      where.append(details);
    }
  }
  async function modes(current) {
    const [rows, states] = await Promise.all([request("control", "/api/modes"), request("list", "/api/services")]);
    if (current !== version) return;
    const status = new Map(states.map(row => [row.id, row.status]));
    view.append(component("h3","Modalità server"));
    for (const row of rows) if (safe.test(row.id)) {
      const group = component("section","");
      const active = row.services?.length && row.services.every(s => row.action === "start" ? status.get(s) === "running" : ["stopped","not_created"].includes(status.get(s)));
      group.append(component("p", row.name + " · " + (active ? "Attiva" : "Non attiva") + ": " + row.description));
      confirm(group, "Applica " + row.name, "Modifica lo stato di più servizi. Applicare " + row.name + "?", async v => {
        const result = await request("control", "/api/modes/" + encodeURIComponent(row.id) + "/apply", "POST");
        if (v === version) {
          notice.textContent = "Modalità applicata. Container saltati: " + (result.skipped?.length || 0);
          view.replaceChildren(); await modes(v);
        }
      });
      view.append(group);
    }
  }
  async function backup(current) {
    const data = await request("backup", "/api/backup/status"); if (current !== version) return;
    view.append(component("h3","Backup e ripristino"),
      component("p", data.initialized === true ? "Archivio inizializzato." : "Archivio non disponibile o non inizializzato."),
      component("p", "Ultima copia: " + (data.last_backup_at || "non disponibile")),
      component("p", "Ultimo ripristino verificato: " + (data.last_verified_restore?.at || "non disponibile")));
    if (!data.configured || data.problems?.length) for (const problem of data.problems || []) view.append(component("p", problem));
    if (data.retention_pending) view.append(component("p","Operazioni di conservazione in corso."));
    if (data.job) view.append(component("p", "Job: " + data.job.kind + " · " + data.job.result));
    const out = component("div","");
    button(view, "Leggi snapshot", async v => {
      const rows = await request("backup", "/api/backup/snapshots");
      if (v === version) out.replaceChildren(...rows.map(row => component("p", row.id + " · " + row.time)));
    });
    button(view, "Leggi log backup", async v => {
      const result = await request("backup", "/api/backup/jobs/current/logs?tail=200");
      if (v === version) out.replaceChildren(component("pre", result.logs || ""));
    });
    if (data.configured && data.initialized !== null && !data.retention_pending && data.job?.result !== "running") {
      const jobs = [["init", "Inizializza archivio", data.initialized === false],
        ["check", "Verifica archivio", data.initialized === true],
        ["backup", "Avvia copia conservativa", data.initialized === true && data.capabilities?.preserve_existing === true]];
      for (const [kind, label, allowed] of jobs) if (allowed) confirm(view, label, label + "? Nessuno snapshot verrà eliminato da questa operazione.", async v => {
        await request("backup", "/api/backup/jobs", "POST", kind === "backup" ? {kind, preserve_existing:true} : {kind});
        if (v === version) notice.textContent = "Operazione accodata. Riapri la sezione per verificare lo stato.";
      });
      if (data.initialized === true && data.capabilities?.preserve_existing !== true)
        view.append(component("p","Avvio copia non disponibile: il backend non conferma la conservazione degli snapshot."));
    }
    view.append(out);
  }
  async function users(current) {
    const data = await request("users", "/api/users"); if (current !== version) return;
    view.append(component("h3","Utenti e permessi"));
    for (const row of data.users || []) {
      if (!safe.test(row.username)) continue;
      const section = component("section","");
      section.append(component("p",row.username + " · " + (row.services?.join(", ") || "Nessun servizio")));
      confirm(section,"Revoca " + row.username, "Rimuovere l’account standard e revocarne le sessioni?", async v => {
        await request("users", "/api/users/" + encodeURIComponent(row.username), "DELETE");
        if (v === version) { notice.textContent = "Account revocato."; view.replaceChildren(); await users(v); }
      });
      view.append(section);
    }
    const form = component("form",""); form.autocomplete = "off";
    const username = field(form,"Nome utente","text"); username.autocomplete = "off"; username.maxLength = 32;
    const password = field(form,"Password nuova","password"); password.autocomplete = "new-password"; password.minLength = 15; password.maxLength = 128;
    const grants = component("fieldset",""); grants.append(component("legend","Servizi assegnati")); form.append(grants);
    const allowed = new Map();
    for (const app of data.services || []) if (safe.test(app.id)) {
      const label = component("label",app.name);
      const checkbox = component("input",""); checkbox.type = "checkbox"; label.prepend(checkbox); grants.append(label);
      allowed.set(app.id, checkbox);
    }
    const submit = component("button","Crea utente standard"); submit.type = "submit"; form.append(submit); view.append(form);
    form.addEventListener("submit", async e => {
      e.preventDefault(); if (submit.disabled || !form.reportValidity()) return;
      submit.disabled = true;
      const selected = [...allowed].filter(([, input]) => input.checked).map(([sid]) => sid);
      const body = {username:username.value,password:password.value,services:selected};
      password.value = "";
      try {
        await request("users", "/api/users", "POST", body);
        if (current === version) { notice.textContent = "Utente creato."; view.replaceChildren(); await users(current); }
      } catch (err) { if (current === version) notice.textContent = err.message; }
      finally { submit.disabled = false; body.password = ""; }
    });
  }
  function field(parent, caption, type) {
    const label = component("label",""); label.append(component("span",caption));
    const input = component("input",""); input.type = type; input.required = true; label.append(input); parent.append(label); return input;
  }
  async function network(current) {
    const [data, session] = await Promise.all([request("control","/api/tailscale/status"),request("control","/api/session")]);
    if (current !== version) return;
    view.append(component("h3","Rete e sessione"),
      component("p", "Tailscale: " + (data.state || "non disponibile")),
      component("p", "Sessione: " + session.username + " · " + session.role),
      component("p", "HTTPS Tailscale: " + (data.https_enabled === true ? "attivo" : "non disponibile")));
    for (const peer of data.peers || []) view.append(component("p", peer.name + " · " + (peer.online ? "Online" : "Offline")));
    view.append(component("p","Per l’uso mobile apri questa dashboard HTTPS dal browser e usa il menu per aggiungerla alla schermata Home, se disponibile."));
  }
  async function access(current) {
    const data = await request("control","/api/access"); if (current !== version) return;
    view.append(component("h3","Istruzioni di accesso"));
    for (const row of data.items || []) {
      const details = component("details","");
      details.append(component("summary", row.name), component("p",row.where),component("p",row.note));
      if (row.command) {
        const command = component("pre",row.command); details.append(command);
        button(details,"Copia comando", async v => {
          try { await navigator.clipboard.writeText(row.command); if (version === v) notice.textContent = "Comando copiato."; }
          catch {
            const selection = window.getSelection(), range = document.createRange();
            range.selectNodeContents(command); selection.removeAllRanges(); selection.addRange(range);
            if (version === v) notice.textContent = "Comando selezionato. Copialo con il menu del browser.";
          }
        });
      }
      view.append(details);
    }
  }
  async function admin(current) {
    const [stats, visits, reboot] = await Promise.all([
      request("stats","/api/stats"),request("control","/api/session/history"),request("control","/api/host/reboot")]);
    if (current !== version) return;
    const host = stats.host || {};
    const value = (number, unit) => Number.isFinite(number) ? number + unit : "non disponibile";
    const mib = n => Number.isFinite(n) ? Math.round(n / 1048576) : null;
    view.append(component("h3","Amministrazione"),
      component("p","CPU host: " + value(host.cpu_percent,"%") + " · RAM: " + value(mib(host.mem_used)," MiB") +
        " · Temperatura: " + value(host.temp_c," °C") + " · Uptime: " + value(Number.isFinite(host.uptime_s) ? Math.floor(host.uptime_s/60) : null," min")));
    for (const disk of host.disks || []) view.append(component("p", disk.label + ": " + value(mib(disk.used)," MiB") + " usati"));
    const services = component("details",""); services.append(component("summary","Risorse per servizio"));
    for (const [sid, serviceStats] of Object.entries(stats.services || {}))
      services.append(component("p",sid + " · CPU " + value(serviceStats.cpu_percent,"%") + " · RAM " + value(mib(serviceStats.mem_bytes)," MiB")));
    view.append(services,component("h4","Accessi degli ultimi sette giorni"));
    for (const day of visits || []) view.append(component("p", day.day + ": " + day.count));
    if (!reboot.enabled) { view.append(component("p","Riavvio host disabilitato.")); return; }
    button(view,"Riavvia host", () => {
      if (view.querySelector("#confirm-reboot")) return;
      const form = component("form",""); form.id = "confirm-reboot"; form.autocomplete = "off";
      form.append(component("p","Il server sarà temporaneamente irraggiungibile."));
      const input = field(form,"Password amministratore","password");
      input.autocomplete = "current-password"; input.maxLength = 128;
      button(form,"Annulla",() => form.remove());
      const submit = component("button","Conferma riavvio host"); submit.type = "submit"; form.append(submit);
      form.addEventListener("submit", async e => {
        e.preventDefault(); if (submit.disabled || !form.reportValidity()) return;
        submit.disabled = true;
        const password = input.value; input.value = "";
        try {
          await request("control","/api/host/reboot","POST",{password});
          if (current === version) { notice.textContent = "Richiesta di riavvio accettata."; form.remove(); }
        } catch (err) { if (current === version) notice.textContent = err.message; }
        finally { submit.disabled = false; }
      });
      view.append(form); input.focus();
    });
  }
  for (const [id, label, fn] of [
    ["services", "Gestione servizi", services], ["modes", "Modalità", modes], ["backup", "Backup e snapshot", backup],
    ["users","Utenti e permessi",users],["network","Rete e sessione",network],["access","Accessi",access],["admin","Amministrazione",admin]]) {
    const control = button(document.querySelector("#management-nav"), label, async () => {
      const current = ++version; view.replaceChildren(); notice.textContent = "";
      try { await fn(current); } catch (err) { if (current === version) notice.textContent = err.message; }
    });
    control.id = "management-" + id;
  }
}
