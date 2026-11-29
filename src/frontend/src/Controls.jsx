import React, { useEffect, useState } from "react";
import { api } from "./api.js";
import { Card } from "./ui.jsx";

const ACTIONS = { avvia: "start", ferma: "stop", riavvia: "restart" };
const LEVELS = { tutti: null, errori: /\b(?:err|error|errors|errore|fatal|panic|critical)\b/i, avvisi: /\b(?:wrn|warn|warning|avviso)\b/i };

export default function Controls({ services, onChanged }) {
  const targets = services.flatMap((service) =>
    service.containers.filter((container) => container.status !== "not_created")
      .map((container) => ({ ...container, service })),
  );
  const [selected, select] = useState("");
  const [level, setLevel] = useState("tutti");
  const [command, setCommand] = useState("");
  const [logs, setLogs] = useState(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [canReboot, setCanReboot] = useState(false);
  const [confirmReboot, setConfirmReboot] = useState(false);
  const [rebootPassword, setRebootPassword] = useState("");
  const target = targets.find((item) => item.name === selected) || targets[0];

  useEffect(() => {
    let active = true;
    api("/host/reboot").then((result) => {
      if (active) setCanReboot(result.enabled);
    }).catch(() => {});
    return () => { active = false; };
  }, []);

  function path(item) {
    return `/services/${encodeURIComponent(item.service.id)}/containers/${encodeURIComponent(item.name)}`;
  }

  async function run(verb, names = [], filter = level, password = "") {
    if (busy) return;
    setMessage("");
    setError("");
    const items = names.map((name) => targets.find((item) => item.name === name));
    const reboot = verb === "riavvia" && names.length === 1 && names[0] === "server";
    if (reboot) {
      if (!canReboot) {
        setError("Riavvio del server disabilitato. Vedi la guida Controlli.");
        return;
      }
      if (!password) {
        setConfirmReboot(true);
        return;
      }
    } else {
      if (!items.length || items.some((item) => !item)) {
        setError("Indica uno o più container presenti nel pannello.");
        return;
      }
      if (verb === "log" && items.length !== 1) {
        setError("Indica un solo container per leggere i log.");
        return;
      }
      if (verb === "ferma" || verb === "riavvia") {
        if (items.some((item) => !item.service.can_stop)) {
          setError("Uno dei container selezionati è protetto dall’arresto.");
          return;
        }
        if (!window.confirm(`${verb === "ferma" ? "Arrestare" : "Riavviare"} ${names.join(", ")}?`)) return;
      }
    }
    setBusy(true);
    try {
      if (reboot) {
        await api("/host/reboot", { method: "POST", json: { password } });
        setCanReboot(false);
        setConfirmReboot(false);
        setMessage("Richiesta registrata. La connessione potrebbe interrompersi.");
      } else if (verb === "log") {
        const result = await api(path(items[0]) + "/logs");
        select(items[0].name);
        setLevel(filter);
        setLogs({ name: items[0].name, ...result });
      } else {
        const results = [];
        for (const item of items) {
          try {
            await api(path(item) + "/" + ACTIONS[verb], { method: "POST" });
            results.push(`${item.name}: completato`);
          } catch (failure) {
            results.push(`${item.name}: ${failure.message}`);
          }
        }
        setMessage(results.join(" · "));
        await onChanged();
      }
    } catch (failure) {
      setError(failure.message);
    } finally {
      if (reboot) setRebootPassword("");
      setBusy(false);
    }
  }

  function submit(event) {
    event.preventDefault();
    const [inputVerb, ...inputArgs] = command.trim().toLowerCase().split(/[\s,]+/);
    const verb = { accendi: "avvia", spegni: "ferma" }[inputVerb] || inputVerb;
    const args = verb === "riavvia" && inputArgs.join(" ") === "il server" ? ["server"] : inputArgs;
    const levels = Object.keys(LEVELS);
    if (verb === "log" && (args.length === 1 || (args.length === 2 && levels.includes(args[1])))) {
      run(verb, args.slice(0, 1), args[1] || level);
    } else if (Object.hasOwn(ACTIONS, verb)) {
      run(verb, [...new Set(args)]);
    } else {
      setError("Usa avvia, ferma, riavvia o log, seguiti dal nome del container.");
    }
  }

  const visibleLogs = logs?.name === target?.name ? logs : null;
  const text = visibleLogs?.text || "";
  const visibleText = LEVELS[level] ? text.split("\n").filter((line) => LEVELS[level].test(line)).join("\n") : text;
  return (
    <div className="page-stack">
      <Card title="Comandi">
        <form className="control-input" onSubmit={submit}>
          <label htmlFor="control-command">Comando</label>
          <input id="control-command" value={command} onChange={(event) => setCommand(event.target.value)}
            aria-describedby="control-help" maxLength={300} required />
          <button className="button primary" disabled={busy}>Esegui</button>
        </form>
        <details className="muted-copy">
          <summary id="control-help">Comandi supportati</summary>
          <ul>
            <li><code>accendi jellyfin</code> o <code>avvia jellyfin</code></li>
            <li><code>spegni radarr, sonarr</code> o <code>ferma radarr, sonarr</code></li>
            <li><code>riavvia jellyfin</code></li>
            <li><code>log jellyfin tutti</code>, <code>log jellyfin errori</code> o <code>log jellyfin avvisi</code></li>
            <li><code>riavvia il server</code> (richiede il servizio host)</li>
          </ul>
          <p>Usa i nomi del selettore. Per le azioni su più container separali con una virgola.</p>
        </details>
        <button type="button" className="button danger" disabled={busy || !canReboot}
          onClick={() => run("riavvia", ["server"])}>Riavvia server</button>
        {confirmReboot && canReboot && (
          <form className="confirm-box" onSubmit={(event) => {
            event.preventDefault();
            run("riavvia", ["server"], level, rebootPassword);
          }}>
            <p>Durante il riavvio perderai temporaneamente la connessione.</p>
            <label htmlFor="reboot-password">Password di amministratore</label>
            <input id="reboot-password" type="password" autoComplete="current-password" required
              value={rebootPassword} onChange={(event) => setRebootPassword(event.target.value)} />
            <button className="button danger" disabled={busy}>Conferma riavvio</button>
            <button type="button" className="button subtle" disabled={busy} onClick={() => {
              setConfirmReboot(false);
              setRebootPassword("");
            }}>Annulla</button>
          </form>
        )}
        {!canReboot && <p className="muted-copy">Il riavvio richiede la configurazione del servizio host.</p>}
        {message && <p role="status">{message}</p>}
        {error && <p role="alert" className="warning-box">{error}</p>}
      </Card>
      <Card title="Log dei container">
        <div className="control-input">
          <label htmlFor="control-container">Container</label>
          <select id="control-container" value={target?.name || ""} disabled={!target || busy}
            onChange={(event) => select(event.target.value)}>
            {!target && <option value="">Nessun container disponibile</option>}
            {targets.map((item) => <option key={item.name}>{item.name}</option>)}
          </select>
          <label htmlFor="control-level">Filtro</label>
          <select id="control-level" value={level} onChange={(event) => setLevel(event.target.value)}>
            <option value="tutti">Tutte le righe</option>
            <option value="errori">Errori</option>
            <option value="avvisi">Avvisi (warning)</option>
          </select>
        </div>
        <div className="action-row">
          <button className="button primary" disabled={busy || !target} onClick={() => run("log", [target.name])}>Leggi ultime 200 righe</button>
          {Object.keys(ACTIONS).map((verb) => (
            <button key={verb} className="button subtle"
              disabled={busy || !target || (verb !== "avvia" && !target.service.can_stop)}
              onClick={() => run(verb, [target.name])}>{verb[0].toUpperCase() + verb.slice(1)} container</button>
          ))}
        </div>
        {visibleLogs?.truncated && <p className="warning-box">L’output supera 128 KiB ed è stato troncato.</p>}
        {visibleLogs && <pre className="log-output" tabIndex={0} aria-label="Output dei log">{visibleText || "Nessuna riga corrispondente."}</pre>}
      </Card>
    </div>
  );
}
