import React from "react";

// Only rendered by DashboardApp after its admin-role check.
// No backend executor, credentials, SSH proxy, dynamic destination or iframe.
// Tailscale's own independent console enforces the real authorization.
export default function TerminalPage() {
  return <section className="core-page">
    <h2>Terminale Linux del server</h2>
    <p>Accesso amministrativo separato via Tailscale SSH. Il terminale opera sull'host Linux, non nel container del pannello.</p>
    <article className="core-module">
      <h3>Console SSH nel browser</h3>
      <p>Apri Machines, seleziona il nodo Tailscale dell'host Linux (non il container homeserver) e scegli SSH. Accedi con il tuo account Tailscale autorizzato e il tuo utente Linux non root.</p>
      <p><a className="button" href="https://login.tailscale.com/admin/machines" target="_blank" rel="noopener noreferrer">Apri console SSH Tailscale ↗</a></p>
      <p>Lo stato e i permessi SSH dell'host devono essere verificati dal terminale locale: questa pagina non certifica che l'accesso sia abilitato.</p>
    </article>
    <article className="core-module">
      <h3>Prima configurazione</h3>
      <p>Sul Dell, da un terminale locale del tuo utente Linux, esegui il controllo in sola lettura:</p>
      <pre><code>./src/scripts/terminal-host.sh</code></pre>
      <p>Configura la policy Tailscale per il solo amministratore, verifica il nodo host e abilita SSH come descritto in docs/terminale.md. Non esporre la porta 22 sul router.</p>
      <p><a href="https://tailscale.com/docs/features/tailscale-ssh/tailscale-ssh-console" target="_blank" rel="noopener noreferrer">Guida ufficiale Tailscale SSH Console ↗</a></p>
    </article>
    <article className="core-module">
      <h3>Comandi di verifica</h3>
      <p>Da eseguire nella sessione SSH dopo il login, non nella GUI del pannello:</p>
      <pre><code>{"whoami\nhostname\ndocker ps\npython3 --version\nsensors"}</code></pre>
      <p>I comandi Docker possono equivalere a privilegi root. Non usare Docker Compose globale in modalità esclusiva, non modificare o cancellare volumi mentre un backup è attivo.</p>
    </article>
    <p>La sessione SSH è indipendente dal login HomeServer. Per terminarla usa <code>exit</code> o chiudi la finestra SSH; il logout dal pannello non la chiude.</p>
  </section>;
}
